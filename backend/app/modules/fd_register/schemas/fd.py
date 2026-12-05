from datetime import date
from decimal import Decimal
from typing import List, Literal, Optional
from uuid import UUID

from pydantic import BaseModel, Field, field_validator, model_validator

from app.schemas.common import OrmBase

Payout = Literal["cumulative", "monthly", "quarterly", "half_yearly", "yearly"]
Compounding = Literal["monthly", "quarterly", "half_yearly", "yearly"]
MONEY = dict(gt=0, le=Decimal("100000000000"), decimal_places=2)


def _text(v):
    if v is None:
        return None
    return " ".join(str(v).split()) or None


class FdIn(OrmBase):
    society_id: Optional[UUID] = None
    account_id: Optional[UUID] = None
    bank_name: str = Field(min_length=1, max_length=100)
    branch: Optional[str] = Field(default=None, max_length=100)
    fd_number: str = Field(min_length=1, max_length=60)
    purpose: Optional[str] = Field(default=None, max_length=100)
    principal: Decimal = Field(**MONEY)
    rate_pct: Decimal = Field(gt=0, le=25, decimal_places=2)
    interest_payout: Payout = "cumulative"
    compounding: Compounding = "quarterly"
    start_date: date
    maturity_date: date
    maturity_value: Optional[Decimal] = Field(default=None, **MONEY)     # the bank's figure, when it is held
    auto_renew: bool = False
    lien_note: Optional[str] = Field(default=None, max_length=200)
    notes: Optional[str] = Field(default=None, max_length=2000)

    @field_validator("bank_name", "branch", "fd_number", "purpose", "lien_note", "notes")
    @classmethod
    def _t(cls, v):
        return _text(v)

    @field_validator("bank_name", "fd_number")
    @classmethod
    def _need(cls, v):
        if not v:
            raise ValueError("This cannot be empty")
        return v

    @model_validator(mode="after")
    def _dates(self):
        if self.maturity_date <= self.start_date:
            raise ValueError("The maturity date must be after the start date")
        if self.maturity_value is not None and self.maturity_value < self.principal and self.interest_payout == "cumulative":
            raise ValueError("The maturity value cannot be less than the principal")
        return self


class InterestIn(OrmBase):
    received_on: date
    amount: Decimal = Field(gt=0, le=Decimal("100000000000"), decimal_places=2)
    tds: Decimal = Field(default=Decimal(0), ge=0, le=Decimal("100000000000"), decimal_places=2)
    note: Optional[str] = Field(default=None, max_length=200)

    @field_validator("note")
    @classmethod
    def _n(cls, v):
        return _text(v)

    @model_validator(mode="after")
    def _tds(self):
        if self.tds > self.amount:
            raise ValueError("The tax deducted cannot be more than the interest")
        return self


class CloseIn(OrmBase):
    closed_on: date
    amount_received: Decimal = Field(ge=0, le=Decimal("100000000000"), decimal_places=2)
    interest: Decimal = Field(default=Decimal(0), ge=0, le=Decimal("100000000000"), decimal_places=2)    # interest in that amount
    tds: Decimal = Field(default=Decimal(0), ge=0, le=Decimal("100000000000"), decimal_places=2)
    reason: Optional[str] = Field(default=None, max_length=300)

    @field_validator("reason")
    @classmethod
    def _r(cls, v):
        return _text(v)


class RenewIn(CloseIn):
    """Closing an FD into a new one: what the bank paid out is carried into the new deposit."""
    new_fd_number: str = Field(min_length=1, max_length=60)
    new_principal: Decimal = Field(**MONEY)
    new_rate_pct: Decimal = Field(gt=0, le=25, decimal_places=2)
    new_maturity_date: date
    new_start_date: Optional[date] = None
    new_maturity_value: Optional[Decimal] = Field(default=None, **MONEY)
    new_interest_payout: Payout = "cumulative"
    new_compounding: Compounding = "quarterly"


class CancelIn(OrmBase):
    reason: str = Field(min_length=1, max_length=300)

    @field_validator("reason")
    @classmethod
    def _r(cls, v):
        v = _text(v)
        if not v:
            raise ValueError("Give a reason")
        return v


class InterestOut(BaseModel):
    id: UUID
    received_on: date
    amount: Decimal
    tds: Decimal
    note: Optional[str]


class FdOut(BaseModel):
    id: UUID
    bank_name: str
    branch: Optional[str]
    fd_number: str
    purpose: Optional[str]
    account_id: Optional[UUID]
    principal: Decimal
    rate_pct: Decimal
    interest_payout: str
    payout_label: str
    compounding: str
    start_date: date
    maturity_date: date
    tenure_days: int
    maturity_value: Decimal
    maturity_from_bank: bool
    expected_interest: Decimal
    accrued_interest: Decimal
    interest_received: Decimal
    tds_deducted: Decimal
    days_to_maturity: Optional[int]
    auto_renew: bool
    lien_note: Optional[str]
    notes: Optional[str]
    status: str
    status_label: str
    closed_on: Optional[date]
    amount_received: Optional[Decimal]
    close_reason: Optional[str]
    renewed_from_id: Optional[UUID]
    renewed_to_id: Optional[UUID]
    interest: List[InterestOut]


class RegisterTotals(BaseModel):
    count: int
    principal: Decimal
    accrued_interest: Decimal
    maturity_value: Decimal
    by_bank: dict
    by_purpose: dict


class RegisterOut(BaseModel):
    as_of: date
    totals: RegisterTotals
    rows: List[FdOut]


class LadderBucket(BaseModel):
    key: str
    label: str
    count: int
    principal: Decimal
    maturity_value: Decimal
    fds: List[FdOut]


class LadderOut(BaseModel):
    as_of: date
    buckets: List[LadderBucket]


class FyRow(BaseModel):
    fd_id: UUID
    bank_name: str
    fd_number: str
    principal: Decimal
    accrued: Decimal
    received: Decimal
    tds: Decimal
    not_yet_received: Decimal


class FyOut(BaseModel):
    fy: str
    rows: List[FyRow]
    accrued: Decimal
    received: Decimal
    tds: Decimal
