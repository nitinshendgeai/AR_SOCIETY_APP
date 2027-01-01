"""Collecting an approved shifting charge. The receipt and its voucher are saved together or not at all."""
from datetime import datetime
from typing import Optional
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.audit_log import AuditAction
from app.models.notification import NotificationType
from app.models.user import User
from app.modules.accounts.models.accounts import Voucher
from app.modules.accounts.services.accounts_service import AccountsService, money
from app.modules.accounts.services.postings import AccountPostings
from app.modules.billing.repositories.billing_repo import next_receipt_number
from app.modules.billing.services.bill_locks import lock_receipt_series
from app.modules.shifting.models.shifting import APPROVED, PAID, ShiftingPayment, ShiftingRequest
from app.modules.shifting.services.billed import BilledChargeService
from app.modules.shifting.services.requests import CANCEL, COLLECT, ShiftingRequestService, can, flat_label
from app.services.audit_service import AuditService
from app.utils.date_sanity import check_payment_date
from app.utils.local_time import society_today

SOURCE = "shifting_payment"


def voucher_of(db: Session, payment_id: UUID) -> Optional[Voucher]:
    """The voucher made for this payment, whatever has happened to it since."""
    return (db.query(Voucher).filter(Voucher.source_type == SOURCE, Voucher.source_id == payment_id,
                                     Voucher.reversal_of_id.is_(None))
            .order_by(Voucher.is_cancelled, Voucher.created_at.desc()).first())


def posting_status(payment: ShiftingPayment, voucher: Optional[Voucher]) -> str:
    """How far the money has got in the books; not the same thing as whether a receipt was issued."""
    if payment.cancelled_at is not None:
        return "reversed" if voucher is not None and voucher.reversed_at is not None else "cancelled"
    if voucher is None or voucher.is_cancelled:
        return "not_posted"
    return {"pending": "pending_verification", "rejected": "rejected"}.get(voucher.approval_status, "posted")


