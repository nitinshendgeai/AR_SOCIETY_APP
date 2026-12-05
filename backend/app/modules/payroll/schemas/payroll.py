from datetime import date
from decimal import Decimal
from typing import List, Literal, Optional
from uuid import UUID

from pydantic import BaseModel, Field, field_validator, model_validator

from app.schemas.common import OrmBase

PayMode = Literal["cash", "bank_transfer", "upi", "cheque"]
MIN_DATE = date(1950, 1, 1)
MONEY = dict(ge=0, le=Decimal("100000000"), decimal_places=2)


def _text(v):
    if v is None:
        return None
    v = " ".join(str(v).split())
    return v or None


def _past(v: Optional[date]):
    if v is None:
        return None
    if v < MIN_DATE:
        raise ValueError("Date is too far in the past")
    if v > date.today():
        raise ValueError("Date cannot be in the future")
    return v


class SettingsIn(OrmBase):
    society_id: Optional[UUID] = None
    pf_wage_ceiling: Decimal = Field(gt=0, le=Decimal("10000000"), decimal_places=2)
    pf_cap_wages: bool = True
    pf_employer_pct: Decimal = Field(ge=0, le=100, decimal_places=2)
    esi_gross_ceiling: Decimal = Field(gt=0, le=Decimal("10000000"), decimal_places=2)
    esi_employer_pct: Decimal = Field(ge=0, le=100, decimal_places=2)
    overtime_multiplier: Decimal = Field(ge=1, le=5, decimal_places=2)


class SettingsOut(BaseModel):
    society_id: UUID
    pf_wage_ceiling: Decimal
    pf_cap_wages: bool
    pf_employer_pct: Decimal
    esi_gross_ceiling: Decimal
    esi_employer_pct: Decimal
    overtime_multiplier: Decimal
    is_default: bool


class RuleCheck(BaseModel):
    applies: bool
    rate_pct: float
    reason: str


class Applicability(BaseModel):
    staff_id: UUID
    staff_name: str
    monthly_gross: Decimal
    basic: Decimal
    pf: RuleCheck
    esi: RuleCheck
    is_default_settings: bool


class AdvanceIn(OrmBase):
    society_id: Optional[UUID] = None
    staff_id: UUID
    amount: Decimal = Field(gt=0, le=Decimal("100000000"), decimal_places=2)
    given_on: date
    reason: Optional[str] = Field(default=None, max_length=300)
    monthly_recovery: Decimal = Field(gt=0, le=Decimal("100000000"), decimal_places=2)

    @field_validator("reason", mode="before")
    @classmethod
    def _r(cls, v):
        return _text(v)

    @field_validator("given_on")
    @classmethod
    def _g(cls, v):
        return _past(v)

    @model_validator(mode="after")
    def _installment(self):
        if self.monthly_recovery > self.amount:
            raise ValueError("The monthly recovery cannot be more than the advance")
        return self


class AdvanceClose(OrmBase):
    note: str = Field(max_length=300)

    @field_validator("note", mode="before")
    @classmethod
    def _n(cls, v):
        v = _text(v)
        if not v:
            raise ValueError("Give a reason")
        return v


class AdvanceOut(BaseModel):
    id: UUID
    staff_id: UUID
    staff_name: str
    amount: Decimal
    given_on: date
    reason: Optional[str]
    monthly_recovery: Decimal
    recovered: Decimal
    outstanding: Decimal
    status: str
    closed_on: Optional[date]
    close_note: Optional[str]


class RunCreate(OrmBase):
    society_id: Optional[UUID] = None
    year: int = Field(ge=2000, le=2100)
    month: int = Field(ge=1, le=12)


class AdjustIn(OrmBase):
    bonus: Decimal = Field(default=Decimal(0), **MONEY)
    other_deduction: Decimal = Field(default=Decimal(0), **MONEY)
    note: Optional[str] = Field(default=None, max_length=300)

    @field_validator("note", mode="before")
    @classmethod
    def _n(cls, v):
        return _text(v)


class PayIn(OrmBase):
    paid_on: date
    mode: PayMode
    reference: Optional[str] = Field(default=None, max_length=120)
    payslip_ids: Optional[List[UUID]] = None        # None = every payslip of the run not yet paid

    @field_validator("reference", mode="before")
    @classmethod
    def _r(cls, v):
        return _text(v)

    @field_validator("paid_on")
    @classmethod
    def _p(cls, v):
        return _past(v)


class PayslipOut(BaseModel):
    id: UUID
    staff_id: UUID
    staff_name: str
    employee_code: Optional[str]
    working_days: int
    paid_days: Decimal
    absent_days: Decimal
    overtime_hours: Decimal
    basic: Decimal
    hra: Decimal
    conveyance: Decimal
    medical: Decimal
    special: Decimal
    shift_allowance: Decimal
    overtime_pay: Decimal
    bonus: Decimal
    gross: Decimal
    pf_employee: Decimal
    esi_employee: Decimal
    tds: Decimal
    advance_recovery: Decimal
    other_deduction: Decimal
    total_deductions: Decimal
    net: Decimal
    pf_employer: Decimal
    esi_employer: Decimal
    pf_applies: bool
    esi_applies: bool
    adjustment_note: Optional[str]
    notes: List[str]
    paid_on: Optional[date]
    pay_mode: Optional[str]
    pay_reference: Optional[str]


class Skipped(BaseModel):
    staff_id: UUID
    staff_name: str
    reason: str


class RunTotals(BaseModel):
    staff: int
    gross: Decimal
    deductions: Decimal
    net: Decimal
    pf_employer: Decimal
    esi_employer: Decimal
    paid: int
    net_paid: Decimal


class RunOut(BaseModel):
    id: UUID
    society_id: UUID
    year: int
    month: int
    status: str
    status_label: str
    finalized_on: Optional[date]
    totals: RunTotals
    payslips: List[PayslipOut]
    skipped: List[Skipped]


class RunRow(BaseModel):
    id: UUID
    year: int
    month: int
    status: str
    status_label: str
    staff: int
    net: Decimal
    paid: int


class RegisterRow(BaseModel):
    payslip_id: UUID
    year: int
    month: int
    staff_id: UUID
    staff_name: str
    employee_code: Optional[str]
    net: Decimal
    paid_on: Optional[date]
    pay_mode: Optional[str]
    pay_mode_label: Optional[str]
    pay_reference: Optional[str]


class Register(BaseModel):
    rows: List[RegisterRow]
    total_net: Decimal
    total_paid: Decimal
    total_unpaid: Decimal
