"""Treasurer-first Accounts Agent notifications: recipient resolution, fallback, priority, retry, escalation, isolation."""
from datetime import datetime, timedelta

import pytest
from fastapi import HTTPException

from app.models.notification import Notification, NotificationType
from app.models.permission import Permission, RolePermission
from app.models.rbac.grant_events import GrantEvent, GrantEventType
from app.models.role import Role
from app.models.society import AccountStatus
from app.models.user import UserRole, UserStatus
from app.modules.accounts.services.accounts_service import AccountsService
from app.modules.accounts_agent import worker
from app.modules.accounts_agent.models.agent import AgentAuditLog, AgentFinding
from app.modules.accounts_agent.services import auto_correction as ac
from app.modules.accounts_agent.models.agent import AgentNotificationJob as Job
from app.modules.accounts_agent.services import notify, notify_outbox as outbox, notify_routing as routing, proposals
from app.modules.accounts_agent.services.engine import get_settings
from app.services.notification_service import NotificationService
from tests.accounts_agent.helpers import Rig
from tests.accounts_agent.test_controlled_auto_correction import dead_event, enable
from tests.conftest import make_user, place_in

API = "/api/v1/accounts-agent"


@pytest.fixture
def rig(db):
    r = Rig(db, "tre")
    r.society.account_status = AccountStatus.ACTIVE
    db.commit()
    return r


def officer(db, rig, email, role="Committee Treasurer", society=None):
    return place_in(db, make_user(db, email, role=role), society or rig.society)["user"]


def mine(db, user, entity=None):
    q = db.query(Notification).filter(Notification.user_id == user.id, Notification.module == notify.MODULE)
    if entity:
        q = q.filter(Notification.entity_id.like(f"{entity}%"))
    return q.order_by(Notification.created_at).all()


def everyone(db, rig):
    return [rig.admin["user"], rig.manager["user"], rig.chair["user"]]


def dup(rig, db):
    ven = rig.vendor()
    rig.payment(2, "security_charges", 25000, vendor=ven, reference="INV-1")
    second = rig.payment(2, "security_charges", 25000, vendor=ven, reference="INV-1")
    worker.run_once(db, "w", limit=500)
    f = db.query(AgentFinding).filter(AgentFinding.voucher_id == second.id, AgentFinding.rule_code == "R-DUP-02").one()
    return second, f


def finding(db, rig, severity="HIGH", n=[0]):
    n[0] += 1
    f = AgentFinding(society_id=rig.sid, category="test", finding_class="confirmed_validation_failure", severity=severity,
                     confidence=1.0, rule_code="R-T", dedupe_key=f"T:{n[0]}:{rig.sid}", title=f"Test finding {n[0]}",
                     explanation="x", recommended_action="Check the entry and correct it.", transaction_ref=f"V-{n[0]}", status="NEW")
    db.add(f)
    db.commit()
    return f


def audits(db, sid, action):
    return db.query(AgentAuditLog).filter(AgentAuditLog.society_id == sid, AgentAuditLog.action == action).all()


# 1-2 the Treasurer is the primary recipient, of the right society ------------------------------------------------------

def test_the_treasurer_alone_gets_a_finding_notification(db, rig):
    t = officer(db, rig, "t@tre.com")
    notify.notify_findings(db, rig.sid, [finding(db, rig, "CRITICAL")])
    (n,) = mine(db, t)
    assert n.extra_data["route"] == "treasurer" and n.extra_data["fallback_reason"] is None
    assert [mine(db, u) for u in everyone(db, rig)] == [[], [], []]
    assert audits(db, rig.sid, "notification_fallback") == []


def test_only_this_societys_treasurer_is_used(db, rig):
    other = Rig(db, "treB")
    tb = officer(db, other, "tb@tre.com", society=other.society)          # another society's Treasurer
    notify.notify_findings(db, rig.sid, [finding(db, rig, "HIGH")])
    assert mine(db, tb) == []
    assert routing.resolve(db, rig.sid).route == "society_admin"            # this society has none of its own
    assert tb.id not in routing.resolve(db, rig.sid).user_ids
    assert routing.resolve(db, other.sid).user_ids == [tb.id] or routing.resolve(db, other.sid).route == "treasurer"


