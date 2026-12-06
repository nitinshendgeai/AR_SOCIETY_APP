"""Reconciling again: the whole reconciliation of a bank ledger can be started over (nothing deleted), an ignored
statement row can be brought back, and the same statement can be reconciled any number of times."""
from tests.accounts.test_bank_reconciliation_books import (
    API, BILLING, _books, _brs, _cheque, _clear, _deposit, _entry_id, _import,
)

CSV = ("Date,Description,Reference,Debit,Credit\n"
       "2025-01-07,NEFT CR,neft-778,,5000.00\n"
       "2025-01-12,CHQ,,2000.00,\n"
       "2025-01-20,BANK CHARGES,,,\n")


def _rig(client, db, tag):
    society, _flat, admin, _m, L = _books(client, db, tag)
    h, sid = admin["headers"], str(society.id)
    dep = _deposit(client, h, sid, L, 5000, "2025-01-05", ref="NEFT-778")
    chq = _cheque(client, h, sid, L, 2000, "2025-01-10")
    csv_text = ("Date,Description,Reference,Debit,Credit\n"
                "2025-01-07,NEFT CR,neft-778,,5000.00\n"
                "2025-01-12,CHQ,,2000.00,\n")
    assert _import(client, sid, h, csv_text, bank_account_id=L["bank"]["id"], include_debits="true").status_code == 201
    return society, admin, L, dep, chq, h, sid


def _rows(client, h, sid):
    return client.get(f"{API}/bank-reconciliation/{sid}/rows", headers=h).json()


def test_reset_undoes_every_clearing_then_it_can_be_done_again(client, db):
    _society, _admin, L, dep, chq, h, sid = _rig(client, db, "rd1")
    first = client.post(f"{API}/bank-reconciliation/{sid}/auto-match", headers=h).json()
    assert first["matched"] == 2
    assert _brs(client, h, sid, "2025-01-31")["uncleared_count"] == 0

    preview = client.post(f"{API}/bank-reconciliation/{sid}/reset", json={"dry_run": True}, headers=h).json()
    assert preview == {"dry_run": True, "lines_cleared": 2, "rows_released": 2, "rows_unignored": 0,
                       "online_payments_kept_confirmed": 0}
    assert _brs(client, h, sid, "2025-01-31")["uncleared_count"] == 0           # a preview changes nothing

    done = client.post(f"{API}/bank-reconciliation/{sid}/reset", json={}, headers=h).json()
    assert done["lines_cleared"] == 2 and done["rows_released"] == 2 and done["dry_run"] is False
    brs = _brs(client, h, sid, "2025-01-31")
    assert brs["uncleared_count"] == 2 and brs["unmatched_statement_rows"] == 2
    # nothing was deleted: the vouchers and the statement rows are all still there
    assert {x["voucher_number"] for x in brs["deposits_not_cleared"] + brs["payments_not_cleared"]} == {
        dep["voucher_number"], chq["voucher_number"]}
    assert len(_rows(client, h, sid)) == 2

    again = client.post(f"{API}/bank-reconciliation/{sid}/auto-match", headers=h).json()
    assert again["matched"] == 2                                                # the same result, a second time
    assert _brs(client, h, sid, "2025-01-31")["uncleared_count"] == 0
    assert client.post(f"{API}/bank-reconciliation/{sid}/reset", json={}, headers=h).status_code == 200
    assert client.post(f"{API}/bank-reconciliation/{sid}/reset", json={}, headers=h).json()["lines_cleared"] == 0


