"""Automatic settlement of maintenance bills from developer advances.

Runs right after a bill is posted to the books (BillingService._issue). For a bill that is issued, posted, not
cancelled and still owing, it settles — oldest advance first — as much as the flat's approved-and-posted advances
whose period covers the bill's period can pay:

    Dr Resident – Maintenance Advance Liability (flat)
    Cr Members' Dues (flat)                        — a Journal; no bank or cash entry, no receipt

The developer's recoverable is deliberately untouched: it falls only when the developer pays (or an authorised
settlement is posted). The adjustment is a DeveloperAdvanceAdjustment, reversed (never deleted) when the bill is
cancelled or someone corrects it.

Safety: the candidate advances are read with a row lock (SELECT … FOR UPDATE on PostgreSQL) and re-read fresh, the
adjustment has a unique idempotency key and a unique live (bill, advance) pair, and the whole thing runs in a savepoint,
so two simultaneous requests cannot spend an advance twice and a failure leaves no partial posting."""
import logging
from datetime import date, datetime
from decimal import Decimal
from typing import List, Optional
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.audit_log import AuditAction
from app.models.resident import Resident
from app.models.user import User
from app.modules.accounts.models.accounts import Voucher
from app.modules.billing.models.billing import BillStatus, MaintenanceBill
from app.modules.billing.services.bill_locks import lock_bills
from app.modules.developer_advance.models.developer_advance import (
    ACTIVE_STATUSES, FULLY_ADJUSTED, MV_ADJUSTMENT, MV_ADJUSTMENT_REVERSAL, PARTIALLY_ADJUSTED, POSTED,
    DeveloperAdvanceAdjustment, DeveloperAdvanceRecord,
)
from app.modules.developer_advance.services.batches import scoped
from app.modules.developer_advance.services.common import ZERO, audit, flat_label, money, record_event
from app.modules.developer_advance.services.ledger import SRC_ADJUSTMENT, AdvanceLedger
from app.utils.local_time import society_today

logger = logging.getLogger(__name__)

OPEN_STATUSES = (BillStatus.ISSUED, BillStatus.PARTIALLY_PAID, BillStatus.OVERDUE)
SETTLEMENT_METHOD = "DEVELOPER_ADVANCE_ADJUSTMENT"
NOTICE = ("This maintenance demand has been settled against an advance previously paid to the developer. "
          "No new payment was received by the society for this adjustment.")


def bill_period(bill: MaintenanceBill):
    """The days the bill charges for: its own period, else its billing cycle's."""
    start = bill.period_start or (bill.cycle.cycle_start if bill.cycle else bill.bill_date)
    end = bill.period_end or (bill.cycle.cycle_end if bill.cycle else bill.bill_date)
    return start, end


class _Spent(Exception):
    """The advance no longer has the money (someone else spent it first)."""