def test_the_message_names_only_its_own_society_and_has_no_other_societys_data(db, rig):
    other = Rig(db, "treC")
    officer(db, rig, "t@tre.com")
    officer(db, other, "tc@tre.com", society=other.society)
    f = finding(db, other, "HIGH")
    notify.notify_findings(db, rig.sid, [finding(db, rig, "HIGH")])
    for n in db.query(Notification).filter(Notification.module == notify.MODULE):
        assert (rig.society.name in n.body) and (other.society.name not in n.body) and f.title not in n.body


# 3-6 fallback ------------------------------------------------------------------------------------------------------

def test_an_inactive_treasurer_falls_back_to_the_society_admin_with_the_reason_recorded(db, rig):
    t = officer(db, rig, "t@tre.com")
    t.status = UserStatus.INACTIVE
    db.commit()
    notify.notify_findings(db, rig.sid, [finding(db, rig, "HIGH")])
    assert mine(db, t) == [] and mine(db, rig.chair["user"]) == []
    (n,) = mine(db, rig.admin["user"])
    assert n.extra_data["route"] == "society_admin" and n.extra_data["fallback_reason"] == "treasurer_inactive"
    (a,) = audits(db, rig.sid, "notification_fallback")
    assert a.details["route"] == "society_admin" and a.details["reason"] == "treasurer_inactive"


def test_a_deactivated_account_flag_is_respected_too(db, rig):
    t = officer(db, rig, "t@tre.com")
    t.is_active = False
    db.commit()
    assert routing.resolve(db, rig.sid).route == "society_admin"


def _acting(db, rig, with_permission):
    role = Role(name="Acting Treasurer", society_id=rig.sid)
    db.add(role)
    db.flush()
    if with_permission:
        event = GrantEvent(event_type=GrantEventType.ORDINARY_GRANT, role_id=role.id)
        db.add(event)
        db.flush()
        db.add(RolePermission(role_id=role.id, permission_id=db.query(Permission).filter_by(code="admin_committee").one().id,
                               originating_grant_event_id=event.id))
    u = place_in(db, make_user(db, "act@tre.com", role="Resident"), rig.society)["user"]
    db.add(UserRole(user_id=u.id, role_id=role.id))
    db.commit()
    return u


def test_an_authorised_acting_treasurer_takes_over_when_there_is_no_treasurer(db, rig):
    a = _acting(db, rig, with_permission=True)
    notify.notify_findings(db, rig.sid, [finding(db, rig, "HIGH")])
    (n,) = mine(db, a)
    assert n.extra_data["route"] == "acting_treasurer" and n.extra_data["fallback_reason"] == "no_treasurer"
    assert mine(db, rig.admin["user"]) == []


def test_an_acting_treasurer_without_the_committee_permission_is_not_used(db, rig):
    a = _acting(db, rig, with_permission=False)
    assert routing.resolve(db, rig.sid).route == "society_admin" and a.id not in routing.resolve(db, rig.sid).user_ids


def test_the_treasurer_is_preferred_over_an_acting_treasurer(db, rig):
    t = officer(db, rig, "t@tre.com")
    _acting(db, rig, with_permission=True)
    assert routing.resolve(db, rig.sid).user_ids == [t.id]


def test_with_nobody_designated_the_society_admin_gets_it_not_every_committee_member(db, rig):
    notify.notify_findings(db, rig.sid, [finding(db, rig, "HIGH")])
    assert len(mine(db, rig.admin["user"])) == 1 and mine(db, rig.chair["user"]) == [] and mine(db, rig.manager["user"]) == []
    assert mine(db, rig.admin["user"])[0].extra_data["fallback_reason"] == "no_treasurer"