class ShiftingPaymentService:
    def __init__(self, db: Session):
        self.db = db
        self.requests = ShiftingRequestService(db)
        self.accounts = AccountsService(db)

    def collect(self, request_id: UUID, data: dict, user: User, request=None) -> ShiftingRequest:
        seen = self.requests.get(request_id, user)
        if not can(user, COLLECT):
            raise HTTPException(403, "You can't collect shifting charges")
        sid = seen.society_id
        lock_receipt_series(self.db, sid)                       # the receipt book first, then the request
        req = self.requests.get(request_id, user, lock=True)
        if req.status == PAID or req.live_payment is not None:
            raise HTTPException(409, f"{req.request_number} has already been collected")
        if req.status != APPROVED:
            raise HTTPException(409, "Only an approved request can be collected")
        blocker = BilledChargeService(self.db).blocker(req)
        if blocker:
            raise HTTPException(409, blocker)
        if money(data["amount"]) != money(req.amount):
            raise HTTPException(422, f"The charge for {req.request_number} is Rs. {money(req.amount)}; it is collected "
                                     f"in one full payment")
        check_payment_date(data["payment_date"], society_today(self.db, sid))
        mode, ref = data["payment_mode"], data.get("transaction_ref")
        if mode != "cash" and not ref:
            raise HTTPException(422, "Enter the cheque number" if mode == "cheque" else "Enter the payment reference")
        cash_bank = self.accounts.resolve_cash_bank(sid, mode == "cash", data.get("cash_bank_account_id"))
        payment = ShiftingPayment(
            society_id=sid, request_id=req.id, flat_id=req.flat_id,
            receipt_number=next_receipt_number(self.db, sid), payment_date=data["payment_date"], amount=req.amount,
            mode=mode, transaction_ref=ref, bank_name=data.get("bank_name"), cash_bank_account_id=cash_bank.id,
            remarks=data.get("remarks"), received_by=user.id)
        payment.request = req
        self.db.add(payment)
        try:
            self.db.flush()
        except IntegrityError:
            self.db.rollback()
            raise HTTPException(409, "This request was collected at the same moment by someone else")
        voucher = AccountPostings(self.db, self.accounts).post_shifting_payment(payment, user)
        req.status = PAID
        AuditService.log(db=self.db, action=AuditAction.CREATE, module="shifting", entity_id=str(payment.id),
                         entity_type="ShiftingPayment", user=user, request=request, commit=False,
                         new_values={"request": req.request_number, "receipt": payment.receipt_number,
                                     "amount": str(payment.amount), "mode": mode, "voucher": voucher.voucher_number,
                                     "posting": posting_status(payment, voucher)})
        self.db.commit()
        req = self.requests.repo.find(req.id)
        if voucher.approval_status == "pending":
            self._tell_treasurer(req, payment)
        return req

    def cancel(self, payment_id: UUID, reason: str, user: User, request=None) -> ShiftingRequest:
        payment = self.db.get(ShiftingPayment, payment_id)
        if payment is None or (user.society_id is not None and payment.society_id != user.society_id):
            raise HTTPException(404, "Receipt not found")
        if not can(user, CANCEL):
            raise HTTPException(403, "You can't cancel shifting receipts")
        req = self.requests.get(payment.request_id, user, lock=True)
        self.db.refresh(payment)
        if payment.cancelled_at is not None:
            raise HTTPException(409, "This receipt is already cancelled")
        voucher = voucher_of(self.db, payment.id)
        if voucher is not None and not voucher.is_cancelled and voucher.reversed_at is None:
            self.db.query(Voucher.id).filter(Voucher.id == voucher.id).with_for_update().first()
            self.db.refresh(voucher)
            why = f"Receipt {payment.receipt_number} cancelled: {reason}"
            if voucher.approval_status == "approved":
                self.accounts.void(voucher, why, user)      # reversed in the open year if its year is closed
            else:
                self.accounts.cancel(voucher, why, user)    # it never counted in any year's books
        payment.cancelled_at, payment.cancelled_by, payment.cancel_reason = datetime.utcnow(), user.id, reason
        req.status, req.reopened = APPROVED, True
        AuditService.log(db=self.db, action=AuditAction.UPDATE, module="shifting", entity_id=str(payment.id),
                         entity_type="ShiftingPayment", user=user, request=request, commit=False,
                         old_values={"receipt": payment.receipt_number, "amount": str(payment.amount)},
                         new_values={"cancelled": True, "reason": reason, "request": req.request_number})
        self.db.commit()
        return self.requests.repo.find(req.id)

    def viewable(self, payment: Optional[ShiftingPayment], user: User) -> ShiftingPayment:
        """The payment, for someone who may see its receipt: the office, or the flat's owner (not its tenant)."""
        if payment is None:
            raise HTTPException(404, "Receipt not found")
        try:
            self.requests.get(payment.request_id, user)
        except HTTPException:
            raise HTTPException(404, "Receipt not found")
        return payment

    def by_id(self, payment_id: UUID, user: User) -> ShiftingPayment:
        return self.viewable(self.db.get(ShiftingPayment, payment_id), user)

    def by_receipt_number(self, receipt_number: str, user: User) -> ShiftingPayment:
        q = self.db.query(ShiftingPayment).filter(ShiftingPayment.receipt_number == receipt_number)
        if user.society_id is not None:
            q = q.filter(ShiftingPayment.society_id == user.society_id)
        return self.viewable(q.first(), user)

    def _tell_treasurer(self, req: ShiftingRequest, payment: ShiftingPayment) -> None:
        for u in self.db.query(User).filter(User.society_id == req.society_id, User.is_active == True):  # noqa: E712
            if u.id != payment.received_by and self.accounts.treasurer_may_decide(req.society_id, u):
                self.requests._notify(
                    u.id, "Receipt waiting for approval",
                    f"{payment.receipt_number} for {flat_label(req.flat)} is waiting to be approved in the books", req,
                    NotificationType.APPROVAL)
