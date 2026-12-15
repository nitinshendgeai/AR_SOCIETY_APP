import calendar
from datetime import date
from decimal import Decimal
from typing import List, Optional
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.tenant_scope import assert_society_access, resolve_create_society_id
from app.models.audit_log import AuditAction
from app.models.society import Society
from app.models.user import User
from app.modules.accounts.services.postings import AccountPostings
from app.modules.payroll.models.payroll import (
    PAY_MODE_LABELS, RUN_LABELS, Payslip, PayslipAdvanceLine, PayrollRun, PayrollSettings, StaffAdvance,
)
from app.modules.payroll.schemas.payroll import (
    AdjustIn, AdvanceClose, AdvanceIn, AdvanceOut, Applicability, PayIn, PayslipOut, Register, RegisterRow, RuleCheck,
    RunCreate, RunOut, RunRow, RunTotals, SettingsIn, SettingsOut, Skipped,
)
from app.modules.payroll.services.payslip_pdf import generate_payslip_pdf
from app.modules.payroll.services.calculator import (
    ZERO, Attendance, OpenAdvance, Rules, Structure, calculate, cents, check_esi, check_pf,
)
from app.modules.staff.models.payroll_readiness import MonthlyAttendanceSummary, StaffSalaryStructure
from app.modules.staff.models.staff import Staff, StaffStatus
from app.modules.staff.services.payroll_service import PayrollService
from app.services.audit_service import AuditService

DEFAULTS = dict(pf_wage_ceiling=Decimal("15000.00"), pf_cap_wages=True, pf_employer_pct=Decimal("12.00"),
                esi_gross_ceiling=Decimal("21000.00"), esi_employer_pct=Decimal("3.25"),
                overtime_multiplier=Decimal("2.00"))
PAYABLE = (StaffStatus.ACTIVE, StaffStatus.PROBATION, StaffStatus.ON_LEAVE)


def _d(v) -> Decimal:
    return Decimal(str(v or 0))


