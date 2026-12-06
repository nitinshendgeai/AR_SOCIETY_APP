"""Tests 4, 5, 8–11: partial adjustment, eligibility by period, oldest first, idempotency, concurrency, cancellation."""
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy.exc import IntegrityError

from app.models.resident import Resident
from app.modules.developer_advance.models.developer_advance import DeveloperAdvanceAdjustment, DeveloperAdvanceRecord
from app.modules.developer_advance.services.adjustment import AdjustmentEngine
from tests.developer_advance.helpers import API, BILLING, Rig

D = Decimal
DEC = (date(2026, 12, 1), date(2026, 12, 31))


def _advance(rig, flat_key):
    rig.db.expire_all()
    return rig.db.query(DeveloperAdvanceRecord).filter_by(flat_id=rig.flats[flat_key].id).order_by(
        DeveloperAdvanceRecord.original_payment_date).all()


def test_partial_adjustment_leaves_the_rest_to_be_paid(client, db):
    rig = Rig(client, db, "part1")
    rig.approved_batch([rig.row("A-101", 3000)])
    rig.charge("5000.00")
    cid = rig.bill_month("Dec 2026", *DEC)
    bill = rig.bill("A-101", cid)
    assert (bill.paid_amount, bill.outstanding) == (D("3000.00"), D("2000.00"))
    assert bill.bill_status.value == "partially_paid"
    [adv] = _advance(rig, "A-101")
    assert adv.remaining_amount == 0 and adv.status == "FULLY_ADJUSTED"
    d = client.get(f"{BILLING}/bills/{bill.id}", headers=rig.mh).json()["developer_advance"]
    assert d["settlement_status"] == "PARTIALLY_SETTLED" and d["outstanding"] == "2000.00"
    # the rest goes through the normal payment process, as a normal receipt
    r = client.post(f"{BILLING}/payments", json={"bill_id": str(bill.id), "amount": "2000.00", "payment_date": "2026-12-05",
                                                  "payment_mode": "cash"}, headers=rig.mh)
    assert r.status_code == 201, r.text
    d = client.get(f"{BILLING}/bills/{bill.id}", headers=rig.mh).json()["developer_advance"]
    assert d["settlement_status"] == "SETTLED" and d["amount_paid_to_society"] == "2000.00"
    assert d["settlement_method"] == "DEVELOPER_ADVANCE_ADJUSTMENT + PAYMENT"


def test_advance_outside_its_period_is_not_used(client, db):
    rig = Rig(client, db, "per1")
    rig.approved_batch([rig.row("A-101", 20000, start="2026-10", end="2026-11")])
    rig.charge("5000.00")
    cid = rig.bill_month("Dec 2026", *DEC)
    bill = rig.bill("A-101", cid)
    assert bill.paid_amount == 0 and bill.outstanding == D("5000.00")
    assert rig.vouchers("developer_advance_adjustment") == []
    # a bill that starts before the advance period does not qualify either
    rig2 = Rig(client, db, "per2")
    rig2.approved_batch([rig2.row("A-101", 20000, start="2026-12", end="2027-03")])
    rig2.charge()
    cid2 = rig2.bill_month("Nov 2026", date(2026, 11, 1), date(2026, 11, 30))
    assert rig2.bill("A-101", cid2).paid_amount == 0


def test_oldest_eligible_advance_is_consumed_first(client, db):
    rig = Rig(client, db, "old1")
    rig.approved_batch([
        rig.row("A-101", 4000, ref="NEW", paid="2026-02-05"),
        rig.row("A-101", 3000, ref="OLD", paid="2026-01-05"),
        rig.row("A-101", 9000, ref="OTHER-PERIOD", paid="2026-01-01", start="2027-01", end="2027-03")])
    rig.charge("5000.00")
    cid = rig.bill_month("Dec 2026", *DEC)
    bill = rig.bill("A-101", cid)
    assert bill.paid_amount == D("5000.00")
    by_ref = {a.payment_reference: a for a in _advance(rig, "A-101")}
    assert by_ref["OLD"].remaining_amount == 0 and by_ref["OLD"].status == "FULLY_ADJUSTED"
    assert by_ref["NEW"].remaining_amount == D("2000.00") and by_ref["NEW"].status == "PARTIALLY_ADJUSTED"
    assert by_ref["OTHER-PERIOD"].remaining_amount == D("9000.00")
    rows = client.get(f"{API}/society/{rig.sid}/adjustments", headers=rig.mh).json()["rows"]
    assert [(r["advance_reference"], r["adjusted_amount"]) for r in rows] == [("OLD", "3000.00"), ("NEW", "2000.00")]


