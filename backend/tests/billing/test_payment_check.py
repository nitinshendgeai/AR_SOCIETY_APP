"""Why a cycle's bills are paid, part paid or unpaid when advances were taken: each bill that still owes gets a reason."""
from decimal import Decimal
from uuid import UUID

from app.modules.billing.models.billing import MaintenanceBill, OnlinePaymentSubmission
from app.modules.billing.services.allocations import PaymentAllocator
from tests.billing.test_advance_import import _post, _row
from tests.billing.test_maintenance_billing import _charge, _cycle, _rig

B = "/api/v1/billing"


def _issued_cycle(client, h, society):
    _charge(client, h, society.id, amount="2500.00")
    cycle_id = _cycle(client, h, society.id).json()["id"]
    assert client.post(f"{B}/cycles/{cycle_id}/generate-bills", headers=h).status_code == 200
    assert client.post(f"{B}/cycles/{cycle_id}/issue-all", headers=h).status_code == 200
    return cycle_id


def _check(client, h, cycle_id):
    r = client.get(f"{B}/cycles/{cycle_id}/payment-check", headers=h)
    assert r.status_code == 200, r.text
    return r.json()


def test_a_full_advance_pays_the_bill_a_short_one_leaves_the_rest_and_no_advance_shows_why(client, db):
    society, flat1, flat2, manager, *_ = _rig(db, "pc1")
    h = manager["headers"]
    assert _post(client, h, [_row(2, "101", "6000"), _row(3, "102", "1000")], society=society).status_code == 200
    cycle_id = _issued_cycle(client, h, society)
    out = _check(client, h, cycle_id)
    assert out["summary"]["bills"] == 2 and out["summary"]["paid"] == 1 and out["summary"]["owing"] == 1
    [row] = out["bills"]
    assert row["flat_label"].endswith("102") and row["reason"] == "advance_short"
    assert row["paid"] == "1000.00" and row["outstanding"] == "1500.00" and row["received_on_flat"] == "1000.00"
    assert out["summary"]["by_reason"] == [
        {"reason": "advance_short", "text": row["reason_text"], "count": 1, "outstanding": "1500.00"}]


def test_flats_with_nothing_recorded_are_named_as_such(client, db):
    society, *_x, manager, _r, _o = _rig(db, "pc2")
    h = manager["headers"]
    cycle_id = _issued_cycle(client, h, society)
    out = _check(client, h, cycle_id)
    assert {r["reason"] for r in out["bills"]} == {"nothing_received"} and len(out["bills"]) == 2
    assert out["summary"]["paid"] == 0 and out["summary"]["by_reason"][0]["count"] == 2


def test_money_recorded_but_not_set_off_is_found_and_applying_advances_settles_it(client, db):
    society, flat1, _f2, manager, *_ = _rig(db, "pc3")
    h = manager["headers"]
    _post(client, h, [_row(2, "101", "6000")], society=society)
    cycle_id = _issued_cycle(client, h, society)
    sub = db.query(OnlinePaymentSubmission).filter_by(flat_id=flat1.id).one()
    PaymentAllocator(db).release_payment(sub, "test: undone", manager["user"])         # leaves the money unapplied
    db.commit()
    out = _check(client, h, cycle_id)
    row = next(r for r in out["bills"] if r["flat_id"] == str(flat1.id))
    assert row["reason"] == "not_set_off" and Decimal(row["not_set_off"]) == Decimal("6000.00")
    assert out["summary"]["by_reason"][0]["reason"] == "not_set_off"                    # what a click fixes comes first
    assert Decimal(out["summary"]["not_set_off_amount"]) == Decimal("6000.00")

    assert client.post(f"{B}/online-payments/society/{society.id}/apply", headers=h).status_code == 200
    db.expire_all()
    after = _check(client, h, cycle_id)
    assert all(r["flat_id"] != str(flat1.id) for r in after["bills"])
    assert db.query(MaintenanceBill).filter_by(flat_id=flat1.id, cycle_id=UUID(cycle_id)).one().outstanding == 0


