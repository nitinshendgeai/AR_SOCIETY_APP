from datetime import date
from decimal import Decimal
from typing import List, Literal, Optional
from uuid import UUID

from pydantic import BaseModel, Field, field_validator

from app.schemas.common import OrmBase

Basis = Literal["equal", "area"]
MONEY = dict(ge=0, le=Decimal("10000000000"), decimal_places=2)
PCT = dict(ge=0, le=100, decimal_places=2)


def _text(v):
    if v is None:
        return None
    v = " ".join(str(v).split())
    return v or None


class PlanIn(OrmBase):
    society_id: Optional[UUID] = None
    title: str = Field(min_length=1, max_length=200)
    purpose: Optional[str] = Field(default=None, max_length=2000)
    audit_id: Optional[UUID] = None
    works_cost: Decimal = Field(gt=0, le=Decimal("10000000000"), decimal_places=2)
    other_cost: Decimal = Field(default=Decimal(0), **MONEY)
    contingency_pct: Decimal = Field(default=Decimal(0), **PCT)
    professional_pct: Decimal = Field(default=Decimal(0), **PCT)
    fund_available: Decimal = Field(default=Decimal(0), **MONEY)
    basis: Basis = "equal"
    instalment_count: int = Field(default=1, ge=1, le=24)
    first_due_on: date
    credit_ledger_id: Optional[UUID] = None          # fund or income ledger; needed before posting to bills

    @field_validator("title", "purpose", mode="before")
    @classmethod
    def _clean(cls, v):
        return _text(v)

    @field_validator("title")
    @classmethod
    def _need(cls, v):
        if not v:
            raise ValueError("Give the levy a title")
        return v

    @field_validator("first_due_on")
    @classmethod
    def _due(cls, v):
        if v < date(2000, 1, 1) or v > date(date.today().year + 10, 12, 31):
            raise ValueError("Choose a due date within the next ten years")
        return v


class ExemptIn(OrmBase):
    flat_id: UUID
    reason: str = Field(min_length=1, max_length=300)

    @field_validator("reason", mode="before")
    @classmethod
    def _r(cls, v):
        v = _text(v)
        if not v:
            raise ValueError("Give the reason for the exemption")
        return v


class ApproveIn(OrmBase):
    approved_on: date
    approval_reference: str = Field(min_length=1, max_length=200)

    @field_validator("approval_reference", mode="before")
    @classmethod
    def _r(cls, v):
        v = _text(v)
        if not v:
            raise ValueError("Give the resolution this levy was approved by")
        return v

    @field_validator("approved_on")
    @classmethod
    def _past(cls, v):
        if v < date(1950, 1, 1) or v > date.today():
            raise ValueError("The approval date cannot be in the future")
        return v


class PostIn(OrmBase):
    credit_ledger_id: Optional[UUID] = None          # for a plan that has not said yet what it collects for


class CancelIn(OrmBase):
    reason: str = Field(min_length=1, max_length=300)

    @field_validator("reason", mode="before")
    @classmethod
    def _r(cls, v):
        v = _text(v)
        if not v:
            raise ValueError("Give a reason")
        return v


class BreakdownOut(BaseModel):
    base: Decimal
    contingency: Decimal
    professional: Decimal
    requirement: Decimal
    fund_available: Decimal
    amount_to_collect: Decimal
    flats_charged: int
    flats_exempt: int
    average_share: Decimal
    notes: List[str]
    blockers: List[str]


class InstalmentOut(BaseModel):
    no: int
    due_on: date
    amount: Decimal


class ShareOut(BaseModel):
    flat_id: UUID
    flat_label: str
    area_sqft: Optional[float]
    amount: Decimal
    exempt_reason: Optional[str]
    instalments: List[InstalmentOut]


class PlanOut(BaseModel):
    id: UUID
    society_id: UUID
    title: str
    purpose: Optional[str]
    audit_id: Optional[UUID]
    audit_scope: Optional[str]
    works_cost: Decimal
    other_cost: Decimal
    contingency_pct: Decimal
    professional_pct: Decimal
    fund_available: Decimal
    basis: str
    basis_label: str
    instalment_count: int
    first_due_on: date
    status: str
    status_label: str
    approved_on: Optional[date]
    approval_reference: Optional[str]
    cancel_reason: Optional[str]
    credit_ledger_id: Optional[UUID] = None
    credit_ledger_name: Optional[str] = None
    credit_kind: Optional[str] = None                # "fund" or "income"
    breakdown: BreakdownOut
    shares: List[ShareOut]


class PlanRow(BaseModel):
    id: UUID
    title: str
    status: str
    status_label: str
    basis_label: str
    amount_to_collect: Decimal
    instalment_count: int
    first_due_on: date
    approved_on: Optional[date]


class PostOut(BaseModel):
    posted: int            # charges newly raised by this call
    already_posted: int    # charges that were already there
    flats: int
    total: Decimal         # sum of all this plan's live charges


class TrackInstalment(BaseModel):
    no: int
    due_on: date
    amount: Decimal
    state: str             # not_posted | pending | billed | partly_paid | paid | withdrawn
    state_label: str
    invoice_number: Optional[str] = None
    bill_total: Optional[Decimal] = None
    bill_paid: Optional[Decimal] = None


class TrackFlat(BaseModel):
    flat_id: UUID
    flat_label: str
    amount: Decimal
    settled: Decimal       # instalments whose bill is fully paid
    outstanding: Decimal
    instalments: List[TrackInstalment]


class TrackOut(BaseModel):
    plan_id: UUID
    status: str
    total: Decimal
    posted: Decimal
    billed: Decimal
    settled: Decimal
    outstanding: Decimal
    not_posted: Decimal
    flats: List[TrackFlat]
    note: str
