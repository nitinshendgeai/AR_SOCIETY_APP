"""The last step of a bank reconciliation: proving the Bank Reconciliation Statement against the balance the bank's own
statement shows, and recording the bank's own items (charges, interest) in the books from the statement row."""
import io
from decimal import Decimal
from types import SimpleNamespace

from app.modules.accounts.services.bank_reconciliation import _ref_agrees, _same_ref
from tests.accounts.test_bank_reconciliation_books import (
    API, BILLING, _books, _brs, _cheque, _deposit, _entry_id, _import,
)
from tests.billing.bank_pdf import build_statement_pdf, row


def _rows(client, h, sid):
    r = client.get(f"{BILLING}/bank-reconciliation/society/{sid}", params={"limit": 500}, headers=h)
    assert r.status_code == 200, r.text
    return r.json()


def _pdf_import(client, h, sid, bank_id, rows, opening="100000.00"):
    r = client.post(f"{BILLING}/bank-reconciliation/society/{sid}/import",
                    params={"include_debits": "true", "bank_account_id": bank_id, "detail": "true"}, headers=h,
                    files={"statement": ("s.pdf", io.BytesIO(build_statement_pdf(rows, opening=opening)), "application/pdf")})
    assert r.status_code == 201, r.text
    return r.json()


def _statement_rows():
    return [
        row("02-Oct-2026", "NEFT SOCIETY MAINTENANCE", "UTR00001", credit="5000.00"),
        row("10-Oct-2026", "CHQ PAID 000123", "000123", debit="2000.00", mode="To Clg"),
        row("20-Oct-2026", "SMS CHARGES", "SMS1020", debit="25.00"),
        row("31-Oct-2026", "INT PAID TILL 30-09-2026", "INT1031", credit="100.00"),
    ]


def test_a_pdf_import_proves_the_reconciliation_and_the_banks_own_items_are_booked_from_the_rows(client, db):
    society, _f, admin, _m, L = _books(client, db, "bp1")
    h, sid, bank = admin["headers"], str(society.id), L["bank"]["id"]
    _deposit(client, h, sid, L, 5000, "2026-10-01")
    _cheque(client, h, sid, L, 2000, "2026-10-05", ref="123")

    body = _pdf_import(client, h, sid, bank, _statement_rows())
    assert body["summary"]["statement_date"] == "2026-10-31"
    auto = client.post(f"{API}/bank-reconciliation/{sid}/auto-match", params={"account_id": bank}, headers=h).json()
    assert auto["matched"] == 2                               # the deposit by amount and date; the cheque 000123 = 123

    brs = _brs(client, h, sid, "2026-10-31", bank)
    assert brs["statement_balance"] == "103075.00" and brs["statement_balance_source"] == "pdf"
    assert brs["balance_per_bank"] == "103000.00" and brs["difference"] == "-75.00"
    # the difference is exactly the bank's own items the books do not have: -25 of charges, +100 of interest
    assert brs["unexplained"] == "0.00" and brs["status"] == "bank_items_to_book"
    assert {r["description"] for r in brs["bank_only_rows"]} == {"SMS CHARGES", "INT PAID TILL 30-09-2026"}

    for r in brs["bank_only_rows"]:
        ledger = L["bank_charges"] if r["direction"] == "debit" else L["interest_sb"]
        done = client.post(f"{API}/bank-reconciliation/{sid}/rows/{r['id']}/book", json={"account_id": ledger["id"]},
                           headers=h)
        assert done.status_code == 200, done.text
        assert done.json()["match_status"] == "matched"

    brs = _brs(client, h, sid, "2026-10-31", bank)
    assert brs["status"] == "reconciled" and brs["difference"] == "0.00" and brs["bank_only_rows"] == []
    assert brs["balance_per_books"] == "103075.00" and brs["uncleared_count"] == 0
    assert all(r["match_status"] == "matched" for r in _rows(client, h, sid))