def test_reset_can_be_limited_to_a_period(client, db):
    _society, _admin, L, dep, chq, h, sid = _rig(client, db, "rd2")
    client.post(f"{API}/bank-reconciliation/{sid}/auto-match", headers=h)
    r = client.post(f"{API}/bank-reconciliation/{sid}/reset",
                    json={"date_from": "2025-01-10", "date_to": "2025-01-31"}, headers=h).json()
    assert r["lines_cleared"] == 1 and r["rows_released"] == 1                  # only the cheque (cleared 12 Jan)
    brs = _brs(client, h, sid, "2025-01-31")
    assert [x["voucher_number"] for x in brs["payments_not_cleared"]] == [chq["voucher_number"]]
    assert brs["deposits_not_cleared"] == []
    bad = client.post(f"{API}/bank-reconciliation/{sid}/reset",
                      json={"date_from": "2025-02-01", "date_to": "2025-01-01"}, headers=h)
    assert bad.status_code == 422


def test_hand_cleared_lines_are_reset_too_and_the_statement_balance_is_kept(client, db):
    _society, _admin, L, dep, chq, h, sid = _rig(client, db, "rd3")
    brs = _brs(client, h, sid, "2025-01-31")
    _clear(client, h, sid, [_entry_id(brs, dep["voucher_number"])], "2025-01-07")
    assert client.put(f"{API}/bank-reconciliation/{sid}/statement-balance",
                      json={"as_on": "2025-01-31", "balance": "103000"}, headers=h).status_code == 200
    r = client.post(f"{API}/bank-reconciliation/{sid}/reset", json={}, headers=h).json()
    assert r["lines_cleared"] == 1 and r["rows_released"] == 0
    after = _brs(client, h, sid, "2025-01-31")
    assert after["uncleared_count"] == 2 and after["statement_balance"] == "103000.00"


def test_an_ignored_row_can_be_brought_back_and_a_reset_brings_back_ignored_rows(client, db):
    _society, _admin, L, dep, chq, h, sid = _rig(client, db, "rd4")
    row = next(r for r in _rows(client, h, sid) if r["direction"] == "debit")
    assert client.post(f"{BILLING}/bank-reconciliation/{row['id']}/ignore", json={"reason": "not ours"},
                       headers=h).status_code == 200
    assert client.post(f"{API}/bank-reconciliation/{sid}/rows/{row['id']}/unignore", headers=h).json()[
        "match_status"] == "unmatched"
    # only an ignored row can be brought back
    assert client.post(f"{API}/bank-reconciliation/{sid}/rows/{row['id']}/unignore", headers=h).status_code == 409
    client.post(f"{BILLING}/bank-reconciliation/{row['id']}/ignore", json={"reason": "again"}, headers=h)
    r = client.post(f"{API}/bank-reconciliation/{sid}/reset", json={}, headers=h).json()
    assert r["rows_unignored"] == 1
    assert next(x for x in _rows(client, h, sid) if x["id"] == row["id"])["match_status"] == "unmatched"
    kept = client.post(f"{BILLING}/bank-reconciliation/{row['id']}/ignore", json={"reason": "x"}, headers=h)
    assert kept.status_code == 200
    r = client.post(f"{API}/bank-reconciliation/{sid}/reset", json={"include_ignored": False}, headers=h).json()
    assert r["rows_unignored"] == 0


def test_reset_and_unignore_are_for_admin_and_committee_and_stay_in_the_society(client, db):
    from tests.conftest import place_in
    society, admin, L, dep, chq, h, sid = _rig(client, db, "rd5")
    row = _rows(client, h, sid)[0]
    other_society, _f, other_admin, manager, _L = _books(client, db, "rd5b")
    # a manager may look but not undo
    mh = place_in(db, manager, other_society)["headers"]
    assert client.post(f"{API}/bank-reconciliation/{str(other_society.id)}/reset", json={}, headers=mh).status_code == 403
    # an admin of another society cannot touch this one
    oh = place_in(db, other_admin, other_society)["headers"]
    assert client.post(f"{API}/bank-reconciliation/{sid}/reset", json={}, headers=oh).status_code == 403
    assert client.post(f"{API}/bank-reconciliation/{sid}/rows/{row['id']}/unignore", headers=oh).status_code == 403
    # ... and its own admin may
    assert client.post(f"{API}/bank-reconciliation/{str(other_society.id)}/reset", json={}, headers=oh).status_code == 200