def test_the_fallback_chain_ends_at_the_remaining_authorised_users(db, rig):
    rig.admin["user"].status = UserStatus.INACTIVE
    db.commit()
    assert routing.resolve(db, rig.sid).route == "chairman"
    rig.chair["user"].status = UserStatus.INACTIVE
    sec = officer(db, rig, "sec@tre.com", role="Committee Secretary")
    db.commit()
    assert routing.resolve(db, rig.sid).user_ids == [sec.id] and routing.resolve(db, rig.sid).route == "secretary"
    sec.status = UserStatus.INACTIVE
    member = officer(db, rig, "mem@tre.com", role="Committee Member")
    db.commit()
    r = routing.resolve(db, rig.sid)
    assert r.route == "committee" and r.user_ids == [member.id]
    member.status = UserStatus.INACTIVE
    db.commit()
    assert routing.resolve(db, rig.sid).user_ids == []
    assert notify.notify_findings(db, rig.sid, [finding(db, rig, "HIGH")]) == 0
    db.commit()
    assert audits(db, rig.sid, "alert_undeliverable")                        # recorded, as before


def test_a_role_change_takes_effect_immediately(db, rig):
    t = officer(db, rig, "t@tre.com")
    assert routing.resolve(db, rig.sid).user_ids == [t.id]
    db.query(UserRole).filter(UserRole.user_id == t.id).delete()
    db.commit()
    assert routing.resolve(db, rig.sid).route == "society_admin"


# 7 duplicate roles -------------------------------------------------------------------------------------------------

def test_a_person_with_several_relevant_roles_is_told_once(db, rig):
    t = officer(db, rig, "t@tre.com")
    for role in ("Society Admin", "Committee Chairman"):
        db.add(UserRole(user_id=t.id, role_id=db.query(Role).filter(Role.name == role).first().id))
    db.commit()
    assert routing.resolve(db, rig.sid).user_ids == [t.id]
    notify.notify_findings(db, rig.sid, [finding(db, rig, "HIGH")])
    assert len(mine(db, t)) == 1


# 9 preferences ---------------------------------------------------------------------------------------------------------

def test_the_societys_threshold_is_respected_but_critical_always_gets_through(db, rig):
    t = officer(db, rig, "t@tre.com")
    get_settings(db, rig.sid).notify_min_severity = "CRITICAL"
    db.commit()
    assert notify.notify_findings(db, rig.sid, [finding(db, rig, "HIGH"), finding(db, rig, "MEDIUM")]) == 0
    assert notify.notify_findings(db, rig.sid, [finding(db, rig, "CRITICAL")]) == 1
    assert len(mine(db, t)) == 1
    get_settings(db, rig.sid).notify_min_severity = "HIGH"
    db.commit()
    assert notify.notify_findings(db, rig.sid, [finding(db, rig, "LOW")]) == 0              # below the threshold: no alert


# 12 priority -------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("sev,prio", [("CRITICAL", "critical"), ("HIGH", "high"), ("MEDIUM", "normal"), ("LOW", "normal")])
def test_priority_follows_the_findings_own_severity(db, rig, sev, prio):
    t = officer(db, rig, "t@tre.com")
    get_settings(db, rig.sid).notify_min_severity = "LOW"
    db.commit()
    notify.notify_findings(db, rig.sid, [finding(db, rig, sev)])
    assert mine(db, t)[0].extra_data["priority"] == prio and notify.priority_of_severity(sev) == prio


def test_only_a_critical_notification_is_pushed(db, rig, monkeypatch):
    from app.services.push_service import PushService
    officer(db, rig, "t@tre.com")
    pushed = []
    monkeypatch.setattr(PushService, "send_to_user", staticmethod(lambda db_, uid, title, body, **k: pushed.append(k.get("urgent"))))
    notify.notify_findings(db, rig.sid, [finding(db, rig, "CRITICAL")])
    notify.notify_findings(db, rig.sid, [finding(db, rig, "HIGH")])
    assert pushed == [True]


def test_a_batch_takes_the_highest_priority_and_is_one_message(db, rig):
    t = officer(db, rig, "t@tre.com")
    notify.notify_findings(db, rig.sid, [finding(db, rig, "HIGH"), finding(db, rig, "CRITICAL"), finding(db, rig, "HIGH")])
    (n,) = mine(db, t)
    assert n.extra_data["priority"] == "critical" and "3 findings" in n.title