def test_a_difference_the_bank_items_do_not_explain_is_shown_not_hidden(client, db):
    society, _f, admin, _m, L = _books(client, db, "bp2")
    h, sid, bank = admin["headers"], str(society.id), L["bank"]["id"]
    _deposit(client, h, sid, L, 5000, "2026-10-01")             # recorded, the bank has not credited it yet

    r = client.get(f"{API}/bank-reconciliation/{sid}", params={"as_on": "2026-10-31", "account_id": bank}, headers=h)
    assert r.json()["status"] == "no_statement_balance" and r.json()["statement_balance"] is None

    brs = _brs_with(client, h, sid, bank, "2026-10-31", "100000")
    assert brs["balance_per_bank"] == "100000.00" and brs["status"] == "reconciled"   # books 105000, less the 5000 on its way

    brs = _brs_with(client, h, sid, bank, "2026-10-31", "99000")
    assert (brs["difference"], brs["unexplained"], brs["status"]) == ("1000.00", "1000.00", "difference")


def _brs_with(client, h, sid, bank, as_on, balance):
    r = client.get(f"{API}/bank-reconciliation/{sid}", params={"as_on": as_on, "account_id": bank,
                                                               "bank_balance": balance}, headers=h)
    assert r.status_code == 200, r.text
    return r.json()


def test_a_typed_balance_can_be_kept_for_the_day(client, db):
    society, _f, admin, _m, L = _books(client, db, "bp3")
    h, sid, bank = admin["headers"], str(society.id), L["bank"]["id"]
    r = client.put(f"{API}/bank-reconciliation/{sid}/statement-balance", headers=h,
                   json={"account_id": bank, "as_on": "2026-10-31", "balance": "100000"})
    assert r.status_code == 200, r.text
    brs = _brs(client, h, sid, "2026-10-31", bank)
    assert (brs["statement_balance"], brs["statement_balance_source"], brs["status"]) == ("100000.00", "manual", "reconciled")
    assert brs["latest_statement"] == {"as_on": "2026-10-31", "balance": "100000.00"}
    assert _brs(client, h, sid, "2026-10-30", bank)["statement_balance"] is None      # a balance belongs to its day
    future = client.put(f"{API}/bank-reconciliation/{sid}/statement-balance", headers=h,
                        json={"account_id": bank, "as_on": "2999-01-01", "balance": "1"})
    assert future.status_code == 422


def test_booking_a_row_is_refused_for_a_resident_vendor_or_cash_ledger_and_for_a_manager(client, db):
    society, _f, admin, manager, L = _books(client, db, "bp4")
    h, sid, bank = admin["headers"], str(society.id), L["bank"]["id"]
    assert _import(client, sid, h, "Date,Description,Amount,Reference\n2026-10-20,SMS CHARGES,-25.00,SMS1\n",
                   include_debits="true", bank_account_id=bank).status_code == 201
    (stmt_row,) = _rows(client, h, sid)
    url = f"{API}/bank-reconciliation/{sid}/rows/{stmt_row['id']}/book"
    for key in ("members_dues", "sundry_creditors", "cash"):
        r = client.post(url, json={"account_id": L[key]["id"]}, headers=h)
        assert r.status_code == 422, (key, r.text)
    assert client.post(url, json={"account_id": L["bank_charges"]["id"]}, headers=manager["headers"]).status_code == 403
    assert _rows(client, h, sid)[0]["match_status"] == "unmatched"                  # nothing was booked

    ok = client.post(url, json={"account_id": L["bank_charges"]["id"], "narration": "SMS alert charges Q2"}, headers=h)
    assert ok.status_code == 200, ok.text
    again = client.post(url, json={"account_id": L["bank_charges"]["id"]}, headers=h)
    assert again.status_code == 409                                                  # a row is booked once
    brs = _brs(client, h, sid, "2026-10-31", bank)
    assert brs["balance_per_books"] == "99975.00" and brs["uncleared_count"] == 0    # cleared at once: the bank did it
    cleared = client.get(f"{API}/bank-reconciliation/{sid}/cleared", params={"account_id": bank}, headers=h).json()
    assert [(c["amount"], c["direction"], c["narration"]) for c in cleared] == [("25.00", "payment", "SMS alert charges Q2")]


def test_references_agree_by_cheque_number_or_utr_in_the_banks_text():
    bank_row = lambda ref, desc: SimpleNamespace(reference=ref, description=desc)
    assert _same_ref("000123", "123") and _same_ref("utr-77 ", "UTR77") and not _same_ref("0", "0") and not _same_ref("124", "123")
    assert _ref_agrees(bank_row("000123", "CHQ PAID"), "123")
    assert _ref_agrees(bank_row(None, "NEFT-HDFCN52026100312345-SOCIETY"), "HDFCN52026100312345")   # UTR inside the narration
    assert not _ref_agrees(bank_row(None, "NEFT-HDFCN52026100312345"), "1234")                       # too short to trust inside text
    assert not _ref_agrees(bank_row("999", "CHQ PAID"), "123")


