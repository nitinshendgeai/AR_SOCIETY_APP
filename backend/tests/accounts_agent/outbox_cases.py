"""Durable notification outbox (Prompt 4A) — the cases that run on SQLite AND on PostgreSQL (see the two files that import them): atomic creation, recovery after a crash/restart, per-recipient delivery, back-off,
dead-letter, lock expiry, escalation, isolation, visibility.

Every test marked `odb` runs on SQLite and, when AGENT_TEST_PG_URL names a THROWAWAY PostgreSQL database, on PostgreSQL too.
The `pg_only` ones need real transactions and row locks (visibility between connections, FOR UPDATE SKIP LOCKED, racing threads)."""
import uuid
from datetime import datetime, timedelta

import pytest
from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.models.notification import Notification
from app.models.society import AccountStatus
from app.models.user import UserStatus
from app.modules.accounts_agent import worker
from app.modules.accounts_agent.models.agent import (
    AgentAuditLog, AgentEvent, AgentFinding, AgentNotificationDelivery as Delivery, AgentNotificationJob as Job, AgentProposal,
)
from app.modules.accounts_agent.services import notify, notify_outbox as outbox, proposals
from app.modules.accounts_agent.services.engine import get_settings, process_event
from app.services.notification_service import NotificationService
from tests.accounts_agent.helpers import Rig
from tests.conftest import make_user, place_in

API = "/api/v1/accounts-agent"


# ── fixtures ──────────────────────────────────────────────────────────────────────────────────────────────────────

def new_rig(db):
    r = Rig(db, uuid.uuid4().hex[:8])
    r.society.account_status = AccountStatus.ACTIVE
    db.commit()
    return r


def officer(db, rig, role="Committee Treasurer", society=None):
    return place_in(db, make_user(db, f"{role[:4].lower()}{uuid.uuid4().hex[:6]}@o.com", role=role), society or rig.society)["user"]


def finding(db, rig, severity="HIGH"):
    f = AgentFinding(society_id=rig.sid, category="test", finding_class="confirmed_validation_failure", severity=severity, confidence=1.0,
                     rule_code="R-T", dedupe_key=f"T:{uuid.uuid4().hex}", title="Test finding", explanation="x",
                     recommended_action="Check the entry and correct it.", transaction_ref="V-1", status="NEW")
    db.add(f)
    db.commit()
    return f


def inbox(db, user):
    return db.query(Notification).filter(Notification.user_id == user.id, Notification.module == notify.MODULE).all()


def jobs(db, rig):
    return db.query(Job).filter(Job.society_id == rig.sid).order_by(Job.created_at).all()


def deliveries(db, job):
    return db.query(Delivery).filter(Delivery.job_id == job.id).all()


def audits(db, rig, action):
    return db.query(AgentAuditLog).filter(AgentAuditLog.society_id == rig.sid, AgentAuditLog.action == action).all()


def make_due(db):
    db.query(Job).filter(Job.status == "failed").update({"next_attempt_at": datetime.utcnow() - timedelta(seconds=1)})
    db.commit()


def a_pass(db, wid="w1"):
    make_due(db)
    return outbox.deliver_due(db, wid)


def failing_for(monkeypatch, users):
    """The in-app write fails for these users, always (a database that rejects their rows)."""
    real = NotificationService.send
    ids = {u.id for u in users}

    def send(db_, user_id, *a, **k):
        return None if user_id in ids else real(db_, user_id, *a, **k)
    monkeypatch.setattr(NotificationService, "send", staticmethod(send))


def later_all_work(monkeypatch):
    monkeypatch.undo()


def only_enqueue(db, rig, severity="HIGH"):
    """A job that is committed but not yet delivered (the process 'died' right after the commit)."""
    f = finding(db, rig, severity)
    notify.notify_findings(db, rig.sid, [f], commit=False)
    db.commit()
    db.info.pop("agent_notify_jobs", None)
    return f


