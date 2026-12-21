"""Controlled automatic correction: only allowlisted, non-financial, internal corrections can execute by themselves."""
import uuid
from datetime import datetime, timedelta

import pytest
from fastapi import HTTPException

from app.models.society import AccountStatus
from app.modules.accounts.models.accounts import Voucher
from app.modules.accounts_agent import worker
from app.modules.accounts_agent.models.agent import (
    AgentAuditLog, AgentEvent, AgentFinding, AgentProposal, AgentRemark,
)
from app.modules.accounts_agent.services import auto_correction as ac
from app.modules.accounts_agent.services import event_recovery, proposals
from app.modules.accounts_agent.services.engine import get_settings
from tests.accounts_agent.helpers import Rig
from tests.conftest import make_user
from tests.platform_admin.test_platform_admin import make_superadmin

API = "/api/v1/accounts-agent"
P = "/api/v1/platform-admin"


@pytest.fixture
def rig(db):
    r = Rig(db, "auto")
    r.society.account_status = AccountStatus.ACTIVE
    db.commit()
    return r


@pytest.fixture
def on(monkeypatch):
    monkeypatch.setenv(ac.ENV_SWITCH, "true")


def enable(db, rig, flag=True):
    get_settings(db, rig.sid).auto_correction_enabled = flag
    db.commit()


def dead_event(db, rig, ref="A1"):
    v = rig.payment(3, "office_expenses", 1000, reference=ref)
    e = db.query(AgentEvent).filter(AgentEvent.society_id == rig.sid, AgentEvent.voucher_id == v.id).first()
    e.status, e.attempts, e.dead_at, e.last_error = "dead", 6, datetime.utcnow(), "boom"
    db.commit()
    return v, e


def proposal_for(db, sid):
    return db.query(AgentProposal).filter(AgentProposal.society_id == sid, AgentProposal.action_type == "requeue_event").all()


def rtypes(db, pid):
    return [r.event_type for r in db.query(AgentRemark).filter(AgentRemark.proposal_id == pid).order_by(AgentRemark.created_at, AgentRemark.id)]


def acts(db, sid, action):
    return db.query(AgentAuditLog).filter(AgentAuditLog.society_id == sid, AgentAuditLog.action == action).count()


# 1-3 eligibility ---------------------------------------------------------------------------------------------------

def test_only_the_requeue_of_the_agents_own_job_is_allowlisted():
    assert ac.ALLOWLIST == frozenset({"requeue_event"})
    c = ac.classify("requeue_event")
    assert c["category"] == "A" and c["allowlisted"] and "no accounting record" in c["reason"]


def test_every_existing_correction_type_is_manual_only_with_a_reason():
    from app.modules.accounts_agent.models.agent import PROPOSAL_ACTIONS
    for t in PROPOSAL_ACTIONS:
        if t != "requeue_event":
            c = ac.classify(t)
            assert c["category"] == "B" and not c["allowlisted"] and c["reason"], t
    assert set(ac.MANUAL_ONLY) == {"cancel_voucher", "reverse_voucher", "edit_voucher", "source_review", "remediation"}


@pytest.mark.parametrize("name", ["post_journal", "adjust_balance", "REQUEUE_EVENT", "requeue_event ", "*", "", "fund_transfer"])
def test_unknown_types_default_to_manual(name):
    c = ac.classify(name)
    assert c["category"] == "B" and not c["allowlisted"] and "needs a person" in c["reason"]


# 6 configuration fails safe ----------------------------------------------------------------------------------------

@pytest.mark.parametrize("value", [None, "", "0", "false", "off", "no", "maybe", "tru", "enabled", " "])
def test_missing_or_invalid_deployment_switch_means_off(monkeypatch, value):
    if value is None:
        monkeypatch.delenv(ac.ENV_SWITCH, raising=False)
    else:
        monkeypatch.setenv(ac.ENV_SWITCH, value)
    assert ac.global_enabled() is False


@pytest.mark.parametrize("value", ["true", "TRUE", "1", "yes", " on "])
def test_only_an_explicit_value_turns_it_on(monkeypatch, value):
    monkeypatch.setenv(ac.ENV_SWITCH, value)
    assert ac.global_enabled() is True


def test_a_new_society_has_it_off(rig, db):
    assert get_settings(db, rig.sid).auto_correction_enabled is False


