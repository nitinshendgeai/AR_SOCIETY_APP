"""Phase 2 reliability checks on a real PostgreSQL (true transactions, rollbacks and FOR UPDATE SKIP LOCKED claiming).

Skipped unless AGENT_TEST_PG_URL points at a THROWAWAY PostgreSQL database, e.g.
    AGENT_TEST_PG_URL=postgresql://postgres@localhost:54329/agent_test pytest tests/accounts_agent/test_phase2_reliability_pg.py
The schema is created (and dropped) by the test run."""
import os
from datetime import datetime, timedelta

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models.notification import Notification
from app.modules.accounts.models.accounts import Voucher
from app.modules.accounts_agent import worker
from app.modules.accounts_agent.models.agent import AgentEvent, AgentFinding, AgentProposal
from app.modules.accounts_agent.services import engine, event_recovery, proposals, queries
from tests.accounts_agent.helpers import Rig
from tests.accounts_agent.legal_helpers import LRig
from tests.accounts_agent.test_phase2_reliability import (
    _crash_checks, actions, crash, due_now, duplicate_pair, duplicate_with_proposal, events, findings,
)

PG = os.environ.get("AGENT_TEST_PG_URL")
pytestmark = pytest.mark.skipif(not PG, reason="AGENT_TEST_PG_URL not set")


@pytest.fixture(scope="module")
def pg():
    import app.models  # noqa: F401
    from app.core.rbac_seed import seed_form_definitions, seed_permission_definitions
    from app.db.base import Base
    engine_ = create_engine(PG)
    Base.metadata.drop_all(engine_)
    Base.metadata.create_all(engine_)
    with engine_.begin() as conn:
        seed_permission_definitions(conn)
        seed_form_definitions(conn)
    yield engine_
    Base.metadata.drop_all(engine_)
    engine_.dispose()


@pytest.fixture
def db(pg):
    with Session(pg) as s:
        yield s


def test_pg_detector_failure_fails_the_event_retries_and_recovers(db, monkeypatch):
    rig = Rig(db, "pgr1")
    state = crash(monkeypatch)
    duplicate_pair(rig)
    worker.drain(db, "w1")
    assert {e.status for e in events(db, rig.sid)} == {"failed"} and findings(db, rig.sid, "R-DUP-02") == []
    assert engine.get_settings(db, rig.sid).last_monitored_at is None
    state["on"] = False
    due_now(db, rig.sid)
    worker.drain(db, "w1")
    assert {e.status for e in events(db, rig.sid)} == {"done"}
    assert len(findings(db, rig.sid, "R-DUP-02")) == 1                          # found after recovery, exactly once
    assert engine.get_settings(db, rig.sid).last_error is None


def test_pg_retry_exhaustion_is_dead_lettered_and_can_be_requeued(db, monkeypatch):
    rig = Rig(db, "pgr2")
    state = crash(monkeypatch)
    v = rig.payment(1, "office_expenses", 500)
    ev = events(db, rig.sid, voucher_id=v.id)[0]
    for _ in range(worker.MAX_ATTEMPTS):
        ev.next_attempt_at = datetime.utcnow() - timedelta(seconds=1)
        db.commit()
        worker.run_once(db, "w1")
        db.refresh(ev)
    assert ev.status == "dead" and ev.attempts == worker.MAX_ATTEMPTS
    assert actions(db, rig.sid).count("detector_failed") == worker.MAX_ATTEMPTS
    assert db.query(Notification).filter(Notification.user_id == rig.admin["user"].id,
                                         Notification.title.like("%monitoring job is failing%")).count() == 1
    assert queries.status(db, rig.sid)["state"] == "degraded"
    state["on"] = False
    event_recovery.requeue(db, rig.sid, ev.id, rig.admin["user"])
    worker.drain(db, "w1")
    db.refresh(ev)
    assert ev.status == "done" and queries.status(db, rig.sid)["state"] == "operational"