def _clean(s):
    """The PostgreSQL schema lives for the whole module: start each test with an empty outbox (a worker pass is global)."""
    s.query(Delivery).delete()
    s.query(Job).delete()
    s.commit()


# ═════════════════════════════ 1-3. atomic creation (PostgreSQL: real transactions) ═════════════════════════════

def _duplicate_pair(rig, db):
    ven = rig.vendor()
    rig.payment(2, "security_charges", 25000, vendor=ven, reference="INV-9")
    return rig.payment(2, "security_charges", 25000, vendor=ven, reference="INV-9")


# ═════════════════════════════ 6-7. per-recipient delivery, partial delivery ═════════════════════════════

def _committee_of_two(odb, rig):
    for u in (rig.admin["user"], rig.chair["user"]):
        u.status = UserStatus.INACTIVE
    odb.commit()
    return officer(odb, rig, "Committee Member"), officer(odb, rig, "Committee Member")


# ═════════════════════════════ 17. visibility and recovery (authorised users only) ═════════════════════════════

def _dead_job(db, rig, monkeypatch, severity="HIGH"):
    t = officer(db, rig)
    failing_for(monkeypatch, [t])
    notify.notify_findings(db, rig.sid, [finding(db, rig, severity)])
    for _ in range(worker.MAX_ATTEMPTS + 1):
        a_pass(db)
    monkeypatch.undo()
    return t, jobs(db, rig)[0]


def test_an_automatic_correction_alert_is_recorded_with_the_proposal(odb):
    rig = new_rig(odb)
    rig.auto_corrections(True)
    t = officer(odb, rig)
    _duplicate_pair(rig, odb)
    worker.run_once(odb, "w", 500)
    (p,) = odb.query(AgentProposal).filter_by(society_id=rig.sid).all()
    (j,) = odb.query(Job).filter(Job.society_id == rig.sid, Job.dedupe == f"correction-ready:{p.id}").all()
    assert j.status == "sent" and len([n for n in inbox(odb, t) if not n.entity_id.startswith("learning")]) == 1   # one alert, not two
    assert not [x for x in jobs(odb, rig) if x.kind == "findings" and x.status != "sent"]


# ═════════════════════════════ 4, 18. restart recovery ═════════════════════════════

def test_a_job_committed_before_a_crash_is_delivered_by_the_next_worker(odb):
    rig = new_rig(odb)
    t = officer(odb, rig)
    only_enqueue(odb, rig)
    assert inbox(odb, t) == [] and jobs(odb, rig)[0].status == "pending"
    odb.close()                                                           # the process is gone
    assert outbox.deliver_due(odb, "worker-after-restart") == 1
    (n,) = inbox(odb, t)
    assert n.extra_data["job_id"] == str(jobs(odb, rig)[0].id) and jobs(odb, rig)[0].status == "sent"


def test_a_born_leased_job_of_a_dead_worker_is_recovered_after_its_lease_expires(odb):
    rig = new_rig(odb)
    t = officer(odb, rig)
    f = finding(odb, rig)
    lease = type("E", (), {"locked_by": "dead-worker", "locked_until": datetime.utcnow() + timedelta(seconds=120)})()
    notify.enqueue_findings(odb, rig.sid, [f], token="e1:1", lease_from=lease)
    odb.commit()
    (j,) = jobs(odb, rig)
    assert j.status == "processing" and j.locked_by == "dead-worker"
    assert outbox.deliver_due(odb, "w2") == 0 and inbox(odb, t) == []        # its owner is presumably still working
    j.locked_until = datetime.utcnow() - timedelta(seconds=1)               # the lease ran out: the worker died
    odb.commit()
    assert outbox.deliver_due(odb, "w2") == 1 and len(inbox(odb, t)) == 1