# 5 disabled: nothing happens ----------------------------------------------------------------------------------------

def test_disabled_globally_nothing_is_proposed_or_changed(rig, db, monkeypatch):
    monkeypatch.delenv(ac.ENV_SWITCH, raising=False)
    enable(db, rig)
    v, e = dead_event(db, rig)
    assert ac.process_dead_events(db) == {"proposed": 0, "executed": 0, "blocked": 0}
    db.refresh(e)
    assert e.status == "dead" and e.requeue_count == 0 and proposal_for(db, rig.sid) == []


def test_disabled_for_the_society_nothing_is_proposed_or_changed(rig, db, on):
    v, e = dead_event(db, rig)
    assert ac.process_dead_events(db)["proposed"] == 0
    db.refresh(e)
    assert e.status == "dead" and proposal_for(db, rig.sid) == []


# 12 success, 11 remarks, verified only after the worker re-processed ----------------------------------------------------

def test_execution_waits_for_verification_before_it_is_called_fixed(rig, db, on):
    enable(db, rig)
    v, e = dead_event(db, rig)
    out = ac.process_dead_events(db)
    assert out["proposed"] == 1 and out["executed"] == 1
    (p,) = proposal_for(db, rig.sid)
    f = db.get(AgentFinding, p.finding_id)
    db.refresh(e)
    assert p.status == "VERIFYING" and p.result["automatic"] is True and p.result["verification"]["state"] == "pending"
    assert e.status == "pending" and e.requeue_count == 1 and f.rule_code == "R-JOB-01" and f.status == "UNDER_REVIEW"
    assert rtypes(db, p.id) == ["proposal_created", "auto_correction_executed"]         # no success claimed yet
    assert ac.verify_pending(db) == {"verified": 0, "failed": 0, "waiting": 1}
    worker.run_once(db, "w", limit=500)                                                   # the agent really re-checks it
    assert ac.verify_pending(db)["verified"] == 1
    db.expire_all()
    p, f = db.get(AgentProposal, p.id), db.get(AgentFinding, f.id)
    assert p.status == "EXECUTED" and p.result["verification"]["state"] == "verified" and f.status == "RESOLVED"
    assert rtypes(db, p.id) == ["proposal_created", "auto_correction_executed", "correction_verified"]
    ex = db.query(AgentRemark).filter_by(proposal_id=p.id, event_type="auto_correction_executed").one()
    assert ex.source == "correction" and ex.actor_id is None and ex.details["automatic"] is True
    assert "No accounting record was touched" in ex.text
    assert acts(db, rig.sid, "auto_correction_executed") == 1 and acts(db, rig.sid, "event_requeued") == 1


def test_financial_records_are_untouched_by_the_automatic_path(rig, db, on):
    enable(db, rig)
    v, e = dead_event(db, rig)
    before = (v.amount, v.is_cancelled, v.narration, len(v.entries), v.approval_status)
    ac.process_dead_events(db)
    worker.run_once(db, "w", limit=500)
    ac.verify_pending(db)
    db.expire_all()
    v = db.get(Voucher, v.id)
    assert (v.amount, v.is_cancelled, v.narration, len(v.entries), v.approval_status) == before


# 14 verification failure ------------------------------------------------------------------------------------------------

def test_a_rerun_that_fails_again_is_not_reported_as_fixed(rig, db, on):
    enable(db, rig)
    v, e = dead_event(db, rig)
    ac.process_dead_events(db)
    (p,) = proposal_for(db, rig.sid)
    e.status, e.dead_at = "dead", datetime.utcnow()                                      # parked again
    db.commit()
    assert ac.verify_pending(db)["failed"] == 1
    db.expire_all()
    p = db.get(AgentProposal, p.id)
    f = db.get(AgentFinding, p.finding_id)
    assert p.status == "FAILED" and p.result["verification"]["state"] == "still_detected" and f.status == "NEW"
    r = db.query(AgentRemark).filter_by(proposal_id=p.id, event_type="correction_verified").one()
    assert r.details["outcome"] == "still_detected" and r.details["further_action_required"] and "Verification failed" in r.text
    ac.verify_pending(db)                                                                  # a retry adds nothing
    assert db.query(AgentRemark).filter_by(proposal_id=p.id, event_type="correction_verified").count() == 1
    # and it is never retried automatically a second time
    assert ac.process_dead_events(db)["proposed"] == 0 and len(proposal_for(db, rig.sid)) == 1