def test_running_the_adjustment_twice_posts_once(client, db):
    rig = Rig(client, db, "dup1")
    rig.approved_batch([rig.row("A-101", 3000, start="2026-12", end="2027-03")])
    rig.charge("5000.00")
    cid = rig.bill_month("Dec 2026", *DEC)
    bill = rig.bill("A-101", cid)
    assert len(rig.vouchers("developer_advance_adjustment")) == 1
    for _ in range(2):
        r = client.post(f"{API}/bills/{bill.id}/adjust", headers=rig.mh)
        assert r.status_code == 200 and r.json()["adjustments"] == 0
    assert client.post(f"{API}/society/{rig.sid}/adjust-open-bills", headers=rig.th).json()["adjustments"] == 0
    assert len(rig.vouchers("developer_advance_adjustment")) == 1
    assert rig.bill("A-101", cid).paid_amount == D("3000.00")


def test_an_advance_cannot_be_spent_twice_even_by_a_stale_reader(client, db):
    """Two requests that both read the advance as holding ₹3,000: the second spend is refused by the guarded update, and
    the database's own constraints reject a duplicate adjustment."""
    rig = Rig(client, db, "conc1")
    rig.approved_batch([rig.row("A-101", 3000, start="2026-12", end="2027-03")])
    rig.charge("5000.00")
    rig.bill_month("Dec 2026", *DEC, issue=False)
    [adv] = _advance(rig, "A-101")
    stale_remaining = adv.remaining_amount
    cid_bill = rig.bill("A-101")
    # request 1 wins: it issues the bill and spends the advance
    client.post(f"{BILLING}/bills/{cid_bill.id}/issue", headers=rig.mh)
    rig.db.expire_all()
    # request 2 still believes the advance holds the old amount and tries to spend it on another bill of the flat
    other = rig.bill_month("Jan 2027", date(2027, 1, 1), date(2027, 1, 31), issue=False)
    jan = rig.bill("A-101", other)
    client.post(f"{BILLING}/bills/{jan.id}/issue", headers=rig.mh)
    rig.db.expire_all()
    [adv] = _advance(rig, "A-101")
    assert stale_remaining == D("3000.00") and adv.remaining_amount == 0
    engine = AdjustmentEngine(db)
    assert engine._adjust(rig.bill("A-101", other), adv, D("3000.00"), rig.manager["user"], None) is None
    total = sum(a.amount for a in db.query(DeveloperAdvanceAdjustment).filter_by(advance_id=adv.id, reversed_at=None))
    assert total == D("3000.00")
    # the database refuses a second live adjustment of the same pair, and any overspend
    live = db.query(DeveloperAdvanceAdjustment).filter_by(advance_id=adv.id, reversed_at=None).first()
    dup = DeveloperAdvanceAdjustment(
        society_id=live.society_id, advance_id=live.advance_id, bill_id=live.bill_id, flat_id=live.flat_id,
        developer_id=live.developer_id, amount=D("1.00"), adjusted_on=live.adjusted_on, outstanding_before=D("1"),
        outstanding_after=D("0"), idempotency_key="another-key")
    with pytest.raises(IntegrityError):
        with db.begin_nested():
            db.add(dup)
            db.flush()
    with pytest.raises(IntegrityError):
        with db.begin_nested():
            db.query(DeveloperAdvanceRecord).filter_by(id=adv.id).update({DeveloperAdvanceRecord.remaining_amount: D("-1")})
            db.flush()


