"""Phase 2 (P1-01, P1-02, P1-03): a detector that could not run is never a clean verification.

* a crashing rule fails the event (retry → dead letter) instead of marking it done, keeps what the other rules found,
  and is audited;
* a crashing rule during a correction approval decides nothing: the proposal stays pending, the finding stays open;
* a compliance scan in which a check failed is PARTIAL: no finding is auto-resolved, administrators are told, it is
  retried and finally parked.
"""
from datetime import datetime, timedelta

import pytest
from fastapi import HTTPException

from app.models.notification import Notification
from app.modules.accounts_agent import worker
from app.modules.accounts_agent.legal import compliance
from app.modules.accounts_agent.models.agent import AgentAuditLog, AgentEvent, AgentFinding, AgentProposal
from app.modules.accounts_agent.services import engine, event_recovery, proposals, queries
from tests.accounts_agent.helpers import D, Rig
from tests.accounts_agent.legal_helpers import LRig


@pytest.fixture
def rig(db):
    return Rig(db, "p2")


@pytest.fixture
def lrig(db):
    return LRig(db, "p2l")


# ── helpers ─────────────────────────────────────────────────────────────────────────────────────────────────────────

def crash(monkeypatch, name="check_duplicates", only_society=None, failing=None):
    """Make the rule `name` raise. `state["on"]` switches the crash off again (recovery); `only_society` limits it to one
    society; `failing` limits it to the first N calls (a transient fault)."""
    pool = "DETERMINISTIC" if any(f.__name__ == name for f in engine.DETERMINISTIC) else "STATISTICAL"
    funcs = getattr(engine, pool)
    real = next(f for f in funcs if f.__name__ == name)
    state = {"on": True, "raised": 0}

    def boom(c):
        hit = state["on"] and (only_society is None or c.voucher.society_id == only_society)
        if hit and (failing is None or state["raised"] < failing):
            state["raised"] += 1
            raise RuntimeError("detector blew up")
        return real(c)
    boom.__name__ = name
    monkeypatch.setattr(engine, pool, tuple(boom if f is real else f for f in funcs))
    return state


def events(db, sid, **kw):
    return db.query(AgentEvent).filter(AgentEvent.society_id == sid, *[getattr(AgentEvent, k) == v for k, v in kw.items()]).all()


def findings(db, sid, rule=None, open_only=False):
    q = db.query(AgentFinding).filter(AgentFinding.society_id == sid)
    if rule:
        q = q.filter(AgentFinding.rule_code == rule)
    if open_only:
        q = q.filter(AgentFinding.status.in_(("NEW", "UNDER_REVIEW", "APPROVED")))
    return q.all()


def actions(db, sid):
    return [a.action for a in db.query(AgentAuditLog).filter(AgentAuditLog.society_id == sid).order_by(AgentAuditLog.created_at)]


def due_now(db, sid):
    for e in events(db, sid):
        if e.status == "failed":
            e.next_attempt_at = datetime.utcnow() - timedelta(seconds=1)
    db.commit()


def duplicate_pair(rig, amount=4500, ref="DUP-1"):
    return rig.payment(1, "office_expenses", amount, reference=ref), rig.payment(1, "office_expenses", amount, reference=ref)


def duplicate_with_proposal(rig, db):
    a, b = duplicate_pair(rig)
    worker.drain(db, "w")
    f = findings(db, rig.sid, "R-DUP-02")[0]
    p = proposals.create_proposal(db, rig.sid, f.id, rig.admin["user"])
    return a, b, f, p


# ── P1-01: normal event processing ───────────────────────────────────────────────────────────────────────────────────