def test_a_rerun_that_never_finishes_fails_verification_after_the_timeout(rig, db, on):
    enable(db, rig)
    v, e = dead_event(db, rig)
    ac.process_dead_events(db)
    (p,) = proposal_for(db, rig.sid)
    assert ac.verify_pending(db, now=datetime.utcnow() + ac.VERIFY_TIMEOUT + timedelta(minutes=1))["failed"] == 1
    assert db.get(AgentProposal, p.id).status == "FAILED"


# 13 failed execution + rollback -----------------------------------------------------------------------------------------

def test_a_failed_execution_is_rolled_back_and_recorded_as_failed(rig, db, on, monkeypatch):
    enable(db, rig)
    v, e = dead_event(db, rig)
    real = event_recovery.requeue

    def half_applied(db_, sid, eid, user, commit=True):
        real(db_, sid, eid, user, commit=False)               # the change is made in the session ...
        raise RuntimeError("database went away")              # ... then the step fails
    monkeypatch.setattr(event_recovery, "requeue", half_applied)
    out = ac.process_dead_events(db)
    assert out["proposed"] == 1
    (p,) = proposal_for(db, rig.sid)
    db.expire_all()
    e = db.get(AgentEvent, e.id)
    assert e.status == "dead" and e.requeue_count == 0                                   # nothing was left half-applied
    assert p.status == "FAILED" and p.result["executed"] is False
    assert rtypes(db, p.id) == ["proposal_created", "correction_failed"]
    r = db.query(AgentRemark).filter_by(proposal_id=p.id, event_type="correction_failed").one()
    assert r.actor_id is None and "No books were changed" in r.text and r.details["books_changed"] is False
    assert acts(db, rig.sid, "event_requeued") == 0 and acts(db, rig.sid, "auto_correction_executed") == 0


# 7 stale, 8 duplicate, 9 concurrency --------------------------------------------------------------------------------------

def test_a_proposal_goes_stale_when_a_person_dealt_with_the_event_first(rig, db, on):
    enable(db, rig)
    v, e = dead_event(db, rig)
    p = ac._propose(db, rig.sid, e)
    event_recovery.requeue(db, rig.sid, e.id, rig.admin["user"])                           # a person got there first
    e.status, e.dead_at = "dead", datetime.utcnow()                                        # and it died again
    db.commit()
    assert ac.execute(db, rig.sid, p.id) == "stale"
    db.expire_all()
    assert db.get(AgentEvent, e.id).requeue_count == 1                                     # NOT retried a second time
    p = db.get(AgentProposal, p.id)
    assert p.status == "STALE" and "no longer waiting" in p.decision_note
    assert rtypes(db, p.id)[-1] == "proposal_stale"


def test_a_proposal_goes_stale_when_the_event_was_acknowledged(rig, db, on):
    enable(db, rig)
    v, e = dead_event(db, rig)
    p = ac._propose(db, rig.sid, e)
    event_recovery.acknowledge(db, rig.sid, e.id, rig.admin["user"], "known problem, ignore")
    assert ac.execute(db, rig.sid, p.id) == "stale"
    assert db.get(AgentEvent, e.id).status == "dead"


def test_executing_twice_applies_once(rig, db, on):
    enable(db, rig)
    v, e = dead_event(db, rig)
    p = ac._propose(db, rig.sid, e)
    assert ac.execute(db, rig.sid, p.id) == "executed"
    assert ac.execute(db, rig.sid, p.id) == "skipped:verifying"
    assert ac.execute(db, rig.sid, p.id) == "skipped:verifying"
    db.expire_all()
    assert db.get(AgentEvent, e.id).requeue_count == 1
    assert rtypes(db, p.id).count("auto_correction_executed") == 1 and acts(db, rig.sid, "event_requeued") == 1