def test_a_failed_job_is_retried_after_a_restart_and_succeeds(odb, monkeypatch):
    rig = new_rig(odb)
    t = officer(odb, rig)
    failing_for(monkeypatch, [t])
    notify.notify_findings(odb, rig.sid, [finding(odb, rig)])
    (j,) = jobs(odb, rig)
    assert j.status == "failed" and inbox(odb, t) == [] and j.next_attempt_at > datetime.utcnow()
    monkeypatch.undo()                                                    # the database recovers; the process restarts
    odb.close()
    assert outbox.deliver_due(odb, "w-new") == 0                           # not due yet: back-off is respected
    assert a_pass(odb, "w-new") == 1 and len(inbox(odb, t)) == 1 and jobs(odb, rig)[0].status == "sent"


# ═════════════════════════════ 5. crash after the notification insert ═════════════════════════════

def test_a_crash_before_the_delivery_commit_leaves_no_notification_and_one_after_the_retry(odb, monkeypatch):
    rig = new_rig(odb)
    t = officer(odb, rig)
    only_enqueue(odb, rig)
    real_commit = Session.commit
    calls = {"n": 0}

    def flaky_commit(self):
        calls["n"] += 1
        if calls["n"] == 3:                                               # the commit that would record the notification + delivery
            raise RuntimeError("process killed")
        return real_commit(self)
    monkeypatch.setattr(Session, "commit", flaky_commit)
    assert outbox.deliver_due(odb, "w1") == 0
    monkeypatch.setattr(Session, "commit", real_commit)
    odb.rollback()
    assert inbox(odb, t) == []                                            # notification and delivery record are one commit
    make_due(odb)
    odb.query(Job).update({"locked_until": datetime.utcnow() - timedelta(seconds=1)})
    odb.commit()
    outbox.deliver_due(odb, "w2")
    assert len(inbox(odb, t)) == 1


def test_a_notification_already_written_for_the_job_is_adopted_not_duplicated(odb):
    rig = new_rig(odb)
    t = officer(odb, rig)
    f = only_enqueue(odb, rig)
    (j,) = jobs(odb, rig)
    # the notification was committed, but the delivery record never was (the older, non-atomic crash window)
    odb.add(Delivery(job_id=j.id, society_id=rig.sid, user_id=t.id, route="treasurer"))
    odb.add(Notification(user_id=t.id, title="x", body="x", module=notify.MODULE, entity_id=f"finding:{f.id}", extra_data={"job_id": str(j.id)}))
    odb.commit()
    assert outbox.deliver_due(odb, "w1") == 0
    assert len(inbox(odb, t)) == 1
    (d,) = deliveries(odb, j)
    assert d.status == "sent" and d.notification_id == inbox(odb, t)[0].id and jobs(odb, rig)[0].status == "sent"


def test_each_recipient_has_their_own_delivery_state(odb):
    rig = new_rig(odb)
    a, b = _committee_of_two(odb, rig)
    notify.notify_findings(odb, rig.sid, [finding(odb, rig)])
    (j,) = jobs(odb, rig)
    ds = deliveries(odb, j)
    assert {d.user_id for d in ds} == {a.id, b.id} and {d.status for d in ds} == {"sent"} and {d.route for d in ds} == {"committee"}


def test_only_the_recipient_who_failed_is_retried(odb, monkeypatch):
    rig = new_rig(odb)
    a, b = _committee_of_two(odb, rig)
    failing_for(monkeypatch, [a])
    notify.notify_findings(odb, rig.sid, [finding(odb, rig)])
    (j,) = jobs(odb, rig)
    assert j.status == "failed" and len(inbox(odb, b)) == 1 and inbox(odb, a) == []
    assert {d.user_id: d.status for d in deliveries(odb, j)} == {a.id: "failed", b.id: "sent"}
    monkeypatch.undo()
    assert a_pass(odb) == 1
    assert len(inbox(odb, a)) == 1 and len(inbox(odb, b)) == 1               # b was NOT told a second time
    assert jobs(odb, rig)[0].status == "sent"