def test_pg_failed_verification_at_approval_changes_nothing_then_succeeds(db, monkeypatch):
    rig = Rig(db, "pgr3")
    a, b, f, p = duplicate_with_proposal(rig, db)
    state = crash(monkeypatch)
    with pytest.raises(HTTPException) as ei:
        proposals.approve_proposal(db, rig.sid, p.id, rig.chair["user"], "go")
    assert ei.value.status_code == 503
    db.expire_all()
    assert db.get(AgentProposal, p.id).status == "PENDING" and db.get(AgentFinding, f.id).status == "UNDER_REVIEW"
    assert db.get(Voucher, b.id).is_cancelled is False
    assert "verification_failed" in actions(db, rig.sid)
    with pytest.raises(HTTPException) as e2:                                      # maker–checker still enforced
        proposals.approve_proposal(db, rig.sid, p.id, rig.admin["user"], "mine")
    assert e2.value.status_code == 403
    state["on"] = False
    out = proposals.approve_proposal(db, rig.sid, p.id, rig.chair["user"], "go")
    db.expire_all()
    assert out.status == "EXECUTED" and db.get(Voucher, b.id).is_cancelled and not db.get(Voucher, a.id).is_cancelled
    assert out.result["verification"]["finding_cleared"] is True


def test_pg_partial_scan_keeps_findings_reports_and_recovers(db, monkeypatch):
    r = LRig(db, "pgr4")
    first = r.scan()
    before = {f.id for f in r.findings()}
    assert first["status"] == "complete" and len(before) >= 2
    with monkeypatch.context() as m:
        names = _crash_checks(m, n=3)
        second = r.scan()
    assert second["status"] == "partial" and second["failed_checks"] == names and second["auto_resolved"] == 0
    assert {f.id for f in r.findings()} == before
    st = queries.status(db, r.sid)
    assert st["compliance_scan"]["status"] == "partial" and st["state"] == "degraded"
    third = r.scan()
    assert third["status"] == "complete" and queries.status(db, r.sid)["compliance_scan"]["status"] == "complete"
    assert queries.status(db, r.sid)["last_error"] is None


def test_pg_scan_retry_is_parked_after_repeated_failures(db, monkeypatch):
    r = LRig(db, "pgr5")
    _crash_checks(monkeypatch, n=2, only_society=r.sid)
    for _ in range(worker.SCAN_MAX_PARTIAL):                     # (other societies in the database are scanned too)
        worker.scan_due(db)
    assert actions(db, r.sid).count("compliance_scan_partial") == worker.SCAN_MAX_PARTIAL
    worker.scan_due(db)                                          # parked: the seventh pass does not scan this society again
    assert actions(db, r.sid).count("compliance_scan_partial") == worker.SCAN_MAX_PARTIAL
    assert queries.status(db, r.sid)["compliance_scan"]["partial_attempts"] == worker.SCAN_MAX_PARTIAL


def test_pg_tenant_isolation_of_failures_audit_and_status(db, monkeypatch):
    a, b = Rig(db, "pgr6a"), Rig(db, "pgr6b")
    crash(monkeypatch, only_society=a.sid)
    duplicate_pair(a)
    duplicate_pair(b, ref="DUP-B")
    worker.drain(db, "w1")
    assert {e.status for e in events(db, a.sid)} == {"failed"} and {e.status for e in events(db, b.sid)} == {"done"}
    assert len(findings(db, b.sid, "R-DUP-02")) == 1 and findings(db, a.sid, "R-DUP-02") == []
    assert actions(db, b.sid).count("detector_failed") == 0 and actions(db, a.sid).count("detector_failed") == 2
    assert queries.status(db, b.sid)["last_error"] is None and queries.status(db, a.sid)["last_error"]
    # society A's failure never leaks into B's audit trail, notifications or events
    assert db.query(Notification).filter(Notification.user_id == b.admin["user"].id, Notification.title.like("%failing%")).count() == 0


def test_pg_audit_history_only_grows_and_findings_are_kept(db, monkeypatch):
    rig = Rig(db, "pgr7")
    a, b, f, p = duplicate_with_proposal(rig, db)
    before = actions(db, rig.sid)
    crash(monkeypatch)
    b.reference, b.edited_at = "OTHER", datetime.utcnow()
    db.commit()
    worker.drain(db, "w1")
    db.expire_all()
    after = actions(db, rig.sid)
    assert after[:len(before)] == before and "detector_failed" in after
    assert db.get(AgentFinding, f.id).status == "UNDER_REVIEW" and db.get(AgentProposal, p.id).status == "PENDING"