# ── ticking both grids by hand ───────────────────────────────────────────────

def _csv_rows(client, db, tag, csv_text):
    society, _f, admin, _m, L = _books(client, db, tag)
    h, sid, bank = admin["headers"], str(society.id), L["bank"]["id"]
    assert _import(client, sid, h, csv_text, include_debits="true", bank_account_id=bank).status_code == 201
    return h, sid, bank, L, {r["description"]: r["id"] for r in _rows(client, h, sid)}


def _match_selected(client, h, sid, rows, entries, expect=200):
    r = client.post(f"{API}/bank-reconciliation/{sid}/match-selected", json={"row_ids": rows, "entry_ids": entries}, headers=h)
    assert r.status_code == expect, r.text
    return r


def test_one_bank_credit_clears_a_deposit_slip_of_several_cheques_and_taking_it_back_releases_them_all(client, db):
    society, _f, admin, _m, L = _books(client, db, "bp5")
    h, sid, bank = admin["headers"], str(society.id), L["bank"]["id"]
    _deposit(client, h, sid, L, 3000, "2026-10-01")
    _deposit(client, h, sid, L, 2000, "2026-10-02")
    assert _import(client, sid, h, "Date,Description,Amount\n2026-10-03,CASH DEP SLIP,5000.00\n",
                   include_debits="true", bank_account_id=bank).status_code == 201
    (stmt_row,) = _rows(client, h, sid)
    brs = _brs(client, h, sid, "2026-10-31", bank)
    entries = [l["entry_id"] for l in brs["deposits_not_cleared"]]
    assert len(entries) == 2

    # the wrong total is refused with the difference; so is one side only
    _match_selected(client, h, sid, [stmt_row["id"]], entries[:1], expect=422)
    _match_selected(client, h, sid, [], entries, expect=422)
    _match_selected(client, h, sid, [stmt_row["id"]], entries)
    brs = _brs(client, h, sid, "2026-10-31", bank)
    assert brs["uncleared_count"] == 0 and _rows(client, h, sid)[0]["match_status"] == "matched"

    # taking back the row (or any one line) releases everything the row cleared
    assert client.post(f"{API}/bank-reconciliation/{sid}/rows/{stmt_row['id']}/unmatch", headers=h).status_code == 200
    assert _brs(client, h, sid, "2026-10-31", bank)["uncleared_count"] == 2
    assert _rows(client, h, sid)[0]["match_status"] == "unmatched"


def test_several_bank_rows_clear_one_line_and_a_mismatch_is_refused(client, db):
    society, _f, admin, _m, L = _books(client, db, "bp6")
    h, sid, bank = admin["headers"], str(society.id), L["bank"]["id"]
    _cheque(client, h, sid, L, 3000, "2026-10-01")
    _deposit(client, h, sid, L, 700, "2026-10-01")
    assert _import(client, sid, h, "Date,Description,Amount\n2026-10-04,PART ONE,-1000.00\n2026-10-05,PART TWO,-2000.00\n"
                   "2026-10-05,SOME CREDIT,700.00\n", include_debits="true", bank_account_id=bank).status_code == 201
    by = {r["description"]: r["id"] for r in _rows(client, h, sid)}
    brs = _brs(client, h, sid, "2026-10-31", bank)
    pay, dep = brs["payments_not_cleared"][0]["entry_id"], brs["deposits_not_cleared"][0]["entry_id"]

    _match_selected(client, h, sid, [by["PART ONE"]], [pay], expect=422)                    # 1000 against 3000
    _match_selected(client, h, sid, [by["SOME CREDIT"]], [pay], expect=422)                 # a credit against a payment
    _match_selected(client, h, sid, [by["PART ONE"], by["SOME CREDIT"]], [pay], expect=422)  # credits and debits mixed
    _match_selected(client, h, sid, [by["PART ONE"], by["PART TWO"]], [pay, dep], expect=422)   # several on both sides
    done = _match_selected(client, h, sid, [by["PART ONE"], by["PART TWO"]], [pay]).json()
    assert done == {"rows": 2, "lines": 1, "amount": "3000.00"}
    _match_selected(client, h, sid, [by["PART ONE"]], [pay], expect=409)                    # already matched
    assert _brs(client, h, sid, "2026-10-31", bank)["uncleared_count"] == 1
    # taking the line back frees both rows
    assert client.post(f"{API}/bank-reconciliation/{sid}/unclear", json={"entry_ids": [pay]}, headers=h).status_code == 200
    assert {r["match_status"] for r in _rows(client, h, sid) if r["description"].startswith("PART")} == {"unmatched"}


