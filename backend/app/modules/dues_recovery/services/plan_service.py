from datetime import date, timedelta
from decimal import Decimal
from typing import List, Optional
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.core.tenant_scope import assert_society_access
from app.models.audit_log import AuditAction
from app.models.user import User
from app.modules.billing.models.billing import InterestWaiver, MaintenanceBill
from app.modules.billing.services.bill_pdf import flat_label
from app.modules.billing.services.defaulters import MemberDues, bill_label, member_contact
from app.modules.dues_recovery.models.dues_recovery import (
    PLAN_LABELS, PaymentPlan, PaymentPlanBill, PaymentPlanInstalment,
)
from app.modules.dues_recovery.schemas.dues_recovery import (
    NoticeBill, PlanBillOut, PlanIn, PlanInstalmentOut, PlanOut, PlanPreview,
)
from app.modules.dues_recovery.services.common import ZERO, flat_for, money, next_number, split_amount
from app.modules.levy.services.calculator import add_months
from app.services.audit_service import AuditService

STATE_LABELS = {"paid": "Paid", "upcoming": "Upcoming", "due": "Due now", "overdue": "Overdue"}
HEALTH_LABELS = {"on_track": "On track", "behind": "Behind", "done": "Paid in full", "closed": "Closed"}


def instalment_states(rows, paid: Decimal, grace_days: int, today: date) -> list:
    """(no, due_on, amount, state): an instalment is paid once the money paid so far covers it and all before it."""
    out, running = [], ZERO
    for no, due_on, amount in rows:
        running += amount
        if paid >= running:
            state = "paid"
        elif today > due_on + timedelta(days=grace_days):
            state = "overdue"
        elif today >= due_on:
            state = "due"
        else:
            state = "upcoming"
        out.append((no, due_on, amount, state))
    return out


