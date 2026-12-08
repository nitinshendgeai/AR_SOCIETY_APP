"""What a person types into the books is checked before it is saved: amounts in rupees and paise within what the database
holds, dates that can be real, names that are names, and entries that mean something. A refused entry saves nothing, and
no input ever ends in a server error."""
import decimal
from uuid import UUID
from datetime import date, timedelta

import pytest
from sqlalchemy.exc import DataError

from app.modules.accounts.models.accounts import Voucher
from app.utils.date_sanity import EARLIEST, voucher_date_limits
from app.utils.exceptions import error_response
from app.utils.local_time import society_today
from tests.accounts.test_accounts import _issued_bills, _ledgers
from tests.billing.test_maintenance_billing import _charge, _rig
from tests.conftest import make_user

API = "/api/v1/accounts"
BILLING = "/api/v1/billing"


def _vouchers(db, sid):
    return db.query(Voucher).filter(Voucher.society_id == UUID(str(sid))).count()


def _payment(L, amount, on=None, **extra):
    body = {"voucher_type": "payment", "voucher_date": str(on or date.today()),
            "entries": [{"account_id": L["electricity"]["id"], "debit": str(amount)},
                        {"account_id": L["bank"]["id"], "credit": str(amount)}]}
    return {**body, **extra}


def _post(client, h, sid, body):
    return client.post(f"{API}/vouchers", json={"society_id": sid, **body}, headers=h)


@pytest.fixture
def books(client, db):
    society, *_, manager, _res, _other = _rig(db, "inval")
    h, sid = manager["headers"], str(society.id)
    return client, db, h, sid, _ledgers(client, h, sid)


# ── Amounts ──────────────────────────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("amount", ["1e30", "99999999999999999", "10000000000.00", "100.005", "100.555", "-5", "NaN", "Infinity", "abc"])
def test_a_voucher_amount_that_is_too_large_fractional_or_not_a_number_is_refused_and_nothing_is_saved(books, amount):
    client, db, h, sid, L = books
    before = _vouchers(db, sid)
    r = _post(client, h, sid, _payment(L, amount))
    assert r.status_code == 422, (amount, r.status_code, r.text[:200])      # never a 500
    assert _vouchers(db, sid) == before


def test_the_largest_amount_the_books_hold_is_accepted_and_balances(books):
    client, db, h, sid, L = books
    r = _post(client, h, sid, _payment(L, "9999999999.99"))
    assert r.status_code == 201, r.text
    assert r.json()["amount"] == "9999999999.99"
    assert _post(client, h, sid, _payment(L, "100.50")).status_code == 201        # paise are fine


def test_a_voucher_whose_lines_add_up_beyond_the_limit_is_refused_not_crashed(books):
    client, db, h, sid, L = books
    lines = [{"account_id": L["electricity"]["id"], "debit": "9999999999.99"} for _ in range(3)]
    lines.append({"account_id": L["bank"]["id"], "credit": "29999999999.97"})            # credit line itself over the limit
    r = _post(client, h, sid, {"voucher_type": "payment", "voucher_date": str(date.today()), "entries": lines})
    assert r.status_code == 422


# ── Dates ────────────────────────────────────────────────────────────────────────────────────────────────────────────

def test_a_typo_in_the_year_is_refused_instead_of_posting_into_a_nonsense_financial_year(books):
    client, db, h, sid, L = books
    before = _vouchers(db, sid)
    for bad in ("1900-01-05", "1999-12-31", "2062-04-05", "2099-01-05"):
        r = _post(client, h, sid, _payment(L, "100", on=bad))
        assert r.status_code == 422 and "looks wrong" in r.text, (bad, r.text[:200])
    assert _vouchers(db, sid) == before                                              # nothing posted to "1899-00" or "2098-99"


def test_the_voucher_date_window_runs_from_2000_to_the_end_of_next_financial_year(books):
    client, db, h, sid, L = books
    today = society_today(db, __import__("uuid").UUID(sid))
    lo, hi = voucher_date_limits(today)
    assert lo == EARLIEST == date(2000, 1, 1) and hi > today + timedelta(days=365)
    assert _post(client, h, sid, _payment(L, "100", on=today)).status_code == 201
    assert _post(client, h, sid, _payment(L, "100", on=hi)).status_code == 201       # a year-end provision, entered before 31 March
    assert _post(client, h, sid, _payment(L, "100", on=hi + timedelta(days=1))).status_code == 422
    assert _post(client, h, sid, _payment(L, "100", on=today - timedelta(days=400))).status_code == 201   # an old entry still goes in


