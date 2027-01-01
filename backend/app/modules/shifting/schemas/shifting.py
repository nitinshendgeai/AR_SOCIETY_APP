from datetime import date
from decimal import Decimal
from typing import Literal, Optional
from uuid import UUID

from pydantic import BaseModel, Field, field_validator

from app.schemas import validators as val
from app.utils.money_input import MONEY

ShiftingType = Literal["inward", "outward"]


class SettingsIn(BaseModel):
    inward_amount: Decimal = Field(Decimal("5000"), gt=0, **MONEY)
    outward_amount: Decimal = Field(Decimal("5000"), gt=0, **MONEY)
    gst_enabled: bool = False
    # A ledger of the same name already in another group is moved into the shifting group only when this is said.
    move_existing_ledgers: bool = False


class RequestIn(BaseModel):
    society_id: UUID
    flat_id: UUID
    shifting_type: ShiftingType
    expected_date: date
    tenant_id: Optional[UUID] = None
    tenant_name: str = Field(max_length=255)
    contact_number: str
    remarks: Optional[str] = None

    _date = field_validator("expected_date")(val.sane_date)
    _name = field_validator("tenant_name", mode="before")(val.line_max(255, required=True))
    _phone = field_validator("contact_number")(val.contact_phone)
    _remarks = field_validator("remarks", mode="before")(val.note_max(1000))


class RequestUpdate(BaseModel):
    expected_date: Optional[date] = None
    tenant_name: Optional[str] = Field(None, max_length=255)
    contact_number: Optional[str] = None
    remarks: Optional[str] = None

    _date = field_validator("expected_date")(lambda cls, v: val.sane_date(v) if v is not None else v)
    _phone = field_validator("contact_number")(lambda cls, v: val.contact_phone(v) if v is not None else v)
    _remarks = field_validator("remarks", mode="before")(val.note_max(1000))


class Note(BaseModel):
    note: Optional[str] = None

    _note = field_validator("note", mode="before")(val.note_max(1000))


class Reason(BaseModel):
    reason: str

    _reason = field_validator("reason", mode="before")(val.note_max(1000, required=True))


PaymentModeIn = Literal["cash", "upi", "bank_transfer", "cheque", "neft", "rtgs"]


class PaymentIn(BaseModel):
    payment_date: date
    payment_mode: PaymentModeIn
    # What the payer was asked for, sent back so a figure changed on screen is refused rather than silently ignored
    amount: Decimal = Field(gt=0, **MONEY)
    transaction_ref: Optional[str] = None          # UPI / NEFT reference, or the cheque number
    bank_name: Optional[str] = None
    cash_bank_account_id: Optional[UUID] = None
    remarks: Optional[str] = None

    _date = field_validator("payment_date")(val.sane_date)
    _ref = field_validator("transaction_ref", mode="before")(val.line_max(100))
    _bank = field_validator("bank_name", mode="before")(val.line_max(100))
    _remarks = field_validator("remarks", mode="before")(val.note_max(1000))


class LinkIn(Note):
    line_item_id: UUID


class DismissIn(Reason):
    line_item_id: Optional[UUID] = None
    flat_charge_id: Optional[UUID] = None


class CloseBilledIn(Note):
    charge_paid: Optional[bool] = None       # asked only for a part-paid bill