def test_a_competing_worker_that_already_applied_it_is_not_repeated(rig, db, on, monkeypatch):
    """Worker 2 reaches the proposal, but worker 1's whole step commits before worker 2 takes the row lock: worker 2 then sees
    the proposal is no longer PENDING and does nothing."""
    enable(db, rig)
    v, e = dead_event(db, rig)
    p = ac._propose(db, rig.sid, e)
    real_lock = ac._lock

    def lock_after_the_other_worker(db_, sid, pid):
        monkeypatch.setattr(ac, "_lock", real_lock)
        assert ac.execute(db_, sid, pid) == "executed"        # the other worker finishes first
        return real_lock(db_, sid, pid)
    monkeypatch.setattr(ac, "_lock", lock_after_the_other_worker)
    assert ac.execute(db, rig.sid, p.id) == "skipped:verifying"
    db.expire_all()
    assert db.get(AgentEvent, e.id).requeue_count == 1 and acts(db, rig.sid, "event_requeued") == 1
    assert rtypes(db, p.id).count("auto_correction_executed") == 1


# 2, 4 financial corrections never execute automatically ----------------------------------------------------------------

def _dup(rig, db):
    ven = rig.vendor()
    rig.payment(2, "security_charges", 25000, vendor=ven, reference="INV-1")
    second = rig.payment(2, "security_charges", 25000, vendor=ven, reference="INV-1")
    worker.run_once(db, "w", limit=500)
    return second, db.query(AgentFinding).filter(AgentFinding.voucher_id == second.id, AgentFinding.rule_code == "R-DUP-02").one()


def test_a_financial_proposal_is_never_executed_automatically_even_with_everything_on(rig, db, on):
    enable(db, rig)
    v, f = _dup(rig, db)
    p = proposals.create_proposal(db, rig.sid, f.id, rig.admin["user"])
    assert p.action_type == "cancel_voucher"
    assert ac.execute(db, rig.sid, p.id) == "blocked:not_allowlisted"
    assert ac.execute(db, rig.sid, p.id) == "blocked:not_allowlisted"                    # a retry changes nothing
    db.expire_all()
    p = db.get(AgentProposal, p.id)
    assert p.status == "PENDING" and db.get(Voucher, v.id).is_cancelled is False
    blocked = db.query(AgentRemark).filter_by(proposal_id=p.id, event_type="auto_correction_blocked").all()
    assert len(blocked) == 1 and "cancels a voucher" in blocked[0].text and blocked[0].details["executed"] is False
    assert acts(db, rig.sid, "auto_correction_blocked") == 1


def test_the_agents_own_prepared_financial_correction_still_waits_for_a_person(rig, db, on):
    enable(db, rig)
    rig.auto_corrections(True)
    v, f = _dup(rig, db)
    worker.run_once(db, "w", limit=500)
    ac.process_dead_events(db)
    p = db.query(AgentProposal).filter(AgentProposal.society_id == rig.sid, AgentProposal.action_type == "cancel_voucher").one()
    db.refresh(v)
    assert p.status == "PENDING" and not db.get(Voucher, v.id).is_cancelled
    created = db.query(AgentRemark).filter_by(proposal_id=p.id, event_type="proposal_created").one()
    assert "Automatic correction is not permitted for this proposal" in created.text
    assert created.details["automatic_correction"]["allowlisted"] is False


def test_manual_approval_of_a_financial_correction_is_unchanged(client, rig, db, on):
    enable(db, rig)
    v, f = _dup(rig, db)
    p = client.post(f"{API}/findings/{f.id}/proposals", headers=rig.admin["headers"]).json()
    assert p["automatic_correction"]["allowlisted"] is False and p["executed_automatically"] is False
    assert client.post(f"{API}/proposals/{p['id']}/approve", json={"confirm": True}, headers=rig.admin["headers"]).status_code == 403   # maker-checker
    assert client.post(f"{API}/proposals/{p['id']}/approve", json={"confirm": True}, headers=rig.chair["headers"]).status_code == 200
    assert db.get(Voucher, v.id).is_cancelled


# 10 permissions and entitlement --------------------------------------------------------------------------------------------

@pytest.mark.parametrize("status", [AccountStatus.SUSPENDED, AccountStatus.EXPIRED, AccountStatus.CANCELLED])
def test_an_inactive_subscription_blocks_automatic_correction(rig, db, on, status):
    enable(db, rig)
    v, e = dead_event(db, rig)
    p = ac._propose(db, rig.sid, e)
    rig.society.account_status = status
    db.commit()
    assert ac.execute(db, rig.sid, p.id) == "blocked:not_entitled"
    db.expire_all()
    assert db.get(AgentEvent, e.id).requeue_count == 0 and db.get(AgentProposal, p.id).status == "PENDING"
    assert ac.process_dead_events(db)["proposed"] == 0