# ═════════════════════════════ 8-10. back-off, dead letter, lock expiry ═════════════════════════════

def test_retries_back_off_exponentially(odb, monkeypatch):
    rig = new_rig(odb)
    t = officer(odb, rig)
    failing_for(monkeypatch, [t])
    notify.notify_findings(odb, rig.sid, [finding(odb, rig)])
    seen = []
    for attempt in range(1, 5):
        j = jobs(odb, rig)[0]
        seen.append(round((j.next_attempt_at - datetime.utcnow()).total_seconds()))
        assert j.status == "failed"
        a_pass(odb)
    expected = [worker.backoff(k).total_seconds() for k in range(1, 5)]
    assert all(abs(s - e) <= 5 for s, e in zip(seen, expected)), (seen, expected)
    assert expected == [30, 60, 120, 240]


def test_after_the_maximum_attempts_the_job_is_dead_with_its_reason_and_is_not_retried(odb, monkeypatch):
    rig = new_rig(odb)
    t = officer(odb, rig)
    failing_for(monkeypatch, [t])
    notify.notify_findings(odb, rig.sid, [finding(odb, rig, "HIGH")])
    for _ in range(worker.MAX_ATTEMPTS + 2):
        a_pass(odb)
    (j,) = jobs(odb, rig)
    assert j.status == "dead" and j.dead_at is not None and "could not be saved" in j.last_error
    (d,) = deliveries(odb, j)
    assert d.status == "dead" and d.attempts == worker.MAX_ATTEMPTS
    (a,) = audits(odb, rig, "notification_delivery_failed")
    assert a.details["priority"] == "high" and a.details["delivered"] == 0
    assert [x for x in [rig.admin["user"], rig.chair["user"], t] if inbox(odb, x)] == []        # a high item is never broadcast
    assert audits(odb, rig, "notification_escalated") == []
    assert a_pass(odb) == 0 and jobs(odb, rig)[0].status == "dead"


def test_a_missing_recipient_is_never_a_success(odb):
    rig = new_rig(odb)
    for u in (rig.admin["user"], rig.chair["user"], rig.manager["user"]):
        u.status = UserStatus.INACTIVE
    odb.commit()
    assert notify.notify_findings(odb, rig.sid, [finding(odb, rig)]) == 0
    (j,) = jobs(odb, rig)
    assert j.status == "failed" and "no eligible recipient" in j.last_error and deliveries(odb, j) == []
    assert audits(odb, rig, "alert_undeliverable")
    for _ in range(worker.MAX_ATTEMPTS + 1):
        a_pass(odb)
    assert jobs(odb, rig)[0].status == "dead"                                          # kept, visible, requeue-able
    officer(odb, rig)                                                                  # a Treasurer is appointed...
    admin = rig.admin["user"]
    admin.status = UserStatus.ACTIVE
    odb.commit()
    outbox.requeue(odb, rig.sid, jobs(odb, rig)[0].id, admin)                          # ...and an administrator requeues it
    assert outbox.deliver_due(odb, "w") == 1


def test_a_lease_that_has_not_expired_blocks_other_workers_and_an_expired_one_does_not(odb):
    rig = new_rig(odb)
    t = officer(odb, rig)
    only_enqueue(odb, rig)
    (j,) = jobs(odb, rig)
    assert outbox.claim(odb, "w1") == [j.id]
    assert outbox.claim(odb, "w2") == []                                   # w1 holds it
    j = jobs(odb, rig)[0]
    j.locked_until = datetime.utcnow() - timedelta(seconds=1)
    odb.commit()
    assert outbox.claim(odb, "w2") == [j.id]                               # w1 died: w2 takes over
    assert outbox.deliver(odb, j.id, "w1") == 0 and inbox(odb, t) == []    # a late w1 no longer owns it and does nothing
    assert outbox.deliver(odb, j.id, "w2") == 1 and len(inbox(odb, t)) == 1


