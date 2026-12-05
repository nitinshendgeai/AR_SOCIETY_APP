from datetime import date
from decimal import Decimal
from typing import List, Literal, Optional
from uuid import UUID

from pydantic import BaseModel, Field, field_validator, model_validator

from app.schemas.common import OrmBase

Mode = Literal["hand", "post", "email", "whatsapp", "notice_board"]
MIN_DATE = date(1950, 1, 1)


def _text(v):
    if v is None:
        return None
    v = " ".join(str(v).split())
    return v or None


def _req(v):
    v = _text(v)
    if not v:
        raise ValueError("Cannot be blank")
    return v


def _date(v: Optional[date], future_ok=False):
    if v is None:
        return None
    if v < MIN_DATE:
        raise ValueError("Date is too far in the past")
    if not future_ok and v > date.today():
        raise ValueError("Date cannot be in the future")
    return v


class RulesIn(OrmBase):
    society_id: Optional[UUID] = None
    notice_days_general: int = Field(ge=1, le=90)
    notice_days_committee: int = Field(ge=0, le=90)
    quorum_percent: Decimal = Field(gt=0, le=100, decimal_places=2)
    quorum_minimum: int = Field(ge=1, le=10000)
    adjourned_waives_quorum: bool = True
    max_proxies_per_holder: int = Field(ge=0, le=50)


class RulesOut(BaseModel):
    society_id: UUID
    notice_days_general: int
    notice_days_committee: int
    quorum_percent: Decimal
    quorum_minimum: int
    adjourned_waives_quorum: bool
    max_proxies_per_holder: int
    is_default: bool          # true until the society saves its own, from its bye-laws


class NoticeDraftIn(OrmBase):
    notice_date: Optional[date] = None
    signed_by: Optional[str] = Field(default=None, max_length=200)
    designation: Optional[str] = Field(default=None, max_length=100)
    standard_items: bool = True         # for an AGM: the usual statutory items ahead of the agenda
    extra_items: List[str] = []

    @field_validator("signed_by", "designation", mode="before")
    @classmethod
    def _o(cls, v):
        return _text(v)

    @field_validator("extra_items", mode="before")
    @classmethod
    def _items(cls, v):
        return [i for i in (_text(x) for x in (v or [])) if i]

    @field_validator("notice_date")
    @classmethod
    def _nd(cls, v):
        return _date(v, future_ok=True)


class NoticeDraft(BaseModel):
    meeting_id: UUID
    notice_date: date
    subject: str
    agenda: List[str]
    body: str
    required_days: int
    days_given: int
    compliant: bool
    latest_notice_date: date            # the last day the notice can be issued for this meeting date
    warnings: List[str]


class DispatchRow(BaseModel):
    flat_id: UUID
    flat_label: str
    served: bool
    mode: Optional[str]
    mode_label: Optional[str]
    dispatched_on: Optional[date]
    acknowledged_on: Optional[date]
    on_time: Optional[bool]
    remarks: Optional[str]


class NoticeOut(BaseModel):
    id: UUID
    meeting_id: UUID
    revision: int
    notice_date: date
    body: str
    signed_by: Optional[str]
    designation: Optional[str]
    members: int
    served: int
    acknowledged: int
    late: int
    rows: List[DispatchRow]


class DispatchIn(OrmBase):
    mode: Mode
    dispatched_on: date
    flat_ids: Optional[List[UUID]] = None     # None = every flat not yet served
    remarks: Optional[str] = Field(default=None, max_length=300)

    @field_validator("remarks", mode="before")
    @classmethod
    def _r(cls, v):
        return _text(v)

    @field_validator("dispatched_on")
    @classmethod
    def _d(cls, v):
        return _date(v)


class AckIn(OrmBase):
    acknowledged_on: date

    @field_validator("acknowledged_on")
    @classmethod
    def _a(cls, v):
        return _date(v)


class ProxyIn(OrmBase):
    flat_id: UUID
    given_by: str = Field(max_length=200)
    holder_name: str = Field(max_length=200)
    holder_flat_id: Optional[UUID] = None
    received_on: date
    remarks: Optional[str] = Field(default=None, max_length=300)

    @field_validator("given_by", "holder_name", mode="before")
    @classmethod
    def _n(cls, v):
        return _req(v)

    @field_validator("remarks", mode="before")
    @classmethod
    def _r(cls, v):
        return _text(v)

    @field_validator("received_on")
    @classmethod
    def _d(cls, v):
        return _date(v)


class ProxyOut(BaseModel):
    id: UUID
    flat_id: UUID
    flat_label: str
    given_by: str
    holder_name: str
    holder_flat_label: Optional[str]
    received_on: date
    revoked: bool
    revoked_on: Optional[date]
    remarks: Optional[str]


class AttendanceEntry(OrmBase):
    flat_id: UUID
    mode: Literal["self", "proxy"]


class AttendanceIn(OrmBase):
    entries: List[AttendanceEntry]

    @model_validator(mode="after")
    def _unique(self):
        ids = [e.flat_id for e in self.entries]
        if len(ids) != len(set(ids)):
            raise ValueError("A flat can be marked present only once")
        return self


class AttendanceRow(BaseModel):
    flat_id: UUID
    flat_label: str
    mode: str


class QuorumOut(BaseModel):
    meeting_id: UUID
    members: int
    quorum_percent: Decimal
    quorum_minimum: int
    required: int
    present_self: int
    present_proxy: int
    present: int
    met: bool
    shortfall: int
    proxies_held: int
    proxies_used: int
    adjourned_note: Optional[str]
    is_default_rules: bool
    present_flats: List[str]
    entries: List[AttendanceRow]