def test_a_crashing_detector_fails_the_event_instead_of_marking_it_done(rig, db, monkeypatch):
    crash(monkeypatch)
    v = rig.payment(1, "office_expenses", 500)
    out = worker.run_once(db, "w")
    ev = events(db, rig.sid, voucher_id=v.id)[0]
    st = engine.get_settings(db, rig.sid)
    assert out["failed"] == 1 and out["done"] == 0
    assert ev.status == "failed" and ev.attempts == 1 and ev.next_attempt_at > datetime.utcnow()
    assert "verification incomplete" in ev.last_error and "check_duplicates" in ev.last_error
    assert st.last_monitored_at is None                                 # NOT reported as monitored
    assert "verification incomplete" in st.last_error
    assert queries.status(db, rig.sid)["last_error"] == st.last_error   # visible to the administrators


def test_an_actual_duplicate_is_not_lost_when_its_detector_fails(rig, db, monkeypatch):
    state = crash(monkeypatch)
    duplicate_pair(rig)
    worker.drain(db, "w")
    assert findings(db, rig.sid, "R-DUP-02") == []                      # nothing found ...
    assert {e.status for e in events(db, rig.sid)} == {"failed"}        # ... and nothing claimed as verified
    state["on"] = False                                                 # the detector recovers
    due_now(db, rig.sid)
    worker.drain(db, "w")
    assert {e.status for e in events(db, rig.sid)} == {"done"}
    assert len(findings(db, rig.sid, "R-DUP-02")) == 1                  # the duplicate is found after all
    assert engine.get_settings(db, rig.sid).last_error is None


def test_what_the_other_rules_found_is_kept_and_the_failure_is_audited(rig, db, monkeypatch):
    crash(monkeypatch)
    v = rig.journal(1, "office_expenses", "bank", 700, narration="")      # R-JRN-01 (not the crashing rule)
    worker.run_once(db, "w")
    kept = findings(db, rig.sid, "R-JRN-01")
    assert len(kept) == 1                                               # the working rules' findings were saved
    assert len(findings(db, rig.sid)) >= 1
    row = db.query(AgentAuditLog).filter(AgentAuditLog.society_id == rig.sid, AgentAuditLog.action == "detector_failed").one()
    assert row.details["rules"] == ["check_duplicates"] and row.details["findings_kept"] == len(findings(db, rig.sid))
    assert row.details["voucher"] == v.voucher_number
    assert "finding_created" in actions(db, rig.sid)


def test_a_transient_detector_failure_is_retried_and_then_verified(rig, db, monkeypatch):
    crash(monkeypatch, failing=1)
    duplicate_pair(rig)
    worker.drain(db, "w")                                               # the first event's first attempt fails
    failed = [e for e in events(db, rig.sid) if e.status == "failed"]
    assert len(failed) == 1 and failed[0].attempts == 1
    due_now(db, rig.sid)
    worker.drain(db, "w")
    assert {e.status for e in events(db, rig.sid)} == {"done"}
    assert max(e.attempts for e in events(db, rig.sid)) == 2
    assert len(findings(db, rig.sid, "R-DUP-02")) == 1
    st = engine.get_settings(db, rig.sid)
    assert st.last_error is None and st.last_monitored_at is not None   # successful verification after recovery


def test_a_detector_that_never_recovers_ends_in_the_dead_letter_with_an_alert(rig, db, monkeypatch):
    state = crash(monkeypatch)
    v = rig.payment(1, "office_expenses", 500)
    ev = events(db, rig.sid, voucher_id=v.id)[0]
    for _ in range(worker.MAX_ATTEMPTS):
        ev.next_attempt_at = datetime.utcnow() - timedelta(seconds=1)
        db.commit()
        worker.run_once(db, "w")
        db.refresh(ev)
    assert ev.status == "dead" and ev.attempts == worker.MAX_ATTEMPTS and ev.dead_at is not None
    assert "verification incomplete" in ev.last_error
    assert db.query(Notification).filter(Notification.user_id == rig.admin["user"].id, Notification.module == "accounts_agent",
                                         Notification.title.like("%monitoring job is failing%")).count() == 1
    st = queries.status(db, rig.sid)
    assert st["state"] == "degraded" and st["failed_events"] == 1
    assert actions(db, rig.sid).count("detector_failed") == worker.MAX_ATTEMPTS      # the whole history is kept
    # An administrator can requeue it once the fault is fixed; it is then verified.
    state["on"] = False
    event_recovery.requeue(db, rig.sid, ev.id, rig.admin["user"])
    worker.drain(db, "w")
    db.refresh(ev)
    assert ev.status == "done"
    assert queries.status(db, rig.sid)["state"] == "operational"


