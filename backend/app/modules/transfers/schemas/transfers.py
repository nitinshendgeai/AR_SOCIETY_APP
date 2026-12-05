import re
from datetime import date
from decimal import Decimal
from typing import List, Literal, Optional
from uuid import UUID

from pydantic import BaseModel, Field, field_validator, model_validator

from app.modules.shares.schemas.shares import CertificateTransfer
from app.schemas.common import OrmBase, TimestampSchema

TransferType = Literal["sale", "gift", "inheritance", "other"]
_PHONE = re.compile(r"^\+?\d{7,15}$")
MIN_DATE = date(1950, 1, 1)
MONEY = dict(ge=0, le=Decimal("100000000000"), decimal_places=2)


def _text(v):
    if v is None:
        return None
    v = " ".join(str(v).split())
    return v or None


def _required(v):
    v = _text(v)
    if not v:
        raise ValueError("Cannot be blank")
    return v


def _phone(v):
    v = _text(v)
    if v is None:
        return None
    digits = re.sub(r"[\s\-()]", "", v)
    if not _PHONE.match(digits):
        raise ValueError("Enter a valid phone number")
    return digits


def _past(v: Optional[date]):
    if v is None:
        return None
    if v < MIN_DATE:
        raise ValueError("Date is too far in the past")
    if v > date.today():
        raise ValueError("Date cannot be in the future")
    return v


# ── Settings and the fee calculator ──────────────────────────────────────────

class SettingsIn(OrmBase):
    """A blank (null) rate means that charge does not apply."""
    society_id:      Optional[UUID] = None
    transfer_fee:    Optional[Decimal] = Field(default=None, **MONEY)
    entrance_fee:    Optional[Decimal] = Field(default=None, **MONEY)
    share_fee:       Optional[Decimal] = Field(default=None, **MONEY)
    premium_percent: Optional[Decimal] = Field(default=None, ge=0, le=100, decimal_places=3)
    premium_cap:     Optional[Decimal] = Field(default=None, **MONEY)
    premium_minimum: Optional[Decimal] = Field(default=None, **MONEY)

    @model_validator(mode="after")
    def _range(self):
        if self.premium_cap is not None and self.premium_minimum is not None and self.premium_minimum > self.premium_cap:
            raise ValueError("The minimum premium cannot be above the cap")
        return self


class SettingsOut(OrmBase):
    society_id: UUID
    transfer_fee: Optional[Decimal]
    entrance_fee: Optional[Decimal]
    share_fee: Optional[Decimal]
    premium_percent: Optional[Decimal]
    premium_cap: Optional[Decimal]
    premium_minimum: Optional[Decimal]


class CalculateIn(OrmBase):
    society_id:    Optional[UUID] = None
    transfer_type: TransferType
    consideration: Optional[Decimal] = Field(default=None, **MONEY)


class FeeBreakdown(BaseModel):
    transfer_fee: Decimal
    premium: Decimal
    entrance_fee: Decimal
    share_fee: Decimal
    total: Decimal
    notes: List[str]            # why a charge is nil or capped, in words


# ── Applications ─────────────────────────────────────────────────────────────

class _Fields(OrmBase):
    transferor_name:   str = Field(max_length=255)
    transferee_name:   str = Field(max_length=255)
    transferee_phone:  Optional[str] = None
    transferee_email:  Optional[str] = Field(default=None, max_length=255)
    heir_relationship: Optional[str] = Field(default=None, max_length=60)
    consideration:     Optional[Decimal] = Field(default=None, **MONEY)
    agreement_date:    Optional[date] = None
    remarks:           Optional[str] = None

    @field_validator("transferor_name", "transferee_name", mode="before")
    @classmethod
    def _req(cls, v):
        return _required(v)

    @field_validator("transferee_email", "heir_relationship", "remarks", mode="before")
    @classmethod
    def _opt(cls, v):
        return _text(v)

    @field_validator("transferee_phone", mode="before")
    @classmethod
    def _ph(cls, v):
        return _phone(v)

    @field_validator("agreement_date")
    @classmethod
    def _agr(cls, v):
        return _past(v)


class ApplicationCreate(_Fields):
    society_id:    Optional[UUID] = None
    flat_id:       UUID
    transfer_type: TransferType
    applied_on:    Optional[date] = None

    @field_validator("applied_on")
    @classmethod
    def _app(cls, v):
        return _past(v)

    @model_validator(mode="after")
    def _sale(self):
        if self.transfer_type == "sale" and self.consideration is None:
            raise ValueError("A sale needs the consideration (sale price)")
        return self


