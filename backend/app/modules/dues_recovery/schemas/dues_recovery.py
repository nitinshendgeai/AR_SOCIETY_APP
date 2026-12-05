from datetime import date
from decimal import Decimal
from typing import List, Literal, Optional
from uuid import UUID

from pydantic import BaseModel, Field, field_validator

from app.schemas.common import OrmBase


def _text(v):
    if v is None:
        return None
    return " ".join(str(v).split()) or None


class NoticeIn(OrmBase):
    flat_id: UUID
    stage: Literal["first", "final"]
    pay_within_days: int = Field(default=15, ge=1, le=90)
    delivery_mode: Literal["app", "hand", "post", "email"] = "app"
    send_in_app: bool = True


class ReasonIn(OrmBase):
    reason: str = Field(min_length=1, max_length=300)

    @field_validator("reason")
    @classmethod
    def _r(cls, v):
        v = _text(v)
        if not v:
            raise ValueError("Give a reason")
        return v


class NoticeBill(BaseModel):
    invoice_number: str
    month: str
    due_date: date
    outstanding: Decimal


class NoticeOut(BaseModel):
    id: UUID
    notice_number: str
    stage: str
    stage_label: str
    flat_id: UUID
    flat_label: str
    member_name: Optional[str]
    issued_on: date
    pay_by: date
    total_due: Decimal
    delivery_mode: str
    notified: int
    status: str
    withdraw_reason: Optional[str]
    bills: List[NoticeBill]


class PlanIn(OrmBase):
    flat_id: UUID
    instalment_count: int = Field(ge=2, le=24)
    first_due_on: date
    agreed_on: Optional[date] = None
    approval_reference: str = Field(min_length=1, max_length=200)
    grace_days: int = Field(default=7, ge=0, le=30)
    waive_interest: bool = False
    notes: Optional[str] = Field(default=None, max_length=1000)

    @field_validator("approval_reference", "notes")
    @classmethod
    def _t(cls, v):
        return _text(v)

    @field_validator("approval_reference")
    @classmethod
    def _need(cls, v):
        if not v:
            raise ValueError("Give the committee decision this plan was agreed under")
        return v


class PlanInstalmentOut(BaseModel):
    no: int
    due_on: date
    amount: Decimal
    state: str            # paid | upcoming | due | overdue
    state_label: str


class PlanBillOut(BaseModel):
    invoice_number: str
    outstanding_at_agreement: Decimal
    outstanding_now: Decimal


class PlanOut(BaseModel):
    id: UUID
    plan_number: str
    flat_id: UUID
    flat_label: str
    member_name: Optional[str]
    agreed_on: date
    approval_reference: str
    total_covered: Decimal
    paid: Decimal
    outstanding: Decimal
    instalment_count: int
    grace_days: int
    waive_interest: bool
    status: str
    status_label: str
    health: str           # on_track | behind | done | closed
    health_label: str
    closed_on: Optional[date]
    close_reason: Optional[str]
    notes: Optional[str]
    bills: List[PlanBillOut]
    instalments: List[PlanInstalmentOut]


class PlanPreview(BaseModel):
    flat_id: UUID
    flat_label: str
    total: Decimal
    bills: List[NoticeBill]
    instalments: List[PlanInstalmentOut]


class LastNotice(BaseModel):
    id: UUID
    notice_number: str
    stage: str
    stage_label: str
    issued_on: date
    pay_by: date


class PlanSummary(BaseModel):
    id: UUID
    plan_number: str
    health: str
    health_label: str
    paid: Decimal
    total: Decimal


class OverviewRow(BaseModel):
    flat_id: UUID
    flat_label: str
    member_name: Optional[str]
    phone: Optional[str]
    total: Decimal
    in_default: Decimal
    bills: int
    oldest_due: Optional[date]
    days_overdue: int
    last_notice: Optional[LastNotice]
    plan: Optional[PlanSummary]
    next_step: str        # first_notice | final_notice | wait | escalate | chase_plan | on_plan
    next_step_label: str


class OverviewOut(BaseModel):
    min_months: int
    flats: int
    total_outstanding: Decimal
    in_default: Decimal
    rows: List[OverviewRow]