def test_an_ended_trial_blocks_it(rig, db, on):
    from datetime import date
    enable(db, rig)
    rig.society.account_status, rig.society.trial_end_date = AccountStatus.TRIAL, date.today() - timedelta(days=1)
    db.commit()
    assert ac.society_entitled(db, rig.sid) is False
    rig.society.trial_end_date = date.today() + timedelta(days=5)
    db.commit()
    assert ac.society_entitled(db, rig.sid) is True


def test_a_blocked_proposal_waits_for_a_person_and_is_remarked_once(rig, db, on):
    v, e = dead_event(db, rig)
    p = ac._propose(db, rig.sid, e)                                    # society switch is off
    for _ in range(3):
        assert ac.execute(db, rig.sid, p.id) == "blocked:disabled_society"
    assert rtypes(db, p.id).count("auto_correction_blocked") == 1 and acts(db, rig.sid, "auto_correction_blocked") == 1
    enable(db, rig)                                                    # once allowed, the waiting proposal is picked up
    assert ac.process_dead_events(db)["executed"] == 1
    assert db.get(AgentProposal, p.id).status == "VERIFYING"


def test_a_person_can_approve_what_the_agent_was_not_allowed_to_apply(client, rig, db, on):
    v, e = dead_event(db, rig)
    p = ac._propose(db, rig.sid, e)
    ac.execute(db, rig.sid, p.id)                                      # blocked: off for this society
    r = client.post(f"{API}/proposals/{p.id}/approve", json={"confirm": True, "note": "ok"}, headers=rig.admin["headers"])
    assert r.status_code == 200 and r.json()["status"] == "VERIFYING" and r.json()["executed_automatically"] is False
    db.expire_all()
    assert db.get(AgentEvent, e.id).requeue_count == 1
    assert rtypes(db, p.id)[-3:] == ["auto_correction_blocked", "proposal_approved", "correction_executed"]
    assert client.post(f"{API}/proposals/{p.id}/approve", json={"confirm": True}, headers=rig.admin["headers"]).status_code == 409
    worker.run_once(db, "w", limit=500)
    ac.verify_pending(db)
    assert db.get(AgentProposal, p.id).status == "EXECUTED"


def test_only_the_platform_administrator_can_switch_it_and_the_change_is_audited(client, rig, db):
    admin, ph = make_superadmin(db)
    assert client.put(f"{P}/societies/{rig.sid}/auto-correction", json={"enabled": True}, headers=rig.admin["headers"]).status_code in (401, 403)
    assert client.put(f"{API}/settings", json={"auto_correction_enabled": True}, headers=rig.admin["headers"]).status_code in (200, 422)
    assert get_settings(db, rig.sid).auto_correction_enabled is False                     # a society cannot set it
    r = client.put(f"{P}/societies/{rig.sid}/auto-correction", json={"enabled": True}, headers=ph)
    assert r.status_code == 200 and r.json()["society_enabled"] is True and r.json()["allowlist"] == ["requeue_event"]
    row = db.query(AgentAuditLog).filter_by(society_id=rig.sid, action="auto_correction_config_changed").one()
    assert row.actor_id == admin.id and row.details == {"enabled": True, "was": False, "allowlist": ["requeue_event"]}
    from app.models.audit_log import AuditLog
    assert db.query(AuditLog).filter(AuditLog.module == "platform_admin", AuditLog.entity_id == str(rig.sid)).count() >= 1


def test_roles_for_the_overview(client, rig, db):
    res = make_user(db, "res@auto.com", role="Resident")
    res["user"].society_id = rig.sid
    db.commit()
    assert client.get(f"{API}/auto-corrections").status_code in (401, 403)
    assert client.get(f"{API}/auto-corrections", headers=res["headers"]).status_code == 403
    assert client.get(f"{API}/auto-corrections", headers=rig.manager["headers"]).status_code == 200


# 11 society isolation -------------------------------------------------------------------------------------------------------