def test_a_rejected_payment_is_the_reason_and_residents_cannot_look(client, db):
    society, flat1, _f2, manager, resident, _o = _rig(db, "pc4")
    h = manager["headers"]
    _post(client, h, [_row(2, "101", "6000")], society=society)
    cycle_id = _issued_cycle(client, h, society)
    sub = db.query(OnlinePaymentSubmission).filter_by(flat_id=flat1.id).one()
    r = client.patch(f"{B}/online-payments/{sub.id}/status", json={"status": "rejected", "review_notes": "bounced"},
                     headers=h)
    assert r.status_code == 200, r.text
    row = next(x for x in _check(client, h, cycle_id)["bills"] if x["flat_id"] == str(flat1.id))
    assert row["reason"] == "rejected"
    assert client.get(f"{B}/cycles/{cycle_id}/payment-check", headers=resident["headers"]).status_code == 403


def test_an_advance_entered_as_a_receipt_voucher_in_accounts_is_named(client, db):
    from datetime import date
    from tests.accounts.test_accounts import API, _ledgers
    society, flat1, _f2, manager, *_ = _rig(db, "pc5")
    h, sid = manager["headers"], str(society.id)
    L = _ledgers(client, h, sid)
    r = client.post(f"{API}/vouchers", headers=h, json={
        "society_id": sid, "voucher_type": "receipt", "voucher_date": str(date.today()),
        "entries": [{"account_id": L["bank"]["id"], "debit": "10000"},
                    {"account_id": L["members_dues"]["id"], "credit": "10000", "flat_id": str(flat1.id)}]})
    assert r.status_code == 201, r.text
    cycle_id = _issued_cycle(client, h, society)
    out = _check(client, h, cycle_id)
    reasons = {r["flat_id"]: r["reason"] for r in out["bills"]}
    assert reasons[str(flat1.id)] == "books_only_advance"
    assert out["summary"]["paid"] == 0 and len(out["bills"]) == 2


def test_converting_a_voucher_advance_sets_it_off_against_the_bills(client, db):
    from datetime import date
    from app.modules.billing.models.billing import MaintenanceBill
    from tests.accounts.test_accounts import API, _balance, _ledgers
    society, flat1, _f2, manager, *_ = _rig(db, "pc6")
    h, sid = manager["headers"], str(society.id)
    L = _ledgers(client, h, sid)
    assert client.post(f"{API}/vouchers", headers=h, json={
        "society_id": sid, "voucher_type": "receipt", "voucher_date": str(date.today()),
        "entries": [{"account_id": L["bank"]["id"], "debit": "10000"},
                    {"account_id": L["members_dues"]["id"], "credit": "10000", "flat_id": str(flat1.id)}]}).status_code == 201
    cycle_id = _issued_cycle(client, h, society)
    url = f"{B}/online-payments/society/{sid}/convert-voucher-advances"
    dry = client.post(url, params={"dry_run": "true"}, headers=h).json()
    assert len(dry["converted"]) == 1 and dry["converted"][0]["flat_label"].endswith("101") and db.query(OnlinePaymentSubmission).count() == 0

    out = client.post(url, headers=h)
    assert out.status_code == 200, out.text
    assert len(out.json()["converted"]) == 1 and out.json()["skipped"] == []
    db.expire_all()
    bill = db.query(MaintenanceBill).filter_by(cycle_id=UUID(cycle_id), flat_id=flat1.id).one()
    assert bill.bill_status.value == "paid" and Decimal(bill.outstanding) == 0
    assert _balance(client, h, sid, "bank") == 10000                        # the money is counted once
    assert client.post(url, headers=h).json()["converted"] == []            # nothing left to convert
    checked = _check(client, h, cycle_id)
    assert all(r["flat_id"] != str(flat1.id) for r in checked["bills"])


def test_a_voucher_advance_smaller_than_the_bill_is_still_named(client, db):
    from datetime import date
    from tests.accounts.test_accounts import API, _ledgers
    society, flat1, _f2, manager, *_ = _rig(db, "pc7")
    h, sid = manager["headers"], str(society.id)
    L = _ledgers(client, h, sid)
    assert client.post(f"{API}/vouchers", headers=h, json={
        "society_id": sid, "voucher_type": "receipt", "voucher_date": str(date.today()),
        "entries": [{"account_id": L["bank"]["id"], "debit": "1000"},
                    {"account_id": L["members_dues"]["id"], "credit": "1000", "flat_id": str(flat1.id)}]}).status_code == 201
    out = _check(client, h, _issued_cycle(client, h, society))
    assert {r["flat_id"]: r["reason"] for r in out["bills"]}[str(flat1.id)] == "books_only_advance"