def test_editing_a_voucher_cannot_move_it_to_an_impossible_date_or_amount(books):
    client, db, h, sid, L = books
    v = _post(client, h, sid, _payment(L, "100")).json()
    edit = {"voucher_date": str(date.today()), "narration": "x", "reason": "Correct it",
            "entries": [{"account_id": L["electricity"]["id"], "debit": "100"}, {"account_id": L["bank"]["id"], "credit": "100"}]}
    assert client.put(f"{API}/vouchers/{v['id']}", json={**edit, "voucher_date": "1900-01-01"}, headers=h).status_code == 422
    assert client.put(f"{API}/vouchers/{v['id']}", json={**edit, "entries": [
        {"account_id": L["electricity"]["id"], "debit": "1e30"}, {"account_id": L["bank"]["id"], "credit": "1e30"}]}, headers=h).status_code == 422
    assert client.put(f"{API}/vouchers/{v['id']}", json=edit, headers=h).status_code == 200


# ── Meaningless or oversized entries ─────────────────────────────────────────────────────────────────────────────────

def test_a_voucher_cannot_debit_and_credit_the_same_ledger(books):
    client, db, h, sid, L = books
    before = _vouchers(db, sid)
    r = _post(client, h, sid, {"voucher_type": "journal", "voucher_date": str(date.today()), "entries": [
        {"account_id": L["electricity"]["id"], "debit": "100"}, {"account_id": L["electricity"]["id"], "credit": "100"}]})
    assert r.status_code == 422 and "both the debit and the credit" in r.text
    assert _vouchers(db, sid) == before
    ok = _post(client, h, sid, {"voucher_type": "journal", "voucher_date": str(date.today()), "entries": [
        {"account_id": L["electricity"]["id"], "debit": "100"}, {"account_id": L["water_charges"]["id"], "credit": "100"}]})
    assert ok.status_code == 201


def test_a_journal_cannot_raise_members_dues_because_dues_come_only_from_bills(client, db):
    society, flat1, flat2, manager, *_ = _rig(db, "inval2")
    h, sid = manager["headers"], str(society.id)
    L = _ledgers(client, h, sid)
    dues = L["members_dues"]["id"]
    before = _vouchers(db, sid)
    for entries in (
        [{"account_id": dues, "debit": "100", "flat_id": str(flat1.id)}, {"account_id": L["service_charges"]["id"], "credit": "100"}],
        [{"account_id": dues, "debit": "100", "flat_id": str(flat1.id)}, {"account_id": dues, "credit": "100", "flat_id": str(flat2.id)}],
    ):
        r = _post(client, h, sid, {"voucher_type": "journal", "voucher_date": str(date.today()), "entries": entries})
        assert r.status_code == 422 and "maintenance bill" in r.text, r.text[:200]
    assert _vouchers(db, sid) == before
    waiver = _post(client, h, sid, {"voucher_type": "journal", "voucher_date": str(date.today()), "entries": [
        {"account_id": L["fines_penalties"]["id"], "debit": "50"}, {"account_id": dues, "credit": "50", "flat_id": str(flat1.id)}]})
    assert waiver.status_code == 201, waiver.text            # lowering a flat's dues is not what is refused


def test_narration_and_reference_have_a_limit(books):
    client, db, h, sid, L = books
    assert _post(client, h, sid, _payment(L, "100", narration="n" * 1000)).status_code == 201
    assert _post(client, h, sid, _payment(L, "100", narration="n" * 1001)).status_code == 422
    assert _post(client, h, sid, _payment(L, "100", reference="r" * 101)).status_code == 422
    big_line = _payment(L, "100")
    big_line["entries"][0]["narration"] = "n" * 1001
    assert _post(client, h, sid, big_line).status_code == 422


# ── Ledgers and charge heads ─────────────────────────────────────────────────────────────────────────────────────────

def test_a_ledger_needs_a_real_name_and_a_sane_opening_balance(books):
    client, db, h, sid, L = books
    group = L["bank"]["group_id"]

    def create(**kw):
        return client.post(f"{API}/ledgers", json={"society_id": sid, "group_id": group, "name": "Probe", **kw}, headers=h)
    for name in ("", "   ", "\t"):
        assert create(name=name).status_code == 422, repr(name)
    for amount in ("1e30", "99999999999999999", "10.555", "-500"):
        assert create(opening_balance=amount, opening_type="dr").status_code == 422, amount
    ok = create(name="Probe ledger", opening_balance="1500.50", opening_type="dr")
    assert ok.status_code == 201 and ok.json()["name"] == "Probe ledger"
    blank = client.get(f"{API}/ledgers/{sid}", headers=h).json()
    assert all(a["name"].strip() for a in blank)                                      # no unnamed ledger exists