class ApplicationUpdate(OrmBase):
    """Only fields sent change; send null (or "") to clear an optional one."""
    transferor_name:   Optional[str] = Field(default=None, max_length=255)
    transferee_name:   Optional[str] = Field(default=None, max_length=255)
    transferee_phone:  Optional[str] = None
    transferee_email:  Optional[str] = Field(default=None, max_length=255)
    heir_relationship: Optional[str] = Field(default=None, max_length=60)
    consideration:     Optional[Decimal] = Field(default=None, **MONEY)
    agreement_date:    Optional[date] = None
    remarks:           Optional[str] = None

    @field_validator("transferor_name", "transferee_name", mode="before")
    @classmethod
    def _req(cls, v):
        return None if v is None else _required(v)

    @field_validator("transferee_email", "heir_relationship", "remarks", mode="before")
    @classmethod
    def _opt(cls, v):
        return _text(v)

    @field_validator("transferee_phone", mode="before")
    @classmethod
    def _ph(cls, v):
        return _phone(v)

    @field_validator("agreement_date")
    @classmethod
    def _agr(cls, v):
        return _past(v)


class ChecklistSet(OrmBase):
    done: bool
    done_on: Optional[date] = None
    note: Optional[str] = Field(default=None, max_length=300)

    @field_validator("note", mode="before")
    @classmethod
    def _n(cls, v):
        return _text(v)

    @field_validator("done_on")
    @classmethod
    def _d(cls, v):
        return _past(v)


class FeesPaid(OrmBase):
    paid_on: date
    reference: Optional[str] = Field(default=None, max_length=120)

    @field_validator("reference", mode="before")
    @classmethod
    def _r(cls, v):
        return _text(v)

    @field_validator("paid_on")
    @classmethod
    def _p(cls, v):
        return _past(v)


class Approve(OrmBase):
    approved_on: date
    approval_reference: str = Field(max_length=200)           # the committee resolution or meeting
    note: Optional[str] = Field(default=None, max_length=1000)
    dues_override_reason: Optional[str] = Field(default=None, max_length=500)

    @field_validator("approval_reference", mode="before")
    @classmethod
    def _ref(cls, v):
        return _required(v)

    @field_validator("note", "dues_override_reason", mode="before")
    @classmethod
    def _o(cls, v):
        return _text(v)

    @field_validator("approved_on")
    @classmethod
    def _a(cls, v):
        return _past(v)


class Reason(OrmBase):
    reason: str = Field(max_length=500)

    @field_validator("reason", mode="before")
    @classmethod
    def _r(cls, v):
        return _required(v)


class NocIssue(OrmBase):
    also_no_dues: bool = False


class Complete(OrmBase):
    completed_on: date
    # Move the flat's share certificate to the new member in the same step (the register is updated atomically).
    share_certificate: Optional[CertificateTransfer] = None

    @field_validator("completed_on")
    @classmethod
    def _c(cls, v):
        return _past(v)


class ChecklistItemOut(OrmBase):
    id: UUID
    position: int
    code: str
    label: str
    required: bool
    done: bool
    done_on: Optional[date]
    note: Optional[str]


class EventOut(OrmBase):
    id: UUID
    event: str
    happened_on: date
    note: Optional[str]


class ApplicationOut(TimestampSchema):
    society_id: UUID
    flat_id: UUID
    flat_label: str
    application_number: str
    transfer_type: str
    type_label: str
    status: str
    status_label: str
    transferor_name: str
    transferee_name: str
    transferee_phone: Optional[str]
    transferee_email: Optional[str]
    heir_relationship: Optional[str]
    consideration: Optional[Decimal]
    agreement_date: Optional[date]
    applied_on: date
    fees: FeeBreakdown
    fees_paid_on: Optional[date]
    fees_reference: Optional[str]
    dues_at_application: Decimal
    dues_now: Decimal
    dues_override_reason: Optional[str]
    approved_on: Optional[date]
    approval_reference: Optional[str]
    decision_note: Optional[str]
    noc_number: Optional[str]
    no_dues_number: Optional[str]
    completed_on: Optional[date]
    share_certificate_id: Optional[UUID]
    remarks: Optional[str]
    checklist: List[ChecklistItemOut]
    events: List[EventOut]
    blockers: List[str]          # what still stops approval (empty once approved)


class ApplicationRow(BaseModel):
    id: UUID
    application_number: str
    flat_label: str
    transfer_type: str
    type_label: str
    status: str
    status_label: str
    transferor_name: str
    transferee_name: str
    applied_on: date
    total_fees: Decimal
    fees_paid: bool
    checklist_done: int
    checklist_total: int
    noc_number: Optional[str]
    completed_on: Optional[date]
