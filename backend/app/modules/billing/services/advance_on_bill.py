"""The advance a bill was (or will be) paid from, for the printed bill and the bill screen.

An advance is money paid on account before the bill. It is set off automatically when a bill is issued, oldest bill
first; this only reads what was set off (and, for a bill not yet issued, what will be), so the printed bill asks for
what is really left to pay. A payment made against the bill, or received after it, is not an advance."""
from datetime import date
from decimal import Decimal
from typing import NamedTuple, Optional

from sqlalchemy.orm import Session

from app.modules.billing.models.billing import BillStatus, MaintenanceBill, PaymentAllocation
from app.modules.billing.services.allocations import PaymentAllocator, payment_counts, unapplied

ZERO = Decimal("0.00")


class AdvanceRow(NamedTuple):
    reference: str                   # the receipt the advance came in on
    paid_on: Optional[date]
    received: Optional[Decimal]
    adjusted: Decimal                # taken by this bill (and the arrears printed on it)
    balance: Optional[Decimal]       # left of that receipt after this bill


class Advance(NamedTuple):
    amount: Decimal
    projected: bool                  # the bill is not issued yet: this is what issuing it will set off
    rows: list


def _money(v) -> Decimal:
    return Decimal(str(v or 0)).quantize(Decimal("0.01"))


def _when(bill: MaintenanceBill):
    return bill.bill_date, bill.created_at


def advance_on_bill(db: Session, bill: MaintenanceBill) -> Optional[Advance]:
    if bill.bill_status == BillStatus.CANCELLED:
        return None
    if bill.bill_status == BillStatus.GENERATED:
        return _projected(db, bill)

    takes: dict = {}
    allocations = (db.query(PaymentAllocation)
                   .filter(PaymentAllocation.flat_id == bill.flat_id, PaymentAllocation.released_at.is_(None))
                   .order_by(PaymentAllocation.created_at).all())
    for a in allocations:
        p, on = a.payment, a.bill
        if p is None or on is None or p.bill_id is not None or not payment_counts(p):
            continue
        if not (p.payment_date <= bill.bill_date or (bill.issued_at and p.created_at <= bill.issued_at)):
            continue
        # Set off on this bill, or, after it was made, on an earlier one whose dues it prints as arrears.
        in_arrears = (on.cycle_id != bill.cycle_id and on.bill_date <= bill.bill_date
                      and on.created_at < bill.created_at and a.created_at > bill.created_at)
        if on.id == bill.id or in_arrears:
            takes[p.id] = (p, takes.get(p.id, (p, ZERO))[1] + _money(a.amount))

    rows = []
    for p, taken in sorted(takes.values(), key=lambda t: (t[0].payment_date, t[0].created_at)):
        used = sum((_money(a.amount) for a in p.allocations
                    if a.is_live and a.bill is not None and _when(a.bill) <= _when(bill)), ZERO)
        rows.append(AdvanceRow(p.receipt_number, p.payment_date, _money(p.amount), taken,
                               max(_money(p.amount) - used, ZERO)))

    from app.modules.developer_advance.services.adjustment import AdjustmentEngine
    developer = sum((_money(a.amount) for a in AdjustmentEngine(db).live_for_bill(bill.id)), ZERO)
    if developer > 0:
        rows.append(AdvanceRow("Paid to developer", None, None, developer, None))

    amount = sum((r.adjusted for r in rows), ZERO)
    return Advance(amount, False, rows) if amount > 0 else None


def _projected(db: Session, bill: MaintenanceBill) -> Optional[Advance]:
    """What issuing the bill will take from the flat's advance, after the flat's older unissued bills have had theirs."""
    older = (db.query(MaintenanceBill)
             .filter(MaintenanceBill.flat_id == bill.flat_id, MaintenanceBill.id != bill.id,
                     MaintenanceBill.is_active == True,  # noqa: E712
                     MaintenanceBill.bill_status == BillStatus.GENERATED).all())
    skip = sum((_money(b.total_amount) for b in older if _when(b) < _when(bill)), ZERO)
    want = _money(bill.total_amount)
    rows = []
    for p in PaymentAllocator(db).credits(bill.flat_id):
        left = unapplied(p)
        gone = min(left, skip)
        skip -= gone
        left -= gone
        take = min(left, want)
        if take > 0:
            want -= take
            rows.append(AdvanceRow(p.receipt_number, p.payment_date, _money(p.amount), take, left - take))
    amount = sum((r.adjusted for r in rows), ZERO)
    return Advance(amount, True, rows) if amount > 0 else None