# 10-11 delivery failure, retry, escalation -----------------------------------------------------------------------------------

def _flaky(monkeypatch, fail_for, times):
    real, calls = NotificationService.send, {"n": 0}

    def send(db_, user_id, *a, **k):
        if user_id in fail_for and calls["n"] < times:
            calls["n"] += 1
            return None
        return real(db_, user_id, *a, **k)
    monkeypatch.setattr(NotificationService, "send", staticmethod(send))
    return calls


def _retry_pass(db):
    """The worker's next delivery pass, once the back-off has elapsed."""
    db.query(Job).filter(Job.status == "failed").update({"next_attempt_at": datetime.utcnow() - timedelta(seconds=1)})
    db.commit()
    return outbox.deliver_due(db, "w-retry")


def test_a_transient_delivery_failure_is_retried_later_and_reaches_only_the_treasurer(db, rig, monkeypatch):
    t = officer(db, rig, "t@tre.com")
    calls = _flaky(monkeypatch, {t.id}, times=2)
    assert notify.notify_findings(db, rig.sid, [finding(db, rig, "CRITICAL")]) == 0          # the first try failed: durable retry
    (job,) = db.query(Job).filter(Job.society_id == rig.sid).all()
    assert job.status == "failed" and mine(db, t) == []
    assert _retry_pass(db) == 0 and _retry_pass(db) == 1                                       # second try fails, third succeeds
    assert calls["n"] == 2 and len(mine(db, t)) == 1
    assert [mine(db, u) for u in everyone(db, rig)] == [[], [], []]
    assert audits(db, rig.sid, "notification_delivery_failed") == [] and audits(db, rig.sid, "notification_escalated") == []


def test_a_failed_normal_or_high_delivery_is_recorded_but_never_broadcast(db, rig, monkeypatch):
    t = officer(db, rig, "t@tre.com")
    _flaky(monkeypatch, {t.id}, times=99)
    assert notify.notify_findings(db, rig.sid, [finding(db, rig, "HIGH")]) == 0
    for _ in range(worker.MAX_ATTEMPTS):
        _retry_pass(db)
    assert [mine(db, u) for u in everyone(db, rig)] == [[], [], []] and mine(db, t) == []
    (a,) = audits(db, rig.sid, "notification_delivery_failed")
    assert (a.details["recipients"], a.details["delivered"], a.details["priority"]) == (1, 0, "high")
    assert a.details["attempts"] == worker.MAX_ATTEMPTS
    assert audits(db, rig.sid, "notification_escalated") == []


def test_a_critical_item_that_cannot_reach_the_treasurer_escalates_once_to_the_society_admin(db, rig, monkeypatch):
    t = officer(db, rig, "t@tre.com")
    _flaky(monkeypatch, {t.id}, times=99)
    assert notify.notify_findings(db, rig.sid, [finding(db, rig, "CRITICAL")]) == 0
    for _ in range(worker.MAX_ATTEMPTS):
        _retry_pass(db)
    (n,) = mine(db, rig.admin["user"])
    assert n.extra_data["route"] == "society_admin" and n.extra_data["fallback_reason"] == "delivery_failed"
    assert mine(db, rig.chair["user"]) == [] and mine(db, t) == []
    (e,) = audits(db, rig.sid, "notification_escalated")
    assert e.details["to"] == "society_admin" and e.details["reason"] == "delivery_failed"


# 13 proposals awaiting approval, maker-checker ---------------------------------------------------------------------------------

def test_a_proposal_awaiting_approval_goes_to_the_treasurer_as_high_priority(client, db, rig):
    t = officer(db, rig, "t@tre.com")
    v, f = dup(rig, db)
    p = client.post(f"{API}/findings/{f.id}/proposals", headers=rig.admin["headers"]).json()
    (n,) = mine(db, t, f"proposal:{p['id']}")
    assert n.type == NotificationType.APPROVAL and n.extra_data["priority"] == "high" and n.extra_data["proposal_id"] == p["id"]
    assert n.action_url == f"/accounts-agent/proposals/{p['id']}" and "waiting for approval" in n.body and v.voucher_number in n.body
    assert mine(db, rig.chair["user"], "proposal:") == []


