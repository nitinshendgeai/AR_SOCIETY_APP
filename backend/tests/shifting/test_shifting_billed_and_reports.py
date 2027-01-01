"""Stage 3: charges already on maintenance bills, the safeguards against charging twice, and the registers."""
import csv
import io
from datetime import date
from decimal import Decimal

from openpyxl import load_workbook

from app.modules.billing.models.billing import BillStatus, MaintenanceBill
from app.modules.shifting.services.wording import reads_like_shifting
from tests.accounts.test_accounts import API as ACCOUNTS, _ledgers
from tests.shifting.helpers import API, act, approved, ask, billed, configure, login, pay, rig

BILLING = "/api/v1/billing"


def _set_up(client, db, code):
    r = rig(client, db, code)
    configure(client, r)
    return r


def _view(client, r, req, who="admin"):
    res = client.get(f"{API}/requests/{req['id']}/billed", headers=r[who]["headers"])
    assert res.status_code == 200, res.text
    return res.json()


def _do(client, r, req, action, who="admin", expect=200, **body):
    res = client.post(f"{API}/requests/{req['id']}/billed/{action}", headers=r[who]["headers"], json=body)
    assert res.status_code == expect, res.text
    return res.json()


def _register(client, r, who="admin", **params):
    res = client.get(f"{API}/register/{r['sid']}", headers=r[who]["headers"], params=params)
    assert res.status_code == 200, res.text
    return res


def _totals(reg):
    return {t["label"]: t["value"] for t in reg["totals"]}


def test_what_reads_like_a_shifting_charge():
    for text in ("In & Out Charges", "in and out", "Shifting fee", "IN/OUT", "Move-in charges", "Fine — Tenant shifting"):
        assert reads_like_shifting(text), text
    for text in ("Maintenance Charges", "Water Charges", "Sinking Fund", "Cheque Bounce Charges", "Parking outside"):
        assert not reads_like_shifting(text), text


def test_a_paid_bill_closes_the_request_without_a_receipt(client, db):
    r = _set_up(client, db, "b1")
    bill, line = billed(db, r, paid="5000")
    req = approved(client, r)
    seen = _view(client, r, req)
    assert [c["line_item_id"] for c in seen["candidates"]] == [str(line.id)]
    assert "Link it" in seen["blocks_collection"]
    pay(client, r, req, expect=409)
    _do(client, r, req, "close", expect=409)                             # nothing linked yet
    assert _do(client, r, req, "link", line_item_id=str(line.id))["linked"]["state"] == "paid"
    pay(client, r, req, expect=409)
    done = _do(client, r, req, "close")
    assert done["request"]["status"] == "collected_on_bill" and done["request"]["payments"] == []
    db.refresh(bill)
    assert bill.paid_amount == 5000 and bill.bill_status == BillStatus.PAID          # the bill is untouched
    reg = _register(client, r).json()
    assert reg["rows"][0]["status"] == "Collected on maintenance bill" and reg["rows"][0]["bill_no"] == bill.invoice_number
    assert _totals(reg)["Collected Rs."] == "0.00"                                  # not counted a second time


def test_an_unpaid_bill_stays_outstanding_and_blocks_collection_until_cancelled(client, db):
    r = _set_up(client, db, "b2")
    bill, line = billed(db, r)
    req = approved(client, r)
    _do(client, r, req, "link", line_item_id=str(line.id))
    _do(client, r, req, "close", expect=409, charge_paid=True, note="paid in cash")
    pay(client, r, req, expect=409)
    db.refresh(bill)
    assert bill.outstanding == 5000
    bill.bill_status = BillStatus.CANCELLED
    db.commit()
    assert _view(client, r, req)["blocks_collection"] is None
    pay(client, r, req)


def test_a_part_paid_bill_needs_accounts_to_say(client, db):
    r = _set_up(client, db, "b3")
    bill, line = billed(db, r, paid="2000")
    req = approved(client, r)
    _do(client, r, req, "link", line_item_id=str(line.id))
    _do(client, r, req, "close", expect=422)                             # never assumed
    _do(client, r, req, "close", expect=422, charge_paid=True)           # a note is required
    _do(client, r, req, "close", who="secretary", expect=403, charge_paid=True, note="x y z")   # Accounts only
    waiting = _do(client, r, req, "close", charge_paid=False, note="Part payment was for maintenance")
    assert waiting["request"]["status"] == "approved"
    pay(client, r, req, expect=409)
    done = _do(client, r, req, "close", charge_paid=True, note="Member's letter says it was for shifting")
    assert done["request"]["status"] == "collected_on_bill"


