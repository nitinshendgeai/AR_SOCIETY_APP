import json
from datetime import date, timedelta
from typing import List, Optional
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.core.tenant_scope import assert_society_access
from app.models.audit_log import AuditAction
from app.models.notification import NotificationType
from app.models.society import Society
from app.models.user import User
from app.modules.billing.services.bill_pdf import flat_label
from app.modules.billing.services.defaulters import MemberDues, bill_label, member_contact
from app.modules.dues_recovery.models.dues_recovery import (
    STAGE_LABELS, DuesNotice, PaymentPlan,
)
from app.modules.dues_recovery.schemas.dues_recovery import NoticeBill, NoticeIn, NoticeOut
from app.modules.dues_recovery.services.common import flat_for, money, next_number
from app.services.audit_service import AuditService

NOTICE_MODULE = "dues_notice"


def notice_out(n: DuesNotice) -> NoticeOut:
    return NoticeOut(
        id=n.id, notice_number=n.notice_number, stage=n.stage, stage_label=STAGE_LABELS[n.stage], flat_id=n.flat_id,
        flat_label=n.flat_label, member_name=n.member_name, issued_on=n.issued_on, pay_by=n.pay_by,
        total_due=n.total_due, delivery_mode=n.delivery_mode, notified=n.notified, status=n.status,
        withdraw_reason=n.withdraw_reason,
        bills=[NoticeBill(invoice_number=b["invoice_number"], month=b["month"], due_date=date.fromisoformat(b["due_date"]),
                          outstanding=b["outstanding"]) for b in json.loads(n.bills_json)])


class NoticeService:
    def __init__(self, db: Session):
        self.db = db

    def _notice(self, notice_id: UUID, user: User) -> DuesNotice:
        n = self.db.get(DuesNotice, notice_id)
        if n is None:
            raise HTTPException(404, "Notice not found")
        assert_society_access(user, n.society_id)
        return n

    def last_notice(self, flat_id: UUID) -> Optional[DuesNotice]:
        return (self.db.query(DuesNotice).filter(DuesNotice.flat_id == flat_id, DuesNotice.status == "issued")
                .order_by(DuesNotice.issued_on.desc(), DuesNotice.created_at.desc()).first())

    def issue(self, data: NoticeIn, user: User, request=None) -> NoticeOut:
        flat = flat_for(self.db, data.flat_id, user)
        society_id = flat.wing.society_id
        today = date.today()
        if self.db.query(PaymentPlan).filter(PaymentPlan.flat_id == flat.id, PaymentPlan.status == "active").first():
            raise HTTPException(409, "This flat is on an active payment plan. Close the plan before sending a notice.")
        dues = MemberDues(self.db).flats(society_id, today, [flat.id])
        fd = dues[0] if dues else None
        if fd is None or fd.overdue_beyond(today) <= 0:
            raise HTTPException(409, "This flat has no dues past their due date")
        if data.stage == "final":
            first = (self.db.query(DuesNotice).filter(DuesNotice.flat_id == flat.id, DuesNotice.stage == "first",
                                                      DuesNotice.status == "issued")
                     .order_by(DuesNotice.issued_on.desc()).first())
            if first is None:
                raise HTTPException(409, "Send a first notice before a final notice")
            if first.pay_by >= today:
                raise HTTPException(409, f"The first notice gives time until {first.pay_by:%d %b %Y}; "
                                         "a final notice can follow after that")
        name, _ = member_contact(fd.flat)
        bills = [{"invoice_number": b.bill.invoice_number, "month": bill_label(b.bill),
                  "due_date": b.bill.due_date.isoformat(), "outstanding": str(money(b.outstanding))} for b in fd.bills]
        n = DuesNotice(
            society_id=society_id, flat_id=flat.id, issued_by=user.id, stage=data.stage, issued_on=today,
            pay_by=today + timedelta(days=data.pay_within_days), total_due=money(fd.total), bills_json=json.dumps(bills),
            flat_label=flat_label(flat), member_name=None if name == "-" else name, delivery_mode=data.delivery_mode,
            status="issued", notice_number=next_number(self.db, DuesNotice, society_id, "DN", today))
        self.db.add(n)
        self.db.flush()
        if data.send_in_app:
            n.notified = self._notify(n, flat)
        AuditService.log(db=self.db, action=AuditAction.CREATE, module="dues_recovery", entity_id=str(n.id),
                         entity_type="DuesNotice", user=user, request=request,
                         new_values={"number": n.notice_number, "stage": n.stage, "flat": n.flat_label,
                                     "total": str(n.total_due), "pay_by": n.pay_by.isoformat()})
        self.db.commit()
        return notice_out(n)

    def _notify(self, n: DuesNotice, flat) -> int:
        from app.services.notification_service import NotificationService
        users = {r.user_id for r in flat.residents if r.is_active and r.user_id}
        body = (f"{STAGE_LABELS[n.stage]} {n.notice_number}: ₹{n.total_due:,.2f} is outstanding on {n.flat_label}. "
                f"Please pay by {n.pay_by:%d %b %Y}.")
        for uid in users:
            NotificationService.send(db=self.db, user_id=uid, title=STAGE_LABELS[n.stage], body=body,
                                     type=NotificationType.REMINDER, module=NOTICE_MODULE, entity_id=str(flat.id), push=True)
        return len(users)

    def list(self, society_id: UUID, user: User, flat_id: Optional[UUID] = None) -> List[NoticeOut]:
        assert_society_access(user, society_id)
        q = self.db.query(DuesNotice).filter(DuesNotice.society_id == society_id)
        if flat_id:
            q = q.filter(DuesNotice.flat_id == flat_id)
        return [notice_out(n) for n in q.order_by(DuesNotice.issued_on.desc(), DuesNotice.created_at.desc()).all()]

    def withdraw(self, notice_id: UUID, reason: str, user: User, request=None) -> NoticeOut:
        n = self._notice(notice_id, user)
        if n.status == "withdrawn":
            raise HTTPException(409, "This notice is already withdrawn")
        n.status, n.withdraw_reason = "withdrawn", reason
        AuditService.log(db=self.db, action=AuditAction.UPDATE, module="dues_recovery", entity_id=str(n.id),
                         entity_type="DuesNotice", user=user, request=request, new_values={"withdrawn": reason})
        self.db.commit()
        return notice_out(n)

    def pdf(self, notice_id: UUID, user: User):
        from app.modules.dues_recovery.services.notice_pdf import generate_notice_pdf
        n = self._notice(notice_id, user)
        society = self.db.get(Society, n.society_id)
        return generate_notice_pdf(n, notice_out(n), society), n.notice_number.replace("/", "-")
