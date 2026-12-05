from datetime import date
from decimal import Decimal
from typing import List, Literal, Optional
from uuid import UUID

from pydantic import BaseModel, Field, field_validator, model_validator

from app.schemas.common import OrmBase

Category = Literal["C1", "C2A", "C2B", "C3"]
Priority = Literal["immediate", "high", "medium", "low"]
ActionStatus = Literal["open", "in_progress", "done", "cancelled"]
MIN_DATE = date(1950, 1, 1)
MONEY = dict(ge=0, le=Decimal("10000000000"), decimal_places=2)


def _text(v):
    if v is None:
        return None
    v = " ".join(str(v).split())
    return v or None


def _not_future(v: Optional[date]):
    if v is None:
        return None
    if v < MIN_DATE:
        raise ValueError("Date is too far in the past")
    if v > date.today():
        raise ValueError("Date cannot be in the future")
    return v


class AuditIn(OrmBase):
    """Plan an audit (give `scheduled_for`) or record one that has been done (give `audited_on`, the auditor and the category)."""
    society_id: Optional[UUID] = None
    scope: str = Field(min_length=1, max_length=120)
    scheduled_for: Optional[date] = None
    auditor_name: Optional[str] = Field(default=None, max_length=200)
    auditor_registration: Optional[str] = Field(default=None, max_length=80)
    audited_on: Optional[date] = None
    report_reference: Optional[str] = Field(default=None, max_length=120)
    category: Optional[Category] = None
    cycle_years: int = Field(default=3, ge=1, le=10)
    summary: Optional[str] = Field(default=None, max_length=4000)
    fee: Optional[Decimal] = Field(default=None, **MONEY)
    presented_on: Optional[date] = None

    @field_validator("scope", "auditor_name", "auditor_registration", "report_reference", "summary", mode="before")
    @classmethod
    def _clean(cls, v):
        return _text(v)

    @field_validator("audited_on", "presented_on")
    @classmethod
    def _past(cls, v):
        return _not_future(v)

    @field_validator("scheduled_for")
    @classmethod
    def _sched(cls, v):
        if v is not None and (v < MIN_DATE or v > date(date.today().year + 5, 12, 31)):
            raise ValueError("Choose a date within the next five years")
        return v

    @model_validator(mode="after")
    def _shape(self):
        if not self.scope:
            raise ValueError("Say what is being audited")
        if self.audited_on is None:
            if self.scheduled_for is None:
                raise ValueError("Give the date the audit is planned for, or the date it was done")
            if self.category or self.summary or self.report_reference:
                raise ValueError("Give the date the audit was done to record its report")
        else:
            if not self.auditor_name:
                raise ValueError("Give the auditor's name")
            if not self.category:
                raise ValueError("Give the category from the report")
            if self.presented_on and self.presented_on < self.audited_on:
                raise ValueError("The report cannot be presented before the audit")
        return self


class ActionIn(OrmBase):
    description: str = Field(min_length=1, max_length=300)
    location: Optional[str] = Field(default=None, max_length=120)
    priority: Priority = "medium"
    estimated_cost: Optional[Decimal] = Field(default=None, **MONEY)
    due_on: Optional[date] = None

    @field_validator("description", "location", mode="before")
    @classmethod
    def _clean(cls, v):
        return _text(v)

    @field_validator("description")
    @classmethod
    def _need(cls, v):
        if not v:
            raise ValueError("Describe the repair")
        return v


class ActionUpdate(OrmBase):
    status: Optional[ActionStatus] = None
    priority: Optional[Priority] = None
    estimated_cost: Optional[Decimal] = Field(default=None, **MONEY)
    actual_cost: Optional[Decimal] = Field(default=None, **MONEY)
    due_on: Optional[date] = None
    done_on: Optional[date] = None
    note: Optional[str] = Field(default=None, max_length=300)

    @field_validator("note", mode="before")
    @classmethod
    def _clean(cls, v):
        return _text(v)

    @field_validator("done_on")
    @classmethod
    def _past(cls, v):
        return _not_future(v)


class ActionOut(BaseModel):
    id: UUID
    description: str
    location: Optional[str]
    priority: str
    priority_label: str
    estimated_cost: Optional[Decimal]
    actual_cost: Optional[Decimal]
    due_on: Optional[date]
    status: str
    status_label: str
    done_on: Optional[date]
    note: Optional[str]
    overdue: bool


class Progress(BaseModel):
    total: int
    done: int
    percent: int
    estimated_cost: Decimal
    actual_cost: Decimal


class AuditOut(BaseModel):
    id: UUID
    society_id: UUID
    scope: str
    status: str
    scheduled_for: Optional[date]
    auditor_name: Optional[str]
    auditor_registration: Optional[str]
    audited_on: Optional[date]
    report_reference: Optional[str]
    category: Optional[str]
    category_label: Optional[str]
    cycle_years: int
    next_due_on: Optional[date]
    due_status: str                       # ok | due_soon | overdue | upcoming
    summary: Optional[str]
    fee: Optional[Decimal]
    presented_on: Optional[date]
    alert: Optional[str]
    progress: Progress
    actions: List[ActionOut]


class AuditRow(BaseModel):
    id: UUID
    scope: str
    status: str
    scheduled_for: Optional[date]
    audited_on: Optional[date]
    auditor_name: Optional[str]
    category: Optional[str]
    category_label: Optional[str]
    next_due_on: Optional[date]
    due_status: str
    progress: Progress


class Summary(BaseModel):
    audits: int
    latest_category: Optional[str]
    latest_category_label: Optional[str]
    latest_audited_on: Optional[date]
    next_due_on: Optional[date]
    due_status: str
    open_actions: int
    immediate_open: int
    overdue_actions: int
    remaining_estimate: Decimal
    spent: Decimal
    alert: Optional[str]
