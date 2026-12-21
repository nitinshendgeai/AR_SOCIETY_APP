"""Duplicate check: likely duplicates are found, highlighted for everyone who sees the registers, and reversed (never
deleted) by a Society Admin only."""
from datetime import date

from tests.accounts.test_accounts import _ledgers
from tests.billing.test_maintenance_billing import _rig
from tests.conftest import make_user, place_in

D = "/api/v1/duplicates"
PAY = "/api/v1/billing/online-payments"


def _admin(db, society, tag):
    return place_in(db, make_user(db, f"dup.{tag}@t.com", role="Society Admin"), society)


def _pay(client, h, flat, amount="2500.00", ref=None, day=None, **extra):
    data = {"flat_id": str(flat.id), "amount": amount, "payment_date": str(day or date.today()),
            "payment_mode": "cheque" if ref else "cash", **extra}
    if ref:
        data["transaction_ref"] = ref
    r = client.post(PAY, data=data, headers=h)
    assert r.status_code == 201, r.text
    return r.json()


def test_same_payment_entered_twice_is_confirmed_and_flagged_for_every_reader(client, db):
    society, flat1, flat2, manager, resident, _o = _rig(db, "dp1")
    admin, h = _admin(db, society, "dp1"), manager["headers"]
    a = _pay(client, h, flat1, ref="UTR100")
    b = _pay(client, h, flat1, ref="UTR100")
    _pay(client, h, flat2, ref="UTR200")                              # a different flat: not a duplicate
    groups = client.get(f"{D}/{society.id}", headers=admin["headers"]).json()["groups"]
    assert len(groups) == 1 and groups[0]["level"] == "confirmed"
    assert {e["id"] for e in groups[0]["entries"]} == {a["id"], b["id"]}
    flags = client.get(f"{D}/{society.id}/flags", headers=h).json()   # the manager sees the highlight
    assert flags["payment"] == {a["id"]: "confirmed", b["id"]: "confirmed"}


def test_same_amount_and_day_without_a_reference_is_only_possible(client, db):
    society, flat1, _f2, manager, *_ = _rig(db, "dp2")
    admin, h = _admin(db, society, "dp2"), manager["headers"]
    _pay(client, h, flat1)
    _pay(client, h, flat1)
    g = client.get(f"{D}/{society.id}", headers=admin["headers"]).json()["groups"]
    assert [x["level"] for x in g] == ["possible"]


def test_only_a_society_admin_can_see_the_groups_or_reverse(client, db):
    society, flat1, _f2, manager, resident, _o = _rig(db, "dp3")
    admin, h = _admin(db, society, "dp3"), manager["headers"]
    a = _pay(client, h, flat1, ref="U1"); _pay(client, h, flat1, ref="U1")
    body = {"entity_type": "payment", "entity_id": a["id"], "reason": "Entered twice"}
    for who in (manager, resident):
        assert client.get(f"{D}/{society.id}", headers=who["headers"]).status_code == 403
        assert client.post(f"{D}/{society.id}/reverse", json=body, headers=who["headers"]).status_code == 403
        assert client.post(f"{D}/{society.id}/mark", json=body, headers=who["headers"]).status_code == 403
    assert client.get(f"{D}/{society.id}/flags", headers=resident["headers"]).status_code == 403
    assert client.post(f"{D}/{society.id}/reverse", json={**body, "reason": "x"}, headers=admin["headers"]).status_code == 422


def test_reversing_a_duplicate_payment_keeps_it_on_record_and_frees_the_bill(client, db):
    from app.modules.billing.models.billing import OnlinePaymentSubmission
    society, flat1, _f2, manager, *_ = _rig(db, "dp4")
    admin, h = _admin(db, society, "dp4"), manager["headers"]
    a = _pay(client, h, flat1, ref="U9"); b = _pay(client, h, flat1, ref="U9")
    r = client.post(f"{D}/{society.id}/reverse", headers=admin["headers"],
                    json={"entity_type": "payment", "entity_id": b["id"], "reason": "Entered twice"})
    assert r.status_code == 200, r.text
    db.expire_all()
    rows = {str(p.id): p for p in db.query(OnlinePaymentSubmission).filter(OnlinePaymentSubmission.society_id == society.id)}
    assert len(rows) == 2 and rows[b["id"]].status.value == "rejected" and rows[a["id"]].status.value != "rejected"
    assert client.get(f"{D}/{society.id}", headers=admin["headers"]).json()["groups"] == []     # one live entry left
    again = client.post(f"{D}/{society.id}/reverse", headers=admin["headers"],
                        json={"entity_type": "payment", "entity_id": b["id"], "reason": "Again"})
    assert again.status_code == 409