def test_a_treasurer_who_made_the_voucher_cannot_approve_so_the_next_tier_is_told(db, rig):
    t = officer(db, rig, "t@tre.com")
    v, f = dup(rig, db)
    v.created_by = t.id
    db.commit()
    p = proposals.create_proposal(db, rig.sid, f.id, rig.admin["user"])
    assert mine(db, t, f"proposal:{p.id}") == []
    r = routing.resolve(db, rig.sid, exclude=notify._cannot_act(db, rig.sid, p))
    assert t.id not in r.user_ids and r.reason == "treasurer_cannot_act"
    assert any(n.extra_data["fallback_reason"] == "treasurer_cannot_act" for u in everyone(db, rig) for n in mine(db, u, f"proposal:{p.id}"))


# 14-16 correction lifecycle -------------------------------------------------------------------------------------------------------

def test_an_automatic_correction_that_is_blocked_asks_the_treasurer_once(db, rig, monkeypatch):
    monkeypatch.setenv(ac.ENV_SWITCH, "true")
    t = officer(db, rig, "t@tre.com")
    v, e = dead_event(db, rig)
    p = ac._propose(db, rig.sid, e)
    for _ in range(3):
        assert ac.execute(db, rig.sid, p.id) == "blocked:disabled_society"
    (n,) = mine(db, t, f"auto-blocked:{p.id}")
    assert n.extra_data["priority"] == "high" and n.type == NotificationType.APPROVAL and "waiting for approval" in n.body


def test_an_automatic_correction_is_announced_and_then_its_verification(db, rig, monkeypatch):
    monkeypatch.setenv(ac.ENV_SWITCH, "true")
    t = officer(db, rig, "t@tre.com")
    enable(db, rig)
    v, e = dead_event(db, rig)
    ac.process_dead_events(db)
    ex = [n for n in mine(db, t) if n.entity_id.startswith("auto-executed:")]
    assert len(ex) == 1 and ex[0].extra_data["priority"] == "normal" and "verifying" in ex[0].body
    assert not [n for n in mine(db, t) if n.entity_id.startswith("verified:")]              # not claimed before verification
    worker.run_once(db, "w", limit=500)
    ac.verify_pending(db)
    ok = [n for n in mine(db, t) if n.entity_id.startswith("verified:")]
    assert len(ok) == 1 and "no longer detected" in ok[0].body and ok[0].extra_data["priority"] == "normal"


def test_a_failed_verification_is_a_high_priority_alert(db, rig, monkeypatch):
    monkeypatch.setenv(ac.ENV_SWITCH, "true")
    t = officer(db, rig, "t@tre.com")
    enable(db, rig)
    v, e = dead_event(db, rig)
    ac.process_dead_events(db)
    e.status = "dead"
    db.commit()
    ac.verify_pending(db)
    (n,) = [n for n in mine(db, t) if n.entity_id.startswith("verification-failed:")]
    assert n.extra_data["priority"] == "high" and "second look" in n.title


def test_a_failed_correction_is_a_critical_alert_to_the_treasurer(client, db, rig, monkeypatch):
    t = officer(db, rig, "t@tre.com")
    v, f = dup(rig, db)
    p = client.post(f"{API}/findings/{f.id}/proposals", headers=rig.admin["headers"]).json()

    def boom(self, *a, **k):
        raise HTTPException(409, "The financial year is closed")
    monkeypatch.setattr(AccountsService, "cancel_manual_voucher", boom)
    assert client.post(f"{API}/proposals/{p['id']}/approve", json={"confirm": True}, headers=rig.chair["headers"]).status_code == 409
    (n,) = mine(db, t, f"correction-failed:{p['id']}")
    assert n.extra_data["priority"] == "critical" and "No books were changed" in n.body and "financial year is closed" in n.body


