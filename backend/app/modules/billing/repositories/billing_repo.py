from typing import Dict, List, Optional
from uuid import UUID
from datetime import date
from sqlalchemy.orm import Session, selectinload
from app.modules.billing.models.billing import (
    FinancialPeriod, MaintenanceChargeConfig, BillingCycle,
    MaintenanceBill, InvoiceLineItem, PaymentReceipt,
    DueTracker, PenaltyRule, BillStatus,
    OnlinePaymentSubmission, ReconciliationStatus,
    BankStatementEntry, BankStatementMatchStatus,
)
from app.modules.billing.services.bill_locks import lock_receipt_series
from app.modules.shifting.models.shifting import ShiftingPayment
from app.repositories.base import BaseRepository


def _highest(db, number_col, society_col, society_id) -> int:
    """The highest sequence number in use in the society (the digits after the
    last dash), so the next one can't repeat after a gap."""
    highest = 0
    for (number,) in db.query(number_col).filter(society_col == society_id):
        digits = number.rsplit("-", 1)[-1]
        if digits.isdigit():
            highest = max(highest, int(digits))
    return highest


def financial_year_label(on: Optional[date] = None) -> str:
    """'2026-27' — the April-March year `on` (default today) falls in, as societies keep their accounts."""
    on = on or date.today()
    start = on.year if on.month >= 4 else on.year - 1
    return f"{start}-{str(start + 1)[-2:]}"


def _next_number(db, prefix: str, society_id, *sources) -> str:
    """'<prefix>-<financial year>-<5 digits>': one serial per society and financial year. `sources` are the
    (number column, society column) pairs the series is shared across, so no two documents repeat a number."""
    stem = f"{prefix}-{financial_year_label()}-"
    highest = 0
    for number_col, society_col in sources:
        for (number,) in db.query(number_col).filter(society_col == society_id, number_col.like(f"{stem}%")):
            digits = number.rsplit("-", 1)[-1]
            if digits.isdigit():
                highest = max(highest, int(digits))
    return f"{stem}{str(highest + 1).zfill(5)}"


# Receipts of both payment records share one series, so a member sees a single receipt book.
_RECEIPT_SOURCES = ((PaymentReceipt.receipt_number, PaymentReceipt.society_id),
                    (OnlinePaymentSubmission.receipt_number, OnlinePaymentSubmission.society_id),
                    (ShiftingPayment.receipt_number, ShiftingPayment.society_id))


def next_receipt_number(db, society_id) -> str:
    """The next number in the society's receipt book, which is held until the transaction ends."""
    lock_receipt_series(db, society_id)
    return _next_number(db, "RCP", society_id, *_RECEIPT_SOURCES)


class FinancialPeriodRepo(BaseRepository[FinancialPeriod]):
    def __init__(self, db): super().__init__(FinancialPeriod, db)
    def get_by_society(self, sid: UUID) -> List[FinancialPeriod]:
        return self.db.query(FinancialPeriod).filter(
            FinancialPeriod.society_id==sid, FinancialPeriod.is_active==True
        ).order_by(FinancialPeriod.period_start.desc()).all()


class ChargeConfigRepo(BaseRepository[MaintenanceChargeConfig]):
    def __init__(self, db): super().__init__(MaintenanceChargeConfig, db)
    def get_by_society(self, sid: UUID) -> List[MaintenanceChargeConfig]:
        return self.db.query(MaintenanceChargeConfig).filter(
            MaintenanceChargeConfig.society_id==sid, MaintenanceChargeConfig.is_active==True
        ).all()


