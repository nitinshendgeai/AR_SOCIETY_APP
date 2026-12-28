"""An advance paid before the bill shows on it: taken off the payable amount, with the receipt it came from."""
import re
from decimal import Decimal
from uuid import UUID

import pytest

from app.modules.billing.models.billing import MaintenanceBill, MaintenanceSettings
from app.modules.billing.services.advance_on_bill import advance_on_bill
from app.modules.billing.services.billing_service import BillingService
from tests.billing.test_advance_import import _post, _row
from tests.billing.test_maintenance_billing import _charge, _cycle, _rig

B = "/api/v1/billing"


def _pages(pdf: bytes) -> int:
    return len(re.findall(rb"/Type /Page\b(?!s)", pdf))


def _setup(client, db, tag, advance="6000"):
    society, flat1, flat2, manager, *_ = _rig(db, tag)
    h = manager["headers"]
    _post(client, h, [_row(2, "101", advance)], society=society)
    _charge(client, h, society.id, amount="2500.00")
    cycle_id = _cycle(client, h, society.id).json()["id"]
    assert client.post(f"{B}/cycles/{cycle_id}/generate-bills", headers=h).status_code == 200
    db.expire_all()
    bill = db.query(MaintenanceBill).filter_by(flat_id=flat1.id, cycle_id=UUID(cycle_id)).one()
    other = db.query(MaintenanceBill).filter_by(flat_id=flat2.id, cycle_id=UUID(cycle_id)).one()
    return society, h, cycle_id, bill, other


def _summary(client, h, bill_id):
    s = client.get(f"{B}/bills/{bill_id}", headers=h).json()["summary"]
    return {r["label"]: Decimal(r["amount"]) for r in s["rows"]}, Decimal(s["payable"])


def test_the_advance_shows_before_and_after_the_bill_is_issued(client, db):
    _s, h, cycle_id, bill, other = _setup(client, db, "ab1")
    before = advance_on_bill(db, bill)
    assert before.projected and before.amount == Decimal("2500.00")
    assert before.rows[0].balance == Decimal("3500.00")

    assert client.post(f"{B}/cycles/{cycle_id}/issue-all", headers=h).status_code == 200
    db.expire_all()
    after = advance_on_bill(db, db.get(MaintenanceBill, bill.id))
    assert not after.projected and after.amount == Decimal("2500.00")
    assert (after.rows[0].received, after.rows[0].balance) == (Decimal("6000.00"), Decimal("3500.00"))
    rows, payable = _summary(client, h, bill.id)
    assert rows["Arrears/Advances"] == Decimal("-2500") and payable == 0
    # a flat with no advance is billed as before
    rows, payable = _summary(client, h, other.id)
    assert rows["Arrears/Advances"] == 0 and payable == Decimal("2500")


def test_an_advance_smaller_than_the_bill_leaves_the_rest_payable(client, db):
    _s, h, cycle_id, bill, _o = _setup(client, db, "ab2", advance="1000")
    assert client.post(f"{B}/cycles/{cycle_id}/issue-all", headers=h).status_code == 200
    rows, payable = _summary(client, h, bill.id)
    assert rows["Arrears/Advances"] == Decimal("-1000") and payable == Decimal("1500")


@pytest.mark.parametrize("layout", [None, "classic", "boxed", "boxed_plain", "adda"])
def test_every_layout_prints_the_adjustment(client, db, layout):
    tag = f"ab3{layout or 'std'}".replace("_", "")
    society, h, cycle_id, bill, _o = _setup(client, db, tag)
    assert client.post(f"{B}/cycles/{cycle_id}/issue-all", headers=h).status_code == 200
    service = BillingService(db)
    settings = service.get_maintenance_settings(society.id)
    if settings is None:
        settings = MaintenanceSettings(society_id=society.id)
        db.add(settings)
    settings.bill_layout = layout
    db.commit()
    from app.modules.billing.services.bill_pdf import generate_maintenance_bill_pdf
    bill = db.get(MaintenanceBill, bill.id)
    pdf = generate_maintenance_bill_pdf(bill, settings, compress=False, **service._bill_print_context(bill))
    assert b"Advance adjusted in this bill" in pdf and b"-2,500.00" in pdf
    # on the bill itself, not a second page, with the bill cycle's name and the bill's amount
    assert _pages(pdf) == 1 and b"Bill Cycle" in pdf and b"Bill Amount" in pdf
    assert b"Powered by DuxOS Society" in pdf and b"society.duxos.in" in pdf