def test_a_job_that_keeps_crashing_its_workers_is_parked(odb):
    rig = new_rig(odb)
    officer(odb, rig)
    only_enqueue(odb, rig)
    for i in range(worker.MAX_ATTEMPTS + 2):
        j = jobs(odb, rig)[0]
        if j.status == "dead":
            break
        j.status, j.locked_until = "processing", datetime.utcnow() - timedelta(seconds=1)       # each worker died mid-delivery
        odb.commit()
        outbox.claim(odb, f"w{i}")
    j = jobs(odb, rig)[0]
    assert j.status == "dead" and "crashes" in j.last_error


# ═════════════════════════════ 12. critical escalation ═════════════════════════════

def test_a_critical_alert_nobody_received_goes_once_to_the_society_admin_only(odb, monkeypatch):
    rig = new_rig(odb)
    t = officer(odb, rig)
    failing_for(monkeypatch, [t])
    notify.notify_findings(odb, rig.sid, [finding(odb, rig, "CRITICAL")])
    for _ in range(worker.MAX_ATTEMPTS + 1):
        a_pass(odb)
    (j,) = jobs(odb, rig)
    (n,) = inbox(odb, rig.admin["user"])
    assert n.extra_data["route"] == "society_admin" and n.extra_data["fallback_reason"] == "delivery_failed"
    assert inbox(odb, rig.chair["user"]) == [] and inbox(odb, t) == []
    (e,) = audits(odb, rig, "notification_escalated")
    assert e.details["to"] == "society_admin" and j.escalated_at is not None
    assert {d.stage for d in deliveries(odb, j)} == {"primary", "escalation"} and j.status == "dead"      # the Treasurer's stays visible


def test_a_critical_alert_that_reached_someone_does_not_escalate(odb, monkeypatch):
    rig = new_rig(odb)
    a, b = _committee_of_two(odb, rig)
    failing_for(monkeypatch, [a])
    notify.notify_findings(odb, rig.sid, [finding(odb, rig, "CRITICAL")])
    for _ in range(worker.MAX_ATTEMPTS + 1):
        a_pass(odb)
    assert audits(odb, rig, "notification_escalated") == [] and len(inbox(odb, b)) == 1


# ═════════════════════════════ 13-16. isolation, routing, maker-checker, de-duplication ═════════════════════════════

def test_alerts_stay_inside_their_society(odb):
    a, b = new_rig(odb), new_rig(odb)
    ta, tb = officer(odb, a), officer(odb, b)
    notify.notify_findings(odb, a.sid, [finding(odb, a)])
    assert len(inbox(odb, ta)) == 1 and inbox(odb, tb) == []
    assert [j.society_id for j in odb.query(Job).filter(Job.id.in_([d.job_id for d in odb.query(Delivery).all()
                                                                    if d.society_id == b.sid]))] == []
    # a delivery row that names another society's person is refused, whatever put it there
    only_enqueue(odb, a)
    (j,) = [x for x in jobs(odb, a) if x.status == "pending"]
    odb.add(Delivery(job_id=j.id, society_id=a.sid, user_id=tb.id, route="treasurer"))
    odb.commit()
    outbox.deliver_due(odb, "w")
    assert inbox(odb, tb) == []
    assert [d.status for d in deliveries(odb, j) if d.user_id == tb.id] == ["dead"]


def test_the_treasurer_first_order_is_unchanged_in_the_outbox(odb):
    rig = new_rig(odb)
    t = officer(odb, rig)
    notify.notify_findings(odb, rig.sid, [finding(odb, rig)])
    assert len(inbox(odb, t)) == 1 and inbox(odb, rig.admin["user"]) == [] and inbox(odb, rig.chair["user"]) == []
    assert inbox(odb, t)[0].extra_data["route"] == "treasurer" and inbox(odb, t)[0].extra_data["priority"] == "high"
    t.status = UserStatus.INACTIVE
    odb.commit()
    notify.notify_findings(odb, rig.sid, [finding(odb, rig)])
    (n,) = inbox(odb, rig.admin["user"])
    assert n.extra_data["route"] == "society_admin" and n.extra_data["fallback_reason"] == "treasurer_inactive"


