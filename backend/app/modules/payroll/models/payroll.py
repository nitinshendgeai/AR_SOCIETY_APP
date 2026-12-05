"""Payroll: society settings, staff advances, monthly runs, payslips and the payment register.

The salary structure and the monthly attendance summary already exist (staff module); a run reads them and writes a
payslip per staff member. A draft run can be recomputed; a finalized run is the record and is never changed."""
from sqlalchemy import Boolean, Column, Date, ForeignKey, Index, Integer, Numeric, String, Text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship

from app.db.base import Base, TimestampMixin

RUN_STATUSES = ("draft", "finalized", "paid")
RUN_LABELS = {"draft": "Draft", "finalized": "Finalized", "paid": "Paid"}
ADVANCE_STATUSES = ("open", "closed", "waived")
PAY_MODES = ("cash", "bank_transfer", "upi", "cheque")
PAY_MODE_LABELS = {"cash": "Cash", "bank_transfer": "Bank transfer", "upi": "UPI", "cheque": "Cheque"}


class PayrollSettings(Base, TimestampMixin):
    """Statutory ceilings and rates. The defaults are the commonly applied ones, flagged as defaults until the society
    saves its own: they change with the law, so they are settings and not constants."""
    __tablename__ = "payroll_settings"
    __table_args__ = (Index("uq_payroll_settings_society", "society_id", unique=True),)

    society_id          = Column(UUID(as_uuid=True), ForeignKey("societies.id", ondelete="CASCADE"), nullable=False)
    pf_wage_ceiling     = Column(Numeric(12, 2), nullable=False)        # monthly PF wage the contribution is capped at
    pf_cap_wages        = Column(Boolean, nullable=False, default=True)  # cap the base at the ceiling (else actual basic)
    pf_employer_pct     = Column(Numeric(5, 2), nullable=False)
    esi_gross_ceiling   = Column(Numeric(12, 2), nullable=False)        # ESI applies while monthly gross is within this
    esi_employer_pct    = Column(Numeric(5, 2), nullable=False)
    overtime_multiplier = Column(Numeric(4, 2), nullable=False)         # when no explicit overtime rate is on the structure
    updated_by          = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)


class StaffAdvance(Base, TimestampMixin):
    """Money given to a staff member in advance and recovered from later salaries."""
    __tablename__ = "staff_advances"

    society_id       = Column(UUID(as_uuid=True), ForeignKey("societies.id", ondelete="CASCADE"), nullable=False, index=True)
    staff_id         = Column(UUID(as_uuid=True), ForeignKey("staff.id", ondelete="CASCADE"), nullable=False, index=True)
    amount           = Column(Numeric(12, 2), nullable=False)
    given_on         = Column(Date, nullable=False)
    reason           = Column(String(300), nullable=True)
    monthly_recovery = Column(Numeric(12, 2), nullable=False)           # the most taken from each month's salary
    recovered        = Column(Numeric(12, 2), nullable=False, default=0)
    status           = Column(String(10), nullable=False, default="open", index=True)
    closed_on        = Column(Date, nullable=True)
    close_note       = Column(String(300), nullable=True)
    created_by       = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)

    staff = relationship("Staff")


class PayrollRun(Base, TimestampMixin):
    __tablename__ = "payroll_runs"
    __table_args__ = (Index("uq_payroll_run_month", "society_id", "year", "month", unique=True),)

    society_id   = Column(UUID(as_uuid=True), ForeignKey("societies.id", ondelete="CASCADE"), nullable=False, index=True)
    year         = Column(Integer, nullable=False)
    month        = Column(Integer, nullable=False)
    status       = Column(String(10), nullable=False, default="draft", index=True)
    finalized_on = Column(Date, nullable=True)
    finalized_by = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_by   = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)

    payslips = relationship("Payslip", cascade="all, delete-orphan", lazy="selectin", order_by="Payslip.staff_name")


class Payslip(Base, TimestampMixin):
    """One staff member's pay for the month. Every figure is stored as calculated, so a finalized slip never shifts."""
    __tablename__ = "payslips"
    __table_args__ = (Index("uq_payslip_run_staff", "run_id", "staff_id", unique=True),)

    run_id        = Column(UUID(as_uuid=True), ForeignKey("payroll_runs.id", ondelete="CASCADE"), nullable=False, index=True)
    society_id    = Column(UUID(as_uuid=True), ForeignKey("societies.id", ondelete="CASCADE"), nullable=False, index=True)
    staff_id      = Column(UUID(as_uuid=True), ForeignKey("staff.id", ondelete="CASCADE"), nullable=False, index=True)
    staff_name    = Column(String(255), nullable=False)
    employee_code = Column(String(20), nullable=True)

    working_days  = Column(Integer, nullable=False)
    paid_days     = Column(Numeric(6, 2), nullable=False)
    absent_days   = Column(Numeric(6, 2), nullable=False, default=0)
    overtime_hours = Column(Numeric(7, 2), nullable=False, default=0)

    basic         = Column(Numeric(12, 2), nullable=False, default=0)    # earned for the month, after the attendance proration
    hra           = Column(Numeric(12, 2), nullable=False, default=0)
    conveyance    = Column(Numeric(12, 2), nullable=False, default=0)
    medical       = Column(Numeric(12, 2), nullable=False, default=0)
    special       = Column(Numeric(12, 2), nullable=False, default=0)
    shift_allowance = Column(Numeric(12, 2), nullable=False, default=0)
    overtime_pay  = Column(Numeric(12, 2), nullable=False, default=0)
    bonus         = Column(Numeric(12, 2), nullable=False, default=0)
    gross         = Column(Numeric(12, 2), nullable=False, default=0)

    pf_employee   = Column(Numeric(12, 2), nullable=False, default=0)
    esi_employee  = Column(Numeric(12, 2), nullable=False, default=0)
    tds           = Column(Numeric(12, 2), nullable=False, default=0)
    advance_recovery = Column(Numeric(12, 2), nullable=False, default=0)
    other_deduction  = Column(Numeric(12, 2), nullable=False, default=0)
    total_deductions = Column(Numeric(12, 2), nullable=False, default=0)
    net           = Column(Numeric(12, 2), nullable=False, default=0)

    pf_employer   = Column(Numeric(12, 2), nullable=False, default=0)     # the society's own contribution, not deducted
    esi_employer  = Column(Numeric(12, 2), nullable=False, default=0)

    pf_applies    = Column(Boolean, nullable=False, default=False)
    esi_applies   = Column(Boolean, nullable=False, default=False)
    adjustment_note = Column(String(300), nullable=True)
    notes         = Column(Text, nullable=True)                           # cautions raised while calculating

    paid_on       = Column(Date, nullable=True)
    pay_mode      = Column(String(15), nullable=True)
    pay_reference = Column(String(120), nullable=True)

    advance_lines = relationship("PayslipAdvanceLine", cascade="all, delete-orphan", lazy="selectin")


class PayslipAdvanceLine(Base, TimestampMixin):
    """How much of a payslip's advance recovery went against each advance; applied to the advance when the run is finalized."""
    __tablename__ = "payslip_advance_lines"

    payslip_id = Column(UUID(as_uuid=True), ForeignKey("payslips.id", ondelete="CASCADE"), nullable=False, index=True)
    advance_id = Column(UUID(as_uuid=True), ForeignKey("staff_advances.id", ondelete="CASCADE"), nullable=False, index=True)
    amount     = Column(Numeric(12, 2), nullable=False)