def test_only_admin_or_committee_matches_by_hand(client, db):
    society, _f, admin, manager, L = _books(client, db, "bp7")
    h, sid = admin["headers"], str(society.id)
    r = client.post(f"{API}/bank-reconciliation/{sid}/match-selected", headers=manager["headers"],
                    json={"row_ids": ["00000000-0000-0000-0000-000000000001"],
                          "entry_ids": ["00000000-0000-0000-0000-000000000002"]})
    assert r.status_code == 403


def test_the_banks_balance_may_be_kept_for_the_societys_today_even_when_the_server_is_a_day_behind(client, db, monkeypatch):
    """After 18:30 UTC it is already tomorrow in India: today's date must not be refused as "in the future"."""
    from datetime import date, timedelta
    from app.modules.accounts.services import bank_reconciliation as br

    society, _f, admin, _m, L = _books(client, db, "bp4")
    h, sid, bank = admin["headers"], str(society.id), L["bank"]["id"]
    societys_today = date.today() + timedelta(days=1)
    monkeypatch.setattr(br, "society_today", lambda _db, _sid: societys_today)

    def put(day):
        return client.put(f"{API}/bank-reconciliation/{sid}/statement-balance", headers=h,
                          json={"account_id": bank, "as_on": day.isoformat(), "balance": "1"})

    assert put(societys_today).status_code == 200
    assert put(societys_today + timedelta(days=1)).status_code == 422


# ── as on a date, and what "reconciled" means ────────────────────────────────

def test_a_bank_credit_recorded_in_the_books_later_is_still_the_banks_own_item_on_the_day(client, db):
    """The bank credited 5,000 on 2 Oct; the treasurer entered the receipt on 4 Oct. As on 3 Oct the books do not have
    it yet, so the statement's credit is the bank's own item that day -- it explains the difference, it is not hidden."""
    society, _f, admin, _m, L = _books(client, db, "bp8")
    h, sid, bank = admin["headers"], str(society.id), L["bank"]["id"]
    assert _import(client, sid, h, "Date,Description,Amount,Reference\n2026-10-02,NEFT MAINTENANCE,5000.00,UTR9\n",
                   include_debits="true", bank_account_id=bank).status_code == 201
    _deposit(client, h, sid, L, 5000, "2026-10-04")
    auto = client.post(f"{API}/bank-reconciliation/{sid}/auto-match", params={"account_id": bank}, headers=h).json()
    assert auto["matched"] == 1

    on_3 = _brs_with(client, h, sid, bank, "2026-10-03", "105000")          # the bank holds 1,00,000 + 5,000
    assert on_3["balance_per_books"] == "100000.00" and on_3["difference"] == "-5000.00"
    assert on_3["unexplained"] == "0.00" and on_3["status"] == "bank_items_to_book"
    assert on_3["bank_only_rows"] == []          # it is matched: nothing to record, it only explains the day's gap

    on_4 = _brs_with(client, h, sid, bank, "2026-10-04", "105000")
    assert on_4["status"] == "reconciled" and on_4["difference"] == "0.00"


def test_equal_balances_are_not_reconciled_while_bank_items_wait_to_be_recorded(client, db):
    """A charge of 25 and a credit of 25 the books do not have cancel out: the balances agree, but the books are
    incomplete, so the statement is not called reconciled until both are recorded."""
    society, _f, admin, _m, L = _books(client, db, "bp9")
    h, sid, bank = admin["headers"], str(society.id), L["bank"]["id"]
    assert _import(client, sid, h, "Date,Description,Amount,Reference\n2026-10-10,SMS CHARGES,-25.00,C1\n"
                   "2026-10-11,INTEREST,25.00,I1\n", include_debits="true", bank_account_id=bank).status_code == 201
    brs = _brs_with(client, h, sid, bank, "2026-10-31", "100000")
    assert brs["difference"] == "0.00" and len(brs["bank_only_rows"]) == 2
    assert brs["status"] == "bank_items_to_book"
    for r in brs["bank_only_rows"]:
        ledger = L["bank_charges"] if r["direction"] == "debit" else L["interest_sb"]
        assert client.post(f"{API}/bank-reconciliation/{sid}/rows/{r['id']}/book", json={"account_id": ledger["id"]},
                           headers=h).status_code == 200
    assert _brs_with(client, h, sid, bank, "2026-10-31", "100000")["status"] == "reconciled"


