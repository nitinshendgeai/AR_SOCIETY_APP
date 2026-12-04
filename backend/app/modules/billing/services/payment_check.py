"""Why a cycle's bills are paid, part paid or unpaid.

A bill is settled by payments recorded against its flat (an advance, or a payment made later), set off oldest bill
first. So a bill that is not paid has one of a few reasons, which this names for every bill of the cycle that still
owes something, so the person looking at the list does not have to open each flat's payments to find out:

- nothing_received    no advance or payment is recorded for the flat (or only rejected ones)
- advance_short       something was set off but the bill is more than that
- set_off_elsewhere   the flat's payments exist but are already set off against other bills (an older one first)
- not_set_off         a payment is recorded with money left that was not set off against this open bill: an action
                      ("Apply advances") settles it
- rejected            the only payments on the flat were rejected
- books_only_advance  the advance was entered in Accounts as a Receipt voucher on Members' Dues, not recorded as a
                      payment in Billing: the books show the flat in credit but Billing has nothing to set off;
                      "Convert" (voucher_advances.py) records it as a Billing payment and sets it off
"""
from decimal import Decimal
from typing import Dict, List
from uuid import UUID

from sqlalchemy.orm import Session

from app.modules.billing.models.billing import BillStatus, MaintenanceBill, OnlinePaymentSubmission, ReconciliationStatus
from app.modules.billing.services.allocations import OPEN_STATUSES, allocated, payment_counts, unapplied
from app.modules.billing.services.bill_pdf import flat_label, member_name

ZERO = Decimal("0.00")

REASONS = {
    "not_set_off": "A payment is recorded for this flat with money not yet set off: use Apply advances",
    "books_only_advance": "The advance was entered as a Receipt voucher in Accounts, not as a payment in Billing: "
                          "use Convert to record it in Billing so it is set off",
    "advance_short": "What was received covers only part of this bill",
    "set_off_elsewhere": "The flat's payments are already set off against its other bills",
    "rejected": "The only payments recorded for this flat were rejected",
    "nothing_received": "No advance or payment is recorded for this flat",
}
# the order the reasons are listed in: what can be fixed by a click first
ORDER = list(REASONS)


def payment_check(db: Session, cycle_id: UUID) -> dict:
    bills: List[MaintenanceBill] = (db.query(MaintenanceBill)
                                    .filter(MaintenanceBill.cycle_id == cycle_id, MaintenanceBill.is_active == True)  # noqa: E712
                                    .all())
    live = [b for b in bills if b.bill_status != BillStatus.CANCELLED]
    flat_ids = {b.flat_id for b in live}
    subs_by_flat: Dict[UUID, List[OnlinePaymentSubmission]] = {}
    if flat_ids:
        for s in db.query(OnlinePaymentSubmission).filter(OnlinePaymentSubmission.flat_id.in_(flat_ids),
                                                          OnlinePaymentSubmission.is_active == True):  # noqa: E712
            subs_by_flat.setdefault(s.flat_id, []).append(s)

    books_ahead: Dict[UUID, Decimal] = {}
    if live:
        from app.modules.accounts.services.accounts_service import AccountsService
        for r in AccountsService(db).member_balances(live[0].society_id):
            if r["advance"] > 0:
                books_ahead[r["flat"].id] = Decimal(r["advance"])

    rows, by_reason = [], {}
    for b in live:
        if b.bill_status not in OPEN_STATUSES or Decimal(b.outstanding or 0) <= 0:
            continue
        subs = subs_by_flat.get(b.flat_id, [])
        counted = [s for s in subs if payment_counts(s)]
        received = sum((Decimal(s.amount) for s in counted), ZERO)
        left = sum((unapplied(s) for s in counted), ZERO)
        on_this = Decimal(b.paid_amount or 0)
        if left > 0:
            code = "not_set_off"
        elif books_ahead.get(b.flat_id, ZERO) > 0:
            code = "books_only_advance"
        elif on_this > 0:
            code = "advance_short"
        elif received > 0:
            code = "set_off_elsewhere"
        elif any(s.status == ReconciliationStatus.REJECTED for s in subs):
            code = "rejected"
        else:
            code = "nothing_received"
        flat = b.flat
        outstanding = Decimal(b.outstanding)
        rows.append({
            "bill_id": str(b.id), "invoice_number": b.invoice_number, "flat_id": str(b.flat_id),
            "flat_label": flat_label(flat) if flat else "",
            "member_name": member_name(flat) if flat else "",
            "bill_status": b.bill_status.value, "total": str(Decimal(b.total_amount)),
            "paid": str(on_this), "outstanding": str(outstanding),
            "received_on_flat": str(received), "not_set_off": str(left),
            "reason": code, "reason_text": REASONS[code],
        })
        slot = by_reason.setdefault(code, {"count": 0, "outstanding": ZERO})
        slot["count"] += 1
        slot["outstanding"] += outstanding
    rows.sort(key=lambda r: (ORDER.index(r["reason"]), r["flat_label"]))
    paid = sum(1 for b in live if b.bill_status == BillStatus.PAID)
    return {
        "cycle_id": str(cycle_id),
        "summary": {
            "bills": len(live), "paid": paid, "owing": len(rows),
            "by_reason": [{"reason": c, "text": REASONS[c], "count": by_reason[c]["count"],
                           "outstanding": str(by_reason[c]["outstanding"])} for c in ORDER if c in by_reason],
            "not_set_off_amount": str(sum((Decimal(r["not_set_off"]) for r in rows), ZERO)),
        },
        "bills": rows,
    }