# ── P1-01/03: existing findings and proposals are preserved while verification fails ────────────────────────────────

def test_an_edit_whose_recheck_fails_closes_nothing_and_keeps_the_proposal(rig, db, monkeypatch):
    a, b, f, p = duplicate_with_proposal(rig, db)
    assert f.status == "UNDER_REVIEW" and p.status == "PENDING"
    before_audit = actions(db, rig.sid)
    state = crash(monkeypatch)
    b.reference = "DIFFERENT-REF"                                       # the edit that would clear the duplicate
    b.edited_at = datetime.utcnow()
    db.commit()
    worker.drain(db, "w")
    db.expire_all()
    assert db.get(AgentFinding, f.id).status == "UNDER_REVIEW"          # NOT auto-resolved
    assert db.get(AgentProposal, p.id).status == "PENDING"              # NOT made stale
    after_audit = actions(db, rig.sid)
    assert after_audit[:len(before_audit)] == before_audit              # history only ever grows
    assert "detector_failed" in after_audit and "finding_auto_resolved" not in after_audit
    state["on"] = False                                                 # recovery: now the re-check really clears it
    due_now(db, rig.sid)
    worker.drain(db, "w")
    db.expire_all()
    done = db.get(AgentFinding, f.id)
    assert done.status == "RESOLVED" and "edited" in done.resolution_note
    assert db.get(AgentProposal, p.id).status == "STALE"                # stale only because the duplicate really is gone


# ── P1-02: correction approval ────────────────────────────────────────────────────────────────────────────────────────

def test_a_crashing_detector_at_approval_applies_nothing_and_decides_nothing(rig, db, monkeypatch):
    a, b, f, p = duplicate_with_proposal(rig, db)
    state = crash(monkeypatch)
    with pytest.raises(HTTPException) as ei:
        proposals.approve_proposal(db, rig.sid, p.id, rig.chair["user"], "go")
    assert ei.value.status_code == 503 and "try again" in ei.value.detail.lower()
    db.expire_all()
    assert db.get(AgentProposal, p.id).status == "PENDING"              # not STALE, not FAILED
    assert db.get(AgentFinding, f.id).status == "UNDER_REVIEW"          # not RESOLVED
    assert db.get(type(b), b.id).is_cancelled is False                  # nothing applied
    acts = actions(db, rig.sid)
    assert "verification_failed" in acts and "proposal_stale" not in acts and "proposal_approved" not in acts
    # The same proposal can be approved once verification works again.
    state["on"] = False
    out = proposals.approve_proposal(db, rig.sid, p.id, rig.chair["user"], "go")
    db.expire_all()
    assert out.status == "EXECUTED" and db.get(type(b), b.id).is_cancelled is True
    assert out.result["verification"]["finding_cleared"] is True        # successful verification after recovery
    assert db.get(AgentFinding, f.id).status == "RESOLVED"


def test_maker_checker_still_comes_first_when_verification_is_failing(rig, db, monkeypatch):
    a, b, f, p = duplicate_with_proposal(rig, db)
    crash(monkeypatch)
    with pytest.raises(HTTPException) as ei:
        proposals.approve_proposal(db, rig.sid, p.id, rig.admin["user"], "my own")      # the proposer
    assert ei.value.status_code == 403
    assert "proposal_self_approval_refused" in actions(db, rig.sid)


def test_a_stale_voucher_is_still_refused_as_stale_not_as_unverified(rig, db, monkeypatch):
    a, b, f, p = duplicate_with_proposal(rig, db)
    b.narration, b.edited_at = "changed after the proposal", datetime.utcnow()
    db.commit()
    crash(monkeypatch)
    with pytest.raises(HTTPException) as ei:
        proposals.approve_proposal(db, rig.sid, p.id, rig.chair["user"], "late")
    assert ei.value.status_code == 409                                   # the fingerprint check is unchanged
    assert db.get(AgentProposal, p.id).status == "STALE"


