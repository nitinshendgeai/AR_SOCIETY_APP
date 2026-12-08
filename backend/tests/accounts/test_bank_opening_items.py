"""Opening uncleared items: a cheque issued, or a deposit made, before the books started in the app that the bank had
not cleared by then. The opening balance already counts it, so the Bank Reconciliation Statement adds / takes it off
until the bank clears it, and it is cleared the way any line is: matched to a statement row, ticked, or auto-matched."""
from tests.accounts.test_bank_reconciliation_books import API, _books, _brs, _import

OPEN = "/bank-reconciliation/{sid}/opening-items"


def _add(client, h, sid, bank, direction, amount, on, ref=None, expect=201, **extra):
    r = client.post(f"{API}{OPEN.format(sid=sid)}", headers=h, json={
        "account_id": bank, "item_date": on, "direction": direction, "amount": str(amount),
        **({"reference": ref} if ref else {}), **extra})
    assert r.status_code == expect, r.text
    return r.json()


def _with_balance(client, h, sid, bank, as_on, balance):
    r = client.get(f"{API}/bank-reconciliation/{sid}", params={"as_on": as_on, "account_id": bank,
                                                               "bank_balance": balance}, headers=h)
    assert r.status_code == 200, r.text
    return r.json()


def _rows(client, h, sid, bank):
    return client.get(f"{API}/bank-reconciliation/{sid}/rows", params={"account_id": bank}, headers=h).json()


def test_a_cheque_outstanding_when_the_books_started_reconciles_and_clears_like_any_line(client, db):
    society, _f, admin, _m, L = _books(client, db, "op1")            # books open with 1,00,000 in the bank ledger
    h, sid, bank = admin["headers"], str(society.id), L["bank"]["id"]
    # the bank showed 1,02,000 that day: cheque 555 for 2,000, already in the books, had not been presented
    item = _add(client, h, sid, bank, "payment", 2000, "2026-09-28", ref="555", description="Plumber, cheque 555")
    assert item["is_opening"] is True and item["direction"] == "payment" and item["cleared_date"] is None

    start = _with_balance(client, h, sid, bank, "2026-09-30", "102000")
    assert start["status"] == "reconciled" and start["balance_per_bank"] == "102000.00"
    assert [(p["amount"], p["is_opening"]) for p in start["payments_not_cleared"]] == [("2000.00", True)]
    # before it was issued it is not on the statement
    assert _brs(client, h, sid, "2026-09-27", bank)["payments_not_cleared"] == []

    # the bank presents it in October; auto-match finds it by the cheque number
    assert _import(client, sid, h, "Date,Description,Amount,Reference\n2026-10-06,CHQ PAID,-2000.00,000555\n",
                   include_debits="true", bank_account_id=bank).status_code == 201
    auto = client.post(f"{API}/bank-reconciliation/{sid}/auto-match", params={"account_id": bank}, headers=h).json()
    assert auto["matched"] == 1
    end = _with_balance(client, h, sid, bank, "2026-10-31", "100000")
    assert end["status"] == "reconciled" and end["uncleared_count"] == 0
    cleared = client.get(f"{API}/bank-reconciliation/{sid}/cleared", params={"account_id": bank}, headers=h).json()
    assert [(c["voucher_type"], c["cleared_date"]) for c in cleared] == [("opening", "2026-10-06")]
    # on the bank's day before, it was still outstanding
    assert _brs(client, h, sid, "2026-10-05", bank)["payments_not_cleared_total"] == "2000.00"

    # the matched row reports the item, and taking it back puts the item back on the statement
    (row,) = _rows(client, h, sid, bank)
    assert row["match_status"] == "matched" and row["matched_entry_id"] == item["id"]
    assert client.post(f"{API}/bank-reconciliation/{sid}/rows/{row['id']}/unmatch", headers=h).status_code == 200
    assert _brs(client, h, sid, "2026-10-31", bank)["payments_not_cleared_total"] == "2000.00"
    assert _rows(client, h, sid, bank)[0]["match_status"] == "unmatched"


def test_an_opening_deposit_is_ticked_cleared_and_undone(client, db):
    society, _f, admin, _m, L = _books(client, db, "op2")
    h, sid, bank = admin["headers"], str(society.id), L["bank"]["id"]
    item = _add(client, h, sid, bank, "deposit", 3000, "2026-09-29", ref="SLIP7")
    assert _brs(client, h, sid, "2026-09-30", bank)["balance_per_bank"] == "97000.00"     # the bank had not credited it

    early = client.post(f"{API}/bank-reconciliation/{sid}/clear", headers=h,
                        json={"entry_ids": [item["id"]], "cleared_date": "2026-09-27"})
    assert early.status_code == 422                                        # before it was deposited
    ok = client.post(f"{API}/bank-reconciliation/{sid}/clear", headers=h,
                     json={"entry_ids": [item["id"]], "cleared_date": "2026-10-02"})
    assert ok.status_code == 200 and ok.json()["cleared"] == 1
    assert _brs(client, h, sid, "2026-10-01", bank)["deposits_not_cleared_total"] == "3000.00"
    assert _brs(client, h, sid, "2026-10-03", bank)["deposits_not_cleared"] == []

    back = client.post(f"{API}/bank-reconciliation/{sid}/unclear", headers=h, json={"entry_ids": [item["id"]]})
    assert back.status_code == 200 and back.json()["uncleared"] == 1
    assert _brs(client, h, sid, "2026-10-03", bank)["deposits_not_cleared_total"] == "3000.00"