def test_a_dismissed_line_lets_collection_go_ahead_and_the_creator_cannot_settle(client, db):
    r = _set_up(client, db, "b4")
    _, line = billed(db, r, paid="5000")
    req = approved(client, r, who="secretary")
    _do(client, r, req, "dismiss", who="secretary", expect=403, line_item_id=str(line.id), reason="old one")
    _do(client, r, req, "link", who="secretary", expect=403, line_item_id=str(line.id))
    _do(client, r, req, "link", who="owner", expect=403, line_item_id=str(line.id))
    left = _do(client, r, req, "dismiss", line_item_id=str(line.id), reason="Last year's tenant")
    assert left["blocks_collection"] is None and left["candidates"] == []
    pay(client, r, req)
    # it is asked about again for the next movement
    assert _view(client, r, approved(client, r, kind="inward"))["candidates"]


def test_one_bill_line_settles_one_request_only(client, db):
    r = _set_up(client, db, "b5")
    _, line = billed(db, r, paid="5000")
    first = approved(client, r)
    second = approved(client, r, kind="inward")
    _do(client, r, first, "link", line_item_id=str(line.id))
    _do(client, r, second, "link", expect=409, line_item_id=str(line.id))
    assert _view(client, r, second)["candidates"] == []
    other = billed(db, r, flat="flat2")[1]
    _do(client, r, second, "link", expect=404, line_item_id=str(other.id))      # another flat's bill


def test_a_request_can_be_reopened_when_its_bill_is_no_longer_paid(client, db):
    r = _set_up(client, db, "b6")
    bill, line = billed(db, r, paid="5000")
    req = approved(client, r)
    _do(client, r, req, "link", line_item_id=str(line.id))
    _do(client, r, req, "close")
    _do(client, r, req, "reopen", expect=409, reason="Bounced")
    bill.paid_amount, bill.outstanding, bill.bill_status = 0, Decimal(5000), BillStatus.ISSUED
    db.commit()
    assert _register(client, r).json()["rows"][0]["status"] == "Closed on a bill no longer paid"
    assert _do(client, r, req, "reopen", reason="Cheque bounced")["request"]["status"] == "approved"


def test_billing_cannot_use_the_shifting_ledgers_and_is_warned_about_the_wording(client, db):
    r = _set_up(client, db, "b7")
    h = r["manager"]["headers"]
    ledger = _ledgers(client, h, r["sid"])["shifting_inward"]
    offered = client.get(f"{BILLING}/credit-ledgers/{r['sid']}", headers=h)
    if offered.status_code == 200:
        assert ledger["id"] not in [x["id"] for x in offered.json()]
    body = {"society_id": r["sid"], "flat_id": str(r["flat1"].id), "kind": "extra", "title": "Shifting charge",
            "amount": "5000", "effective_date": str(date.today()), "credit_ledger_id": ledger["id"]}
    res = client.post(f"{BILLING}/flat-charges", headers=h, json=body)
    assert res.status_code == 422 and "only shifting receipts" in res.text, res.text
    body["credit_ledger_id"] = _ledgers(client, h, r["sid"])["misc_income"]["id"]
    res = client.post(f"{BILLING}/flat-charges", headers=h, json=body)
    assert res.status_code == 201 and "shifting requests" in res.json()["warning"], res.text
    plain = client.post(f"{BILLING}/flat-charges", headers=h, json={**body, "title": "Damage to gate"})
    assert "warning" not in plain.json()
    # the waiting charge blocks collection until it is dealt with
    req = approved(client, r)
    waiting = _view(client, r, req)["waiting_charges"]
    assert [w["title"] for w in waiting] == ["Shifting charge"]
    pay(client, r, req, expect=409)
    _do(client, r, req, "dismiss", flat_charge_id=waiting[0]["flat_charge_id"], reason="Entered by mistake")
    pay(client, r, req)


def test_the_register_totals_agree_with_the_ledgers_and_filter(client, db):
    r = _set_up(client, db, "g1")
    pay(client, r, approved(client, r))
    pay(client, r, approved(client, r, kind="inward"))
    second = approved(client, r, flat="flat2", who="manager")
    pay(client, r, second)
    ask(client, r, flat="flat2", who="manager", kind="inward")
    reg = _register(client, r).json()
    assert len(reg["rows"]) == 4
    t = _totals(reg)
    assert (t["Inward receipts"], t["Inward Rs."], t["Outward receipts"], t["Outward Rs."], t["Collected Rs."]) == \
        ("1", "5000.00", "2", "10000.00", "15000.00")
    assert {c["ledger"]: (c["books"], c["difference"]) for c in reg["checks"]} == {
        "Inward Shifting Charges": ("5000.00", "0.00"), "Outward Shifting Charges": ("10000.00", "0.00")}
    flatwise = _register(client, r, view="flat").json()
    assert [(x["request_no"], x["amount"]) for x in flatwise["rows"] if x.get("is_total")] == [
        ("Collected: Tower A 101", "10000.00"), ("Collected: Tower A 102", "5000.00")]
    ledgerwise = _register(client, r, view="ledger").json()
    assert [x["amount"] for x in ledgerwise["rows"] if x.get("is_total")] == ["5000.00", "10000.00"]
    one = _register(client, r, flat_id=str(r["flat2"].id)).json()
    assert len(one["rows"]) == 2 and one["checks"] == []
    assert len(_register(client, r, shifting_type="inward").json()["rows"]) == 2
    assert len(_register(client, r, status="awaiting_approval").json()["rows"]) == 1
    assert len(_register(client, r, owner="other owner").json()["rows"]) == 2
    assert len(_register(client, r, receipt_number="00002").json()["rows"]) == 1
    assert _register(client, r, fy="2020-21").json()["rows"] == []


