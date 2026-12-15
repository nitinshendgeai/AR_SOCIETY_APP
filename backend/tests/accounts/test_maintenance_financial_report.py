"""The Maintenance & Financial Report workbook: collection by wing, other receipts, expenses by payee and month."""
import io
from datetime import date
from decimal import Decimal

from openpyxl import load_workbook

from app.modules.accounts.models.accounts import Account, Voucher, VoucherEntry
from app.modules.transfers.models.transfers import TransferApplication
from tests.billing.test_advance_import import _post, _row
from tests.billing.test_maintenance_billing import _rig

TODAY = date.today()


def _voucher(db, society, vtype, lines, when=TODAY, number="X1"):
    v = Voucher(society_id=society.id, voucher_type=vtype, voucher_number=number, voucher_date=when,
                fiscal_year="2026-27", amount=sum(d for _, d, _ in lines), approval_status="approved")
    db.add(v)
    db.flush()
    for i, (key, debit, credit) in enumerate(lines):
        acct = db.query(Account).filter_by(society_id=society.id, system_key=key).one()
        db.add(VoucherEntry(voucher_id=v.id, account_id=acct.id, line_no=i, debit=debit, credit=credit))
    db.commit()


def test_workbook_collects_maintenance_transfer_fees_and_expenses(client, db):
    society, flat1, flat2, manager, resident, _o = _rig(db, "mfr1")
    h = manager["headers"]
    assert _post(client, h, [_row(2, "101", "15000"), _row(3, "102", "5000")], society=society).status_code == 200
    db.add(TransferApplication(
        society_id=society.id, flat_id=flat1.id, application_number="T1", transfer_type="sale", status="completed",
        transferor_name="A", transferee_name="B", applied_on=TODAY, fees_paid_on=TODAY,
        transfer_fee_amount=Decimal("25000"), premium_amount=0, entrance_fee_amount=0, share_fee_amount=Decimal("500")))
    db.commit()
    # ₹4,000 paid to the security agency from the bank (a payment voucher) and ₹1,000 given to petty cash (contra)
    _voucher(db, society, "payment", [("security_charges", Decimal("4000"), 0), ("bank", 0, Decimal("4000"))], number="P1")
    _voucher(db, society, "contra", [("petty_cash", Decimal("1000"), 0), ("bank", 0, Decimal("1000"))], number="C1")

    r = client.get(f"/api/v1/accounts/maintenance-financial-report/{society.id}", headers=h)
    assert r.status_code == 200, r.text
    wb = load_workbook(io.BytesIO(r.content))
    assert wb.sheetnames == ["Executive Summary", "Expense Details", "Maintenance Details", "Other Receipts"]

    s = {row[0].value: row[1].value for row in wb["Executive Summary"].iter_rows(min_row=4) if row[0].value}
    assert s["Total flats as per Records"] == 2 and s["Maintenance paid flats (as per Records)"] == 2
    assert s["Balance flats (as per Records)"] == 0
    assert s["Maintenance received – Wing Tower A"] == 20000.0
    assert s["Transfer fees received"] == 25000.0          # the share fee is share capital, not income

    d = [[c.value for c in row] for row in wb["Maintenance Details"].iter_rows(min_row=2)]
    assert d[0][:2] == ["Tower A", "101"] and d[0][2] == "Asha Rao" and d[0][3] == 15000.0
    assert d[1][3] == 5000.0

    e = {row[0].value: [c.value for c in row[1:]] for row in wb["Expense Details"].iter_rows(min_row=2) if row[0].value}
    month_sum = lambda name: sum(v for v in e[name][:-1])    # the last column is the Total formula
    assert month_sum("Security Charges") == 4000.0 and month_sum("Petty Cash") == 1000.0
    assert e["Security Charges"][-1].startswith("=SUM(")


def test_manager_only_and_dates_checked(client, db):
    society, *_x, manager, resident, _o = _rig(db, "mfr2")
    url = f"/api/v1/accounts/maintenance-financial-report/{society.id}"
    assert client.get(url, headers=resident["headers"]).status_code == 403
    r = client.get(url, params={"date_from": "2026-12-01", "date_to": "2026-01-01"}, headers=manager["headers"])
    assert r.status_code == 422
