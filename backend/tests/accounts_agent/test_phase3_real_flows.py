"""Phase 3: the agent against vouchers the app REALLY posts (billing advance flow), not hand-built ones: no false
positives (P1-04), source documents found (P1-05), and the booked amounts left exactly as they were."""
from decimal import Decimal
from uuid import UUID, uuid4

from app.modules.accounts.models.accounts import Voucher
from app.modules.accounts_agent.services import engine
from tests.accounts.test_member_advances import _pay
from tests.billing.test_defaulters import _two_cycles
from tests.billing.test_maintenance_billing import _cycle

CHECKED = {"R-SUB-01", "R-SUB-02", "R-SUB-03", "R-SUB-04", "R-SUB-05", "R-SRC-01", "R-SRC-02", "R-SRC-03", "R-BAL-01",
           "R-BAL-02", "R-ACC-01", "R-FY-01", "R-VND-01", "R-VND-03"}


def _flow(client, db):
    society, flat, _f2, manager, _res = _two_cycles(client, db, "p3flow")
    h = manager["headers"]
    payment = _pay(client, h, flat, "6000.00")
    cycle_id = _cycle(client, h, society.id, name="P3 advance cycle").json()["id"]
    assert client.post(f"/api/v1/billing/cycles/{cycle_id}/generate-bills", headers=h).status_code == 200
    assert client.post(f"/api/v1/billing/cycles/{cycle_id}/issue-all", headers=h).status_code == 200
    return society, payment


def _hit(db, v):
    db.flush()
    return sorted({d.rule_code for d in engine.analyse(db, v, "voucher.created")} & CHECKED)


def test_real_advance_receipt_and_setoff_raise_no_structural_finding(client, db):
    society, payment = _flow(client, db)
    receipt = db.query(Voucher).filter_by(society_id=society.id, source_type="online_payment", source_id=UUID(payment["id"])).one()
    setoff = db.query(Voucher).filter_by(society_id=society.id, source_type="advance_allocation").one()
    assert _hit(db, receipt) == [] and _hit(db, setoff) == []


def test_every_real_voucher_of_the_flow_is_clean_and_balanced(client, db):
    society, _ = _flow(client, db)
    vouchers = db.query(Voucher).filter_by(society_id=society.id).all()
    assert len(vouchers) >= 3
    for v in vouchers:
        assert _hit(db, v) == [], v.source_type
        assert sum((e.debit for e in v.entries), Decimal("0")) == sum((e.credit for e in v.entries), Decimal("0"))


def test_the_setoff_source_is_found_and_a_lookalike_is_not(client, db):
    society, _ = _flow(client, db)
    setoff = db.query(Voucher).filter_by(society_id=society.id, source_type="advance_allocation").one()
    assert "R-SRC-02" not in _hit(db, setoff)
    setoff.source_id = uuid4()
    assert "R-SRC-02" in _hit(db, setoff)
    db.rollback()


def test_a_flat_moved_to_an_expense_ledger_on_a_real_receipt_is_still_caught(client, db):
    society, payment = _flow(client, db)
    receipt = db.query(Voucher).filter_by(society_id=society.id, source_type="online_payment", source_id=UUID(payment["id"])).one()
    bank_line = next(e for e in receipt.entries if e.debit)
    bank_line.flat_id = next(e.flat_id for e in receipt.entries if e.flat_id)
    assert "R-SUB-02" in _hit(db, receipt)
    db.rollback()
