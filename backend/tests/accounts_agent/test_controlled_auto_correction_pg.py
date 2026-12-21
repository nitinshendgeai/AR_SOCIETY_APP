"""Controlled automatic correction on a real PostgreSQL: two connections racing for the same proposal (FOR UPDATE), and rollback.

Skipped unless AGENT_TEST_PG_URL points at a THROWAWAY PostgreSQL database (the schema is created and dropped by the run)."""
import os
import threading
from datetime import datetime

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models.society import AccountStatus
from app.modules.accounts_agent.models.agent import AgentAuditLog, AgentEvent, AgentProposal, AgentRemark
from app.modules.accounts_agent.services import auto_correction as ac
from app.modules.accounts_agent.services import event_recovery
from app.modules.accounts_agent.services.engine import get_settings
from tests.accounts_agent.helpers import Rig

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


def _setup(db, tag):
    rig = Rig(db, tag)
    rig.society.account_status = AccountStatus.ACTIVE
    get_settings(db, rig.sid).auto_correction_enabled = True
    db.commit()
    v = rig.payment(3, "office_expenses", 1000, reference="PG1")
    e = db.query(AgentEvent).filter(AgentEvent.society_id == rig.sid, AgentEvent.voucher_id == v.id).first()
    e.status, e.attempts, e.dead_at, e.last_error = "dead", 6, datetime.utcnow(), "boom"
    db.commit()
    return rig, e


def test_pg_concurrent_workers_apply_the_correction_exactly_once(pg, db, monkeypatch):
    monkeypatch.setenv(ac.ENV_SWITCH, "true")
    rig, e = _setup(db, "pgac1")
    p = ac._propose(db, rig.sid, e)
    results, barrier = [], threading.Barrier(4)

    def worker_thread():
        with Session(pg) as s:
            barrier.wait()
            results.append(ac.execute(s, rig.sid, p.id))

    threads = [threading.Thread(target=worker_thread) for _ in range(4)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert sorted(results) == ["executed", "skipped:verifying", "skipped:verifying", "skipped:verifying"]
    db.expire_all()
    assert db.get(AgentEvent, e.id).requeue_count == 1
    assert db.query(AgentRemark).filter_by(proposal_id=p.id, event_type="auto_correction_executed").count() == 1
    assert db.query(AgentAuditLog).filter_by(society_id=rig.sid, action="event_requeued").count() == 1


def test_pg_a_failed_step_leaves_no_half_applied_change(pg, db, monkeypatch):
    monkeypatch.setenv(ac.ENV_SWITCH, "true")
    rig, e = _setup(db, "pgac2")
    real = event_recovery.requeue

    def half(db_, sid, eid, user, commit=True):
        real(db_, sid, eid, user, commit=False)
        raise RuntimeError("connection lost")
    monkeypatch.setattr(event_recovery, "requeue", half)
    out = ac.process_dead_events(db)
    assert out["proposed"] == 1
    db.expire_all()
    (p,) = db.query(AgentProposal).filter_by(society_id=rig.sid).all()
    assert db.get(AgentEvent, e.id).status == "dead" and db.get(AgentEvent, e.id).requeue_count == 0
    assert p.status == "FAILED" and db.query(AgentRemark).filter_by(proposal_id=p.id, event_type="correction_failed").count() == 1