def test_two_bank_rows_can_clear_one_opening_item_but_it_is_not_mixed_with_other_lines(client, db):
    society, _f, admin, _m, L = _books(client, db, "op3")
    h, sid, bank = admin["headers"], str(society.id), L["bank"]["id"]
    item = _add(client, h, sid, bank, "deposit", 3000, "2026-09-29")
    other = _add(client, h, sid, bank, "deposit", 1000, "2026-09-29")
    assert _import(client, sid, h, "Date,Description,Amount\n2026-10-02,PART A,1000.00\n2026-10-03,PART B,2000.00\n",
                   include_debits="true", bank_account_id=bank).status_code == 201
    by = {r["description"]: r["id"] for r in _rows(client, h, sid, bank)}
    url = f"{API}/bank-reconciliation/{sid}/match-selected"
    mixed = client.post(url, headers=h, json={"row_ids": [by["PART A"]], "entry_ids": [other["id"], item["id"]]})
    assert mixed.status_code == 422
    short = client.post(url, headers=h, json={"row_ids": [by["PART A"]], "entry_ids": [item["id"]]})
    assert short.status_code == 422                                        # 1,000 against 3,000
    done = client.post(url, headers=h, json={"row_ids": [by["PART A"], by["PART B"]], "entry_ids": [item["id"]]})
    assert done.status_code == 200, done.text
    assert done.json() == {"rows": 2, "lines": 1, "amount": "3000.00"}
    deps = _brs(client, h, sid, "2026-10-31", bank)["deposits_not_cleared"]
    assert [d["entry_id"] for d in deps] == [other["id"]]                   # the other item is still outstanding


def test_opening_items_are_checked_listed_and_removed_only_while_not_cleared(client, db):
    society, _f, admin, manager, L = _books(client, db, "op4")
    h, sid, bank = admin["headers"], str(society.id), L["bank"]["id"]
    _add(client, h, sid, L["cash"]["id"], "payment", 10, "2026-09-28", expect=422)        # cash has no statement
    _add(client, h, sid, bank, "payment", 0, "2026-09-28", expect=422)
    _add(client, h, sid, bank, "refund", 10, "2026-09-28", expect=422)
    _add(client, h, sid, bank, "payment", 10, "2999-01-01", expect=422)                    # in the future
    _add(client, manager["headers"], sid, bank, "payment", 10, "2026-09-28", expect=403)   # admin / committee only
    a = _add(client, h, sid, bank, "payment", 500, "2026-09-28", ref="101")
    b = _add(client, h, sid, bank, "payment", 700, "2026-09-29", ref="102")
    listed = client.get(f"{API}{OPEN.format(sid=sid)}", params={"account_id": bank}, headers=manager["headers"]).json()
    assert [(x["reference"], x["amount"]) for x in listed] == [("101", "500.00"), ("102", "700.00")]

    assert client.post(f"{API}/bank-reconciliation/{sid}/clear", headers=h,
                       json={"entry_ids": [a["id"]], "cleared_date": "2026-10-01"}).status_code == 200
    assert client.delete(f"{API}{OPEN.format(sid=sid)}/{a['id']}", headers=h).status_code == 409   # cleared
    assert client.delete(f"{API}{OPEN.format(sid=sid)}/{b['id']}", headers=manager["headers"]).status_code == 403
    assert client.delete(f"{API}{OPEN.format(sid=sid)}/{b['id']}", headers=h).status_code == 204
    left = client.get(f"{API}{OPEN.format(sid=sid)}", params={"account_id": bank}, headers=h).json()
    assert [x["reference"] for x in left] == ["101"]


def test_starting_over_releases_cleared_opening_items_too(client, db):
    society, _f, admin, _m, L = _books(client, db, "op5")
    h, sid, bank = admin["headers"], str(society.id), L["bank"]["id"]
    item = _add(client, h, sid, bank, "payment", 2000, "2026-09-28", ref="555")
    assert _import(client, sid, h, "Date,Description,Amount,Reference\n2026-10-06,CHQ PAID,-2000.00,000555\n",
                   include_debits="true", bank_account_id=bank).status_code == 201
    assert client.post(f"{API}/bank-reconciliation/{sid}/auto-match", params={"account_id": bank},
                       headers=h).json()["matched"] == 1
    r = client.post(f"{API}/bank-reconciliation/{sid}/reset", json={"account_id": bank}, headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["lines_cleared"] == 1 and r.json()["rows_released"] == 1
    assert [p["entry_id"] for p in _brs(client, h, sid, "2026-10-31", bank)["payments_not_cleared"]] == [item["id"]]
    assert _rows(client, h, sid, bank)[0]["match_status"] == "unmatched"