@pytest.mark.parametrize("amount", ["-100", "1e30", "10.555", "99999999999999999"])
def test_a_charge_head_amount_cannot_be_negative_huge_or_fractional_paise(books, amount):
    client, db, h, sid, L = books
    r = _charge(client, h, sid, name="Probe head", amount=amount)
    assert r.status_code == 422, (amount, r.status_code, r.text[:160])
    assert _charge(client, h, sid, name="Real head", amount="2500.50").status_code in (200, 201)
    head = next(c for c in client.get(f"{BILLING}/charges/{sid}", headers=h).json() if c["name"] == "Real head")
    r = client.patch(f"{BILLING}/charges/{head['id']}", json={"default_amount": amount}, headers=h)
    assert r.status_code == 422


# ── A member's payment ───────────────────────────────────────────────────────────────────────────────────────────────

def _pay(client, h, flat_id, **kw):
    body = {"flat_id": str(flat_id), "amount": "500", "payment_date": str(date.today()), "payment_mode": "cash"}
    return client.post(f"{BILLING}/online-payments", data={**body, **kw}, headers=h)


def test_a_members_payment_is_checked_before_it_reaches_the_books(client, db):
    society, flat1, flat2, manager, resident, bill = _issued_bills(client, db, "invalpay")
    h = manager["headers"]
    sid = society.id
    before = _vouchers(db, sid)
    for kw in ({"amount": "1e30"}, {"amount": "99999999999999999"}, {"amount": "100.555"}, {"amount": "-5"}, {"amount": "0"},
               {"amount": "abc"}, {"transaction_ref": "r" * 101}, {"bank_name": "b" * 101}, {"notes": "n" * 1001},
               {"payment_date": "1900-01-01"}, {"payment_date": "1999-12-31"}, {"payment_date": "2099-01-01"},
               {"payment_date": str(date.today() + timedelta(days=2))}):
        r = _pay(client, h, flat1.id, **kw)
        assert r.status_code == 422, (kw, r.status_code, r.text[:200])         # a clear message, never a 500
    assert _vouchers(db, sid) == before                                          # nothing was posted for any of them
    ok = _pay(client, h, flat1.id, bill_id=str(bill.id), amount="500.25")
    assert ok.status_code == 201, ok.text
    assert _vouchers(db, sid) == before + 1


def test_a_payment_can_be_dated_before_its_bill_or_in_an_earlier_year_but_not_before_2000(client, db):
    society, flat1, flat2, manager, resident, bill = _issued_bills(client, db, "invalpay2")
    h = manager["headers"]
    assert _pay(client, h, flat1.id, payment_date=str(date.today() - timedelta(days=200)), amount="100").status_code == 201
    assert _pay(client, h, flat1.id, payment_date="2000-01-01", amount="100").status_code in (201, 409)   # 409: that year is closed
    assert _pay(client, h, flat1.id, payment_date="1999-12-31", amount="100").status_code == 422


def test_the_date_a_payment_is_corrected_to_follows_the_same_rule_as_a_new_one(client, db):
    society, flat1, flat2, manager, resident, bill = _issued_bills(client, db, "invalpay3")
    h = make_user(db, "admin@invalpay3.com", role="Society Admin")["headers"]
    p = _pay(client, manager["headers"], flat1.id, amount="100").json()
    for bad in (str(date.today() + timedelta(days=3)), "1900-01-01"):
        r = client.patch(f"{BILLING}/online-payments/{p['id']}/date", json={"payment_date": bad, "reason": "typo"}, headers=h)
        assert r.status_code == 422, (bad, r.text[:160])


# ── The safety net ───────────────────────────────────────────────────────────────────────────────────────────────────

def test_a_value_too_big_for_its_column_is_a_clear_422_never_an_internal_server_error():
    for exc in (DataError("INSERT", {}, Exception("numeric field overflow")), decimal.InvalidOperation()):
        r = error_response(exc)
        assert r.status_code == 422 and b"VALUE_OUT_OF_RANGE" in r.body and b"rupees and paise" in r.body
    assert error_response(RuntimeError("a real bug")).status_code == 500           # a real bug is still reported as one
