"""Audit phase 1: maker–checker for agent-prepared corrections (AA-09) and the worker heartbeat (AA-02)."""
from datetime import datetime, timedelta

import pytest

from app.modules.accounts_agent import worker
from app.modules.accounts_agent.models.agent import AgentAuditLog, AgentFinding, AgentProposal, WorkerHeartbeat
from app.modules.accounts_agent.services import queries
from tests.accounts_agent.helpers import Rig

API = "/api/v1/accounts-agent"


@pytest.fixture
def rig(db):
    r = Rig(db, "ph1")
    r.auto_corrections(True)
    return r


def _prepared(rig, db):
    ven = rig.vendor()
    rig.payment(2, "security_charges", 25000, vendor=ven, reference="INV-1")
    second = rig.payment(2, "security_charges", 25000, vendor=ven, reference="INV-1")
    worker.run_once(db, "w", limit=500)
    f = db.query(AgentFinding).filter(AgentFinding.voucher_id == second.id, AgentFinding.rule_code == "R-DUP-02").one()
    return second, db.query(AgentProposal).filter(AgentProposal.finding_id == f.id).one()


def test_the_vouchers_own_approver_cannot_approve_the_agents_correction_of_it(client, rig, db):
    second, p = _prepared(rig, db)
    assert p.created_by is None and second.approved_by == rig.admin["user"].id
    r = client.post(f"{API}/proposals/{p.id}/approve", json={"confirm": True}, headers=rig.admin["headers"])
    assert r.status_code == 403 and "Maker" in r.json()["detail"]
    db.refresh(second), db.refresh(p)
    assert second.is_cancelled is False and p.status == "PENDING"
    assert db.query(AgentAuditLog).filter(AgentAuditLog.entity_id == str(p.id), AgentAuditLog.action == "proposal_self_approval_refused").count() == 1


def test_the_vouchers_own_maker_cannot_approve_it_either(client, rig, db):
    second, p = _prepared(rig, db)
    second.created_by = rig.admin["user"].id
    second.approved_by = None
    db.commit()
    r = client.post(f"{API}/proposals/{p.id}/approve", json={"confirm": True}, headers=rig.admin["headers"])
    assert r.status_code == 403


def test_an_independent_person_can_still_approve_it(client, rig, db):
    second, p = _prepared(rig, db)
    r = client.post(f"{API}/proposals/{p.id}/approve", json={"confirm": True}, headers=rig.chair["headers"])
    assert r.status_code == 200 and r.json()["status"] == "EXECUTED"
    db.refresh(second)
    assert second.is_cancelled is True


def test_worker_state_is_never_seen_then_healthy_then_stale(db):
    now = datetime.utcnow()
    assert queries.worker_health(db, now)["worker"] == "never_seen"
    worker.beat(db, "w1", now=now)
    assert queries.worker_health(db, now)["worker"] == "healthy"
    assert queries.worker_health(db, now + timedelta(minutes=6))["worker"] == "stale"
    worker.beat(db, "w1", now=now + timedelta(minutes=7))               # same worker: one row, refreshed
    assert db.query(WorkerHeartbeat).count() == 1
    assert queries.worker_health(db, now + timedelta(minutes=8))["worker"] == "healthy"


def test_the_dashboard_status_reports_the_worker_even_with_an_empty_outbox(client, rig, db):
    r = client.get(f"{API}/dashboard", headers=rig.admin["headers"])
    assert r.status_code == 200 and r.json()["status"]["worker"] == "never_seen"
    worker.beat(db, "w1")
    r = client.get(f"{API}/dashboard", headers=rig.admin["headers"])
    assert r.json()["status"]["worker"] == "healthy"