# ── the bank book shows what the reconciliation cleared ──────────────────────

def test_the_bank_book_shows_each_line_cleared_on_the_banks_date_once_reconciled(client, db):
    from tests.accounts.test_bank_reconciliation_books import _clear, _entry_id
    society, _f, admin, _m, L = _books(client, db, "bp10")
    h, sid, bank = admin["headers"], str(society.id), L["bank"]["id"]
    dep = _deposit(client, h, sid, L, 5000, "2026-10-01")
    chq = _cheque(client, h, sid, L, 2000, "2026-10-05")
    brs = _brs(client, h, sid, "2026-10-31", bank)
    _clear(client, h, sid, [_entry_id(brs, dep["voucher_number"])], "2026-10-03")

    def book():
        r = client.get(f"{API}/registers/cash-bank/{sid}", params={"account_id": bank}, headers=h)
        assert r.status_code == 200, r.text
        (section,) = r.json()["sections"]
        return {l["voucher_number"]: l["cleared_date"] for l in section["lines"]}

    assert book() == {dep["voucher_number"]: "2026-10-03", chq["voucher_number"]: None}   # reconciled / not yet
    led = client.get(f"{API}/ledgers/{bank}/statement", headers=h)
    assert led.status_code == 200, led.text                                # the bank's own ledger account says the same
    assert {l["voucher_number"]: l["cleared_date"] for l in led.json()["lines"]} == book()
    # taking the clearing back shows it as not cleared again
    back = client.post(f"{API}/bank-reconciliation/{sid}/unclear", headers=h,
                       json={"entry_ids": [_cleared_entry(client, h, sid, bank, dep["voucher_number"])]})
    assert back.status_code == 200, back.text
    assert book() == {dep["voucher_number"]: None, chq["voucher_number"]: None}


def _cleared_entry(client, h, sid, bank, voucher_number):
    cleared = client.get(f"{API}/bank-reconciliation/{sid}/cleared", params={"account_id": bank}, headers=h).json()
    return next(c["entry_id"] for c in cleared if c["voucher_number"] == voucher_number)


def test_an_ignored_bank_line_is_listed_by_name_while_the_balances_differ(client, db):
    society, _f, admin, _m, L = _books(client, db, "bpig")
    h, sid, bank = admin["headers"], str(society.id), L["bank"]["id"]
    _deposit(client, h, sid, L, 5000, "2026-10-01")
    _cheque(client, h, sid, L, 2000, "2026-10-05", ref="123")
    _pdf_import(client, h, sid, bank, _statement_rows())
    client.post(f"{API}/bank-reconciliation/{sid}/auto-match", params={"account_id": bank}, headers=h)
    for r in _brs(client, h, sid, "2026-10-31", bank)["bank_only_rows"]:
        x = client.post(f"{BILLING}/bank-reconciliation/{r['id']}/ignore", json={"reason": "not ours"}, headers=h)
        assert x.status_code == 200, x.text

    brs = _brs(client, h, sid, "2026-10-31", bank)
    assert brs["status"] == "bank_items_to_book"
    assert {(r["description"], r["match_status"]) for r in brs["bank_only_rows"]} == {
        ("SMS CHARGES", "ignored"), ("INT PAID TILL 30-09-2026", "ignored")}
    report = client.get(f"{API}/bank-reconciliation/{sid}/report/brs",
                        params={"as_on": "2026-10-31", "account_id": bank}, headers=h).json()
    particulars = [r["particulars"] for r in report["rows"]]
    assert "SMS CHARGES (ignored)" in particulars
    assert not any("recorded in the books after" in p for p in particulars)

    # balances that agree without the ignored lines (wrong or repeated ones) still tally
    brs = client.get(f"{API}/bank-reconciliation/{sid}", headers=h,
                     params={"as_on": "2026-10-31", "account_id": bank, "bank_balance": "103000"}).json()
    assert (brs["status"], brs["unexplained"], brs["bank_only_rows"]) == ("reconciled", "0.00", [])
