"""Editing an advance that was entered wrongly: only the society admin, only while nothing of it is set off against a
bill; the receipt voucher is cancelled and posted again from the corrected figures."""
from datetime import timedelta
from decimal import Decimal

from app.modules.billing.models.billing import OnlinePaymentSubmission, ReconciliationStatus
from app.modules.billing.services.allocations import PaymentAllocator
from tests.billing.test_advance_import import _post, _row
from tests.billing.test_maintenance_billing import _charge, _cycle, _rig
from tests.billing.test_payment_date_correction import PAY, _admin, _live_vouchers, _today
from tests.conftest import make_user, place_in


def _body(sub, **changes):
    body = {"payment_date": str(sub.payment_date), "amount": str(sub.amount), "payment_mode": sub.payment_mode.value,
            "transaction_ref": sub.transaction_ref, "bank_name": sub.bank_name, "notes": sub.notes,
            "reason": "Entered wrongly"}
    body.update(changes)
    return body


def _advance(client, db, tag, amount="15000"):
    society, flat1, _f2, manager, *_ = _rig(db, tag)
    old = _today() - timedelta(days=100)
    r = _post(client, manager["headers"], [_row(2, "101", amount, payment_date=str(old))], society=society)
    assert r.json()[0]["status"] == "recorded", r.text
    sub = db.query(OnlinePaymentSubmission).filter_by(flat_id=flat1.id).one()
    return society, flat1, manager, sub


def test_the_admin_edits_an_unadjusted_advance_and_the_books_follow(client, db):
    society, flat1, manager, sub = _advance(client, db, "pe1")
    admin = _admin(db, society, "pe1")
    [first] = _live_vouchers(db, sub.id)
    number, new = sub.receipt_number, _today() - timedelta(days=10)
    body = _body(sub, payment_date=str(new), amount="12500.00", payment_mode="cash")

    res = client.put(f"{PAY}/{sub.id}", json=body, headers=admin["headers"])
    assert res.status_code == 200, res.text
    db.expire_all()
    sub = db.get(OnlinePaymentSubmission, sub.id)
    assert (sub.payment_date, sub.amount, sub.receipt_number) == (new, Decimal("12500.00"), number)
    assert sub.status == ReconciliationStatus.RECONCILED                          # cash needs no bank statement
    [moved] = _live_vouchers(db, sub.id)
    assert moved.id != first.id and moved.voucher_date == new and moved.amount == Decimal("12500.00")
    db.refresh(first)
    assert first.is_cancelled and "Entered wrongly" in (first.cancel_reason or "")
    assert PaymentAllocator(db).advance(flat1.id) == Decimal("12500.00")


def test_notes_alone_leave_the_books_as_they_are(client, db):
    society, _flat, _manager, sub = _advance(client, db, "pe2")
    admin = _admin(db, society, "pe2")
    [first] = _live_vouchers(db, sub.id)
    res = client.put(f"{PAY}/{sub.id}", json=_body(sub, notes="For April to June"), headers=admin["headers"])
    assert res.status_code == 200, res.text
    assert res.json()["notes"] == "For April to June"
    assert [v.id for v in _live_vouchers(db, sub.id)] == [first.id]


def test_only_the_society_admin_may_edit(client, db):
    society, _flat, manager, sub = _advance(client, db, "pe3")
    committee = make_user(db, "chair@pdpe3.com", role="Chairman")
    place_in(db, committee, society)
    for who in (manager, committee):
        res = client.put(f"{PAY}/{sub.id}", json=_body(sub, amount="1.00"), headers=who["headers"])
        assert res.status_code == 403, res.text


def test_an_advance_already_adjusted_against_a_bill_is_refused(client, db):
    society, _flat, manager, sub = _advance(client, db, "pe4", amount="6000")
    admin = _admin(db, society, "pe4")
    h = manager["headers"]
    _charge(client, h, society.id, amount="2500.00")
    cycle_id = _cycle(client, h, society.id).json()["id"]
    assert client.post(f"/api/v1/billing/cycles/{cycle_id}/generate-bills", headers=h).status_code == 200
    assert client.post(f"/api/v1/billing/cycles/{cycle_id}/issue-all", headers=h).status_code == 200
    [before] = _live_vouchers(db, sub.id)

    res = client.put(f"{PAY}/{sub.id}", json=_body(sub, amount="100.00"), headers=admin["headers"])
    assert res.status_code == 409 and "already adjusted" in res.json()["detail"], res.text
    db.expire_all()
    assert db.get(OnlinePaymentSubmission, sub.id).amount == Decimal("6000.00")
    assert [v.id for v in _live_vouchers(db, sub.id)] == [before.id]
