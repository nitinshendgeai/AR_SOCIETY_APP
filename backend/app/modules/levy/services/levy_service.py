from datetime import date
from uuid import uuid5, NAMESPACE_URL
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
from app.modules.billing.models.billing import (
    BillStatus, ChargeType, FlatCharge, FlatChargeKind, FlatChargeStatus, MaintenanceBill,
)
from app.modules.billing.services.flat_charges import FlatChargeService
from app.modules.billing.services.credit_ledger import check_ledger, ledger_kind, still_open_to_choice
from app.modules.accounts.models.accounts import Account
from app.modules.levy.models.levy import BASIS_LABELS, PLAN_LABELS, LevyExemption, LevyPlan, LevyShare
from app.modules.levy.schemas.levy import (
    ApproveIn, BreakdownOut, CancelIn, ExemptIn, InstalmentOut, PlanIn, PlanOut, PlanRow, PostOut, ShareOut,
    TrackFlat, TrackInstalment, TrackOut,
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
            approval_reference=p.approval_reference, cancel_reason=p.cancel_reason, breakdown=breakdown, shares=shares,
            **self._credit_out(p))

    # ── plans ────────────────────────────────────────────────────────────────

    def _credit_out(self, p) -> dict:
        account = self.db.get(Account, p.credit_ledger_id) if p.credit_ledger_id else None
        return {"credit_ledger_id": p.credit_ledger_id, "credit_ledger_name": account.name if account else None,
                "credit_kind": ledger_kind(account)}

    def preview(self, data: PlanIn, user: User) -> PlanOut:
        """The working for figures that are not saved yet."""
        society_id = resolve_create_society_id(user, data.society_id)
        self._check_audit(data.audit_id, society_id)
        p = LevyPlan(society_id=society_id, title=data.title, purpose=data.purpose, audit_id=data.audit_id,
                     works_cost=data.works_cost, other_cost=data.other_cost, contingency_pct=data.contingency_pct,
                     professional_pct=data.professional_pct, fund_available=data.fund_available, basis=data.basis,
                     instalment_count=data.instalment_count, first_due_on=data.first_due_on, status="draft")
        p.id = UUID(int=0)
        if data.credit_ledger_id:
            check_ledger(self.db, society_id, data.credit_ledger_id)
        p.credit_ledger_id = data.credit_ledger_id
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
                    for s in live],
            **self._credit_out(p))

    def _apply(self, p: LevyPlan, data: PlanIn) -> None:
        if "credit_ledger_id" in data.model_fields_set:            # an older app does not send it: keep the choice
            if data.credit_ledger_id:
                check_ledger(self.db, p.society_id, data.credit_ledger_id)
            p.credit_ledger_id = data.credit_ledger_id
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
        withdrawn = self._withdraw(p, data.reason, user)
        p.status, p.cancel_reason = "cancelled", data.reason
        self._log(AuditAction.UPDATE, p, user, request, new_values={"cancelled": data.reason, "charges_withdrawn": withdrawn})
        self.db.commit()
        return self._out(p)

    # ── bill posting and payment tracking ────────────────────────────────────

    SOURCE = "levy"

    @staticmethod
    def _source_id(plan_id: UUID, flat_id: UUID, no: int) -> UUID:
        """The same plan, flat and instalment always give the same id, so posting twice cannot double-charge."""
        return uuid5(NAMESPACE_URL, f"levy:{plan_id}:{flat_id}:{no}")

    def _plan_charges(self, p: LevyPlan) -> dict:
        ids = {self._source_id(p.id, s.flat_id, n): (s.flat_id, n)
               for s in p.shares if not s.exempt_reason and s.amount > 0 for n in range(1, p.instalment_count + 1)}
        if not ids:
            return {}
        rows = (self.db.query(FlatCharge).filter(FlatCharge.source_type == self.SOURCE, FlatCharge.source_id.in_(list(ids)),
                                                 FlatCharge.is_active == True)  # noqa: E712
                .order_by(FlatCharge.created_at).all())
        out = {}
        for fc in rows:                         # the latest per source wins
            out[ids[fc.source_id]] = fc
        return out

    def post(self, plan_id: UUID, user: User, request=None, credit_ledger_id: Optional[UUID] = None) -> PostOut:
        """Raise each charged flat's instalments as one-off charges, to go on its maintenance bills from the due date."""
        p = self._plan(plan_id, user)
        if p.status != "approved":
            raise HTTPException(409, "Only an approved levy plan can be posted to bills")
        ledger_id = self._posting_ledger(p, credit_ledger_id)
        svc = FlatChargeService(self.db)
        new = old = 0
        flats = set()
        for sh in p.shares:
            if sh.exempt_reason or sh.amount <= 0:
                continue
            flats.add(sh.flat_id)
            for no, due, amt in instalments(Decimal(sh.amount), p.instalment_count, p.first_due_on):
                sid = self._source_id(p.id, sh.flat_id, no)
                had = svc.for_source(self.SOURCE, sid)
                if had is not None and had.status != FlatChargeStatus.CANCELLED:
                    if still_open_to_choice(had):                   # not on an issued bill: it follows the plan
                        had.credit_ledger_id = ledger_id
                    old += 1
                    continue
                title = f"{p.title} — instalment {no} of {p.instalment_count}"
                fc = svc.raise_for_source(
                    society_id=p.society_id, flat_id=sh.flat_id, kind=FlatChargeKind.EXTRA, title=title, amount=amt,
                    source_type=self.SOURCE, source_id=sid, user=user, reason=p.purpose,
                    charge_type=ChargeType.SPECIAL_ASSESSMENT, effective_date=due, credit_ledger_id=ledger_id)
                new += 1 if fc else 0
        self._log(AuditAction.UPDATE, p, user, request,
                  new_values={"posted": new, "already_posted": old, "credit_ledger": str(ledger_id)})
        self.db.commit()
        total = sum((c.amount for c in self._plan_charges(p).values() if c.status != FlatChargeStatus.CANCELLED), ZERO)
        return PostOut(posted=new, already_posted=old, flats=len(flats), total=total)

    def _posting_ledger(self, p: LevyPlan, chosen: Optional[UUID]) -> UUID:
        """The ledger the levy is collected into. It can still be chosen or changed while none of the levy is on a
        bill; once some is, the rest goes to the same place."""
        ledger_id = chosen or p.credit_ledger_id
        if ledger_id is None:
            raise HTTPException(422, "Choose what this levy is for (a fund or an income ledger) before posting it")
        check_ledger(self.db, p.society_id, ledger_id)
        if p.credit_ledger_id and ledger_id != p.credit_ledger_id and any(
                c.status == FlatChargeStatus.BILLED for c in self._plan_charges(p).values()):
            raise HTTPException(409, "Some of this levy is already on bills, so its ledger can't be changed")
        p.credit_ledger_id = ledger_id
        return ledger_id

    def _withdraw(self, p: LevyPlan, reason: str, user: User) -> int:
        n = 0
        svc = FlatChargeService(self.db)
        for (_, _), fc in self._plan_charges(p).items():
            if svc.withdraw_for_source(self.SOURCE, fc.source_id, f"Levy cancelled: {reason}", user) == "cancelled":
                n += 1
        return n

    def track(self, plan_id: UUID, user: User) -> TrackOut:
        """Where each instalment stands: not posted, waiting for a bill, billed, part-paid or paid. Payments are
        recorded against a whole bill, so an instalment counts as paid when its bill has been paid in full."""
        p = self._plan(plan_id, user)
        if p.status == "draft":
            raise HTTPException(409, "A draft levy plan has nothing to track")
        charges = self._plan_charges(p)
        bills = {}
        bill_ids = {c.bill_id for c in charges.values() if c.bill_id}
        if bill_ids:
            bills = {b.id: b for b in self.db.query(MaintenanceBill).filter(MaintenanceBill.id.in_(bill_ids)).all()}
        labels = {"not_posted": "Not posted", "pending": "Waiting for a bill", "billed": "Billed, unpaid",
                  "partly_paid": "Part-paid", "paid": "Paid", "withdrawn": "Withdrawn"}
        tot = dict(posted=ZERO, billed=ZERO, settled=ZERO, not_posted=ZERO)
        flats = []
        for sh in p.shares:
            if sh.exempt_reason or sh.amount <= 0:
                continue
            rows, settled = [], ZERO
            for no, due, amt in instalments(Decimal(sh.amount), p.instalment_count, p.first_due_on):
                fc = charges.get((sh.flat_id, no))
                bill = bills.get(fc.bill_id) if fc is not None and fc.bill_id else None
                if fc is None:
                    state = "not_posted"
                elif fc.status == FlatChargeStatus.CANCELLED:
                    state = "withdrawn"
                elif bill is None or fc.status != FlatChargeStatus.BILLED or bill.bill_status == BillStatus.CANCELLED:
                    state = "pending"
                elif bill.outstanding <= 0:
                    state = "paid"
                elif bill.paid_amount > 0:
                    state = "partly_paid"
                else:
                    state = "billed"
                if state in ("not_posted", "withdrawn"):
                    tot["not_posted"] += amt
                else:
                    tot["posted"] += amt
                    if state in ("billed", "partly_paid", "paid"):
                        tot["billed"] += amt
                    if state == "paid":
                        tot["settled"] += amt
                        settled += amt
                rows.append(TrackInstalment(no=no, due_on=due, amount=amt, state=state, state_label=labels[state],
                                            invoice_number=bill.invoice_number if bill and state in ("billed", "partly_paid", "paid") else None,
                                            bill_total=bill.total_amount if bill and state in ("billed", "partly_paid", "paid") else None,
                                            bill_paid=bill.paid_amount if bill and state in ("billed", "partly_paid", "paid") else None))
            flats.append(TrackFlat(flat_id=sh.flat_id, flat_label=sh.flat_label, amount=sh.amount, settled=settled,
                                   outstanding=Decimal(sh.amount) - settled, instalments=rows))
        total = p.amount_to_collect or ZERO
        return TrackOut(plan_id=p.id, status=p.status, total=total, posted=tot["posted"], billed=tot["billed"],
                        settled=tot["settled"], outstanding=total - tot["settled"], not_posted=tot["not_posted"], flats=flats,
                        note="A payment is recorded against a whole maintenance bill, so an instalment shows as paid only "
                             "once the bill it is on has been paid in full.")