class BillingCycleRepo(BaseRepository[BillingCycle]):
    def __init__(self, db): super().__init__(BillingCycle, db)
    def get_by_society(self, sid: UUID, skip=0, limit=20) -> List[BillingCycle]:
        # Every cycle's bills are added up for the list: read them all at once, and only the columns that are summed
        # (a bill also carries long text and the interest working, which the list never shows).
        bills = selectinload(BillingCycle.bills).load_only(
            MaintenanceBill.cycle_id, MaintenanceBill.flat_id, MaintenanceBill.is_active, MaintenanceBill.bill_status,
            MaintenanceBill.invoice_number, MaintenanceBill.issued_at, MaintenanceBill.due_date,
            MaintenanceBill.total_amount, MaintenanceBill.paid_amount, MaintenanceBill.outstanding)
        return self.db.query(BillingCycle).options(bills).filter(
            BillingCycle.society_id==sid, BillingCycle.is_active==True
        ).order_by(BillingCycle.cycle_start.desc()).offset(skip).limit(limit).all()


class MaintenanceBillRepo(BaseRepository[MaintenanceBill]):
    def __init__(self, db): super().__init__(MaintenanceBill, db)

    def get_by_flat(self, flat_id: UUID, skip=0, limit=50) -> List[MaintenanceBill]:
        return self.db.query(MaintenanceBill).filter(
            MaintenanceBill.flat_id==flat_id, MaintenanceBill.is_active==True
        ).order_by(MaintenanceBill.bill_date.desc()).offset(skip).limit(limit).all()

    def get_by_cycle(self, cycle_id: UUID) -> List[MaintenanceBill]:
        return self.db.query(MaintenanceBill).filter(
            MaintenanceBill.cycle_id==cycle_id, MaintenanceBill.is_active==True
        ).all()

    def get_overdue(self, sid: UUID) -> List[MaintenanceBill]:
        return self.db.query(MaintenanceBill).filter(
            MaintenanceBill.society_id==sid,
            MaintenanceBill.bill_status.in_([BillStatus.ISSUED, BillStatus.PARTIALLY_PAID, BillStatus.OVERDUE]),
            MaintenanceBill.due_date < date.today(),
            MaintenanceBill.is_active==True,
        ).all()

    def get_outstanding_by_society(self, sid: UUID) -> List[MaintenanceBill]:
        return self.db.query(MaintenanceBill).filter(
            MaintenanceBill.society_id==sid,
            MaintenanceBill.bill_status.in_([BillStatus.ISSUED, BillStatus.PARTIALLY_PAID, BillStatus.OVERDUE]),
            MaintenanceBill.is_active==True,
        ).order_by(MaintenanceBill.due_date).all()

    def next_invoice_number(self, sid: UUID) -> str:
        return _next_number(self.db, "INV", sid, (MaintenanceBill.invoice_number, MaintenanceBill.society_id))

    def next_invoice_numbers(self, sid: UUID, count: int) -> List[str]:
        """`count` numbers in a row, reading the numbers already used once rather than once per bill."""
        stem, first = self.next_invoice_number(sid).rsplit("-", 1)
        return [f"{stem}-{str(int(first) + i).zfill(5)}" for i in range(count)]


class PaymentReceiptRepo(BaseRepository[PaymentReceipt]):
    def __init__(self, db): super().__init__(PaymentReceipt, db)

    def get_by_bill(self, bill_id: UUID) -> List[PaymentReceipt]:
        return self.db.query(PaymentReceipt).filter(
            PaymentReceipt.bill_id==bill_id, PaymentReceipt.is_reversed==False
        ).order_by(PaymentReceipt.payment_date.asc()).all()

    def get_by_flat(self, flat_id: UUID, skip=0, limit=50) -> List[PaymentReceipt]:
        return self.db.query(PaymentReceipt).filter(
            PaymentReceipt.flat_id==flat_id
        ).order_by(PaymentReceipt.payment_date.desc()).offset(skip).limit(limit).all()

    def next_receipt_number(self, sid: UUID) -> str:
        lock_receipt_series(self.db, sid)       # held to the end of the transaction: the number is read and used under it
        return _next_number(self.db, "RCP", sid, *_RECEIPT_SOURCES)


