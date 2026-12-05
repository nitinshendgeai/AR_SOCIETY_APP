from datetime import date
from decimal import Decimal
from typing import List, Optional
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy.orm import Session, joinedload

from app.core.tenant_scope import assert_society_access, resolve_create_society_id
from app.models.audit_log import AuditAction
from app.models.flat import Flat
from app.models.user import User
from app.models.wing import Wing
from app.modules.levy.models.levy import BASIS_LABELS, PLAN_LABELS, LevyExemption, LevyPlan, LevyShare
from app.modules.levy.schemas.levy import (
    ApproveIn, BreakdownOut, CancelIn, ExemptIn, InstalmentOut, PlanIn, PlanOut, PlanRow, ShareOut,
)
from app.modules.levy.services.calculator import (
    ZERO, FlatInput, Requirement, allocate, cents, instalments, requirement,
)
from app.modules.structural_audit.models.structural_audit import StructuralAudit
from app.services.audit_service import AuditService


class LevyService:
    def __init__(self, db: Session):
        self.db = db

    def _log(self, action, obj, user, request=None, **kw):
        AuditService.log(db=self.db, action=action, module="levy", entity_id=str(obj.id), entity_type=type(obj).__name__,
                         user=user, request=request, **kw)

    def _plan(self, plan_id: UUID, user: User) -> LevyPlan:
        p = self.db.get(LevyPlan, plan_id)
        if p is None or (user.society_id is not None and p.society_id != user.society_id):
            raise HTTPException(404, "Levy plan not found")
        return p

    def _flats(self, society_id: UUID) -> List[Flat]:
        return (self.db.query(Flat).options(joinedload(Flat.wing)).join(Wing, Flat.wing_id == Wing.id)
                .filter(Wing.society_id == society_id, Flat.is_active == True)  # noqa: E712
                .order_by(Wing.name, Flat.flat_number).all())

    @staticmethod
    def _label(f: Flat) -> str:
        return f"{f.wing.name} {f.flat_number}" if f.wing else f.flat_number

    def _check_audit(self, audit_id: Optional[UUID], society_id: UUID) -> Optional[StructuralAudit]:
        if audit_id is None:
            return None
        a = self.db.get(StructuralAudit, audit_id)
        if a is None or a.society_id != society_id:
            raise HTTPException(404, "Structural audit not found")
        return a

    @staticmethod
    def _requirement(p) -> Requirement:
        return Requirement(works_cost=p.works_cost, other_cost=p.other_cost, contingency_pct=p.contingency_pct,
                           professional_pct=p.professional_pct, fund_available=p.fund_available)

    # ── the working ──────────────────────────────────────────────────────────

    def _work_out(self, p, society_id: UUID, exempt: dict):
        """(breakdown, per-flat shares) for a plan or a plan-shaped input, from the society's flats as they stand."""
        b = requirement(self._requirement(p))
        flats = [FlatInput(str(f.id), self._label(f), f.area_sqft, exempt.get(f.id)) for f in self._flats(society_id)]
        if not flats:
            shares, blockers = [], ["The society has no flats set up."]
        else:
            shares, blockers = allocate(b.amount_to_collect, p.basis, flats)
        charged = [s for s in shares if not s.exempt_reason]
        n = len(charged)
        out = BreakdownOut(
            base=b.base, contingency=b.contingency, professional=b.professional, requirement=b.requirement,
            fund_available=b.fund_available, amount_to_collect=b.amount_to_collect, flats_charged=n,
            flats_exempt=len(shares) - n, average_share=cents(b.amount_to_collect / n) if n and not blockers else ZERO,
            notes=b.notes, blockers=blockers)
        return out, shares

    def _share_out(self, flat_id, label, area, amount, reason, count: int, first_due: date) -> ShareOut:
        return ShareOut(flat_id=flat_id, flat_label=label, area_sqft=area, amount=amount, exempt_reason=reason,
                        instalments=[InstalmentOut(no=n, due_on=d, amount=a) for n, d, a in instalments(Decimal(amount), count, first_due)])

    def _out(self, p: LevyPlan) -> PlanOut:
        audit = self.db.get(StructuralAudit, p.audit_id) if p.audit_id else None
        if p.status == "draft":
            exempt = {e.flat_id: e.reason for e in p.exemptions}
            breakdown, live = self._work_out(p, p.society_id, exempt)
            shares = [self._share_out(UUID(s.flat_id), s.label, s.area_sqft, s.amount, s.exempt_reason, p.instalment_count, p.first_due_on)
                      for s in live]
        else:                                  # approved or cancelled: the figures frozen at approval
            breakdown, _ = self._work_out(p, p.society_id, {e.flat_id: e.reason for e in p.exemptions})
            if p.amount_to_collect is not None:
                breakdown.amount_to_collect = p.amount_to_collect
            breakdown.blockers = []
            frozen = list(p.shares)
            if frozen:
                charged = [s for s in frozen if not s.exempt_reason]
                breakdown.flats_charged, breakdown.flats_exempt = len(charged), len(frozen) - len(charged)
                breakdown.average_share = cents(p.amount_to_collect / len(charged)) if charged and p.amount_to_collect else ZERO
            shares = [self._share_out(s.flat_id, s.flat_label, float(s.area_sqft) if s.area_sqft is not None else None, s.amount,
                                      s.exempt_reason, p.instalment_count, p.first_due_on) for s in frozen]
        return PlanOut(
            id=p.id, society_id=p.society_id, title=p.title, purpose=p.purpose, audit_id=p.audit_id,
            audit_scope=audit.scope if audit else None, works_cost=p.works_cost, other_cost=p.other_cost,
            contingency_pct=p.contingency_pct, professional_pct=p.professional_pct, fund_available=p.fund_available,
            basis=p.basis, basis_label=BASIS_LABELS[p.basis], instalment_count=p.instalment_count, first_due_on=p.first_due_on,
            status=p.status, status_label=PLAN_LABELS[p.status], approved_on=p.approved_on,
            approval_reference=p.approval_reference, cancel_reason=p.cancel_reason, breakdown=breakdown, shares=shares)

    # ── plans ────────────────────────────────────────────────────────────────

    def preview(self, data: PlanIn, user: User) -> PlanOut:
        """The working for figures that are not saved yet."""
        society_id = resolve_create_society_id(user, data.society_id)
        self._check_audit(data.audit_id, society_id)
        p = LevyPlan(society_id=society_id, title=data.title, purpose=data.purpose, audit_id=data.audit_id,
                     works_cost=data.works_cost, other_cost=data.other_cost, contingency_pct=data.contingency_pct,
                     professional_pct=data.professional_pct, fund_available=data.fund_available, basis=data.basis,
                     instalment_count=data.instalment_count, first_due_on=data.first_due_on, status="draft")
        p.id = UUID(int=0)
        breakdown, live = self._work_out(p, society_id, {})
        audit = self.db.get(StructuralAudit, data.audit_id) if data.audit_id else None
        return PlanOut(
            id=p.id, society_id=society_id, title=p.title, purpose=p.purpose, audit_id=p.audit_id,
            audit_scope=audit.scope if audit else None, works_cost=p.works_cost, other_cost=p.other_cost,
            contingency_pct=p.contingency_pct, professional_pct=p.professional_pct, fund_available=p.fund_available,
            basis=p.basis, basis_label=BASIS_LABELS[p.basis], instalment_count=p.instalment_count, first_due_on=p.first_due_on,
            status="draft", status_label=PLAN_LABELS["draft"], approved_on=None, approval_reference=None, cancel_reason=None,
            breakdown=breakdown,
            shares=[self._share_out(UUID(s.flat_id), s.label, s.area_sqft, s.amount, s.exempt_reason, p.instalment_count, p.first_due_on)
                    for s in live])

    @staticmethod
    def _apply(p: LevyPlan, data: PlanIn) -> None:
        for k in ("title", "purpose", "audit_id", "works_cost", "other_cost", "contingency_pct", "professional_pct",
                  "fund_available", "basis", "instalment_count", "first_due_on"):
            setattr(p, k, getattr(data, k))

    def create(self, data: PlanIn, user: User, request=None) -> PlanOut:
        society_id = resolve_create_society_id(user, data.society_id)
        self._check_audit(data.audit_id, society_id)
        p = LevyPlan(society_id=society_id, status="draft", created_by=user.id)
        self._apply(p, data)
        self.db.add(p)
        self.db.flush()
        self._log(AuditAction.CREATE, p, user, request, new_values={"title": p.title, "works_cost": str(p.works_cost)})
        self.db.commit()
        return self._out(p)

    def update(self, plan_id: UUID, data: PlanIn, user: User, request=None) -> PlanOut:
        p = self._plan(plan_id, user)
        if p.status != "draft":
            raise HTTPException(409, f"A {p.status} levy plan cannot be changed")
        self._check_audit(data.audit_id, p.society_id)
        self._apply(p, data)
        self._log(AuditAction.UPDATE, p, user, request, new_values={"title": p.title, "works_cost": str(p.works_cost)})
        self.db.commit()
        return self._out(p)

    def get(self, plan_id: UUID, user: User) -> PlanOut:
        return self._out(self._plan(plan_id, user))

    def list(self, society_id: UUID, user: User) -> List[PlanRow]:
        assert_society_access(user, society_id)
        rows = self.db.query(LevyPlan).filter(LevyPlan.society_id == society_id).order_by(LevyPlan.created_at.desc()).all()
        out = []
        for p in rows:
            amount = p.amount_to_collect if p.amount_to_collect is not None else requirement(self._requirement(p)).amount_to_collect
            out.append(PlanRow(id=p.id, title=p.title, status=p.status, status_label=PLAN_LABELS[p.status],
                               basis_label=BASIS_LABELS[p.basis], amount_to_collect=amount, instalment_count=p.instalment_count,
                               first_due_on=p.first_due_on, approved_on=p.approved_on))
        return out

    # ── exemptions ───────────────────────────────────────────────────────────

    def exempt(self, plan_id: UUID, data: ExemptIn, user: User, request=None) -> PlanOut:
        p = self._plan(plan_id, user)
        if p.status != "draft":
            raise HTTPException(409, f"A {p.status} levy plan cannot be changed")
        if not any(f.id == data.flat_id for f in self._flats(p.society_id)):
            raise HTTPException(404, "Flat not found")
        existing = next((e for e in p.exemptions if e.flat_id == data.flat_id), None)
        if existing:
            existing.reason = data.reason
        else:
            p.exemptions.append(LevyExemption(flat_id=data.flat_id, reason=data.reason))
        self.db.flush()
        self._log(AuditAction.UPDATE, p, user, request, new_values={"exempted": str(data.flat_id), "reason": data.reason})
        self.db.commit()
        return self._out(p)

    def unexempt(self, plan_id: UUID, flat_id: UUID, user: User, request=None) -> PlanOut:
        p = self._plan(plan_id, user)
        if p.status != "draft":
            raise HTTPException(409, f"A {p.status} levy plan cannot be changed")
        e = next((e for e in p.exemptions if e.flat_id == flat_id), None)
        if e is None:
            raise HTTPException(404, "That flat is not exempt")
        p.exemptions.remove(e)
        self.db.flush()
        self._log(AuditAction.UPDATE, p, user, request, new_values={"exemption_removed": str(flat_id)})
        self.db.commit()
        return self._out(p)

    # ── approval ─────────────────────────────────────────────────────────────

    def approve(self, plan_id: UUID, data: ApproveIn, user: User, request=None) -> PlanOut:
        p = self._plan(plan_id, user)
        if p.status != "draft":
            raise HTTPException(409, f"This levy plan is already {p.status}")
        breakdown, shares = self._work_out(p, p.society_id, {e.flat_id: e.reason for e in p.exemptions})
        if breakdown.blockers:
            raise HTTPException(422, " ".join(breakdown.blockers))
        if breakdown.amount_to_collect <= 0:
            raise HTTPException(422, "There is nothing to collect: the money already set aside covers the requirement")
        for s in shares:
            p.shares.append(LevyShare(plan_id=p.id, flat_id=UUID(s.flat_id), flat_label=s.label, area_sqft=s.area_sqft,
                                      amount=s.amount, exempt_reason=s.exempt_reason))
        p.status, p.approved_on, p.approval_reference = "approved", data.approved_on, data.approval_reference
        p.amount_to_collect = breakdown.amount_to_collect
        self.db.flush()
        self._log(AuditAction.UPDATE, p, user, request,
                  new_values={"approved": data.approval_reference, "amount": str(p.amount_to_collect), "flats": breakdown.flats_charged})
        self.db.commit()
        return self._out(p)

    def cancel(self, plan_id: UUID, data: CancelIn, user: User, request=None) -> PlanOut:
        p = self._plan(plan_id, user)
        if p.status == "cancelled":
            raise HTTPException(409, "This levy plan is already cancelled")
        p.status, p.cancel_reason = "cancelled", data.reason
        self._log(AuditAction.UPDATE, p, user, request, new_values={"cancelled": data.reason})
        self.db.commit()
        return self._out(p)
