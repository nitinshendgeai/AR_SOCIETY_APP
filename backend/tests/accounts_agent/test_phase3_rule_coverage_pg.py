"""Phase 3 rule changes on a real PostgreSQL: the P1-04/05/06 behaviour, the worker's SKIP LOCKED path, stale-voucher
protection with real row locks, and balance preservation. Skipped unless AGENT_TEST_PG_URL points at a THROWAWAY database."""
import uuid

import pytest
from fastapi import HTTPException

from app.modules.accounts_agent import worker
from app.modules.accounts_agent.models.agent import AgentFinding, AgentProposal
from app.modules.accounts_agent.services import proposals
from tests.accounts_agent.helpers import Rig
from tests.accounts_agent.test_phase2_reliability import duplicate_with_proposal
from tests.accounts_agent.test_phase2_reliability_pg import PG, db, pg  # noqa: F401  (fixtures)
from tests.accounts_agent.test_phase3_rule_coverage import (
    advance_receipt, bank_payment, creditor_line_payment, fired, line_on, snapshot,
)
from tests.accounts_agent.legal_helpers import LRig

pytestmark = pytest.mark.skipif(not PG, reason="AGENT_TEST_PG_URL not set")


def test_pg_advance_receipt_is_clean_and_a_flat_on_expenses_is_not(db):
    r = LRig(db, "p3pg1")
    v = advance_receipt(r, r.flat_rows[0])
    assert "R-SUB-02" not in fired(r, v)
    line_on(v, r.chart["bank"]).flat_id = r.flat_rows[0].id
    assert "R-SUB-02" in fired(r, v)


def test_pg_creditors_without_vendor_and_invented_source_through_the_worker(db):
    r = LRig(db, "p3pg2")
    creditor_line_payment(r)
    v = bank_payment(r)
    v.source_type, v.source_id = "developer_recovery", uuid.uuid4()
    db.commit()
    before = snapshot(db, r.sid)
    worker.drain(db, "w")
    db.commit()
    assert snapshot(db, r.sid) == before
    rules = {f.rule_code for f in db.query(AgentFinding).filter(AgentFinding.society_id == r.sid)}
    assert {"R-SUB-05", "R-SRC-02"} <= rules and "R-SUB-02" not in rules


def test_pg_findings_stay_inside_their_society(db):
    a, b = LRig(db, "p3pg3a"), LRig(db, "p3pg3b")
    creditor_line_payment(a)
    worker.drain(db, "w")
    assert db.query(AgentFinding).filter(AgentFinding.society_id == b.sid, AgentFinding.rule_code == "R-SUB-05").count() == 0
    assert db.query(AgentFinding).filter(AgentFinding.society_id == a.sid, AgentFinding.rule_code == "R-SUB-05").count() == 1


def test_pg_maker_checker_and_stale_protection_still_hold(db):
    r = Rig(db, "p3pg4")
    a, b, f, p = duplicate_with_proposal(r, db)
    before = snapshot(db, r.sid)
    with pytest.raises(HTTPException) as e:
        proposals.approve_proposal(db, r.sid, p.id, r.admin["user"], None)
    assert e.value.status_code == 403
    b.narration = "changed"
    db.commit()
    with pytest.raises(HTTPException) as e:
        proposals.approve_proposal(db, r.sid, p.id, r.chair["user"], None)
    assert e.value.status_code == 409 and db.get(AgentProposal, p.id).status == "STALE"
    assert [x for x in snapshot(db, r.sid) if x[-1]] == []
    assert len(snapshot(db, r.sid)) == len(before)