def test_a_long_adjustment_still_fits_one_page(client, db):
    society, h, cycle_id, bill, _o = _setup(client, db, "ab5", advance="100000")
    assert client.post(f"{B}/cycles/{cycle_id}/issue-all", headers=h).status_code == 200
    for i in range(12):
        nxt = _cycle(client, h, society.id, name=f"Cycle {i}").json()["id"]
        assert client.post(f"{B}/cycles/{nxt}/generate-bills", headers=h).status_code == 200
        assert client.post(f"{B}/cycles/{nxt}/issue-all", headers=h).status_code == 200
    db.expire_all()
    last = db.query(MaintenanceBill).filter_by(flat_id=bill.flat_id, cycle_id=UUID(nxt)).one()
    service = BillingService(db)
    from app.modules.billing.services.bill_pdf import generate_maintenance_bill_pdf
    pdf = generate_maintenance_bill_pdf(last, service.get_maintenance_settings(society.id), compress=False,
                                        **service._bill_print_context(last))
    assert _pages(pdf) == 1 and b"Total: 13 bills" in pdf


def test_each_receipt_lists_the_bills_it_was_adjusted_in(client, db):
    society, h, cycle_id, bill, _o = _setup(client, db, "ab4")
    assert client.post(f"{B}/cycles/{cycle_id}/issue-all", headers=h).status_code == 200
    second = _cycle(client, h, society.id, name="Nov 2026").json()["id"]
    assert client.post(f"{B}/cycles/{second}/generate-bills", headers=h).status_code == 200
    db.expire_all()
    later = db.query(MaintenanceBill).filter_by(flat_id=bill.flat_id, cycle_id=UUID(second)).one()

    for issued in (False, True):
        if issued:
            assert client.post(f"{B}/cycles/{second}/issue-all", headers=h).status_code == 200
        receipt = client.get(f"{B}/bills/{later.id}", headers=h).json()["advance"]["receipts"][0]
        assert [(b["this_bill"], Decimal(b["amount"])) for b in receipt["bills"]] == [
            (False, Decimal("2500")), (True, Decimal("2500"))]
        assert Decimal(receipt["balance"]) == Decimal("1000")
    # the earlier bill does not show what was adjusted after it
    receipt = client.get(f"{B}/bills/{bill.id}", headers=h).json()["advance"]["receipts"][0]
    assert len(receipt["bills"]) == 1 and Decimal(receipt["balance"]) == Decimal("3500")


def test_a_long_running_advance_totals_its_earlier_bills():
    from datetime import date
    from io import BytesIO
    from reportlab.platypus import SimpleDocTemplate
    from app.modules.billing.services.advance_on_bill import Advance, AdvanceRow, BillUse
    from app.modules.billing.services.bill_pdf import advance_table
    uses = tuple(BillUse(f"INV-{i:02d}", "Jan 2026", Decimal("100.00"), i == 14) for i in range(1, 15))
    row = AdvanceRow("R1", date(2026, 1, 1), Decimal("2000.00"), Decimal("100.00"), Decimal("600.00"), uses)
    buf = BytesIO()
    SimpleDocTemplate(buf, pageCompression=0).build([advance_table(Advance(Decimal("100.00"), False, [row]), 500)])
    pdf = buf.getvalue()
    assert b"Earlier 2 bills" in pdf and b"Total: 14 bills" in pdf and b"INV-02" not in pdf
