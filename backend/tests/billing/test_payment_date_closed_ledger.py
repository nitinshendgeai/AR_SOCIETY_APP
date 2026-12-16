"""A payment's entry is cancelled and posted again when its date is corrected or a rejected payment is reinstated. If
the cash or bank ledger it was paid into has been closed, that must be refused up front, with everything left as it was:
the live entry, the payment, its allocations and its date. Never a 200 with the receipt missing from the books."""
from datetime import date, timedelta
from decimal import Decimal as D
from uuid import UUID

from app.modules.accounts.models.accounts import Account, Voucher
from app.modules.billing.models.billing import BillStatus, OnlinePaymentSubmission, PaymentAllocation
from tests.billing.test_issue_safety import B, Rig

OLD, NEW = date.today() - timedelta(days=3), date.today() - timedelta(days=1)


def _paid_into_a_custom_cash_ledger(client, db, tag):
    s = Rig(client, db, tag, 1).maintenance()
    cycle = s.cycle("Dates")
    assert s.generate(cycle).status_code == 200 and s.issue_all(cycle).status_code == 200
    anchor = db.query(Account).filter_by(society_id=s.society.id, system_key="cash").one()
    ledger = Account(society_id=s.society.id, group_id=anchor.group_id, name="Petty Cash Box", code="9100",
                     is_cash=True, is_active=True)
    db.add(ledger)
    db.commit()
    r = client.post(f"{B}/online-payments", headers=s.h, data={
        "flat_id": str(s.flats[0].id), "amount": "800.00", "payment_date": str(OLD), "payment_mode": "cash",
        "deposit_account_id": str(ledger.id)})
    assert r.status_code == 201, r.text
    return s, cycle, ledger, UUID(r.json()["id"])


def _facts(s, sub_id, cycle):
    s.db.expire_all()
    live = s.db.query(Voucher).filter_by(source_type="online_payment", source_id=sub_id, is_cancelled=False).all()
    cancelled = s.db.query(Voucher).filter_by(source_type="online_payment", source_id=sub_id, is_cancelled=True).count()
    sub = s.db.get(OnlinePaymentSubmission, sub_id)
    bill = s.bill(cycle)
    allocated = sum((a.amount for a in s.db.query(PaymentAllocation).filter_by(payment_id=sub_id, released_at=None)), D(0))
    return {"vouchers": [(v.id, v.voucher_date) for v in live], "cancelled": cancelled, "date": sub.payment_date,
            "status": sub.status.value, "allocated": allocated, "paid": bill.paid_amount, "outstanding": bill.outstanding,
            "bill_status": bill.bill_status, "pending": s.pending()[0]}


def _change(s, sub_id, day=NEW):
    return s.client.patch(f"{B}/online-payments/{sub_id}/date", headers=s.admin, json={"payment_date": str(day), "reason": "typo"})


def _set(s, sub_id, status):
    return s.client.patch(f"{B}/online-payments/{sub_id}/status", headers=s.h, json={"status": status, "review_notes": "check"})


def test_a_date_correction_with_an_open_ledger_replaces_the_entry_once(client, db):
    s, cycle, ledger, sub = _paid_into_a_custom_cash_ledger(client, db, "d1")
    before = _facts(s, sub, cycle)
    assert len(before["vouchers"]) == 1 and before["allocated"] == D("800.00") and before["outstanding"] == D("200.00")
    r = _change(s, sub)
    assert r.status_code == 200, r.text
    after = _facts(s, sub, cycle)
    assert after["date"] == NEW and len(after["vouchers"]) == 1 and after["vouchers"][0][1] == NEW
    assert after["vouchers"][0][0] != before["vouchers"][0][0] and after["cancelled"] == 1
    assert (after["allocated"], after["paid"], after["outstanding"], after["bill_status"], after["pending"]) == (
        D("800.00"), D("800.00"), D("200.00"), BillStatus.PARTIALLY_PAID, 0)
    s.assert_every_voucher_balances()


def test_a_date_correction_with_a_closed_ledger_is_refused_and_changes_nothing(client, db):
    s, cycle, ledger, sub = _paid_into_a_custom_cash_ledger(client, db, "d2")
    before = _facts(s, sub, cycle)
    s.close(str(ledger.id))
    r = _change(s, sub)
    assert r.status_code == 409 and "Petty Cash Box" in r.json()["detail"] and "Reopen" in r.json()["detail"]
    assert _facts(s, sub, cycle) == before                      # same live voucher (same id), date, allocations, balance
    s.assert_every_voucher_balances()


def test_after_reopening_the_ledger_the_same_date_correction_goes_through(client, db):
    s, cycle, ledger, sub = _paid_into_a_custom_cash_ledger(client, db, "d3")
    s.close(str(ledger.id))
    assert _change(s, sub).status_code == 409
    s.close(str(ledger.id), closed=False)
    assert _change(s, sub).status_code == 200
    after = _facts(s, sub, cycle)
    assert after["date"] == NEW and len(after["vouchers"]) == 1 and after["cancelled"] == 1
    assert (after["allocated"], after["outstanding"], after["pending"]) == (D("800.00"), D("200.00"), 0)


def test_reinstating_a_rejected_payment_with_a_closed_ledger_is_refused_and_changes_nothing(client, db):
    s, cycle, ledger, sub = _paid_into_a_custom_cash_ledger(client, db, "d4")
    assert _set(s, sub, "rejected").status_code == 200
    rejected = _facts(s, sub, cycle)
    assert rejected["status"] == "rejected" and rejected["vouchers"] == [] and rejected["allocated"] == 0
    assert rejected["outstanding"] == D("1000.00")
    s.close(str(ledger.id))
    r = _set(s, sub, "pending")
    assert r.status_code == 409 and "Reopen" in r.json()["detail"]
    assert _facts(s, sub, cycle) == rejected                    # still rejected, nothing allocated, no entry
    s.close(str(ledger.id), closed=False)
    assert _set(s, sub, "pending").status_code == 200
    back = _facts(s, sub, cycle)
    assert back["status"] != "rejected" and len(back["vouchers"]) == 1
    assert (back["allocated"], back["paid"], back["outstanding"], back["pending"]) == (D("800.00"), D("800.00"), D("200.00"), 0)
    s.assert_every_voucher_balances()


def test_an_ordinary_status_change_with_a_closed_ledger_keeps_the_entry_that_is_in_the_books(client, db):
    s, cycle, ledger, sub = _paid_into_a_custom_cash_ledger(client, db, "d5")
    before = _facts(s, sub, cycle)
    s.close(str(ledger.id))
    assert _set(s, sub, "reconciled").status_code == 200        # nothing is re-posted, so nothing is blocked
    after = _facts(s, sub, cycle)
    assert after["vouchers"] == before["vouchers"] and after["status"] == "reconciled"
