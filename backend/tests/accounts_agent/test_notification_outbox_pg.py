"""Durable notification outbox (Prompt 4A) on a real PostgreSQL: the shared cases, plus atomicity across connections,
FOR UPDATE SKIP LOCKED claiming and racing workers.

Skipped unless AGENT_TEST_PG_URL points at a THROWAWAY PostgreSQL database (the schema is created and dropped by the run)."""
import os
import threading
import uuid
from datetime import datetime, timedelta

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.modules.accounts_agent import worker
from app.modules.accounts_agent.models.agent import (
    AgentEvent, AgentFinding, AgentNotificationDelivery as Delivery, AgentNotificationJob as Job, AgentProposal,
)
from app.modules.accounts_agent.services import notify_outbox as outbox, proposals
from app.modules.accounts_agent.services.engine import process_event
from tests.accounts_agent.outbox_cases import *  # noqa: F401,F403 — the shared cases run here on PostgreSQL
from tests.accounts_agent.outbox_cases import _clean, _duplicate_pair, inbox, jobs, new_rig, officer, only_enqueue, deliveries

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
def pgdb(pg):
    with Session(pg) as s:
        _clean(s)
        yield s


@pytest.fixture
def odb(pgdb):
    return pgdb


def test_a_finding_and_its_alert_become_durable_in_the_same_commit(pg, pgdb):
    rig = new_rig(pgdb)
    t = officer(pgdb, rig)
    second = _duplicate_pair(rig, pgdb)
    ids = worker.claim_batch(pgdb, "w1", 500)
    events = [pgdb.get(AgentEvent, i) for i in ids]
    for e in events:
        process_event(pgdb, e)                                            # NOT committed yet
    pgdb.flush()
    with Session(pg) as other:                                            # a second connection sees neither
        assert other.query(AgentFinding).filter_by(society_id=rig.sid).count() == 0
        assert other.query(Job).filter_by(society_id=rig.sid).count() == 0
    assert pgdb.query(Job).filter_by(society_id=rig.sid).count() >= 1     # ...while this transaction holds both
    pgdb.commit()
    with Session(pg) as other:                                            # after the commit both are there, together
        assert other.query(AgentFinding).filter_by(society_id=rig.sid).count() >= 1
        js = other.query(Job).filter_by(society_id=rig.sid, kind="findings").all()
        assert js and all(j.status == "processing" and j.locked_by == "w1" for j in js)      # born leased to the event's worker
        assert all(j.payload["finding_ids"] for j in js)
    assert inbox(pgdb, t) == []                                           # nothing is told until the worker delivers


def test_rolling_back_removes_the_event_result_the_findings_and_the_alert_together(pg, pgdb):
    rig = new_rig(pgdb)
    officer(pgdb, rig)
    _duplicate_pair(rig, pgdb)
    ids = worker.claim_batch(pgdb, "w1", 500)
    for i in ids:
        process_event(pgdb, pgdb.get(AgentEvent, i))
    pgdb.flush()
    assert pgdb.query(Job).filter_by(society_id=rig.sid).count() >= 1
    pgdb.rollback()                                                       # the worker died before the commit
    assert pgdb.query(AgentFinding).filter_by(society_id=rig.sid).count() == 0
    assert pgdb.query(Job).filter_by(society_id=rig.sid).count() == 0
    assert {e.status for e in pgdb.query(AgentEvent).filter_by(society_id=rig.sid)} == {"processing"}     # still owed: re-run later


def test_a_proposal_and_its_approval_alert_are_one_transaction(pg, pgdb, monkeypatch):
    rig = new_rig(pgdb)
    t = officer(pgdb, rig)
    _duplicate_pair(rig, pgdb)
    worker.run_once(pgdb, "w0", 500)
    f = pgdb.query(AgentFinding).filter(AgentFinding.society_id == rig.sid, AgentFinding.rule_code == "R-DUP-02").one()
    # the process dies at the proposal's commit: neither the proposal nor its alert may exist afterwards
    real_commit = Session.commit

    def die(self):
        raise RuntimeError("connection lost")
    monkeypatch.setattr(Session, "commit", die)
    with pytest.raises(RuntimeError):
        proposals.create_proposal(pgdb, rig.sid, f.id, rig.admin["user"])
    monkeypatch.setattr(Session, "commit", real_commit)
    pgdb.rollback()
    assert pgdb.query(AgentProposal).filter_by(society_id=rig.sid).count() == 0
    assert pgdb.query(Job).filter(Job.society_id == rig.sid, Job.dedupe.like("proposal:%")).count() == 0
    p = proposals.create_proposal(pgdb, rig.sid, f.id, rig.admin["user"])                  # and when it commits, both exist
    (j,) = pgdb.query(Job).filter(Job.society_id == rig.sid, Job.dedupe == f"proposal:{p.id}").all()
    assert j.payload["proposal_id"] == str(p.id) and len(inbox(pgdb, t)) >= 1


# ═════════════════════════════ 11. concurrency (PostgreSQL only) ═════════════════════════════

def test_pg_concurrent_workers_cannot_claim_or_deliver_the_same_job_twice(pg, pgdb):
    rig = new_rig(pgdb)
    t = officer(pgdb, rig)
    only_enqueue(pgdb, rig)
    (j,) = jobs(pgdb, rig)
    out, barrier = [], threading.Barrier(4)

    def racer(i):
        with Session(pg) as s:
            barrier.wait()
            out.append(outbox.deliver_due(s, f"w{i}"))

    ts = [threading.Thread(target=racer, args=(i,)) for i in range(4)]
    [x.start() for x in ts]
    [x.join() for x in ts]
    assert sorted(out) == [0, 0, 0, 1]
    pgdb.expire_all()
    assert len(inbox(pgdb, t)) == 1 and pgdb.get(Job, j.id).status == "sent"


def test_pg_two_workers_in_the_middle_of_the_same_delivery_still_write_one_notification(pg, pgdb):
    """Even if a lease expired while a slow worker was still going, the recipient's row lock serialises the two."""
    rig = new_rig(pgdb)
    t = officer(pgdb, rig)
    only_enqueue(pgdb, rig)
    (j,) = jobs(pgdb, rig)
    pgdb.add(Delivery(job_id=j.id, society_id=rig.sid, user_id=t.id, route="treasurer"))
    j.status, j.locked_by, j.locked_until = "processing", "w1", datetime.utcnow() + timedelta(seconds=60)
    j.kind, j.title, j.body, j.dedupe = "message", "Test alert", "Body", f"x:{uuid.uuid4().hex[:8]}"
    pgdb.commit()
    did = deliveries(pgdb, j)[0].id
    out, barrier = [], threading.Barrier(4)

    def racer():
        with Session(pg) as s:
            job = s.get(Job, j.id)
            barrier.wait()
            out.append(outbox._deliver_one(s, job, did))

    ts = [threading.Thread(target=racer) for _ in range(4)]
    [x.start() for x in ts]
    [x.join() for x in ts]
    assert sorted(out) == [0, 0, 0, 1]
    assert len(inbox(pgdb, t)) == 1
