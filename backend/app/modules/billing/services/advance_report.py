"""The advance report: for every flat, the advance received and what each month's bill took of it.

One row per flat. The first columns are the same for every flat — wing-flat, the advance received and the date(s) it
was paid — and then, for each billing cycle (month), what was billed, what has been adjusted against that bill and what
is still due. The same sheet shows paid / outstanding for each new month once its bills are generated, so it can be used
all year without a different report each month.

"Advance received" is the money recorded for the flat in Billing (Online Payments / Import advances) that stands: not
rejected, not deactivated. "Adjusted" on a bill is what has been set off against it (its paid amount); "advance left" is
the part of the received money not yet set off against any bill."""
from collections import defaultdict
from decimal import Decimal
from typing import Dict, List, Optional
from uuid import UUID

from sqlalchemy.orm import Session, joinedload

from app.modules.billing.models.billing import BillStatus, BillingCycle, MaintenanceBill, OnlinePaymentSubmission
from app.modules.billing.services.allocations import payment_counts, unapplied
from app.modules.billing.services.bill_pdf import flat_label, member_name

ZERO = Decimal("0.00")


def _m(v) -> Decimal:
    return Decimal(str(v or 0)).quantize(Decimal("0.01"))


def advance_report(db: Session, society_id: UUID, wing: Optional[str] = None) -> dict:
    bills: List[MaintenanceBill] = (
        db.query(MaintenanceBill).options(joinedload(MaintenanceBill.flat), joinedload(MaintenanceBill.cycle))
        .filter(MaintenanceBill.society_id == society_id, MaintenanceBill.is_active == True,  # noqa: E712
                MaintenanceBill.bill_status != BillStatus.CANCELLED).all())
    subs: List[OnlinePaymentSubmission] = (
        db.query(OnlinePaymentSubmission).options(joinedload(OnlinePaymentSubmission.flat))
        .filter(OnlinePaymentSubmission.society_id == society_id, OnlinePaymentSubmission.is_active == True)  # noqa: E712
        .all())
    subs = [s for s in subs if payment_counts(s)]

    cycles: Dict[UUID, BillingCycle] = {b.cycle_id: b.cycle for b in bills if b.cycle is not None}
    months = sorted(cycles.values(), key=lambda c: (c.cycle_start, c.created_at))
    flats = {b.flat_id: b.flat for b in bills if b.flat is not None}
    flats.update({s.flat_id: s.flat for s in subs if s.flat is not None})

    paid_by_flat: Dict[UUID, List[OnlinePaymentSubmission]] = defaultdict(list)
    for s in subs:
        paid_by_flat[s.flat_id].append(s)
    bills_by_flat: Dict[UUID, Dict[UUID, MaintenanceBill]] = defaultdict(dict)
    for b in bills:
        bills_by_flat[b.flat_id][b.cycle_id] = b

    rows = []
    for fid, flat in flats.items():
        if wing and not (flat.wing and flat.wing.name == wing):
            continue
        pays = sorted(paid_by_flat.get(fid, []), key=lambda s: (s.payment_date, s.created_at))
        received = sum((_m(s.amount) for s in pays), ZERO)
        left = sum((unapplied(s) for s in pays), ZERO)
        per_month, billed_t, adjusted_t, due_t = {}, ZERO, ZERO, ZERO
        for c in months:
            b = bills_by_flat.get(fid, {}).get(c.id)
            if b is None:
                continue
            billed, adjusted = _m(b.total_amount), _m(b.paid_amount)
            due = _m(b.outstanding)
            per_month[str(c.id)] = {"billed": str(billed), "adjusted": str(adjusted), "due": str(due),
                                    "issued": b.bill_status != BillStatus.GENERATED}
            billed_t += billed
            adjusted_t += adjusted
            due_t += due
        rows.append({
            "flat_id": str(fid), "flat_label": flat_label(flat), "member_name": member_name(flat),
            "advance_amount": str(received), "advance_dates": [s.payment_date.isoformat() for s in pays],
            "advance_left": str(left), "months": per_month,
            "total_billed": str(billed_t), "total_adjusted": str(adjusted_t), "total_due": str(due_t),
        })

    import re
    key = lambda r: [int(p) if p.isdigit() else p.lower() for p in re.split(r"(\d+)", r["flat_label"])]
    rows.sort(key=key)
    total = lambda f: str(sum((Decimal(r[f]) for r in rows), ZERO))
    month_totals = {}
    for c in months:
        cells = [r["months"][str(c.id)] for r in rows if str(c.id) in r["months"]]
        month_totals[str(c.id)] = {k: str(sum((Decimal(x[k]) for x in cells), ZERO)) for k in ("billed", "adjusted", "due")}
    return {
        "wing": wing,
        "wings": sorted({f.wing.name for f in flats.values() if f.wing}, key=lambda s: [int(p) if p.isdigit() else p.lower() for p in re.split(r"(\d+)", s)]),
        "months": [{"cycle_id": str(c.id), "label": c.name, "start": c.cycle_start.isoformat()} for c in months],
        "rows": rows,
        "totals": {"advance_amount": total("advance_amount"), "advance_left": total("advance_left"),
                   "total_billed": total("total_billed"), "total_adjusted": total("total_adjusted"),
                   "total_due": total("total_due"), "months": month_totals},
    }
