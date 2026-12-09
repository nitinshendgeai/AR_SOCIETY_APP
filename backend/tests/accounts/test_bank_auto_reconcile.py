"""Auto reconcile on real-looking data: many receipts of the same amount (₹15,000 maintenance) on nearby days. A row is
told apart by the cheque no. / UTR the books hold (the voucher's, the payment's own, or one in the narration) or by the
payer's name the bank prints; amount and date alone are used only when nothing else could be meant."""
import io

from tests.accounts.test_bank_reconciliation_books import API, BILLING, _books, _brs, _import


def _receipt(client, h, sid, L, amount, on, narration):
    r = client.post(f"{API}/vouchers", headers=h, json={
        "society_id": sid, "voucher_type": "receipt", "voucher_date": on, "narration": narration,
        "entries": [{"account_id": L["bank"]["id"], "debit": str(amount)},
                    {"account_id": L["misc_income"]["id"], "credit": str(amount)}]})
    assert r.status_code == 201, r.text
    return r.json()


def _auto(client, h, sid, bank):
    r = client.post(f"{API}/bank-reconciliation/{sid}/auto-match", params={"account_id": bank}, headers=h)
    assert r.status_code == 200, r.text
    return r.json()


def _cleared(client, h, sid, bank):
    rows = client.get(f"{API}/bank-reconciliation/{sid}/rows", params={"account_id": bank}, headers=h).json()
    lines = {c["entry_id"]: c["voucher_number"] for c in
             client.get(f"{API}/bank-reconciliation/{sid}/cleared", params={"account_id": bank}, headers=h).json()}
    return {r["description"]: lines.get(r["matched_entry_id"]) for r in rows}


def test_equal_amounts_on_the_same_days_are_told_apart_by_utr_and_by_name(client, db):
    society, _f, admin, _m, L = _books(client, db, "ar1")
    h, sid, bank = admin["headers"], str(society.id), L["bank"]["id"]
    a = _receipt(client, h, sid, L, 15000, "2026-10-01",
                 "Received from A Wing 2101 (Pravin Krishna Rawool) vide Bank Transfer Ref. 615155222331")
    b = _receipt(client, h, sid, L, 15000, "2026-10-01", "Received from A Wing 302 (Shivangini Girish Mistry) vide UPI")
    c = _receipt(client, h, sid, L, 15000, "2026-10-02", "Received from B Wing 505 (Harishchandra Salunke) vide UPI")
    csv = ("Date,Description,Amount,Reference\n"
           "2026-10-01,UPI/ CR/ 615155222331/ ICIC/ SOMEONE ELSE/ x@ptyes,15000.00,77496874\n"
           "2026-10-01,NEFT/SHIVANGINI GIRISH MISTRY/HDFC0000572,15000.00,77407422\n"
           "2026-10-02,UPI/ CR/ 664167583870/ UTIB/ HARISHCHANDRABABU SALUNKE/ h@okaxis,15000.00,77703773\n"
           "2026-10-03,UPI/ CR/ 627616809411/ SBIN/ NOBODY IN THE BOOKS,15000.00,77933769\n")
    assert _import(client, sid, h, csv, include_debits="true", bank_account_id=bank).status_code == 201

    result = _auto(client, h, sid, bank)
    assert result == {"matched": 3, "left_for_a_person": 1, "left_no_entry": 1, "left_more_than_one": 0}
    got = _cleared(client, h, sid, bank)
    assert got["UPI/ CR/ 615155222331/ ICIC/ SOMEONE ELSE/ x@ptyes"] == a["voucher_number"]          # by the UTR
    assert got["NEFT/SHIVANGINI GIRISH MISTRY/HDFC0000572"] == b["voucher_number"]                    # by the name
    assert got["UPI/ CR/ 664167583870/ UTIB/ HARISHCHANDRABABU SALUNKE/ h@okaxis"] == c["voucher_number"]
    assert got["UPI/ CR/ 627616809411/ SBIN/ NOBODY IN THE BOOKS"] is None
    # the suggestions for the row left over say nothing is waiting; for a matched one the books agree
    assert _brs(client, h, sid, "2026-10-31", bank)["deposits_not_cleared"] == []


def test_residents_online_payments_are_matched_by_their_own_utr_and_confirmed(client, db):
    society, flat, admin, manager, L = _books(client, db, "ar2")
    h, sid, bank = admin["headers"], str(society.id), L["bank"]["id"]
    subs = []
    for utr in ("UTR40011122", "UTR40033344"):                  # same flat, same amount, same day: only the UTR differs
        r = client.post(f"{BILLING}/online-payments", headers=manager["headers"], data={
            "flat_id": str(flat.id), "amount": "800.00", "payment_date": "2026-10-05", "payment_mode": "upi",
            "transaction_ref": utr}, files={"screenshot": ("u.jpg", io.BytesIO(b"\xff\xd8\xff\xe0x"), "image/jpeg")})
        assert r.status_code == 201, r.text
        subs.append(r.json())
    csv = ("Date,Description,Amount\n"
           "2026-10-05,UPI CR UTR40033344 RESIDENT,800.00\n"
           "2026-10-05,UPI CR UTR40011122 RESIDENT,800.00\n")
    assert _import(client, sid, h, csv, include_debits="true", bank_account_id=bank).status_code == 201
    assert _auto(client, h, sid, bank)["matched"] == 2
    for sub in subs:
        got = client.get(f"{BILLING}/online-payments/{sub['id']}", headers=manager["headers"]).json()
        assert got["status"] == "reconciled"
    rows = client.get(f"{API}/bank-reconciliation/{sid}/rows", params={"account_id": bank}, headers=h).json()
    assert {r["match_status"] for r in rows} == {"matched"}


def test_amount_and_date_alone_match_only_when_nothing_else_could_be_meant(client, db):
    society, _f, admin, _m, L = _books(client, db, "ar3")
    h, sid, bank = admin["headers"], str(society.id), L["bank"]["id"]
    one = _receipt(client, h, sid, L, 7777, "2026-10-01", "Hall booking")
    _receipt(client, h, sid, L, 4444, "2026-10-01", "Hall booking")
    _receipt(client, h, sid, L, 4444, "2026-10-02", "Hall booking")            # two lines the 4,444 row could be
    csv = ("Date,Description,Amount\n"
           "2026-10-02,CASH DEP,7777.00\n"                                    # one line, one row, within 3 days
           "2026-10-02,CASH DEP 2,4444.00\n"
           "2026-10-20,CASH DEP 3,9999.00\n")                                 # nothing of that amount in the books
    assert _import(client, sid, h, csv, include_debits="true", bank_account_id=bank).status_code == 201
    assert _auto(client, h, sid, bank) == {"matched": 1, "left_for_a_person": 2, "left_no_entry": 1,
                                           "left_more_than_one": 1}
    assert _cleared(client, h, sid, bank)["CASH DEP"] == one["voucher_number"]
