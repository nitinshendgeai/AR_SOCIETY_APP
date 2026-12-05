from datetime import date, timedelta
from decimal import Decimal
from typing import List, Optional
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.core.tenant_scope import assert_society_access, resolve_create_society_id
from app.models.audit_log import AuditAction
from app.models.user import User
from app.modules.structural_audit.models.structural_audit import (
    ACTION_LABELS, CATEGORY_LABELS, PRIORITY_LABELS, StructuralAudit, StructuralAuditAction,
)
from app.modules.structural_audit.schemas.structural_audit import (
    ActionIn, ActionOut, ActionUpdate, AuditIn, AuditOut, AuditRow, Progress, Summary,
)
from app.services.audit_service import AuditService

ZERO = Decimal("0")
DUE_SOON_DAYS = 90
LIVE = ("open", "in_progress")
ALERTS = {
    "C1": "Dangerous building: the report calls for it to be vacated. Act on this now.",
    "C2A": "Structurally unsafe: major repairs are needed and the building has to be vacated while they are done.",
    "C2B": "Structurally unsafe: major repairs are needed. Plan them and the funds without delay.",
}


def _d(v) -> Decimal:
    return Decimal(v) if v is not None else ZERO


def _add_years(d: date, years: int) -> date:
    try:
        return d.replace(year=d.year + years)
    except ValueError:                       # 29 February
        return d.replace(year=d.year + years, day=28)


def _due_status(a: StructuralAudit, today: date) -> str:
    if a.status == "scheduled":
        return "overdue" if a.scheduled_for and a.scheduled_for < today else "upcoming"
    if a.next_due_on is None:
        return "ok"
    if a.next_due_on < today:
        return "overdue"
    return "due_soon" if a.next_due_on <= today + timedelta(days=DUE_SOON_DAYS) else "ok"