class PlanService:
    def __init__(self, db: Session):
        self.db = db

    def _plan(self, plan_id: UUID, user: User) -> PaymentPlan:
        p = self.db.get(PaymentPlan, plan_id)
        if p is None:
            raise HTTPException(404, "Payment plan not found")
        assert_society_access(user, p.society_id)
        return p

    def _dues(self, flat, society_id):
        dues = MemberDues(self.db).flats(society_id, date.today(), [flat.id])
        if not dues or dues[0].total <= 0:
            raise HTTPException(409, "This flat has no dues to put on a plan")
        return dues[0]

    @staticmethod
    def _schedule(total: Decimal, count: int, first: date):
        return [(i + 1, add_months(first, i), amt) for i, amt in enumerate(split_amount(total, count))]

    def preview(self, data: PlanIn, user: User) -> PlanPreview:
        flat = flat_for(self.db, data.flat_id, user)
        fd = self._dues(flat, flat.wing.society_id)
        total = money(fd.total)
        rows = self._schedule(total, data.instalment_count, data.first_due_on)
        return PlanPreview(
            flat_id=flat.id, flat_label=flat_label(flat), total=total,
            bills=[NoticeBill(invoice_number=b.bill.invoice_number, month=bill_label(b.bill), due_date=b.bill.due_date,
                              outstanding=money(b.outstanding)) for b in fd.bills],
            instalments=[PlanInstalmentOut(no=n, due_on=d, amount=a, state="upcoming", state_label="Upcoming") for n, d, a in rows])

    def create(self, data: PlanIn, user: User, request=None) -> PlanOut:
        flat = flat_for(self.db, data.flat_id, user)
        society_id = flat.wing.society_id
        today = date.today()
        agreed = data.agreed_on or today
        if agreed > today:
            raise HTTPException(422, "The plan cannot be agreed on a future date")
        if data.first_due_on < agreed:
            raise HTTPException(422, "The first instalment cannot fall before the plan was agreed")
        if self.db.query(PaymentPlan).filter(PaymentPlan.flat_id == flat.id, PaymentPlan.status == "active").first():
            raise HTTPException(409, "This flat already has an active payment plan")
        fd = self._dues(flat, society_id)
        total = money(fd.total)
        rows = self._schedule(total, data.instalment_count, data.first_due_on)
        name, _ = member_contact(fd.flat)
        p = PaymentPlan(
            society_id=society_id, flat_id=flat.id, created_by=user.id, flat_label=flat_label(flat),
            member_name=None if name == "-" else name, agreed_on=agreed, approval_reference=data.approval_reference,
            total_covered=total, instalment_count=data.instalment_count, grace_days=data.grace_days,
            waive_interest=data.waive_interest, status="active", notes=data.notes,
            plan_number=next_number(self.db, PaymentPlan, society_id, "PP", today))
        for b in fd.bills:
            p.bills.append(PaymentPlanBill(bill_id=b.bill.id, invoice_number=b.bill.invoice_number,
                                           outstanding_at_agreement=money(b.outstanding)))
        for n, d, a in rows:
            p.instalments.append(PaymentPlanInstalment(no=n, due_on=d, amount=a))
        self.db.add(p)
        self.db.flush()
        if data.waive_interest:
            w = InterestWaiver(society_id=society_id, flat_id=flat.id, created_by=user.id, mode="waive", from_date=agreed,
                               to_date=rows[-1][1] + timedelta(days=data.grace_days),
                               reason=f"Payment plan {p.plan_number}: {data.approval_reference}")
            self.db.add(w)
            self.db.flush()
            p.waiver_id = w.id
        AuditService.log(db=self.db, action=AuditAction.CREATE, module="dues_recovery", entity_id=str(p.id),
                         entity_type="PaymentPlan", user=user, request=request,
                         new_values={"number": p.plan_number, "flat": p.flat_label, "total": str(total),
                                     "instalments": p.instalment_count, "waive_interest": p.waive_interest})
        self.db.commit()
        return self._out(p)

    # ── reading ──────────────────────────────────────────────────────────────

    def progress(self, p: PaymentPlan):
        """(paid, outstanding) on the bills the plan covers, read from the bills as they stand now."""
        ids = [b.bill_id for b in p.bills if b.bill_id]
        now = {b.id: b for b in self.db.query(MaintenanceBill).filter(MaintenanceBill.id.in_(ids)).all()} if ids else {}
        left = {}
        for b in p.bills:
            bill = now.get(b.bill_id)
            cur = money(bill.outstanding) if bill is not None and bill.bill_status.value not in ("paid", "cancelled") else ZERO
            left[b.invoice_number] = min(cur, b.outstanding_at_agreement)
        outstanding = sum(left.values(), ZERO)
        return money(p.total_covered) - outstanding, outstanding, left

    def _sync(self, p: PaymentPlan, outstanding: Decimal) -> None:
        if p.status == "active" and outstanding <= 0:
            p.status, p.closed_on, p.close_reason = "completed", date.today(), "Paid in full"
            self.db.commit()

    def _out(self, p: PaymentPlan) -> PlanOut:
        paid, outstanding, left = self.progress(p)
        self._sync(p, outstanding)
        today = date.today()
        states = instalment_states([(i.no, i.due_on, i.amount) for i in p.instalments], paid, p.grace_days, today)
        if p.status != "active":
            health = "done" if p.status == "completed" else "closed"
        elif any(s == "overdue" for *_, s in states):
            health = "behind"
        else:
            health = "on_track"
        return PlanOut(
            id=p.id, plan_number=p.plan_number, flat_id=p.flat_id, flat_label=p.flat_label, member_name=p.member_name,
            agreed_on=p.agreed_on, approval_reference=p.approval_reference, total_covered=p.total_covered, paid=paid,
            outstanding=outstanding, instalment_count=p.instalment_count, grace_days=p.grace_days,
            waive_interest=p.waive_interest, status=p.status, status_label=PLAN_LABELS[p.status], health=health,
            health_label=HEALTH_LABELS[health], closed_on=p.closed_on, close_reason=p.close_reason, notes=p.notes,
            bills=[PlanBillOut(invoice_number=b.invoice_number, outstanding_at_agreement=b.outstanding_at_agreement,
                               outstanding_now=left[b.invoice_number]) for b in p.bills],
            instalments=[PlanInstalmentOut(no=n, due_on=d, amount=a, state=s, state_label=STATE_LABELS[s])
                         for n, d, a, s in states])

    def get(self, plan_id: UUID, user: User) -> PlanOut:
        return self._out(self._plan(plan_id, user))

    def list(self, society_id: UUID, user: User, status: Optional[str] = None, flat_id: Optional[UUID] = None) -> List[PlanOut]:
        assert_society_access(user, society_id)
        q = self.db.query(PaymentPlan).filter(PaymentPlan.society_id == society_id)
        if status:
            q = q.filter(PaymentPlan.status == status)
        if flat_id:
            q = q.filter(PaymentPlan.flat_id == flat_id)
        return [self._out(p) for p in q.order_by(PaymentPlan.created_at.desc()).all()]

    # ── closing ──────────────────────────────────────────────────────────────

    def _close(self, plan_id: UUID, status: str, reason: str, user: User, request) -> PlanOut:
        p = self._plan(plan_id, user)
        if p.status != "active":
            raise HTTPException(409, f"This plan is already {p.status}")
        p.status, p.closed_on, p.close_reason = status, date.today(), reason
        if p.waiver_id:
            w = self.db.get(InterestWaiver, p.waiver_id)
            if w is not None and w.status == "active":
                from datetime import datetime
                w.status, w.cancelled_at, w.cancelled_by = "cancelled", datetime.utcnow(), user.id
                w.cancel_reason = f"Payment plan {p.plan_number} {status}"
        AuditService.log(db=self.db, action=AuditAction.UPDATE, module="dues_recovery", entity_id=str(p.id),
                         entity_type="PaymentPlan", user=user, request=request, new_values={"status": status, "reason": reason})
        self.db.commit()
        return self._out(p)

    def mark_broken(self, plan_id: UUID, reason: str, user: User, request=None) -> PlanOut:
        return self._close(plan_id, "broken", reason, user, request)

    def cancel(self, plan_id: UUID, reason: str, user: User, request=None) -> PlanOut:
        return self._close(plan_id, "cancelled", reason, user, request)