def test_post_correction_recheck_that_cannot_run_leaves_the_finding_open(rig, db, monkeypatch):
    """The correction itself is already committed; if the agent cannot re-verify it, it says so instead of claiming success."""
    a, b, f, p = duplicate_with_proposal(rig, db)
    crash(monkeypatch)
    proposals._verify(db, rig.sid, p, f, rig.chair["user"])             # b is still live, the detector crashes
    db.expire_all()
    ver = db.get(AgentProposal, p.id).result["verification"]
    assert ver["verification_incomplete"] is True and ver["finding_cleared"] is None
    assert ver["failed_checks"] == ["check_duplicates"]
    assert db.get(AgentFinding, f.id).status in ("NEW", "UNDER_REVIEW", "APPROVED")         # still open
    assert "proposal_verification_incomplete" in actions(db, rig.sid)


# ── P1-03: compliance scan ─────────────────────────────────────────────────────────────────────────────────────────────

def _crash_checks(monkeypatch, n=2, only_society=None):
    real = list(compliance.CHECKS)
    seen = []

    def make(fn):
        def boom(s):
            if only_society is None or s.sid == only_society:
                raise RuntimeError("check blew up")
            return fn(s)
        boom.__name__ = fn.__name__
        return boom
    patched = [make(fn) if i < n else fn for i, fn in enumerate(real)]
    monkeypatch.setattr(compliance, "CHECKS", patched)
    return [fn.__name__ for fn in real[:n]]


def test_a_partial_scan_keeps_every_finding_and_says_it_was_partial(lrig, db, monkeypatch):
    first = lrig.scan()
    before = {f.id for f in lrig.findings()}
    assert first["status"] == "complete" and len(before) >= 2
    assert len({f.category for f in lrig.findings()}) >= 2              # findings from different checks
    names = _crash_checks(monkeypatch, n=3)
    second = lrig.scan()
    assert second["status"] == "partial" and second["failed_checks"] == names
    assert second["auto_resolved"] == 0 and second["auto_resolve_skipped"] is True
    assert second["detected"] > 0                                        # the checks that ran still reported
    assert {f.id for f in lrig.findings()} == before                    # every finding survived, untouched
    assert not [f for f in lrig.findings(open_only=False) if f.status == "RESOLVED"]
    acts = actions(db, lrig.sid)
    assert acts.count("compliance_scan") == 1 and acts.count("compliance_scan_partial") == 1
    assert "finding_auto_resolved" not in acts


def test_a_partial_scan_is_visible_to_administrators(lrig, db, monkeypatch):
    lrig.scan()
    names = _crash_checks(monkeypatch, n=2)
    out = compliance.run_scan(db, lrig.sid, lrig.admin["user"].id)
    out.pop("_created")
    db.commit()
    st = queries.status(db, lrig.sid)
    assert st["compliance_scan"]["status"] == "partial" and st["compliance_scan"]["failed_checks"] == names
    assert st["state"] == "degraded" and st["last_error"].startswith(compliance.SCAN_ERROR_PREFIX)
    worker.notify.notify_scan_incomplete(db, lrig.sid, names)
    assert db.query(Notification).filter(Notification.user_id == lrig.admin["user"].id, Notification.module == "accounts_agent",
                                         Notification.title.like("%scan incomplete%")).count() == 1


def test_a_scan_that_recovers_clears_the_partial_state(lrig, db, monkeypatch):
    lrig.scan()
    baseline = {f.id for f in lrig.findings()}
    with monkeypatch.context() as m:
        _crash_checks(m, n=2)
        lrig.scan()
    assert queries.status(db, lrig.sid)["compliance_scan"]["status"] == "partial"
    third = lrig.scan()                                                  # the checks work again
    assert third["status"] == "complete" and third["auto_resolve_skipped"] is False
    st = queries.status(db, lrig.sid)
    assert st["compliance_scan"]["status"] == "complete" and st["last_error"] is None and st["state"] == "operational"
    assert {f.id for f in lrig.findings()} == baseline                   # a complete scan still sees the same findings