def test_not_a_duplicate_stops_the_flag_and_can_be_taken_back(client, db):
    society, flat1, _f2, manager, *_ = _rig(db, "dp5")
    admin, h = _admin(db, society, "dp5"), manager["headers"]
    a = _pay(client, h, flat1, ref="U5"); _pay(client, h, flat1, ref="U5")
    ref = {"entity_type": "payment", "entity_id": a["id"]}
    assert client.post(f"{D}/{society.id}/dismiss", json={**ref, "reason": "Two real payments"},
                       headers=admin["headers"]).status_code == 200
    assert client.get(f"{D}/{society.id}", headers=admin["headers"]).json()["groups"] == []
    assert client.post(f"{D}/{society.id}/unmark", json=ref, headers=admin["headers"]).status_code == 200
    assert len(client.get(f"{D}/{society.id}", headers=admin["headers"]).json()["groups"]) == 1


def test_an_admin_can_mark_a_voucher_and_reverse_it(client, db):
    society, *_, manager, _res, _o = _rig(db, "dp6")
    admin, h, sid = _admin(db, society, "dp6"), manager["headers"], str(society.id)
    L = _ledgers(client, h, sid)
    v = client.post("/api/v1/accounts/vouchers", headers=h, json={
        "society_id": sid, "voucher_type": "payment", "voucher_date": "2026-09-15", "narration": "Bill",
        "entries": [{"account_id": L["electricity"]["id"], "debit": "8450"},
                    {"account_id": L["bank"]["id"], "credit": "8450"}]}).json()
    ref = {"entity_type": "voucher", "entity_id": v["id"]}
    assert client.post(f"{D}/{sid}/mark", json={**ref, "reason": "Entered twice"}, headers=admin["headers"]).status_code == 200
    assert client.get(f"{D}/{sid}/flags", headers=h).json()["voucher"] == {v["id"]: "marked"}
    r = client.post(f"{D}/{sid}/reverse", json={**ref, "reason": "Duplicate of PV/1"}, headers=admin["headers"])
    assert r.status_code == 200, r.text
    after = client.get(f"/api/v1/accounts/vouchers/{v['id']}", headers=h).json()
    assert after["is_cancelled"] is True
    assert client.get(f"{D}/{sid}/flags", headers=h).json()["voucher"] == {}


def test_a_voucher_posted_from_a_payment_is_reversed_through_the_payment(client, db):
    from app.modules.accounts.models.accounts import Voucher
    society, flat1, _f2, manager, *_ = _rig(db, "dp7")
    admin, h = _admin(db, society, "dp7"), manager["headers"]
    _pay(client, h, flat1, ref="U7")
    v = db.query(Voucher).filter(Voucher.society_id == society.id, Voucher.source_type.isnot(None)).first()
    assert v is not None
    r = client.post(f"{D}/{society.id}/reverse", headers=admin["headers"],
                    json={"entity_type": "voucher", "entity_id": str(v.id), "reason": "Duplicate"})
    assert r.status_code == 409 and "instead" in r.json()["detail"]


def test_nothing_crosses_a_society(client, db):
    society, flat1, _f2, manager, *_ = _rig(db, "dp8")
    other, oflat, _f, omanager, *_ = _rig(db, "dp9")
    admin, oadmin = _admin(db, society, "dp8"), _admin(db, other, "dp9")
    p = _pay(client, omanager["headers"], oflat, ref="OU1")
    body = {"entity_type": "payment", "entity_id": p["id"], "reason": "Entered twice"}
    assert client.post(f"{D}/{society.id}/reverse", json=body, headers=admin["headers"]).status_code == 404
    assert client.get(f"{D}/{other.id}", headers=admin["headers"]).status_code == 403
    assert client.post(f"{D}/{other.id}/reverse", json=body, headers=admin["headers"]).status_code == 403
    assert oadmin["user"].society_id == other.id