def test_a_cancelled_receipt_and_a_manual_entry_show_in_the_reconciliation(client, db):
    r = _set_up(client, db, "g2")
    p = pay(client, r, approved(client, r))["payments"][0]
    client.post(f"{API}/payments/{p['id']}/cancel", headers=r["admin"]["headers"], json={"reason": "Wrong flat"})
    h = r["manager"]["headers"]
    ledgers = _ledgers(client, h, r["sid"])
    res = client.post(f"{ACCOUNTS}/vouchers", headers=h, json={
        "society_id": r["sid"], "voucher_type": "receipt", "voucher_date": str(date.today()), "narration": "By hand",
        "entries": [{"account_id": ledgers["cash"]["id"], "debit": "700"},
                    {"account_id": ledgers["shifting_outward"]["id"], "credit": "700"}]})
    assert res.status_code == 201, res.text
    reg = _register(client, r).json()
    assert sorted(x["status"] for x in reg["rows"]) == ["Not collected", "Receipt cancelled"]
    check = next(c for c in reg["checks"] if c["ledger"].startswith("Outward"))
    assert (check["register"], check["books"], check["from_receipts"], check["other_entries"]) == \
        ("0.00", "700.00", "0.00", "700.00")


def test_pdf_excel_and_csv_and_who_may_see_them(client, db):
    r = _set_up(client, db, "g3")
    pay(client, r, approved(client, r), payment_mode="upi", transaction_ref="U1")
    assert _register(client, r, format="pdf").content.startswith(b"%PDF")
    rows = list(csv.reader(io.StringIO(_register(client, r, format="csv").text)))
    assert rows[0][:4] == ["Request No.", "Requested", "Shifting", "Society"] and rows[1][3] == "Shifting Society g3"
    sheet = load_workbook(io.BytesIO(_register(client, r, format="xlsx").content)).active
    assert 5000 in [c.value for row in sheet.iter_rows() for c in row]
    for who in ("owner", "family"):
        assert client.get(f"{API}/register/{r['sid']}", headers=r[who]["headers"]).status_code == 403
    other = _set_up(client, db, "g3b")
    assert client.get(f"{API}/register/{r['sid']}", headers=other["admin"]["headers"]).status_code == 403


def test_the_existing_receipts_register_includes_shifting_receipts(client, db):
    r = _set_up(client, db, "g4")
    p = pay(client, r, approved(client, r))["payments"][0]
    url = f"{ACCOUNTS}/registers/receipts/{r['sid']}"
    reg = client.get(url, headers=r["manager"]["headers"]).json()
    assert [(x["receipt_no"], x["amount"], x["purpose"]) for x in reg["rows"]] == [
        (p["receipt_number"], "5000.00", "Outward Shifting")]
    assert _totals(reg)["Of which shifting charges Rs."] == "5000.00"
    client.post(f"{API}/payments/{p['id']}/cancel", headers=r["admin"]["headers"], json={"reason": "Wrong"})
    assert client.get(url, headers=r["manager"]["headers"]).json()["rows"] == []


def test_billed_history_and_the_unpaid_warning(client, db):
    r = _set_up(client, db, "g5")
    billed(db, r, paid="5000")
    res = client.get(f"{API}/billed/{r['sid']}", headers=r["admin"]["headers"])
    assert res.status_code == 200 and res.json()["totals"][1]["value"] == "5000.00", res.text
    url = f"{API}/flats/{r['flat1'].id}/unpaid"
    assert client.get(url, headers=r["manager"]["headers"]).json()["count"] == 0
    ask(client, r, who="owner")
    got = client.get(url, headers=r["manager"]["headers"]).json()
    assert got["count"] == 1 and got["amount"] == "5000.00"
    assert client.get(url, headers=r["family"]["headers"]).json()["count"] == 0
