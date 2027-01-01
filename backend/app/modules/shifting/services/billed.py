"""Shifting charges already raised on maintenance bills. Before a request is collected (or closed) the office settles
every such charge of the flat: it is this request's, or it is not. Bills, receipts and balances are never changed."""
from typing import Optional
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload

from app.models.audit_log import AuditAction
from app.models.user import User
from app.modules.billing.models.billing import (
    BillStatus, FlatCharge, FlatChargeStatus, InvoiceLineItem, MaintenanceBill, PaymentAllocation, ReconciliationStatus,
)
from app.modules.shifting.models.shifting import (
    APPROVED, COLLECTED_ON_BILL, DISMISSED, LINKED, ShiftingBillReview, ShiftingRequest,
)
from app.modules.shifting.services.requests import APPROVE, COLLECT, ShiftingRequestService, can
from app.modules.shifting.services.wording import reads_like_shifting
from app.services.audit_service import AuditService

OUTSTANDING, PART_PAID, PAID_UNVERIFIED, PAID, CANCELLED = (
    "outstanding", "part_paid", "paid_unverified", "paid", "bill_cancelled")


class BilledChargeService:
    def __init__(self, db: Session):
        self.db = db
        self.requests = ShiftingRequestService(db)

    # ── What is on the bills ─────────────────────────────────────────────────

    def bill_state(self, bill: MaintenanceBill) -> str:
        if bill is None or not bill.is_active or bill.bill_status == BillStatus.CANCELLED:
            return CANCELLED
        if bill.bill_status == BillStatus.PAID and bill.outstanding <= 0:
            waiting = (self.db.query(PaymentAllocation).filter(PaymentAllocation.bill_id == bill.id,
                                                               PaymentAllocation.released_at.is_(None)).all())
            checked = all(a.payment is None or a.payment.status == ReconciliationStatus.RECONCILED for a in waiting)
            return PAID if checked else PAID_UNVERIFIED
        return PART_PAID if bill.paid_amount > 0 else OUTSTANDING

    def lines_for(self, society_id: UUID, flat_id: Optional[UUID] = None) -> list:
        """(line, bill) for every line of a standing bill that reads like a shifting charge."""
        q = (self.db.query(InvoiceLineItem, MaintenanceBill)
             .join(MaintenanceBill, InvoiceLineItem.bill_id == MaintenanceBill.id)
             .filter(MaintenanceBill.society_id == society_id, MaintenanceBill.is_active == True,   # noqa: E712
                     MaintenanceBill.bill_status != BillStatus.CANCELLED))
        if flat_id is not None:
            q = q.filter(MaintenanceBill.flat_id == flat_id)
        return [(li, bill) for li, bill in q.order_by(MaintenanceBill.bill_date).all()
                if reads_like_shifting(li.description)]

    def review(self, req: ShiftingRequest) -> dict:
        mine = self.db.query(ShiftingBillReview).filter(ShiftingBillReview.request_id == req.id).all()
        linked = next((r for r in mine if r.decision == LINKED), None)
        dismissed_lines = {r.line_item_id for r in mine if r.decision == DISMISSED and r.line_item_id}
        dismissed_charges = {r.flat_charge_id for r in mine if r.decision == DISMISSED and r.flat_charge_id}
        taken = {i for (i,) in self.db.query(ShiftingBillReview.line_item_id).filter(
            ShiftingBillReview.society_id == req.society_id, ShiftingBillReview.decision == LINKED)}
        candidates = [self._line_out(li, bill) for li, bill in self.lines_for(req.society_id, req.flat_id)
                      if li.id not in taken and li.id not in dismissed_lines
                      and li.flat_charge_id not in dismissed_charges]
        waiting = [{"flat_charge_id": str(c.id), "title": c.title, "amount": str(c.amount),
                    "effective_date": c.effective_date.isoformat()}
                   for c in self.db.query(FlatCharge).filter(
                       FlatCharge.flat_id == req.flat_id, FlatCharge.society_id == req.society_id,
                       FlatCharge.is_active == True, FlatCharge.status == FlatChargeStatus.ACTIVE)   # noqa: E712
                   if reads_like_shifting(c.title) and c.id not in dismissed_charges]
        link = None
        if linked is not None and linked.line is not None:
            link = {**self._line_out(linked.line, self.db.get(MaintenanceBill, linked.line.bill_id)),
                    "charge_paid": linked.charge_paid, "note": linked.note}
        return {"linked": link, "candidates": candidates, "waiting_charges": waiting,
                "dismissed": [{"line_item_id": str(r.line_item_id) if r.line_item_id else None,
                               "flat_charge_id": str(r.flat_charge_id) if r.flat_charge_id else None,
                               "reason": r.note} for r in mine if r.decision == DISMISSED],
                "blocks_collection": self._blocker(link, candidates, waiting)}

    def blocker(self, req: ShiftingRequest) -> Optional[str]:
        return self.review(req)["blocks_collection"]

    @staticmethod
    def _blocker(link, candidates, waiting) -> Optional[str]:
        if link and link["state"] != CANCELLED:
            return (f"This charge is on maintenance bill {link['invoice_number']}, so it is not collected here. Close "
                    f"the request once that bill is paid and verified")
        if candidates:
            return (f"Maintenance bill {candidates[0]['invoice_number']} has a line '{candidates[0]['description']}'. "
                    f"Link it to this request or dismiss it before collecting")
        if waiting:
            return (f"A charge '{waiting[0]['title']}' is waiting for this flat's next bill. Cancel it in Billing or "
                    f"dismiss it before collecting")
        return None

    def _line_out(self, li: InvoiceLineItem, bill: MaintenanceBill) -> dict:
        return {"line_item_id": str(li.id), "bill_id": str(bill.id), "invoice_number": bill.invoice_number,
                "bill_date": bill.bill_date.isoformat(), "description": li.description, "amount": str(li.total),
                "bill_total": str(bill.total_amount), "bill_paid": str(bill.paid_amount),
                "bill_outstanding": str(bill.outstanding), "state": self.bill_state(bill)}

    # ── What the office decides ──────────────────────────────────────────────

    def _open_request(self, request_id: UUID, user: User) -> ShiftingRequest:
        """An approved request, locked, and a person who may settle it: never the one who made or changed it."""
        req = self.requests.get(request_id, user, lock=True)
        if not (can(user, COLLECT) or can(user, APPROVE)):
            raise HTTPException(403, "You can't settle shifting charges billed on maintenance bills")
        if user.id in (req.created_by, req.modified_by):
            raise HTTPException(403, "You made or changed this request, so another authorised person must settle it")
        if req.status != APPROVED:
            raise HTTPException(409, "Only an approved request, not yet collected, can be settled against a bill")
        if req.live_payment is not None:
            raise HTTPException(409, "This request has a receipt")
        return req

    def _line_of(self, req: ShiftingRequest, line_item_id: UUID):
        row = (self.db.query(InvoiceLineItem, MaintenanceBill)
               .join(MaintenanceBill, InvoiceLineItem.bill_id == MaintenanceBill.id)
               .filter(InvoiceLineItem.id == line_item_id, MaintenanceBill.flat_id == req.flat_id,
                       MaintenanceBill.society_id == req.society_id).first())
        if row is None:
            raise HTTPException(404, "That line is not on a bill of this flat")
        return row

    def _row(self, req, **key) -> Optional[ShiftingBillReview]:
        return self.db.query(ShiftingBillReview).filter_by(request_id=req.id, **key).first()

    def link(self, request_id: UUID, line_item_id: UUID, note: Optional[str], user: User, request=None):
        req = self._open_request(request_id, user)
        li, bill = self._line_of(req, line_item_id)
        if self.bill_state(bill) == CANCELLED:
            raise HTTPException(409, "That bill is cancelled")
        other = self.db.query(ShiftingBillReview).filter(ShiftingBillReview.decision == LINKED,
                                                         ShiftingBillReview.line_item_id == li.id).first()
        if other is not None and other.request_id != req.id:
            raise HTTPException(409, "That line is already linked to another shifting request")
        current = self._row(req, decision=LINKED)
        if current is not None and current.line_item_id != li.id:
            if self.bill_state(self.db.get(MaintenanceBill, current.line.bill_id)) != CANCELLED:
                raise HTTPException(409, "This request is already linked to a bill line. Dismiss that one first")
            current.decision = DISMISSED
            self.db.flush()
        row = self._row(req, line_item_id=li.id) or ShiftingBillReview(
            society_id=req.society_id, request_id=req.id, line_item_id=li.id)
        row.decision, row.note, row.decided_by, row.charge_paid = LINKED, note, user.id, None
        self.db.add(row)
        self._save(req, user, request, {"linked_bill": bill.invoice_number, "line": li.description})
        return req

    def dismiss(self, request_id: UUID, line_item_id: Optional[UUID], flat_charge_id: Optional[UUID], reason: str,
                user: User, request=None):
        req = self._open_request(request_id, user)
        if (line_item_id is None) == (flat_charge_id is None):
            raise HTTPException(422, "Name one bill line or one waiting charge")
        if line_item_id is not None:
            li, _ = self._line_of(req, line_item_id)
            key, what = {"line_item_id": li.id}, li.description
        else:
            charge = self.db.get(FlatCharge, flat_charge_id)
            if charge is None or charge.flat_id != req.flat_id or charge.society_id != req.society_id:
                raise HTTPException(404, "That charge is not on this flat")
            key, what = {"flat_charge_id": charge.id}, charge.title
        row = self._row(req, **key) or ShiftingBillReview(society_id=req.society_id, request_id=req.id, **key)
        row.decision, row.note, row.decided_by = DISMISSED, reason, user.id
        self.db.add(row)
        self._save(req, user, request, {"dismissed": what, "reason": reason})
        return req

    def close(self, request_id: UUID, note: Optional[str], charge_paid: Optional[bool], user: User, request=None):
        """Close a request as collected on its linked maintenance bill, with no receipt. A part-paid bill closes only if
        Accounts says, with a note, that the part paid covered this charge; that is never assumed."""
        req = self._open_request(request_id, user)
        row = self._row(req, decision=LINKED)
        if row is None:
            raise HTTPException(409, "Link the maintenance bill line to this request first")
        bill = self.db.get(MaintenanceBill, row.line.bill_id)
        state = self.bill_state(bill)
        if state == CANCELLED:
            raise HTTPException(409, "That bill is cancelled: collect the charge here instead")
        if state == OUTSTANDING:
            raise HTTPException(409, f"Bill {bill.invoice_number} is unpaid. The charge stays outstanding on it")
        if state == PAID_UNVERIFIED:
            raise HTTPException(409, f"The payment of bill {bill.invoice_number} is not yet verified. Reconcile it in "
                                     f"Billing first")
        if state == PART_PAID:
            if not can(user, COLLECT):
                raise HTTPException(403, "A part-paid bill is reconciled by Accounts")
            if charge_paid is None or not (note or "").strip():
                raise HTTPException(422, f"Bill {bill.invoice_number} is only part paid. Say whether the part paid "
                                         f"covers the shifting charge, with a note")
            row.charge_paid, row.note, row.decided_by = charge_paid, note, user.id
            if not charge_paid:
                self._save(req, user, request, {"part_paid_bill": bill.invoice_number, "charge_paid": False,
                                                "note": note})
                return req
        row.note = note or row.note
        req.status = COLLECTED_ON_BILL
        self._save(req, user, request, {"status": COLLECTED_ON_BILL, "bill": bill.invoice_number,
                                        "bill_state": state, "note": note or ""})
        return req

    def reopen(self, request_id: UUID, reason: str, user: User, request=None):
        """A request closed against a bill that is no longer paid (a bounced payment, a cancelled bill)."""
        req = self.requests.get(request_id, user, lock=True)
        if not can(user, COLLECT):
            raise HTTPException(403, "You can't reopen this request")
        row = self._row(req, decision=LINKED)
        if req.status != COLLECTED_ON_BILL or row is None:
            raise HTTPException(409, "This request was not closed against a maintenance bill")
        bill = self.db.get(MaintenanceBill, row.line.bill_id)
        if self.bill_state(bill) == PAID or row.charge_paid and self.bill_state(bill) == PART_PAID:
            raise HTTPException(409, f"Bill {bill.invoice_number} still shows the charge as paid")
        req.status, req.reopened = APPROVED, True
        row.charge_paid = None
        self._save(req, user, request, {"reopened": True, "reason": reason})
        return req

    def _save(self, req, user, request, values: dict) -> None:
        AuditService.log(db=self.db, action=AuditAction.UPDATE, module="shifting", entity_id=str(req.id),
                         entity_type="ShiftingRequest", user=user, request=request, commit=False, new_values=values)
        try:
            self.db.commit()
        except IntegrityError:
            self.db.rollback()
            raise HTTPException(409, "Someone else settled this at the same moment; please look again")
