"""The reports the bank is tallied with: the BRS statement, uncleared items with their age, the bank's own entries not in
the books, and the monthly bank tally -- as JSON (the shared register shape), PDF and Excel."""
import io

from openpyxl import load_workbook

from tests.accounts.test_bank_reconciliation_books import API, _books, _cheque, _deposit, _import


def _report(client, h, sid, kind, **params):
    r = client.get(f"{API}/bank-reconciliation/{sid}/report/{kind}", params=params, headers=h)
    assert r.status_code == 200, r.text
    return r


def _setup(client, db, tag):
    society, _f, admin, _m, L = _books(client, db, tag)            # opening 1,00,000
    h, sid, bank = admin["headers"], str(society.id), L["bank"]["id"]
    _cheque(client, h, sid, L, 2000, "2026-06-05", ref="000555")    # never presented
    _deposit(client, h, sid, L, 5000, "2026-10-28")                 # not credited yet
    _deposit(client, h, sid, L, 3000, "2026-10-02")                 # credited on 10-03
    csv = ("Date,Description,Amount\n"
           "2026-10-03,CASH DEP,3000.00\n"
           "2026-10-30,SMS CHARGES,-25.00\n")
    assert _import(client, sid, h, csv, include_debits="true", bank_account_id=bank).status_code == 201
    assert client.post(f"{API}/bank-reconciliation/{sid}/auto-match", params={"account_id": bank},
                       headers=h).json()["matched"] == 1
    # books 1,06,000; + 2,000 not presented; - 5,000 not credited; - 25 charges = 1,02,975 on the statement
    r = client.put(f"{API}/bank-reconciliation/{sid}/statement-balance", headers=h,
                   json={"account_id": bank, "as_on": "2026-10-31", "balance": "102975.00"})
    assert r.status_code == 200, r.text
    return h, sid, bank


def test_brs_statement_lists_what_is_on_its_way_and_the_difference(client, db):
    h, sid, bank = _setup(client, db, "rp1")
    reg = _report(client, h, sid, "brs", account_id=bank, as_on="2026-10-31").json()
    assert reg["title"] == "Bank Reconciliation Statement"
    totals = {t["label"]: t["value"] for t in reg["totals"]}
    assert totals["Balance as per books"] == "Rs. 1,06,000.00"
    assert totals["Balance as per bank (worked out)"] == "Rs. 1,02,975.00"
    assert totals["Balance as per bank statement"] == "Rs. 1,02,975.00"
    assert totals["Difference"] == "Rs. 0.00"
    assert totals["Status"] == "Record the bank's own entries"         # the 25 is not in the books yet
    texts = [r["particulars"] for r in reg["rows"]]
    assert "SMS CHARGES" in texts
    assert any(r["number"].endswith("000555") and r["amount"] == "2,000.00" for r in reg["rows"])
    pdf = _report(client, h, sid, "brs", account_id=bank, as_on="2026-10-31", format="pdf")
    assert pdf.headers["content-type"] == "application/pdf" and pdf.content[:4] == b"%PDF"


def test_uncleared_items_oldest_first_with_age_and_action(client, db):
    h, sid, bank = _setup(client, db, "rp2")
    reg = _report(client, h, sid, "uncleared", account_id=bank, as_on="2026-10-31").json()
    assert [r["type"] for r in reg["rows"]] == ["Cheque not presented", "Deposit not credited"]
    cheque = reg["rows"][0]
    assert cheque["days"] == "148" and cheque["reference"] == "000555"
    assert cheque["action"].startswith("Over 3 months")
    assert {t["label"]: t["value"] for t in reg["totals"]}["Cheques over 3 months"] == "1"


def test_bank_entries_not_in_books_and_excel(client, db):
    h, sid, bank = _setup(client, db, "rp3")
    reg = _report(client, h, sid, "bank-only", account_id=bank, as_on="2026-10-31").json()
    assert [(r["description"], r["debit"]) for r in reg["rows"]] == [("SMS CHARGES", "25.00")]
    x = _report(client, h, sid, "bank-only", account_id=bank, as_on="2026-10-31", format="xlsx")
    ws = load_workbook(io.BytesIO(x.content)).active
    values = [c for row in ws.iter_rows(values_only=True) for c in row if c is not None]
    assert "SMS CHARGES" in values and 25.0 in values                 # the amount is a number in Excel


def test_monthly_tally_month_by_month(client, db):
    h, sid, bank = _setup(client, db, "rp4")
    reg = _report(client, h, sid, "monthly", account_id=bank, as_on="2026-10-31").json()
    months = {r["month"]: r for r in reg["rows"]}
    assert list(months)[0] == "Apr 2026" and list(months)[-1] == "Oct 2026"   # the financial year so far
    assert months["Jun 2026"]["book_out"] == "2,000.00"
    october = months["Oct 2026"]
    assert october["book_in"] == "8,000.00" and october["bank_in"] == "3,000.00" and october["bank_out"] == "25.00"
    assert october["statement"] == "1,02,975.00" and october["difference"] == "0.00"
    assert months["Sep 2026"]["status"] == "Statement balance not entered"


def test_unknown_report_is_not_found(client, db):
    society, _f, admin, _m, L = _books(client, db, "rp5")
    r = client.get(f"{API}/bank-reconciliation/{society.id}/report/nope", headers=admin["headers"])
    assert r.status_code == 404