class PayrollRunService:
    def __init__(self, db: Session):
        self.db = db

    def _audit(self, action, obj, user, request=None, **kw):
        AuditService.log(db=self.db, action=action, module="payroll", entity_id=str(obj.id),
                         entity_type=type(obj).__name__, user=user, request=request, **kw)

    # ── settings ─────────────────────────────────────────────────────────────

    def _settings_row(self, society_id: UUID) -> Optional[PayrollSettings]:
        return self.db.query(PayrollSettings).filter(PayrollSettings.society_id == society_id).first()

    def _settings_out(self, society_id: UUID) -> SettingsOut:
        r = self._settings_row(society_id)
        src = r if r else type("D", (), DEFAULTS)()
        return SettingsOut(society_id=society_id, pf_wage_ceiling=src.pf_wage_ceiling, pf_cap_wages=src.pf_cap_wages,
                           pf_employer_pct=src.pf_employer_pct, esi_gross_ceiling=src.esi_gross_ceiling,
                           esi_employer_pct=src.esi_employer_pct, overtime_multiplier=src.overtime_multiplier,
                           is_default=r is None)

    def _rules(self, society_id: UUID) -> Rules:
        s = self._settings_out(society_id)
        return Rules(pf_ceiling=_d(s.pf_wage_ceiling), pf_cap=s.pf_cap_wages, pf_employer_pct=_d(s.pf_employer_pct),
                     esi_ceiling=_d(s.esi_gross_ceiling), esi_employer_pct=_d(s.esi_employer_pct),
                     overtime_multiplier=_d(s.overtime_multiplier))

    def settings(self, society_id: UUID, user: User) -> SettingsOut:
        assert_society_access(user, society_id)
        return self._settings_out(society_id)

    def put_settings(self, data: SettingsIn, user: User, request=None) -> SettingsOut:
        society_id = resolve_create_society_id(user, data.society_id)
        r = self._settings_row(society_id)
        if r is None:
            r = PayrollSettings(society_id=society_id)
            self.db.add(r)
        for k in DEFAULTS:
            setattr(r, k, getattr(data, k))
        r.updated_by = user.id
        self.db.flush()
        self._audit(AuditAction.UPDATE, r, user, request, new_values=data.model_dump(mode="json", exclude={"society_id"}))
        self.db.commit()
        return self._settings_out(society_id)

    # ── lookups ──────────────────────────────────────────────────────────────

    def _staff(self, staff_id: UUID, user: User) -> Staff:
        s = self.db.get(Staff, staff_id)
        if s is None or (user.society_id is not None and s.society_id != user.society_id):
            raise HTTPException(404, "Staff not found")
        return s

    def _structure(self, staff_id: UUID, year: int, month: int) -> Optional[StaffSalaryStructure]:
        start, end = date(year, month, 1), date(year, month, calendar.monthrange(year, month)[1])
        return (self.db.query(StaffSalaryStructure)
                .filter(StaffSalaryStructure.staff_id == staff_id, StaffSalaryStructure.is_active == True,  # noqa: E712
                        StaffSalaryStructure.effective_from <= end,
                        (StaffSalaryStructure.effective_to == None) | (StaffSalaryStructure.effective_to >= start))  # noqa: E711
                .order_by(StaffSalaryStructure.effective_from.desc()).first())

    @staticmethod
    def _as_structure(st: StaffSalaryStructure) -> Structure:
        return Structure(basic=_d(st.basic_salary), hra=_d(st.hra), conveyance=_d(st.conveyance), medical=_d(st.medical),
                         special=_d(st.special_allowance), shift_allowance=_d(st.shift_allowance),
                         pf_pct=_d(st.pf_employee_pct), esi_pct=_d(st.esi_employee_pct), tds=_d(st.tds_monthly),
                         overtime_rate=_d(st.overtime_rate_per_hour) if st.overtime_rate_per_hour else None,
                         working_days=st.working_days_per_month)

    # ── applicability checker ────────────────────────────────────────────────

    def applicability(self, staff_id: UUID, user: User) -> Applicability:
        staff = self._staff(staff_id, user)
        today = date.today()
        st = self._structure(staff_id, today.year, today.month)
        if st is None:
            raise HTTPException(404, "This staff member has no salary structure; set one first")
        s, rules = self._as_structure(st), self._rules(staff.society_id)
        pf, pf_why = check_pf(s)
        esi, esi_why = check_esi(s, rules)
        if pf and rules.pf_cap and s.basic > rules.pf_ceiling:
            pf_why += f" The base is capped at Rs. {rules.pf_ceiling:,.2f}."
        return Applicability(staff_id=staff.id, staff_name=staff.full_name, monthly_gross=s.monthly_gross, basic=s.basic,
                             pf=RuleCheck(applies=pf, rate_pct=float(s.pf_pct), reason=pf_why),
                             esi=RuleCheck(applies=esi, rate_pct=float(s.esi_pct), reason=esi_why),
                             is_default_settings=self._settings_row(staff.society_id) is None)

    # ── advances ─────────────────────────────────────────────────────────────

    def _advance_out(self, a: StaffAdvance) -> AdvanceOut:
        return AdvanceOut(id=a.id, staff_id=a.staff_id, staff_name=a.staff.full_name if a.staff else "", amount=a.amount,
                          given_on=a.given_on, reason=a.reason, monthly_recovery=a.monthly_recovery,
                          recovered=a.recovered, outstanding=_d(a.amount) - _d(a.recovered), status=a.status,
                          closed_on=a.closed_on, close_note=a.close_note)

    def add_advance(self, data: AdvanceIn, user: User, request=None) -> AdvanceOut:
        society_id = resolve_create_society_id(user, data.society_id)
        staff = self._staff(data.staff_id, user)
        if staff.society_id != society_id:
            raise HTTPException(422, "Staff member does not belong to this society")
        a = StaffAdvance(society_id=society_id, staff_id=staff.id, amount=data.amount, given_on=data.given_on,
                         reason=data.reason, monthly_recovery=data.monthly_recovery, created_by=user.id)
        self.db.add(a)
        self.db.flush()
        self._audit(AuditAction.CREATE, a, user, request, new_values={"staff": staff.full_name, "amount": str(data.amount)})
        AccountPostings(self.db).run("post_staff_advance", a, user)
        self.db.commit()
        self.db.refresh(a)
        return self._advance_out(a)

    def list_advances(self, society_id: UUID, user: User, staff_id: Optional[UUID] = None,
                      status: Optional[str] = None) -> List[AdvanceOut]:
        assert_society_access(user, society_id)
        q = self.db.query(StaffAdvance).filter(StaffAdvance.society_id == society_id)
        if staff_id:
            q = q.filter(StaffAdvance.staff_id == staff_id)
        if status:
            q = q.filter(StaffAdvance.status == status)
        return [self._advance_out(a) for a in q.order_by(StaffAdvance.given_on.desc()).all()]

    def close_advance(self, advance_id: UUID, data: AdvanceClose, user: User, request=None) -> AdvanceOut:
        a = self.db.get(StaffAdvance, advance_id)
        if a is None or (user.society_id is not None and a.society_id != user.society_id):
            raise HTTPException(404, "Advance not found")
        if a.status != "open":
            raise HTTPException(409, f"This advance is already {a.status}")
        a.status, a.closed_on, a.close_note = "waived", date.today(), data.note
        self._audit(AuditAction.UPDATE, a, user, request, new_values={"waived": str(_d(a.amount) - _d(a.recovered))})
        AccountPostings(self.db).run("post_staff_advance_waiver", a, user)
        self.db.commit()
        return self._advance_out(a)

    def _open_advances(self, staff_id: UUID) -> List[OpenAdvance]:
        rows = (self.db.query(StaffAdvance).filter(StaffAdvance.staff_id == staff_id, StaffAdvance.status == "open")
                .order_by(StaffAdvance.given_on, StaffAdvance.created_at).all())
        return [OpenAdvance(id=a.id, monthly_recovery=_d(a.monthly_recovery), outstanding=_d(a.amount) - _d(a.recovered))
                for a in rows]

    # ── runs ─────────────────────────────────────────────────────────────────

    def _run(self, run_id: UUID, user: User) -> PayrollRun:
        r = self.db.get(PayrollRun, run_id)
        if r is None or (user.society_id is not None and r.society_id != user.society_id):
            raise HTTPException(404, "Payroll run not found")
        return r

    def _summary(self, staff: Staff, year: int, month: int, user: User) -> MonthlyAttendanceSummary:
        """The month's attendance, freshly totalled unless it is already locked."""
        s = (self.db.query(MonthlyAttendanceSummary).filter(
            MonthlyAttendanceSummary.staff_id == staff.id, MonthlyAttendanceSummary.year == year,
            MonthlyAttendanceSummary.month == month).first())
        if s is not None and s.is_finalized:
            return s
        return PayrollService(self.db).aggregate_monthly_attendance(staff.society_id, staff.id, year, month, user)

    def _payslip(self, run: PayrollRun, staff: Staff, st: StaffSalaryStructure, user: User, bonus=ZERO, other=ZERO,
                 note=None) -> Payslip:
        summ = self._summary(staff, run.year, run.month, user)
        att = Attendance(present=summ.present_days, half=summ.half_day_count, leave=summ.leave_days,
                         holiday=summ.holiday_days, absent=summ.absent_days, overtime_hours=_d(summ.total_overtime_hours))
        res = calculate(self._as_structure(st), att, self._rules(run.society_id), bonus=bonus, other_deduction=other,
                        advances=self._open_advances(staff.id))
        p = Payslip(run_id=run.id, society_id=run.society_id, staff_id=staff.id, staff_name=staff.full_name,
                    employee_code=staff.employee_code, working_days=st.working_days_per_month, paid_days=res.paid_days,
                    absent_days=Decimal(summ.absent_days), overtime_hours=_d(summ.total_overtime_hours),
                    basic=res.basic, hra=res.hra, conveyance=res.conveyance, medical=res.medical, special=res.special,
                    shift_allowance=res.shift_allowance, overtime_pay=res.overtime_pay, bonus=res.bonus, gross=res.gross,
                    pf_employee=res.pf_employee, esi_employee=res.esi_employee, tds=res.tds,
                    advance_recovery=res.advance_recovery, other_deduction=res.other_deduction,
                    total_deductions=res.total_deductions, net=res.net, pf_employer=res.pf_employer,
                    esi_employer=res.esi_employer, pf_applies=res.pf_applies, esi_applies=res.esi_applies,
                    adjustment_note=note, notes="\n".join(res.notes) or None)
        p.advance_lines = [PayslipAdvanceLine(advance_id=aid, amount=amt) for aid, amt in res.advance_lines]
        return p

    def _payable_staff(self, society_id: UUID) -> List[Staff]:
        return (self.db.query(Staff).filter(Staff.society_id == society_id, Staff.status.in_(PAYABLE),
                                            Staff.is_active == True).order_by(Staff.full_name).all())  # noqa: E712

    def _fill(self, run: PayrollRun, user: User, keep: Optional[dict] = None) -> None:
        keep = keep or {}
        month_end = date(run.year, run.month, calendar.monthrange(run.year, run.month)[1])
        slips: List[Payslip] = []   # built first: totalling attendance commits, which would invalidate run.payslips
        for staff in self._payable_staff(run.society_id):
            if staff.joining_date and staff.joining_date > month_end:
                continue
            st = self._structure(staff.id, run.year, run.month)
            if st is None:
                continue
            bonus, other, note = keep.get(staff.id, (ZERO, ZERO, None))
            slips.append(self._payslip(run, staff, st, user, bonus, other, note))
        run.payslips.extend(slips)

    def create_run(self, data: RunCreate, user: User, request=None) -> RunOut:
        society_id = resolve_create_society_id(user, data.society_id)
        today = date.today()
        if (data.year, data.month) > (today.year, today.month):
            raise HTTPException(422, "Payroll cannot be run for a month that has not started")
        if (self.db.query(PayrollRun).filter(PayrollRun.society_id == society_id, PayrollRun.year == data.year,
                                             PayrollRun.month == data.month).first()):
            raise HTTPException(409, "A payroll run for this month already exists")
        run = PayrollRun(society_id=society_id, year=data.year, month=data.month, status="draft", created_by=user.id)
        self.db.add(run)
        self.db.flush()
        self._fill(run, user)
        if not run.payslips:
            self.db.delete(run)
            self.db.flush()
            raise HTTPException(422, "No staff member has a salary structure for this month. Set salary structures first.")
        self._audit(AuditAction.CREATE, run, user, request,
                    new_values={"month": f"{data.year}-{data.month:02d}", "staff": len(run.payslips)})
        try:
            self.db.commit()
        except IntegrityError:
            self.db.rollback()
            raise HTTPException(409, "A payroll run for this month already exists")
        return self.run_out(self._run(run.id, user))

    def recompute(self, run_id: UUID, user: User, request=None) -> RunOut:
        run = self._run(run_id, user)
        if run.status != "draft":
            raise HTTPException(409, "Only a draft run can be recalculated")
        keep = {p.staff_id: (_d(p.bonus), _d(p.other_deduction), p.adjustment_note) for p in run.payslips}
        run.payslips[:] = []
        self.db.flush()
        self._fill(run, user, keep)
        self._audit(AuditAction.UPDATE, run, user, request, new_values={"recalculated": len(run.payslips)})
        self.db.commit()
        return self.run_out(self._run(run.id, user))

    def adjust(self, run_id: UUID, payslip_id: UUID, data: AdjustIn, user: User, request=None) -> RunOut:
        run = self._run(run_id, user)
        if run.status != "draft":
            raise HTTPException(409, "Only a draft run can be adjusted")
        if not any(p.id == payslip_id for p in run.payslips):
            raise HTTPException(404, "Payslip not found")
        keep = {p.staff_id: (_d(p.bonus), _d(p.other_deduction), p.adjustment_note) for p in run.payslips}
        target = next(p for p in run.payslips if p.id == payslip_id)
        keep[target.staff_id] = (data.bonus, data.other_deduction, data.note)
        run.payslips[:] = []
        self.db.flush()
        self._fill(run, user, keep)
        self._audit(AuditAction.UPDATE, run, user, request, new_values={"adjusted": target.staff_name})
        self.db.commit()
        return self.run_out(self._run(run.id, user))

    def finalize(self, run_id: UUID, user: User, request=None) -> RunOut:
        run = self._run(run_id, user)
        if run.status != "draft":
            raise HTTPException(409, f"This run is already {run.status}")
        keep = {p.staff_id: (_d(p.bonus), _d(p.other_deduction), p.adjustment_note) for p in run.payslips}
        run.payslips[:] = []                 # recalculated now, so a finalized slip reflects the books as they stand
        self.db.flush()
        self._fill(run, user, keep)
        if not run.payslips:
            raise HTTPException(422, "There are no payslips to finalize")
        for p in run.payslips:
            for line in p.advance_lines:
                adv = self.db.get(StaffAdvance, line.advance_id)
                adv.recovered = _d(adv.recovered) + _d(line.amount)
                if _d(adv.recovered) >= _d(adv.amount):
                    adv.status, adv.closed_on = "closed", date.today()
            summ = (self.db.query(MonthlyAttendanceSummary).filter(
                MonthlyAttendanceSummary.staff_id == p.staff_id, MonthlyAttendanceSummary.year == run.year,
                MonthlyAttendanceSummary.month == run.month).first())
            if summ is not None and not summ.is_finalized:
                summ.is_finalized, summ.finalized_by = True, user.id
        run.status, run.finalized_on, run.finalized_by = "finalized", date.today(), user.id
        self._audit(AuditAction.APPROVE, run, user, request,
                    new_values={"net": str(sum((_d(p.net) for p in run.payslips), ZERO))})
        AccountPostings(self.db).run("post_payroll_run", run, user)
        self.db.commit()
        return self.run_out(self._run(run.id, user))

    def pay(self, run_id: UUID, data: PayIn, user: User, request=None) -> RunOut:
        run = self._run(run_id, user)
        if run.status == "draft":
            raise HTTPException(409, "Finalize the run before recording payments")
        if data.paid_on < date(run.year, run.month, 1):
            raise HTTPException(422, "Salary cannot be paid before the month it is for")
        targets = [p for p in run.payslips if p.paid_on is None]
        if data.payslip_ids is not None:
            ids = set(data.payslip_ids)
            if not ids <= {p.id for p in run.payslips}:
                raise HTTPException(404, "A payslip is not in this run")
            if any(p.paid_on is not None for p in run.payslips if p.id in ids):
                raise HTTPException(409, "A payslip you chose has already been paid")
            targets = [p for p in targets if p.id in ids]
        if not targets:
            raise HTTPException(409, "Nothing left to pay")
        for p in targets:
            p.paid_on, p.pay_mode, p.pay_reference = data.paid_on, data.mode, data.reference
        if all(p.paid_on is not None for p in run.payslips):
            run.status = "paid"
        self._audit(AuditAction.UPDATE, run, user, request, new_values={"paid": len(targets), "mode": data.mode})
        AccountPostings(self.db).run("post_payroll_payment", run, targets, data.mode, data.paid_on, data.reference, user)
        self.db.commit()
        return self.run_out(self._run(run.id, user))

    def payslip_pdf(self, run_id: UUID, payslip_id: UUID, user: User):
        run = self._run(run_id, user)
        if run.status == "draft":
            raise HTTPException(409, "Finalize the run before printing payslips")
        slip = next((p for p in run.payslips if p.id == payslip_id), None)
        if slip is None:
            raise HTTPException(404, "Payslip not found")
        society = self.db.query(Society).filter(Society.id == run.society_id).first()
        name = "".join(c if c.isalnum() else "-" for c in slip.staff_name).strip("-").lower() or "staff"
        return generate_payslip_pdf(run, slip, society), f"payslip-{run.year}-{run.month:02d}-{name}"

    # ── output ───────────────────────────────────────────────────────────────

    def _slip_out(self, p: Payslip) -> PayslipOut:
        return PayslipOut(
            id=p.id, staff_id=p.staff_id, staff_name=p.staff_name, employee_code=p.employee_code,
            working_days=p.working_days, paid_days=p.paid_days, absent_days=p.absent_days, overtime_hours=p.overtime_hours,
            basic=p.basic, hra=p.hra, conveyance=p.conveyance, medical=p.medical, special=p.special,
            shift_allowance=p.shift_allowance, overtime_pay=p.overtime_pay, bonus=p.bonus, gross=p.gross,
            pf_employee=p.pf_employee, esi_employee=p.esi_employee, tds=p.tds, advance_recovery=p.advance_recovery,
            other_deduction=p.other_deduction, total_deductions=p.total_deductions, net=p.net, pf_employer=p.pf_employer,
            esi_employer=p.esi_employer, pf_applies=p.pf_applies, esi_applies=p.esi_applies,
            adjustment_note=p.adjustment_note, notes=(p.notes or "").splitlines(), paid_on=p.paid_on,
            pay_mode=p.pay_mode, pay_reference=p.pay_reference)

    def run_out(self, run: PayrollRun) -> RunOut:
        slips = list(run.payslips)
        total = lambda attr: sum((_d(getattr(p, attr)) for p in slips), ZERO)  # noqa: E731
        skipped: List[Skipped] = []
        if run.status == "draft":
            have = {p.staff_id for p in slips}
            for s in self._payable_staff(run.society_id):
                if s.id not in have:
                    reason = ("Joined after this month" if s.joining_date and s.joining_date > date(
                        run.year, run.month, calendar.monthrange(run.year, run.month)[1])
                        else "No salary structure for this month")
                    skipped.append(Skipped(staff_id=s.id, staff_name=s.full_name, reason=reason))
        paid = [p for p in slips if p.paid_on]
        return RunOut(
            id=run.id, society_id=run.society_id, year=run.year, month=run.month, status=run.status,
            status_label=RUN_LABELS[run.status], finalized_on=run.finalized_on,
            totals=RunTotals(staff=len(slips), gross=total("gross"), deductions=total("total_deductions"), net=total("net"),
                             pf_employer=total("pf_employer"), esi_employer=total("esi_employer"), paid=len(paid),
                             net_paid=sum((_d(p.net) for p in paid), ZERO)),
            payslips=[self._slip_out(p) for p in slips], skipped=skipped)

    def get_run(self, run_id: UUID, user: User) -> RunOut:
        return self.run_out(self._run(run_id, user))

    def list_runs(self, society_id: UUID, user: User) -> List[RunRow]:
        assert_society_access(user, society_id)
        rows = (self.db.query(PayrollRun).filter(PayrollRun.society_id == society_id)
                .order_by(PayrollRun.year.desc(), PayrollRun.month.desc()).all())
        return [RunRow(id=r.id, year=r.year, month=r.month, status=r.status, status_label=RUN_LABELS[r.status],
                       staff=len(r.payslips), net=sum((_d(p.net) for p in r.payslips), ZERO),
                       paid=sum(1 for p in r.payslips if p.paid_on)) for r in rows]

    def register(self, society_id: UUID, user: User, year: Optional[int] = None, month: Optional[int] = None,
                 staff_id: Optional[UUID] = None) -> Register:
        """The salary payment register: every finalized payslip, with how and when it was paid."""
        assert_society_access(user, society_id)
        q = (self.db.query(Payslip, PayrollRun).join(PayrollRun, Payslip.run_id == PayrollRun.id)
             .filter(PayrollRun.society_id == society_id, PayrollRun.status.in_(("finalized", "paid"))))
        if year:
            q = q.filter(PayrollRun.year == year)
        if month:
            q = q.filter(PayrollRun.month == month)
        if staff_id:
            q = q.filter(Payslip.staff_id == staff_id)
        rows = [RegisterRow(payslip_id=p.id, year=r.year, month=r.month, staff_id=p.staff_id, staff_name=p.staff_name,
                            employee_code=p.employee_code, net=p.net, paid_on=p.paid_on, pay_mode=p.pay_mode,
                            pay_mode_label=PAY_MODE_LABELS.get(p.pay_mode), pay_reference=p.pay_reference)
                for p, r in q.order_by(PayrollRun.year.desc(), PayrollRun.month.desc(), Payslip.staff_name).all()]
        total = sum((_d(x.net) for x in rows), ZERO)
        paid = sum((_d(x.net) for x in rows if x.paid_on), ZERO)
        return Register(rows=rows, total_net=total, total_paid=paid, total_unpaid=total - paid)