class StructuralAuditService:
    def __init__(self, db: Session):
        self.db = db

    def _log(self, action, obj, user, request=None, **kw):
        AuditService.log(db=self.db, action=action, module="structural_audit", entity_id=str(obj.id),
                         entity_type=type(obj).__name__, user=user, request=request, **kw)

    def _audit(self, audit_id: UUID, user: User) -> StructuralAudit:
        a = self.db.get(StructuralAudit, audit_id)
        if a is None or (user.society_id is not None and a.society_id != user.society_id):
            raise HTTPException(404, "Structural audit not found")
        return a

    # ── output ───────────────────────────────────────────────────────────────

    @staticmethod
    def _action_out(x: StructuralAuditAction, today: date) -> ActionOut:
        return ActionOut(
            id=x.id, description=x.description, location=x.location, priority=x.priority,
            priority_label=PRIORITY_LABELS[x.priority], estimated_cost=x.estimated_cost, actual_cost=x.actual_cost,
            due_on=x.due_on, status=x.status, status_label=ACTION_LABELS[x.status], done_on=x.done_on, note=x.note,
            overdue=x.status in LIVE and x.due_on is not None and x.due_on < today)

    @staticmethod
    def _progress(a: StructuralAudit) -> Progress:
        counted = [x for x in a.actions if x.status != "cancelled"]
        done = [x for x in counted if x.status == "done"]
        return Progress(total=len(counted), done=len(done), percent=round(100 * len(done) / len(counted)) if counted else 0,
                        estimated_cost=sum((_d(x.estimated_cost) for x in counted), ZERO),
                        actual_cost=sum((_d(x.actual_cost) for x in done), ZERO))

    def _out(self, a: StructuralAudit) -> AuditOut:
        today = date.today()
        return AuditOut(
            id=a.id, society_id=a.society_id, scope=a.scope, status=a.status, scheduled_for=a.scheduled_for,
            auditor_name=a.auditor_name, auditor_registration=a.auditor_registration, audited_on=a.audited_on,
            report_reference=a.report_reference, category=a.category,
            category_label=CATEGORY_LABELS.get(a.category) if a.category else None, cycle_years=a.cycle_years,
            next_due_on=a.next_due_on, due_status=_due_status(a, today), summary=a.summary, fee=a.fee,
            presented_on=a.presented_on, alert=ALERTS.get(a.category), progress=self._progress(a),
            actions=[self._action_out(x, today) for x in a.actions])

    def _row(self, a: StructuralAudit) -> AuditRow:
        return AuditRow(
            id=a.id, scope=a.scope, status=a.status, scheduled_for=a.scheduled_for, audited_on=a.audited_on,
            auditor_name=a.auditor_name, category=a.category,
            category_label=CATEGORY_LABELS.get(a.category) if a.category else None, next_due_on=a.next_due_on,
            due_status=_due_status(a, date.today()), progress=self._progress(a))

    # ── audits ───────────────────────────────────────────────────────────────

    @staticmethod
    def _apply(a: StructuralAudit, data: AuditIn) -> None:
        a.scope, a.scheduled_for = data.scope, data.scheduled_for
        a.auditor_name, a.auditor_registration = data.auditor_name, data.auditor_registration
        a.audited_on, a.report_reference, a.category = data.audited_on, data.report_reference, data.category
        a.cycle_years, a.summary, a.fee, a.presented_on = data.cycle_years, data.summary, data.fee, data.presented_on
        a.status = "completed" if data.audited_on else "scheduled"
        a.next_due_on = _add_years(data.audited_on, data.cycle_years) if data.audited_on else None

    def create(self, data: AuditIn, user: User, request=None) -> AuditOut:
        society_id = resolve_create_society_id(user, data.society_id)
        a = StructuralAudit(society_id=society_id, created_by=user.id)
        self._apply(a, data)
        self.db.add(a)
        self.db.flush()
        self._log(AuditAction.CREATE, a, user, request, new_values={"scope": a.scope, "status": a.status})
        self.db.commit()
        return self._out(a)

    def update(self, audit_id: UUID, data: AuditIn, user: User, request=None) -> AuditOut:
        a = self._audit(audit_id, user)
        if a.status == "completed" and data.audited_on is None:
            raise HTTPException(422, "A completed audit cannot be turned back into a planned one")
        self._apply(a, data)
        self._log(AuditAction.UPDATE, a, user, request, new_values={"scope": a.scope, "status": a.status})
        self.db.commit()
        return self._out(a)

    def get(self, audit_id: UUID, user: User) -> AuditOut:
        return self._out(self._audit(audit_id, user))

    def list(self, society_id: UUID, user: User) -> List[AuditRow]:
        assert_society_access(user, society_id)
        rows = (self.db.query(StructuralAudit).filter(StructuralAudit.society_id == society_id)
                .order_by(StructuralAudit.audited_on.desc().nullsfirst(), StructuralAudit.scheduled_for.desc()).all())
        return [self._row(a) for a in rows]

    def summary(self, society_id: UUID, user: User) -> Summary:
        assert_society_access(user, society_id)
        today = date.today()
        audits = self.db.query(StructuralAudit).filter(StructuralAudit.society_id == society_id).all()
        done = sorted((a for a in audits if a.status == "completed"), key=lambda a: a.audited_on, reverse=True)
        latest = done[0] if done else None
        actions = [x for a in audits for x in a.actions]
        live = [x for x in actions if x.status in LIVE]
        # the next audit is the earliest of the planned ones and the latest report's due date
        dates = [a.scheduled_for for a in audits if a.status == "scheduled" and a.scheduled_for]
        if latest and latest.next_due_on:
            dates.append(latest.next_due_on)
        nxt = min(dates) if dates else None
        status = "ok" if nxt is None else ("overdue" if nxt < today else ("due_soon" if nxt <= today + timedelta(days=DUE_SOON_DAYS) else "ok"))
        return Summary(
            audits=len(audits), latest_category=latest.category if latest else None,
            latest_category_label=CATEGORY_LABELS.get(latest.category) if latest else None,
            latest_audited_on=latest.audited_on if latest else None, next_due_on=nxt, due_status=status,
            open_actions=len(live), immediate_open=sum(1 for x in live if x.priority == "immediate"),
            overdue_actions=sum(1 for x in live if x.due_on and x.due_on < today),
            remaining_estimate=sum((_d(x.estimated_cost) for x in live), ZERO),
            spent=sum((_d(x.actual_cost) for x in actions if x.status == "done"), ZERO),
            alert=ALERTS.get(latest.category) if latest else None)

    # ── actions ──────────────────────────────────────────────────────────────

    def add_action(self, audit_id: UUID, data: ActionIn, user: User, request=None) -> AuditOut:
        a = self._audit(audit_id, user)
        if a.status != "completed":
            raise HTTPException(409, "Record the auditor's report before adding repairs")
        x = StructuralAuditAction(audit_id=a.id, society_id=a.society_id, description=data.description,
                                  location=data.location, priority=data.priority, estimated_cost=data.estimated_cost,
                                  due_on=data.due_on, status="open")
        a.actions.append(x)
        self.db.flush()
        self._log(AuditAction.CREATE, x, user, request, new_values={"description": x.description, "priority": x.priority})
        self.db.commit()
        return self._out(a)

    def update_action(self, action_id: UUID, data: ActionUpdate, user: User, request=None) -> AuditOut:
        x = self.db.get(StructuralAuditAction, action_id)
        if x is None or (user.society_id is not None and x.society_id != user.society_id):
            raise HTTPException(404, "Repair not found")
        fields = data.model_dump(exclude_unset=True)
        status = fields.get("status") or x.status
        if fields.get("actual_cost") is not None and status != "done":
            raise HTTPException(422, "Record the actual cost when the repair is done")
        for k in ("priority", "estimated_cost", "actual_cost", "due_on", "note"):
            if k in fields:
                setattr(x, k, fields[k])
        if status == "done":
            x.done_on = fields.get("done_on") or x.done_on or date.today()
        else:
            x.done_on = None
            if fields.get("status"):          # reopened or cancelled: the cost recorded at completion no longer stands
                x.actual_cost = None
        x.status = status
        self._log(AuditAction.UPDATE, x, user, request, new_values=data.model_dump(mode="json", exclude_unset=True))
        self.db.commit()
        return self._out(x.audit)
