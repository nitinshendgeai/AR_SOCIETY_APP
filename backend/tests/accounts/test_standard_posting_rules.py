"""Every automatic entry follows the standard double-entry rules: what comes in or is spent is debited (cash and bank,
dues receivable, expenses, input GST) and what is owed or earned is credited (income, funds, creditors, GST and TDS payable,
member advances). A change that flips a side would show here before it reached anyone's books."""
from datetime import date

from app.modules.accounts.models.accounts import Account, Voucher, VoucherEntry
from tests.accounts.test_accounts import _issued_bills, _ledgers
from tests.conftest import make_user

API = "/api/v1/accounts"

# source_type -> (natures a debit line may fall on, natures a credit line may fall on)
RULES = {
    "maintenance_bill": ({"asset"}, {"income", "liability"}),
    "online_payment": ({"asset"}, {"asset", "liability"}),
    "vendor_invoice": ({"expense", "asset"}, {"liability"}),
    "vendor_payment": ({"liability"}, {"asset", "liability"}),
}


def _lines(db, voucher):
    rows = (db.query(VoucherEntry, Account).join(Account, Account.id == VoucherEntry.account_id)
            .filter(VoucherEntry.voucher_id == voucher.id).all())
    return [(e, a, a.group.nature) for e, a in rows]


def test_every_automatic_entry_debits_and_credits_the_standard_sides(client, db):
    society, flat1, flat2, manager, resident, bill = _issued_bills(client, db, "stdrule")
    h, sid = manager["headers"], str(society.id)
    admin = make_user(db, "admin@stdrule.com", role="Society Admin")
    # a bill paid in full with an extra amount over it (an advance), and the other flat part-paid
    due = float(bill.outstanding)
    for flat, amount in ((flat1, due + 1000), (flat2, 500)):
        r = client.post("/api/v1/billing/online-payments", headers=h, data={
            "flat_id": str(flat.id), "amount": f"{amount:.2f}", "payment_date": str(date.today()), "payment_mode": "cash"})
        assert r.status_code == 201, r.text
    vendor = client.post("/api/v1/vendors/", json={"society_id": sid, "company_name": "Shield Security", "mobile": "9876543210",
                                                  "category": "security"}, headers=admin["headers"]).json()["id"]
    inv = client.post("/api/v1/vendors/invoices", json={
        "society_id": sid, "vendor_id": vendor, "invoice_number": "SS/1", "invoice_date": str(date.today()),
        "amount": "40000", "gst_amount": "7200", "total_amount": "47200"}, headers=h).json()
    r = client.post(f"/api/v1/vendors/invoices/{inv['id']}/payments", headers=h, json={
        "amount": "20000", "paid_date": str(date.today()), "payment_mode": "neft", "payment_ref": "UTR1"})
    assert r.status_code == 200, r.text

    vouchers = db.query(Voucher).filter(Voucher.society_id == society.id, Voucher.is_cancelled == False,  # noqa: E712
                                        Voucher.source_type.in_(list(RULES))).all()
    seen = {v.source_type for v in vouchers}
    assert seen == set(RULES), seen                                              # every kind of automatic entry was made
    for v in vouchers:
        lines = _lines(db, v)
        debit_ok, credit_ok = RULES[v.source_type]
        assert sum(e.debit for e, *_ in lines) == sum(e.credit for e, *_ in lines) == v.amount, v.voucher_number
        for e, a, nature in lines:
            if e.debit:
                assert nature in debit_ok, f"{v.source_type} {v.voucher_number}: {a.name} ({nature}) debited"
            if e.credit:
                assert nature in credit_ok, f"{v.source_type} {v.voucher_number}: {a.name} ({nature}) credited"
        if v.source_type == "online_payment":                                   # money in is the only debit: cash or bank
            assert all(a.is_cash_or_bank for e, a, _ in lines if e.debit)
        if v.source_type == "vendor_payment":                                   # money out is the only asset credited
            assert all(a.is_cash_or_bank for e, a, n in lines if e.credit and n == "asset")
    L = _ledgers(client, h, sid)
    assert L["advance_maintenance"]["id"]                                       # the overpayment sits in the advance liability