class DueTrackerRepo(BaseRepository[DueTracker]):
    def __init__(self, db): super().__init__(DueTracker, db)

    def get_by_flat(self, flat_id: UUID) -> Optional[DueTracker]:
        return self.db.query(DueTracker).filter(DueTracker.flat_id==flat_id).first()

    def get_or_create(self, flat_id: UUID, society_id: UUID) -> DueTracker:
        t = self.get_by_flat(flat_id)
        if not t:
            t = DueTracker(flat_id=flat_id, society_id=society_id)
            self.db.add(t); self.db.flush()
        return t

    def lock_or_create(self, flat_ids: List[UUID], society_id: UUID) -> Dict[UUID, DueTracker]:
        """get_or_create for many flats at once: flat id -> its tracker, read afresh and locked until commit. New ones
        are added but not yet written."""
        found = {t.flat_id: t for t in self.db.query(DueTracker).filter(DueTracker.flat_id.in_(flat_ids))
                 .order_by(DueTracker.flat_id).with_for_update().populate_existing()}
        for flat_id in flat_ids:
            if flat_id not in found:
                found[flat_id] = DueTracker(flat_id=flat_id, society_id=society_id, total_billed=0, outstanding=0)
                self.db.add(found[flat_id])
        return found

    def get_all_outstanding(self, sid: UUID) -> List[DueTracker]:
        from decimal import Decimal
        return self.db.query(DueTracker).filter(
            DueTracker.society_id==sid, DueTracker.outstanding > 0
        ).order_by(DueTracker.outstanding.desc()).all()


class PenaltyRuleRepo(BaseRepository[PenaltyRule]):
    def __init__(self, db): super().__init__(PenaltyRule, db)
    def get_active(self, sid: UUID) -> List[PenaltyRule]:
        return self.db.query(PenaltyRule).filter(
            PenaltyRule.society_id==sid, PenaltyRule.is_active==True
        ).all()


class OnlinePaymentSubmissionRepo(BaseRepository[OnlinePaymentSubmission]):
    def __init__(self, db): super().__init__(OnlinePaymentSubmission, db)

    def get_by_society(self, sid: UUID, status: Optional[ReconciliationStatus] = None,
                        wing_id: Optional[UUID] = None, flat_id: Optional[UUID] = None,
                        skip=0, limit=50) -> List[OnlinePaymentSubmission]:
        q = self.db.query(OnlinePaymentSubmission).filter(
            OnlinePaymentSubmission.society_id==sid, OnlinePaymentSubmission.is_active==True
        )
        if status is not None:
            q = q.filter(OnlinePaymentSubmission.status==status)
        if wing_id is not None:
            q = q.filter(OnlinePaymentSubmission.wing_id==wing_id)
        if flat_id is not None:
            q = q.filter(OnlinePaymentSubmission.flat_id==flat_id)
        return q.order_by(OnlinePaymentSubmission.payment_date.desc(),
                           OnlinePaymentSubmission.created_at.desc()).offset(skip).limit(limit).all()

    def next_receipt_number(self, sid: UUID) -> str:
        lock_receipt_series(self.db, sid)       # held to the end of the transaction: the number is read and used under it
        return _next_number(self.db, "RCP", sid, *_RECEIPT_SOURCES)


class BankStatementEntryRepo(BaseRepository[BankStatementEntry]):
    def __init__(self, db): super().__init__(BankStatementEntry, db)

    def get_by_society(self, sid: UUID, match_status: Optional[BankStatementMatchStatus] = None,
                        skip=0, limit=100) -> List[BankStatementEntry]:
        q = self.db.query(BankStatementEntry).filter(
            BankStatementEntry.society_id==sid, BankStatementEntry.is_active==True
        )
        if match_status is not None:
            q = q.filter(BankStatementEntry.match_status==match_status)
        return q.order_by(BankStatementEntry.txn_date.desc(),
                           BankStatementEntry.created_at.desc()).offset(skip).limit(limit).all()