def test_the_makers_exclusion_is_kept_in_the_job_and_applied_at_delivery(odb):
    rig = new_rig(odb)
    t = officer(odb, rig)
    ven = rig.vendor()
    rig.payment(2, "security_charges", 25000, vendor=ven, reference="INV-1")
    v = rig.payment(2, "security_charges", 25000, vendor=ven, reference="INV-1")
    v.created_by = t.id
    odb.commit()
    worker.run_once(odb, "w", 500)
    f = odb.query(AgentFinding).filter(AgentFinding.voucher_id == v.id, AgentFinding.rule_code == "R-DUP-02").one()
    p = proposals.create_proposal(odb, rig.sid, f.id, rig.admin["user"])
    (j,) = odb.query(Job).filter(Job.society_id == rig.sid, Job.dedupe == f"proposal:{p.id}").all()
    assert str(t.id) in j.exclude
    assert not [n for n in inbox(odb, t) if n.entity_id == f"proposal:{p.id}"]
    assert any(d.fallback_reason == "treasurer_cannot_act" for d in deliveries(odb, j))


def test_an_unread_alert_for_the_same_item_still_suppresses_a_second_one(odb):
    rig = new_rig(odb)
    t = officer(odb, rig)
    f = finding(odb, rig)
    notify.notify_findings(odb, rig.sid, [f])
    notify.notify_findings(odb, rig.sid, [f])                              # the same item again (a second job)
    assert len(inbox(odb, t)) == 1
    second = jobs(odb, rig)[1]
    (d,) = deliveries(odb, second)
    assert second.status == "sent" and d.duplicate is True
    inbox(odb, t)[0].is_read = True
    odb.commit()
    notify.notify_findings(odb, rig.sid, [f])                              # once read, a new occurrence is allowed (as before)
    assert len(inbox(odb, t)) == 2


def test_the_same_event_attempt_cannot_record_its_alert_twice(odb):
    rig = new_rig(odb)
    officer(odb, rig)
    f = finding(odb, rig)
    a = notify.enqueue_findings(odb, rig.sid, [f], token="evt-1:1")
    b = notify.enqueue_findings(odb, rig.sid, [f], token="evt-1:1")
    odb.commit()
    assert a.id == b.id and len(jobs(odb, rig)) == 1


def test_a_finding_announced_through_its_prepared_correction_is_not_announced_twice(odb):
    rig = new_rig(odb)
    rig.auto_corrections(True)
    t = officer(odb, rig)
    _duplicate_pair(rig, odb)
    worker.run_once(odb, "w", 500)
    assert [n.entity_id.split(":")[0] for n in inbox(odb, t) if not n.entity_id.startswith("learning")] == ["correction-ready"]
    assert not [d for j in jobs(odb, rig) for d in deliveries(odb, j) if j.dedupe.startswith("finding:")]


def test_delivered_jobs_are_purged_after_retention_but_dead_and_waiting_ones_are_kept(odb, monkeypatch):
    rig = new_rig(odb)
    t = officer(odb, rig)
    notify.notify_findings(odb, rig.sid, [finding(odb, rig)])                        # sent
    failing_for(monkeypatch, [t])
    notify.notify_findings(odb, rig.sid, [finding(odb, rig)])                        # failed
    old = datetime.utcnow() - worker.RETENTION - timedelta(days=1)
    odb.query(Job).update({"sent_at": old, "created_at": old})
    odb.commit()
    assert outbox.purge(odb, worker.RETENTION) == 1
    assert [j.status for j in jobs(odb, rig)] == ["failed"] and odb.query(Delivery).filter(Delivery.job_id.notin_([j.id for j in jobs(odb, rig)])).count() == 0