class AdjustmentEngine:

    def __init__(self, db: Session):
        self.db = db
        self.ledger = AdvanceLedger(db)

    # ── eligibility ───────────────────────────────────────────────────────────

    def _bill_is_adjustable(self, bill: MaintenanceBill) -> Optional[str]:
        """None when the bill can be settled now, else why not."""
        if bill.bill_status not in OPEN_STATUSES:
            return f"bill is {bill.bill_status.value}"
        if money(bill.outstanding) <= 0:
            return "nothing is outstanding"
        from app.modules.accounts.services.postings import AccountPostings
        if AccountPostings(self.db).active_voucher("maintenance_bill", bill.id) is None:
            return "the bill is not posted to the books"
        return None

    def candidates(self, bill: MaintenanceBill, lock: bool = True) -> List[DeveloperAdvanceRecord]:
        """The flat's advances that may pay this bill, oldest payment first: posted, with money left, covering the bill's
        whole period, with the resident on record still in the flat."""
        start, end = bill_period(bill)
        q = (self.db.query(DeveloperAdvanceRecord)
             .filter(DeveloperAdvanceRecord.society_id == bill.society_id,
                     DeveloperAdvanceRecord.flat_id == bill.flat_id,
                     DeveloperAdvanceRecord.status.in_(ACTIVE_STATUSES),
                     DeveloperAdvanceRecord.remaining_amount > 0,
                     DeveloperAdvanceRecord.needs_owner_review == False,  # noqa: E712
                     DeveloperAdvanceRecord.start_period <= start,
                     DeveloperAdvanceRecord.end_period >= end)
             .order_by(DeveloperAdvanceRecord.original_payment_date, DeveloperAdvanceRecord.created_at,
                       DeveloperAdvanceRecord.id))
        if lock:
            q = q.with_for_update().populate_existing()
        out = []
        for rec in q.all():
            if rec.resident_id is not None:
                res = self.db.get(Resident, rec.resident_id)
                if res is None or not res.is_active or res.flat_id != rec.flat_id:
                    rec.needs_owner_review = True      # ownership/occupancy changed: held until a person confirms
                    record_event(self.db, rec.society_id, "record", rec.id, "held_for_owner_review", None, None, rec.status,
                                 "The resident on record is no longer in the flat")
                    continue
            out.append(rec)
        return out

    # ── adjusting ─────────────────────────────────────────────────────────────

    def adjust_bill(self, bill: MaintenanceBill, user: Optional[User] = None, request=None) -> List[DeveloperAdvanceAdjustment]:
        """Settle what can be settled; returns the adjustments made (none when nothing is eligible or already done)."""
        if user is not None:
            scoped(user, bill.society_id)
        bill = lock_bills(self.db, [bill.id]).get(bill.id, bill)      # lock, then judge the bill on committed values
        if self._bill_is_adjustable(bill) is not None:
            return []
        made: List[DeveloperAdvanceAdjustment] = []
        for rec in self.candidates(bill):
            left = money(bill.outstanding)
            if left <= 0:
                break
            adj = self._adjust(bill, rec, min(left, money(rec.remaining_amount)), user, request)
            if adj is not None:
                made.append(adj)
        return made

    def _adjust(self, bill: MaintenanceBill, rec: DeveloperAdvanceRecord, amount: Decimal, user: Optional[User],
                request) -> Optional[DeveloperAdvanceAdjustment]:
        if amount <= 0:
            return None
        live = self.db.query(DeveloperAdvanceAdjustment.id).filter(
            DeveloperAdvanceAdjustment.bill_id == bill.id, DeveloperAdvanceAdjustment.advance_id == rec.id,
            DeveloperAdvanceAdjustment.reversed_at.is_(None)).first()
        if live:                       # already adjusted from this advance: running twice changes nothing
            return None
        generation = self.db.query(func.count(DeveloperAdvanceAdjustment.id)).filter(
            DeveloperAdvanceAdjustment.bill_id == bill.id, DeveloperAdvanceAdjustment.advance_id == rec.id).scalar() or 0
        before = money(bill.outstanding)
        flat = bill.flat
        adj = DeveloperAdvanceAdjustment(
            society_id=bill.society_id, advance_id=rec.id, bill_id=bill.id, flat_id=bill.flat_id,
            resident_id=bill.resident_id or rec.resident_id, developer_id=rec.developer_id, amount=amount,
            adjusted_on=society_today(self.db, bill.society_id), outstanding_before=before,
            outstanding_after=before - amount, idempotency_key=f"{bill.id}:{rec.id}:{generation}",
            created_by=user.id if user else None)
        try:
            with self.db.begin_nested():
                # The advance is spent with ONE guarded statement (… SET remaining = remaining − x WHERE remaining ≥ x):
                # the database serialises concurrent requests on the row, so the second sees the reduced balance and is
                # refused rather than spending the same money twice. Then the unique keys guard the adjustment itself.
                spent = (self.db.query(DeveloperAdvanceRecord)
                         .filter(DeveloperAdvanceRecord.id == rec.id, DeveloperAdvanceRecord.remaining_amount >= amount,
                                 DeveloperAdvanceRecord.status.in_(ACTIVE_STATUSES))
                         .update({DeveloperAdvanceRecord.remaining_amount: DeveloperAdvanceRecord.remaining_amount - amount},
                                 synchronize_session=False))
                if spent != 1:
                    raise _Spent()
                self.db.add(adj)
                self.db.flush()
        except _Spent:
            self.db.refresh(rec)
            logger.info("[developer_advance] advance %s has no money left for %s", rec.id, bill.invoice_number)
            return None
        except IntegrityError:
            self.db.refresh(rec)
            logger.info("[developer_advance] adjustment %s already exists", adj.idempotency_key)
            return None
        self.db.refresh(rec)
        lines = [self.ledger.liab_line(flat, bill.society_id, debit=amount,
                                       narration=f"Developer advance {rec.payment_reference or ''} applied to {bill.invoice_number}"),
                 self.ledger.dues_line(flat, bill.society_id, credit=amount,
                                       narration=f"Settled from developer advance — {bill.invoice_number}")]
        # Never dated before the advance itself was recognised, so the liability is never debited before it is credited.
        opened = self.db.query(Voucher.voucher_date).filter(Voucher.id == rec.opening_voucher_id).scalar()
        on = max(bill.bill_date, opened) if opened else bill.bill_date
        voucher = self.ledger.post(
            bill.society_id, "journal", on, lines,
            narration=(f"Maintenance {bill.invoice_number} of {flat_label(flat)} settled against developer advance "
                       f"{rec.payment_reference or rec.id} (no receipt)"),
            reference=bill.invoice_number, source_type=SRC_ADJUSTMENT, source_id=adj.id, user=user, shift_if_closed=True)
        adj.voucher_id = voucher.id
        self._apply_to_bill(bill, amount, +1, user)
        rec.status = FULLY_ADJUSTED if money(rec.remaining_amount) <= 0 else PARTIALLY_ADJUSTED
        self.ledger.move(rec, voucher, MV_ADJUSTMENT, liability=-amount, bill_id=bill.id, source_type=SRC_ADJUSTMENT,
                         source_id=adj.id, reference=bill.invoice_number, user=user)
        record_event(self.db, bill.society_id, "adjustment", adj.id, "adjusted", user, None, rec.status,
                     f"{bill.invoice_number} ₹{amount} from {rec.payment_reference or rec.id}")
        audit(self.db, AuditAction.CREATE, "DeveloperAdvanceAdjustment", adj.id, user, request,
              new_values={"bill": bill.invoice_number, "advance": str(rec.id), "amount": str(amount),
                          "voucher": voucher.voucher_number})
        self.db.flush()
        return adj

    def adjust_open_bills(self, society_id: UUID, user: Optional[User] = None, flat_ids=None, request=None) -> dict:
        """Settle the flats' bills that are already open (oldest first) from their advances — what activating a posted
        batch does, and what "run adjustments" repeats safely. Each bill runs in its own savepoint: one that fails is
        logged and skipped, the rest go on."""
        q = self.db.query(DeveloperAdvanceRecord.flat_id).filter(
            DeveloperAdvanceRecord.society_id == society_id, DeveloperAdvanceRecord.status.in_(ACTIVE_STATUSES),
            DeveloperAdvanceRecord.remaining_amount > 0)
        if flat_ids is not None:
            q = q.filter(DeveloperAdvanceRecord.flat_id.in_(list(flat_ids)))
        flats = {f for (f,) in q.distinct()}
        made, total, failed = 0, ZERO, []
        if not flats:
            return {"adjustments": 0, "amount": "0.00", "failed": failed}
        bills = (self.db.query(MaintenanceBill)
                 .filter(MaintenanceBill.society_id == society_id, MaintenanceBill.flat_id.in_(flats),
                         MaintenanceBill.bill_status.in_(OPEN_STATUSES), MaintenanceBill.outstanding > 0)
                 .order_by(MaintenanceBill.bill_date, MaintenanceBill.due_date, MaintenanceBill.created_at).all())
        for bill in bills:
            try:
                with self.db.begin_nested():
                    for a in self.adjust_bill(bill, user, request):
                        made += 1
                        total += money(a.amount)
            except Exception as exc:  # noqa: BLE001 — one bill must not stop the rest
                logger.exception("[developer_advance] adjusting %s failed", bill.invoice_number)
                failed.append({"bill": bill.invoice_number, "error": str(getattr(exc, "detail", exc))})
        return {"adjustments": made, "amount": str(total), "failed": failed}

    def _apply_to_bill(self, bill: MaintenanceBill, amount: Decimal, sign: int, user: Optional[User]) -> None:
        """Move the bill's settled amount by `sign * amount`. Like a payment on the bill and the flat's dues tracker, but
        it is not a payment: the tracker's last-payment date is left alone."""
        bill.paid_amount = money(bill.paid_amount) + sign * amount
        bill.outstanding = money(bill.total_amount) + money(bill.penalty_amount) - money(bill.paid_amount)
        if bill.bill_status != BillStatus.CANCELLED:
            if bill.outstanding <= 0:
                bill.bill_status, bill.paid_at = BillStatus.PAID, datetime.utcnow()
            elif money(bill.paid_amount) > 0:
                bill.bill_status, bill.paid_at = BillStatus.PARTIALLY_PAID, None
            else:
                bill.bill_status, bill.paid_at = BillStatus.ISSUED, None
        from app.modules.billing.repositories.billing_repo import DueTrackerRepo
        tracker = DueTrackerRepo(self.db).get_or_create(bill.flat_id, bill.society_id)
        tracker.total_paid = money(tracker.total_paid) + sign * amount
        tracker.outstanding = money(tracker.outstanding) - sign * amount
        if user:
            tracker.last_updated_by = user.id

    # ── reversing ─────────────────────────────────────────────────────────────

    def reverse_adjustment(self, adj: DeveloperAdvanceAdjustment, reason: str, user: Optional[User],
                           request=None) -> DeveloperAdvanceAdjustment:
        """Put an adjustment back: a mirror voucher, the bill owes the amount again and the advance has it again. The bill
        is not re-adjusted automatically."""
        if adj.reversed_at is not None:
            return adj
        if not (reason or "").strip():
            raise HTTPException(422, "Give the reason for the reversal")
        bill = lock_bills(self.db, [adj.bill_id])[adj.bill_id]        # the bill first, then the advance, as adjusting does
        self.db.refresh(adj)                                          # another request may have reversed it meanwhile
        if adj.reversed_at is not None:
            return adj
        rec = (self.db.query(DeveloperAdvanceRecord).filter(DeveloperAdvanceRecord.id == adj.advance_id)
               .with_for_update().populate_existing().first())
        original = self.db.get(Voucher, adj.voucher_id)
        amount = money(adj.amount)
        rev = self.ledger.mirror(original, f"{bill.invoice_number} — {reason}", user)
        adj.reversed_at, adj.reversed_by, adj.reversal_reason, adj.reversal_voucher_id = (
            datetime.utcnow(), user.id if user else None, reason, rev.id)
        self._apply_to_bill(bill, amount, -1, user)
        self.db.query(DeveloperAdvanceRecord).filter(DeveloperAdvanceRecord.id == rec.id).update(
            {DeveloperAdvanceRecord.remaining_amount: DeveloperAdvanceRecord.remaining_amount + amount}, synchronize_session=False)
        self.db.refresh(rec)
        if rec.status in (PARTIALLY_ADJUSTED, FULLY_ADJUSTED):
            rec.status = POSTED if money(rec.remaining_amount) >= money(rec.recognised_amount) else PARTIALLY_ADJUSTED
        self.ledger.move(rec, rev, MV_ADJUSTMENT_REVERSAL, liability=amount, bill_id=bill.id, source_type=SRC_ADJUSTMENT,
                         source_id=adj.id, reference=bill.invoice_number, user=user)
        record_event(self.db, adj.society_id, "adjustment", adj.id, "reversed", user, None, rec.status, reason)
        audit(self.db, AuditAction.UPDATE, "DeveloperAdvanceAdjustment", adj.id, user, request, notes=reason,
              new_values={"reversal_voucher": rev.voucher_number, "amount": str(amount)})
        self.db.flush()
        return adj

    def reverse_for_bill(self, bill: MaintenanceBill, reason: str, user: Optional[User], request=None) -> Decimal:
        total = ZERO
        for adj in self.live_for_bill(bill.id):
            self.reverse_adjustment(adj, reason, user, request)
            total += money(adj.amount)
        return total

    # ── reading ───────────────────────────────────────────────────────────────

    def live_for_bill(self, bill_id: UUID) -> List[DeveloperAdvanceAdjustment]:
        return (self.db.query(DeveloperAdvanceAdjustment)
                .filter(DeveloperAdvanceAdjustment.bill_id == bill_id, DeveloperAdvanceAdjustment.reversed_at.is_(None))
                .order_by(DeveloperAdvanceAdjustment.created_at).all())

    def bill_settlement(self, bill: MaintenanceBill) -> dict:
        """What the bill screen shows: the demand, what the developer advance settled, what was paid to the society,
        what is left, how it was settled and the references."""
        adjustments = self.live_for_bill(bill.id)
        adjusted = sum((money(a.amount) for a in adjustments), ZERO)
        demand = money(bill.total_amount) + money(bill.penalty_amount)
        paid_total = money(bill.paid_amount)
        from app.modules.billing.services.credit_notes import CreditNoteService
        paid_direct = max(paid_total - adjusted - CreditNoteService(self.db).on_bill(bill.id), ZERO)
        outstanding = money(bill.outstanding)
        if bill.bill_status == BillStatus.CANCELLED:
            state = "CANCELLED"
        elif outstanding <= 0 and paid_total > 0:
            state = "SETTLED"
        elif paid_total > 0:
            state = "PARTIALLY_SETTLED"
        else:
            state = "UNPAID"
        method = None
        if adjusted > 0:
            method = SETTLEMENT_METHOD if paid_direct <= 0 else "DEVELOPER_ADVANCE_ADJUSTMENT + PAYMENT"
        out = {
            "original_demand": str(demand), "developer_advance_adjusted": str(adjusted),
            "amount_paid_to_society": str(paid_direct), "outstanding": str(outstanding), "settlement_status": state,
            "settlement_method": method,
            "adjustments": [{
                "id": str(a.id), "amount": str(money(a.amount)), "adjusted_on": a.adjusted_on.isoformat(),
                "voucher_id": str(a.voucher_id) if a.voucher_id else None,
                "voucher_number": self._voucher_number(a.voucher_id),
                "advance_id": str(a.advance_id),
                "original_payment_reference": a.advance.payment_reference if a.advance else None,
                "original_payment_date": a.advance.original_payment_date.isoformat() if a.advance else None,
            } for a in adjustments],
            "notice": NOTICE if adjusted > 0 else None,
        }
        return out

    def _voucher_number(self, voucher_id) -> Optional[str]:
        if not voucher_id:
            return None
        row = self.db.query(Voucher.voucher_number).filter(Voucher.id == voucher_id).first()
        return row[0] if row else None
