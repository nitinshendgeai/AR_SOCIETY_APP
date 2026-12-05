from datetime import date
from uuid import UUID

from sqlalchemy.orm import Session

from app.core.tenant_scope import assert_society_access
from app.models.user import User
from app.modules.billing.services.bill_pdf import flat_label
from app.modules.billing.services.defaulters import MemberDues, member_contact, months_before
from app.modules.dues_recovery.models.dues_recovery import STAGE_LABELS, PaymentPlan
from app.modules.dues_recovery.schemas.dues_recovery import LastNotice, OverviewOut, OverviewRow, PlanSummary
from app.modules.dues_recovery.services.common import ZERO, money
from app.modules.dues_recovery.services.notice_service import NoticeService
from app.modules.dues_recovery.services.plan_service import PlanService

STEP_LABELS = {
    "first_notice": "Send a first notice",
    "final_notice": "Send a final notice",
    "wait": "Waiting for the member to pay",
    "escalate": "Refer to the committee for recovery under the bye-laws",
    "chase_plan": "Payment plan is behind: follow up or mark it broken",
    "on_plan": "On a payment plan",
}


def next_step(today: date, notice, plan) -> str:
    if plan is not None:
        return "chase_plan" if plan.health == "behind" else "on_plan"
    if notice is None:
        return "first_notice"
    if notice.pay_by >= today:
        return "wait"
    return "final_notice" if notice.stage == "first" else "escalate"


def overview(db: Session, society_id: UUID, user: User, min_months: int = 3) -> OverviewOut:
    """Every defaulter with where the chase stands and the next step."""
    assert_society_access(user, society_id)
    today = date.today()
    cutoff = months_before(today, min_months)
    dues = [fd for fd in MemberDues(db).flats(society_id, today) if fd.overdue_beyond(cutoff) > 0]
    notices, plans = NoticeService(db), PlanService(db)
    active = {p.flat_id: p for p in db.query(PaymentPlan).filter(PaymentPlan.society_id == society_id,
                                                                 PaymentPlan.status == "active").all()}
    rows = []
    for fd in sorted(dues, key=lambda f: f.overdue_beyond(cutoff), reverse=True):
        n = notices.last_notice(fd.flat.id)
        plan_out = plans._out(active[fd.flat.id]) if fd.flat.id in active else None
        if plan_out is not None and plan_out.status != "active":
            plan_out = None
        step = next_step(today, n, plan_out)
        name, phone = member_contact(fd.flat)
        rows.append(OverviewRow(
            flat_id=fd.flat.id, flat_label=flat_label(fd.flat), member_name=None if name == "-" else name, phone=phone,
            total=money(fd.total), in_default=money(fd.overdue_beyond(cutoff)), bills=len(fd.bills),
            oldest_due=fd.oldest.bill.due_date if fd.oldest else None, days_overdue=fd.oldest.days_overdue if fd.oldest else 0,
            last_notice=LastNotice(id=n.id, notice_number=n.notice_number, stage=n.stage, stage_label=STAGE_LABELS[n.stage],
                                   issued_on=n.issued_on, pay_by=n.pay_by) if n else None,
            plan=PlanSummary(id=plan_out.id, plan_number=plan_out.plan_number, health=plan_out.health,
                             health_label=plan_out.health_label, paid=plan_out.paid, total=plan_out.total_covered) if plan_out else None,
            next_step=step, next_step_label=STEP_LABELS[step]))
    return OverviewOut(min_months=min_months, flats=len(rows), total_outstanding=sum((r.total for r in rows), ZERO),
                       in_default=sum((r.in_default for r in rows), ZERO), rows=rows)
