"""Tests 1–3, 6: migration posting, ordinary billing, automatic adjustment, nothing before approval."""
from datetime import date
from decimal import Decimal

from tests.developer_advance.helpers import API, Rig

D = Decimal


def test_migration_posts_opening_entries_per_flat(client, db):
    rig = Rig(client, db, "mig1")
    rig.approved_batch([rig.row("A-101", 30000), rig.row("A-102", 25000), rig.row("A-103", 15000)])
    [v] = rig.vouchers("developer_advance_opening")
    lines = [(k, d, c) for k, d, c in rig.lines(v)]
    assert lines.count(("developer_advance_recoverable", D("30000.00"), D("0.00"))) == 1
    assert ("resident_advance_liability", D("0.00"), D("30000.00")) in lines
    assert sum(d for _, d, _ in lines) == sum(c for _, _, c in lines) == D("70000.00")
    assert rig.balance("developer_advance_recoverable") == D("70000.00")
    assert rig.balance("resident_advance_liability") == D("-70000.00")        # credit
    assert rig.flat_balance("developer_advance_recoverable", "A-101") == D("30000.00")
    # no bank or cash line anywhere in the voucher
    assert all(k not in ("bank", "cash") for k, _, _ in lines)


def test_nothing_is_posted_before_approval(client, db):
    rig = Rig(client, db, "pend1")
    out = rig.import_rows([rig.row("A-101", 30000)])
    assert rig.vouchers("developer_advance_opening") == []
    assert rig.balance("developer_advance_recoverable") == 0
    # an unapproved batch cannot be posted
    r = client.post(f"{API}/batches/{out['batch']['id']}/post", json={}, headers=rig.th)
    assert r.status_code == 409
    rig.charge()
    rig.bill_month("Dec 2026", date(2026, 12, 1), date(2026, 12, 31))
    assert rig.bill("A-101").paid_amount == 0
    assert rig.vouchers("developer_advance_adjustment") == []


def test_billing_then_automatic_adjustment_settles_the_bill(client, db):
    rig = Rig(client, db, "adj1")
    rig.approved_batch([rig.row("A-101", 30000, end="2027-03")])
    rig.charge("5000.00")
    cid = rig.bill_month("Dec 2026", date(2026, 12, 1), date(2026, 12, 31))
    bill = rig.bill("A-101", cid)
    # ordinary posting: Dr Members' Dues 5,000 / Cr income
    [bv] = [v for v in rig.vouchers("maintenance_bill") if v.source_id == bill.id]
    assert bv.amount == D("5000.00")
    dues = [l for l in rig.lines(bv) if l[0] == "members_dues"]
    assert dues == [("members_dues", D("5000.00"), D("0.00"))]
    # the advance settles it
    assert bill.paid_amount == D("5000.00") and bill.outstanding == 0 and bill.bill_status.value == "paid"
    [av] = rig.vouchers("developer_advance_adjustment")
    assert rig.lines(av) == [("members_dues", D("0.00"), D("5000.00")), ("resident_advance_liability", D("5000.00"), D("0.00"))]
    # developer recoverable did NOT move; resident liability fell
    assert rig.flat_balance("developer_advance_recoverable", "A-101") == D("30000.00")
    assert rig.flat_balance("resident_advance_liability", "A-101") == D("-25000.00")
    # no receipt / bank movement
    assert rig.balance("bank") == 0 and rig.vouchers("payment_receipt") == []
    # the bill screen explains it
    d = client.get(f"/api/v1/billing/bills/{bill.id}", headers=rig.mh).json()["developer_advance"]
    assert d["settlement_status"] == "SETTLED" and d["developer_advance_adjusted"] == "5000.00"
    assert d["amount_paid_to_society"] == "0.00" and d["settlement_method"] == "DEVELOPER_ADVANCE_ADJUSTMENT"
    assert "No new payment was received by the society" in d["notice"]
    assert d["adjustments"][0]["original_payment_reference"] == "UTR-A-101-30000"
    # other flats are untouched
    assert rig.bill("A-102", cid).paid_amount == 0