def test_a_society_is_never_touched_by_anothers_switch_or_proposal(client, rig, db, on):
    other = Rig(db, "autoB")
    other.society.account_status = AccountStatus.ACTIVE
    db.commit()
    enable(db, other)                                                  # only B is switched on
    va, ea = dead_event(db, rig, "A1")
    vb, eb = dead_event(db, other, "B1")
    out = ac.process_dead_events(db)
    assert out["executed"] == 1
    db.expire_all()
    assert db.get(AgentEvent, ea.id).status == "dead" and db.get(AgentEvent, ea.id).requeue_count == 0
    assert db.get(AgentEvent, eb.id).requeue_count == 1
    assert proposal_for(db, rig.sid) == []
    (pb,) = proposal_for(db, other.sid)
    assert ac.execute(db, rig.sid, pb.id) == "not_found"               # A cannot drive B's proposal
    assert client.post(f"{API}/proposals/{pb.id}/approve", json={"confirm": True}, headers=rig.admin["headers"]).status_code == 404
    mine = client.get(f"{API}/auto-corrections", headers=rig.admin["headers"]).json()
    theirs = client.get(f"{API}/auto-corrections", headers=other.admin["headers"]).json()
    assert mine["corrections"] == [] and [c["proposal_id"] for c in theirs["corrections"]] == [str(pb.id)]
    assert client.get(f"{API}/auto-corrections", params={"society_id": str(other.sid)}, headers=rig.admin["headers"]).status_code == 403


# 8 overview + 16 blocked visibility, 17 retry idempotency --------------------------------------------------------------------

def test_the_overview_shows_automatic_and_blocked_corrections_with_their_remarks(client, rig, db, on):
    v1, e1 = dead_event(db, rig, "A1")
    p1 = ac._propose(db, rig.sid, e1)
    ac.execute(db, rig.sid, p1.id)                                     # blocked: society switch off
    d = client.get(f"{API}/auto-corrections", headers=rig.manager["headers"]).json()
    assert d["effective"] is False and d["platform_switch_on"] is True and d["society_enabled"] is False
    assert d["allowlist"] == ["requeue_event"] and d["matrix"]["cancel_voucher"]["category"] == "B"
    (c,) = d["corrections"]
    assert c["status"] == "PENDING" and c["blocked_reason"] and "not enabled for this society" in c["blocked_reason"]
    assert c["execution"] == "not_executed" and c["automatic"] is False
    enable(db, rig)
    ac.process_dead_events(db)
    d = client.get(f"{API}/auto-corrections", headers=rig.manager["headers"]).json()
    c = d["corrections"][0]
    assert d["effective"] is True and c["automatic"] is True and c["actor"] == "agent" and c["execution"] == "executed"
    assert c["verification"] == "pending" and c["blocked_reason"] is None
    assert {r["event_type"] for r in c["remarks"]} >= {"auto_correction_executed", "auto_correction_blocked"}


def test_running_the_pass_again_creates_nothing_new(rig, db, on):
    enable(db, rig)
    dead_event(db, rig)
    ac.process_dead_events(db)
    worker.run_once(db, "w", limit=500)
    ac.verify_pending(db)
    before = (db.query(AgentFinding).filter_by(rule_code="R-JOB-01").count(), db.query(AgentProposal).count(),
              db.query(AgentRemark).count(), db.query(AgentAuditLog).count())
    for _ in range(3):
        assert ac.process_dead_events(db) == {"proposed": 0, "executed": 0, "blocked": 0}
        ac.verify_pending(db)
    assert before == (db.query(AgentFinding).filter_by(rule_code="R-JOB-01").count(), db.query(AgentProposal).count(),
                      db.query(AgentRemark).count(), db.query(AgentAuditLog).count())


def test_an_event_whose_voucher_is_gone_is_not_proposed(rig, db, on):
    enable(db, rig)
    v, e = dead_event(db, rig)
    e.voucher_id = uuid.uuid4()
    db.commit()
    assert ac.process_dead_events(db)["proposed"] == 0 and db.query(AgentFinding).filter_by(rule_code="R-JOB-01").count() == 0


def test_the_worker_pass_runs_it_and_never_raises(rig, db, on, monkeypatch):
    enable(db, rig)
    dead_event(db, rig)
    worker.auto_pass(db)
    assert proposal_for(db, rig.sid)[0].status == "VERIFYING"
    monkeypatch.setattr(ac, "process_dead_events", lambda *_a, **_k: (_ for _ in ()).throw(RuntimeError("x")))
    worker.auto_pass(db)                                               # swallowed: monitoring must go on