def test_a_scan_that_keeps_failing_is_retried_then_parked_with_an_alert(lrig, db, monkeypatch):
    names = _crash_checks(monkeypatch, n=2)
    runs = [worker.scan_due(db) for _ in range(worker.SCAN_MAX_PARTIAL + 2)]
    assert runs == [1] * worker.SCAN_MAX_PARTIAL + [0, 0]                # retried every pass, then parked
    assert actions(db, lrig.sid).count("compliance_scan_partial") == worker.SCAN_MAX_PARTIAL
    titles = [n.title for n in db.query(Notification).filter(Notification.user_id == lrig.admin["user"].id,
                                                             Notification.module == "accounts_agent")]
    assert any("scan incomplete" in t for t in titles) and any("keeps failing" in t for t in titles)
    # A day later the retries resume; with the fault fixed the scan completes and the status clears.
    db.query(AgentAuditLog).filter(AgentAuditLog.society_id == lrig.sid).update(
        {AgentAuditLog.created_at: datetime.utcnow() - timedelta(days=2)})
    db.commit()
    monkeypatch.undo()
    assert worker.scan_due(db) == 1
    st = queries.status(db, lrig.sid)
    assert st["compliance_scan"]["status"] == "complete" and st["last_error"] is None


# ── tenant isolation ─────────────────────────────────────────────────────────────────────────────────────────────────────

def test_a_failure_in_one_society_never_touches_another(db, monkeypatch):
    a, b = Rig(db, "p2a"), Rig(db, "p2b")
    crash(monkeypatch, only_society=a.sid)
    duplicate_pair(a)
    duplicate_pair(b, ref="DUP-B")
    worker.drain(db, "w")
    assert {e.status for e in events(db, a.sid)} == {"failed"}
    assert {e.status for e in events(db, b.sid)} == {"done"}
    assert len(findings(db, b.sid, "R-DUP-02")) == 1 and findings(db, a.sid, "R-DUP-02") == []
    assert actions(db, b.sid).count("detector_failed") == 0 and actions(db, a.sid).count("detector_failed") == 2
    assert engine.get_settings(db, b.sid).last_error is None and engine.get_settings(db, a.sid).last_error
    assert queries.status(db, b.sid)["last_error"] is None


def test_a_failed_scan_in_one_society_leaves_another_societys_scan_complete(db, monkeypatch):
    a, b = LRig(db, "p2sa"), LRig(db, "p2sb")
    base_b = b.scan()
    _crash_checks(monkeypatch, n=2, only_society=a.sid)
    sa, sb = a.scan(), b.scan()
    assert sa["status"] == "partial" and sb["status"] == "complete"
    assert queries.status(db, b.sid)["compliance_scan"]["status"] == "complete"
    assert queries.status(db, a.sid)["compliance_scan"]["status"] == "partial"
    assert actions(db, b.sid).count("compliance_scan_partial") == 0
    assert {f.id for f in findings(db, b.sid, open_only=True)} and sb["auto_resolved"] == 0 and base_b["status"] == "complete"


# ── accounting is never interrupted ─────────────────────────────────────────────────────────────────────────────────────

def test_agent_detector_failures_never_interrupt_voucher_posting(rig, db, monkeypatch):
    for name in ("check_duplicates", "check_balance", "detect_amount_outliers"):
        crash(monkeypatch, name)
    v = rig.payment(1, "office_expenses", 750, reference="OK-1")         # posting does not run the agent at all
    assert v.id is not None and v.is_cancelled is False
    ev = events(db, rig.sid, voucher_id=v.id)
    assert len(ev) == 1 and ev[0].status == "pending"                    # waits for the worker, which will fail it safely
    worker.run_once(db, "w")
    db.refresh(v)
    assert v.is_cancelled is False and v.approval_status == "approved"   # the books are untouched by the agent's failure
