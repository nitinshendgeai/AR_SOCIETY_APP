from datetime import date
from decimal import Decimal
from typing import List, Literal, Optional
from uuid import UUID

from pydantic import Field, field_validator, model_validator

from app.schemas.common import OrmBase

Direction = Literal["issued", "received"]
MONEY = dict(gt=0, le=Decimal("100000000000"), decimal_places=2)


def _text(v):
    if v is None:
        return None
    return " ".join(str(v).split()) or None


class BookIn(OrmBase):
    society_id: Optional[UUID] = None
    account_id: Optional[UUID] = None
    bank_name: str = Field(min_length=1, max_length=100)
    account_label: Optional[str] = Field(default=None, max_length=60)
    first_number: int = Field(ge=1, le=999999999)
    last_number: int = Field(ge=1, le=999999999)
    received_on: Optional[date] = None
    notes: Optional[str] = Field(default=None, max_length=300)

    @field_validator("bank_name", "account_label", "notes")
    @classmethod
    def _t(cls, v):
        return _text(v)

    @model_validator(mode="after")
    def _range(self):
        if not self.bank_name:
            raise ValueError("The bank name cannot be empty")
        if self.last_number < self.first_number:
            raise ValueError("The last cheque number cannot be below the first")
        if self.last_number - self.first_number > 999:
            raise ValueError("A cheque book cannot have more than 1000 leaves")
        return self


class BookOut(OrmBase):
    id: UUID
    bank_name: str
    account_label: Optional[str] = None
    account_id: Optional[UUID] = None
    first_number: int
    last_number: int
    received_on: Optional[date] = None
    status: str
    notes: Optional[str] = None
    leaves: int
    used: int
    cancelled: int
    remaining: int
    next_number: Optional[int] = None
    skipped: List[int] = []          # leaves below the highest one used that have no entry: lost, or not recorded


class ChequeIn(OrmBase):
    society_id: Optional[UUID] = None
    direction: Direction
    cheque_book_id: Optional[UUID] = None
    flat_id: Optional[UUID] = None
    voucher_id: Optional[UUID] = None
    receipt_id: Optional[UUID] = None
    cheque_number: str = Field(min_length=1, max_length=20)
    cheque_date: date
    bank_name: Optional[str] = Field(default=None, max_length=100)
    party_name: str = Field(min_length=1, max_length=150)
    amount: Decimal = Field(**MONEY)
    purpose: Optional[str] = Field(default=None, max_length=200)

    @field_validator("cheque_number", "bank_name", "party_name", "purpose")
    @classmethod
    def _t(cls, v):
        return _text(v)

    @model_validator(mode="after")
    def _need(self):
        if not self.cheque_number or not self.party_name:
            raise ValueError("The cheque number and the party are required")
        if self.direction == "received" and not self.bank_name:
            raise ValueError("Say which bank the cheque is drawn on")
        if self.direction == "issued" and self.cheque_book_id is None and not self.bank_name:
            raise ValueError("Pick the cheque book, or name the bank")
        return self


class ActionIn(OrmBase):
    action: Literal["deposit", "clear", "bounce", "return", "cancel", "stop", "reopen"]
    on: Optional[date] = None
    note: Optional[str] = Field(default=None, max_length=300)
    bounce_charge: Optional[Decimal] = Field(default=None, ge=0, le=Decimal("10000000"), decimal_places=2)

    @field_validator("note")
    @classmethod
    def _t(cls, v):
        return _text(v)


class ChequeOut(OrmBase):
    id: UUID
    direction: str
    cheque_book_id: Optional[UUID] = None
    flat_id: Optional[UUID] = None
    voucher_id: Optional[UUID] = None
    receipt_id: Optional[UUID] = None
    cheque_number: str
    cheque_date: date
    bank_name: str
    party_name: str
    amount: Decimal
    purpose: Optional[str] = None
    status: str
    status_label: str
    status_date: Optional[date] = None
    deposited_on: Optional[date] = None
    cleared_on: Optional[date] = None
    status_note: Optional[str] = None
    bounce_charge: Optional[Decimal] = None
    post_dated: bool = False          # received, in hand, dated in the future
    ready_to_deposit: bool = False    # received, in hand, date reached
    stale: bool = False               # issued, still uncleared three months after its date
    age_days: int = 0
    bank_cleared_on: Optional[date] = None   # the bank statement shows the linked voucher cleared, though the register does not
    receipt_reversed: Optional[bool] = None  # bounced against a receipt: has that receipt been reversed?


class StatusTotal(OrmBase):
    status: str
    label: str
    count: int
    amount: Decimal


class RegisterOut(OrmBase):
    direction: str
    as_of: date
    rows: List[ChequeOut]
    totals: List[StatusTotal]
    open_count: int
    open_amount: Decimal
    stale_count: int
    post_dated_count: int
    ready_count: int