def test_a_successful_manual_correction_tells_the_treasurer_it_is_verified(client, db, rig):
    t = officer(db, rig, "t@tre.com")
    v, f = dup(rig, db)
    p = client.post(f"{API}/findings/{f.id}/proposals", headers=rig.admin["headers"]).json()
    assert client.post(f"{API}/proposals/{p['id']}/approve", json={"confirm": True}, headers=rig.chair["headers"]).status_code == 200
    (n,) = mine(db, t, f"verified:{p['id']}")
    assert n.extra_data["priority"] == "normal" and "no longer detected" in n.body


def test_a_rejection_tells_the_treasurer_but_not_the_person_who_decided(client, db, rig):
    t = officer(db, rig, "t@tre.com")
    v, f = dup(rig, db)
    p = client.post(f"{API}/findings/{f.id}/proposals", headers=rig.admin["headers"]).json()
    client.post(f"{API}/proposals/{p['id']}/reject", json={"reason": "genuine"}, headers=rig.chair["headers"])
    assert len(mine(db, t, f"proposal-rejected:{p['id']}")) == 1 and mine(db, rig.chair["user"], f"proposal-rejected:{p['id']}") == []


def test_a_proposal_withdrawn_by_the_system_is_a_high_priority_notice(client, db, rig):
    t = officer(db, rig, "t@tre.com")
    v, f = dup(rig, db)
    p = client.post(f"{API}/findings/{f.id}/proposals", headers=rig.admin["headers"]).json()
    v.reference = "CHANGED"                                                   # the duplicate no longer matches
    v.edited_at = __import__("datetime").datetime.utcnow()
    db.commit()
    from app.modules.accounts_agent.models.agent import AgentEvent
    from datetime import datetime
    db.add(AgentEvent(society_id=rig.sid, voucher_id=v.id, event_type="voucher.edited", idempotency_key=f"stale-{p['id']}",
                      status="pending", next_attempt_at=datetime.utcnow()))
    db.commit()
    worker.run_once(db, "w", limit=500)
    (n,) = mine(db, t, f"proposal-stale:{p['id']}")
    assert n.extra_data["priority"] == "high" and "no longer valid" in n.title


# 17-18 deduplication, and silence for internal events ---------------------------------------------------------------------------------

def test_reprocessing_the_same_events_does_not_notify_again(db, rig):
    t = officer(db, rig, "t@tre.com")
    v, f = dup(rig, db)
    before = len(mine(db, t))
    from app.modules.accounts_agent.models.agent import AgentEvent
    for e in db.query(AgentEvent).filter(AgentEvent.society_id == rig.sid):
        e.status = "pending"
    db.commit()
    worker.run_once(db, "w2", limit=500)
    assert len(mine(db, t)) == before
    assert notify.notify_findings(db, rig.sid, [f]) == 0                      # the unread one for it already exists


def test_internal_agent_events_send_nothing(client, db, rig):
    t = officer(db, rig, "t@tre.com")
    rig.seed_history()
    worker.run_once(db, "w", limit=500)                                        # ordinary monitoring, learning
    ordinary = [n for n in mine(db, t) if n.extra_data["category"] == "finding"]
    assert ordinary == []
    rig.payment(1, "office_expenses", 1000, reference="ZZ")
    worker.run_once(db, "w", limit=500)
    f = db.query(AgentFinding).filter(AgentFinding.society_id == rig.sid).first()
    n_before = len(mine(db, t))
    if f:
        client.post(f"{API}/findings/{f.id}/review", json={"status": "UNDER_REVIEW"}, headers=rig.admin["headers"])
    client.put(f"{API}/settings", json={"z_threshold": 4.0}, headers=rig.admin["headers"])
    assert len(mine(db, t)) == n_before                                        # reviews and settings changes are not alerts


def test_the_notification_carries_the_society_the_next_step_and_a_link(db, rig):
    t = officer(db, rig, "t@tre.com")
    f = finding(db, rig, "HIGH")
    notify.notify_findings(db, rig.sid, [f])
    (n,) = mine(db, t)
    assert n.body.startswith(f"{rig.society.name}:") and f.transaction_ref in n.body and "Next: Check the entry" in n.body
    assert n.action_url == "/accounts-agent" and n.extra_data["society_id"] == str(rig.sid)
    assert "25000" not in n.body                                               # no amounts or bank details in the alert