def test_cancelling_a_bill_reverses_its_advance_adjustment(client, db):
    rig = Rig(client, db, "can1")
    rig.approved_batch([rig.row("A-101", 30000, end="2027-03")])
    rig.charge("5000.00")
    cid = rig.bill_month("Dec 2026", *DEC)
    bill = rig.bill("A-101", cid)
    assert bill.bill_status.value == "paid"
    assert rig.flat_balance("resident_advance_liability", "A-101") == D("-25000.00")
    r = client.post(f"{BILLING}/bills/{bill.id}/cancel", json={"reason": "wrong flat"}, headers=rig.mh)
    assert r.status_code == 200, r.text
    bill = rig.bill("A-101", cid)
    assert bill.bill_status.value == "cancelled"
    [adv] = _advance(rig, "A-101")
    assert adv.remaining_amount == D("30000.00") and adv.status == "POSTED"
    [adj] = db.query(DeveloperAdvanceAdjustment).all()
    assert adj.reversed_at is not None and adj.reversal_voucher_id is not None
    # the adjustment voucher stands (never edited) and is answered by a mirror voucher: liability is whole again
    assert rig.flat_balance("resident_advance_liability", "A-101") == D("-30000.00")
    assert rig.flat_balance("developer_advance_recoverable", "A-101") == D("30000.00")
    assert rig.flat_balance("members_dues", "A-101") == 0
    rev = [v for v in rig.vouchers("developer_advance_reversal")]
    assert len(rev) == 1 and rev[0].reversal_of_id == adj.voucher_id
    assert client.get(f"{API}/society/{rig.sid}/reconciliation", headers=rig.mh).json()["ok"] is True


def test_reversing_an_adjustment_puts_the_bill_back_to_unpaid(client, db):
    rig = Rig(client, db, "rev1")
    rig.approved_batch([rig.row("A-101", 30000, end="2027-03")])
    rig.charge("5000.00")
    cid = rig.bill_month("Dec 2026", *DEC)
    [adj] = db.query(DeveloperAdvanceAdjustment).all()
    r = client.post(f"{API}/adjustments/{adj.id}/reverse", json={"reason": "applied to the wrong advance"}, headers=rig.mh)
    assert r.status_code == 403          # reversing is a committee / admin permission
    r = client.post(f"{API}/adjustments/{adj.id}/reverse", json={"reason": "applied to the wrong advance"}, headers=rig.th)
    assert r.status_code == 200, r.text
    bill = rig.bill("A-101", cid)
    assert bill.paid_amount == 0 and bill.outstanding == D("5000.00") and bill.bill_status.value in ("issued", "overdue")
    # reversing is not an automatic re-adjustment; running it explicitly adjusts again, with a new key
    assert client.post(f"{API}/bills/{bill.id}/adjust", headers=rig.mh).json()["adjustments"] == 1
    assert db.query(DeveloperAdvanceAdjustment).count() == 2


def test_resident_who_left_holds_the_advance_until_a_person_confirms(client, db):
    rig = Rig(client, db, "own1")
    rig.approved_batch([rig.row("A-101", 30000, end="2027-03")])
    old = db.query(Resident).filter_by(flat_id=rig.flats["A-101"].id).one()
    old.is_active = False
    new = Resident(full_name="New Owner", flat_id=rig.flats["A-101"].id, is_primary=True)
    db.add(new); db.commit()
    rig.charge("5000.00")
    cid = rig.bill_month("Dec 2026", *DEC)
    assert rig.bill("A-101", cid).paid_amount == 0                      # held, not spent
    [adv] = _advance(rig, "A-101")
    assert adv.needs_owner_review is True
    r = client.post(f"{API}/records/{adv.id}/reassign-resident", json={"resident_id": str(new.id), "reason": "Flat sold, transfer 12/2026"}, headers=rig.th)
    assert r.status_code == 200, r.text
    assert client.post(f"{API}/society/{rig.sid}/adjust-open-bills", headers=rig.th).json()["adjustments"] == 1
    assert rig.bill("A-101", cid).paid_amount == D("5000.00")
    # the flat, not the person, is the sub-ledger: the books never needed to change
    assert rig.flat_balance("resident_advance_liability", "A-101") == D("-25000.00")


def test_activating_a_posted_batch_settles_bills_already_open(client, db):
    rig = Rig(client, db, "act1")
    rig.charge("5000.00")
    cid = rig.bill_month("Dec 2026", *DEC)            # bills exist and are unpaid before the migration is posted
    rig.approved_batch([rig.row("A-101", 5000, start="2026-12", end="2026-12")], post=False)
    bid = db.query(__import__("app.modules.developer_advance.models.developer_advance", fromlist=["x"]).DeveloperAdvanceBatch).one().id
    r = client.post(f"{API}/batches/{bid}/post", json={"activate": True}, headers=rig.th)
    assert r.status_code == 200 and r.json()["activation"]["adjustments"] == 1
    assert rig.bill("A-101", cid).bill_status.value == "paid"
    [adj_v] = rig.vouchers("developer_advance_adjustment")
    [open_v] = rig.vouchers("developer_advance_opening")
    assert adj_v.voucher_date >= open_v.voucher_date
