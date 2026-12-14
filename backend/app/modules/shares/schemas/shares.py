import re
from datetime import date
from decimal import Decimal
from typing import List, Literal, Optional
from uuid import UUID

from pydantic import BaseModel, Field, field_validator, model_validator

from app.schemas.common import OrmBase, TimestampSchema

_PHONE = re.compile(r"^\+?\d{7,15}$")
MIN_DATE = date(1950, 1, 1)


def _text(v):
    if v is None:
        return None
    v = " ".join(str(v).split())
    return v or None


def _phone_value(v):
    v = _text(v)
    if v is None:
        return None
    digits = re.sub(r"[\s\-()]", "", v)
    if not _PHONE.match(digits):
        raise ValueError("Enter a valid phone number")
    return digits


def _required(v):
    v = _text(v)
    if not v:
        raise ValueError("Cannot be blank")
    return v


def _past_date(v: Optional[date]):
    if v is None:
        return None
    if v < MIN_DATE:
        raise ValueError("Date is too far in the past")
    if v > date.today():
        raise ValueError("Date cannot be in the future")
    return v


# ── Certificates ─────────────────────────────────────────────────────────────

class _CertFields(OrmBase):
    holder_name:        str = Field(max_length=255)
    certificate_number: str = Field(max_length=30)
    share_count:        int = Field(gt=0, le=100_000)
    face_value:         Decimal = Field(gt=0, le=Decimal("1000000"), decimal_places=2)
    distinctive_from:   Optional[int] = Field(default=None, gt=0)
    distinctive_to:     Optional[int] = Field(default=None, gt=0)
    issue_date:         date
    remarks:            Optional[str] = None

    @field_validator("holder_name", "certificate_number", mode="before")
    @classmethod
    def _req(cls, v):
        return _required(v)

    @field_validator("remarks", mode="before")
    @classmethod
    def _opt(cls, v):
        return _text(v)

    @field_validator("issue_date")
    @classmethod
    def _issue(cls, v):
        return _past_date(v)

    @model_validator(mode="after")
    def _range(self):
        a, b = self.distinctive_from, self.distinctive_to
        if (a is None) != (b is None):
            raise ValueError("Give both ends of the distinctive numbers, or neither")
        if a is not None:
            if b < a:
                raise ValueError("Distinctive numbers must run from a smaller to a larger number")
            if b - a + 1 != self.share_count:
                raise ValueError(f"Distinctive numbers {a} to {b} cover {b - a + 1} shares, not {self.share_count}")
        return self


class CertificateCreate(_CertFields):
    society_id: Optional[UUID] = None        # platform admins only; society users always use their own
    flat_id:    UUID
    # The share money is posted to the books when the certificate is issued. Turn it off for a replacement of a lost
    # certificate, or shares already in the books, so the capital is not counted twice.
    record_payment: bool = True
    payment_mode: Literal["bank", "cash"] = "bank"


class CertificateEnd(OrmBase):
    """Cancelling a certificate (lost, surrendered, member ceased)."""
    ended_on: date
    reason:   str = Field(max_length=500)
    # Tick when the society paid the share money back: it is then posted (Dr Share Capital, Cr bank or cash).
    refund: bool = False
    refund_mode: Literal["bank", "cash"] = "bank"

    @field_validator("reason", mode="before")
    @classmethod
    def _reason(cls, v):
        return _required(v)

    @field_validator("ended_on")
    @classmethod
    def _on(cls, v):
        return _past_date(v)


class CertificateTransfer(_CertFields):
    """A certificate transferred to a new holder: the old one is closed and this new one issued in its place."""
    pass


class CertificateOut(TimestampSchema):
    society_id: UUID
    flat_id: UUID
    flat_label: str
    holder_name: str
    certificate_number: str
    share_count: int
    face_value: Decimal
    amount: Decimal
    distinctive_from: Optional[int]
    distinctive_to: Optional[int]
    issue_date: date
    status: str
    status_label: str
    ended_on: Optional[date]
    ended_reason: Optional[str]
    replaced_by_id: Optional[UUID]
    remarks: Optional[str]


class LedgerLine(BaseModel):
    flat_id: UUID
    flat_label: str
    holder_name: str
    certificate_number: str
    share_count: int
    amount: Decimal
    distinctive: str
    issue_date: date


class LedgerOut(BaseModel):
    """The share ledger: shares in force, flat by flat, and the capital they stand for."""
    society_id: UUID
    lines: List[LedgerLine]
    total_shares: int
    total_capital: Decimal
    flats_with_shares: int
    flats_without_shares: List[str]


# ── Nominees ─────────────────────────────────────────────────────────────────

class _NomineeFields(OrmBase):
    member_name:     str = Field(max_length=255)
    nominee_name:    str = Field(max_length=255)
    relationship_to_member: Optional[str] = Field(default=None, max_length=60)
    share_percent:   Decimal = Field(gt=0, le=100, decimal_places=2)
    date_of_birth:   Optional[date] = None
    guardian_name:   Optional[str] = Field(default=None, max_length=255)
    phone:           Optional[str] = None
    address:         Optional[str] = None
    nomination_date: date
    remarks:         Optional[str] = None

    @field_validator("member_name", "nominee_name", mode="before")
    @classmethod
    def _req(cls, v):
        return _required(v)

    @field_validator("relationship_to_member", "guardian_name", "address", "remarks", mode="before")
    @classmethod
    def _opt(cls, v):
        return _text(v)

    @field_validator("phone", mode="before")
    @classmethod
    def _phone(cls, v):
        return _phone_value(v)

    @field_validator("date_of_birth", "nomination_date")
    @classmethod
    def _dates(cls, v):
        return _past_date(v)


class NomineeCreate(_NomineeFields):
    society_id: Optional[UUID] = None
    flat_id:    UUID


class NomineeUpdate(OrmBase):
    """Only fields sent change; send null (or "") to clear an optional one."""
    nominee_name:    Optional[str] = Field(default=None, max_length=255)
    relationship_to_member: Optional[str] = Field(default=None, max_length=60)
    share_percent:   Optional[Decimal] = Field(default=None, gt=0, le=100, decimal_places=2)
    date_of_birth:   Optional[date] = None
    guardian_name:   Optional[str] = Field(default=None, max_length=255)
    phone:           Optional[str] = None
    address:         Optional[str] = None
    remarks:         Optional[str] = None

    @field_validator("nominee_name", mode="before")
    @classmethod
    def _req(cls, v):
        return None if v is None else _required(v)

    @field_validator("relationship_to_member", "guardian_name", "address", "remarks", mode="before")
    @classmethod
    def _opt(cls, v):
        return _text(v)

    @field_validator("phone", mode="before")
    @classmethod
    def _phone(cls, v):
        return _phone_value(v)

    @field_validator("date_of_birth")
    @classmethod
    def _dob(cls, v):
        return _past_date(v)


class NomineeOut(TimestampSchema):
    society_id: UUID
    flat_id: UUID
    flat_label: str
    member_name: str
    nominee_name: str
    relationship_to_member: Optional[str]
    share_percent: Decimal
    date_of_birth: Optional[date]
    is_minor: bool
    guardian_name: Optional[str]
    phone: Optional[str]
    address: Optional[str]
    nomination_date: date
    remarks: Optional[str]


class NomineeRegisterRow(BaseModel):
    flat_id: UUID
    flat_label: str
    member_name: str
    nominees: List[NomineeOut]
    total_percent: Decimal
    complete: bool            # nominations add up to 100%


class NomineeRegisterOut(BaseModel):
    society_id: UUID
    rows: List[NomineeRegisterRow]
    flats_without_nominee: List[str]