def test_duplicate_vendor_bills_and_payments_are_found_and_the_bill_can_be_cancelled(client, db):
    society, _f1, _f2, manager, *_ = _rig(db, "dp10")
    admin, sid = _admin(db, society, "dp10"), str(society.id)
    ah = admin["headers"]
    vendor = client.post("/api/v1/vendors/", headers=ah, json={
        "society_id": sid, "company_name": "CleanPro", "mobile": "9876543210", "category": "housekeeping"}).json()["id"]
    def bill(no):
        r = client.post("/api/v1/vendors/invoices", headers=ah, json={
            "society_id": sid, "vendor_id": vendor, "invoice_number": no, "invoice_date": str(date.today()),
            "amount": "10000.00", "gst_amount": "0", "total_amount": "10000.00"})
        assert r.status_code == 201, r.text
        return r.json()["id"]
    a, b = bill("INV-A"), bill("INV-B")                                 # same vendor, amount and day; numbers differ
    g = client.get(f"{D}/{sid}", headers=ah).json()["groups"]
    assert [x["level"] for x in g] == ["possible"] and {e["id"] for e in g[0]["entries"]} == {a, b}
    r = client.post(f"{D}/{sid}/reverse", headers=ah,
                    json={"entity_type": "vendor_invoice", "entity_id": b, "reason": "Entered twice"})
    assert r.status_code == 200, r.text
    assert client.get(f"{D}/{sid}", headers=ah).json()["groups"] == []


def test_the_receipts_register_calls_out_duplicates_on_screen_and_in_the_export(client, db):
    society, flat1, flat2, manager, *_ = _rig(db, "dp11")
    h = manager["headers"]
    _pay(client, h, flat2, ref="Z1")
    url = f"/api/v1/accounts/registers/receipts/{society.id}"
    reg = client.get(url, headers=h).json()
    assert "duplicate" not in [c["key"] for c in reg["columns"]]                  # nothing flagged: no extra column
    a = _pay(client, h, flat1, ref="Z2"); _pay(client, h, flat1, ref="Z2")
    reg = client.get(url, headers=h).json()
    assert "duplicate" in [c["key"] for c in reg["columns"]]
    assert sorted(r["duplicate"] for r in reg["rows"]) == ["", "Duplicate", "Duplicate"]
    csv = client.get(url + "?format=csv", headers=h)
    assert csv.status_code == 200 and "Duplicate?" in csv.text


def test_a_reversed_receipt_leaves_the_receipts_register_unless_rejected_is_chosen(client, db):
    society, flat1, _f2, manager, *_ = _rig(db, "dp12")
    admin, h = _admin(db, society, "dp12"), manager["headers"]
    _pay(client, h, flat1, ref="K1"); b = _pay(client, h, flat1, ref="K1")
    url = f"/api/v1/accounts/registers/receipts/{society.id}"
    assert len(client.get(url, headers=h).json()["rows"]) == 2
    assert client.post(f"{D}/{society.id}/reverse", headers=admin["headers"],
                       json={"entity_type": "payment", "entity_id": b["id"], "reason": "Entered twice"}).status_code == 200
    reg = client.get(url, headers=h).json()
    assert [r["receipt_no"] for r in reg["rows"]] == [_pay_no(client, h, society, b["id"], reg)]
    assert {t["label"]: t["value"] for t in reg["totals"]}["Receipts"] == "1"
    assert {t["label"]: t["value"] for t in reg["totals"]}["Received Rs."] == "2500.00"
    shown = client.get(url + "?status=rejected", headers=h).json()
    assert [r["status"] for r in shown["rows"]] == ["Rejected"]


def _pay_no(client, h, society, reversed_id, reg):
    """The receipt number of the payment that was NOT reversed."""
    rejected = client.get(f"/api/v1/accounts/registers/receipts/{society.id}?status=rejected", headers=h).json()["rows"]
    return next(r["receipt_no"] for r in client.get(f"/api/v1/accounts/registers/receipts/{society.id}", headers=h).json()["rows"]
                if r["receipt_no"] not in {x["receipt_no"] for x in rejected})
