from typing import List, Literal, Optional
from uuid import UUID
from datetime import date, timedelta
from decimal import Decimal
from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, Query, Response, UploadFile
from sqlalchemy.orm import Session
import re
from datetime import datetime
from pydantic import BaseModel, Field, field_validator, model_validator
from app.schemas import validators as val
from app.core.tenant_scope import assert_society_access
from app.utils.local_time import society_today

from app.db.session import get_db
from app.core.dependencies import (
    get_current_user, require_roles,
    require_admin_committee, require_supervisor_above, require_any_member,
    require_manager_above, require_manager_above_or_accounts_entry,
)
from app.models.user import User
from app.modules.vendor.models.vendor import (
    VendorCategory, VendorStatus, ServiceFrequency, VendorPaymentMode,
    ServiceRequestStatus, ServiceRequestPriority,
)
from app.modules.vendor.services.vendor_service import VendorService_
from app.modules.vendor.services.vendor_tds import SECTION_LABELS, constitution_label
from app.schemas.common import OrmBase

router = APIRouter(prefix="/vendors", tags=["Vendor & AMC Management"])

admin_committee = require_admin_committee
staff_above     = require_supervisor_above
any_member      = require_any_member
manager_above   = require_manager_above
# READ-ONLY routes the Vendor Bills screen needs: also open to the accounts-entry person, who may look but not record a payment
manager_or_entry_read = require_manager_above_or_accounts_entry


def _vendor_out(v) -> dict:
    return {
        "id": str(v.id),
        "society_id": str(v.society_id),
        "vendor_code": v.vendor_code,
        "company_name": v.company_name,
        "contact_person": v.contact_person,
        "mobile": v.mobile,
        "email": v.email,
        "category": v.category.value,
        "status": v.status.value,
        "gst_number": v.gst_number,
        "pan_number": v.pan_number,
        "constitution": v.constitution,
        "constitution_label": constitution_label(v.constitution),
        "tds_section": v.tds_section,
        "tds_section_label": SECTION_LABELS.get(v.tds_section or ""),
        "tds_lower_rate": str(v.tds_lower_rate) if v.tds_lower_rate is not None else None,
        "tds_lower_cert_no": v.tds_lower_cert_no,
        "tds_lower_valid_from": v.tds_lower_valid_from.isoformat() if v.tds_lower_valid_from else None,
        "tds_lower_valid_to": v.tds_lower_valid_to.isoformat() if v.tds_lower_valid_to else None,
        "bank_account": v.bank_account,
        "bank_name": v.bank_name,
        "bank_ifsc": v.bank_ifsc,
        "address": v.address,
        "city": v.city,
        "pincode": v.pincode,
        "notes": v.notes,
        "blacklist_reason": v.blacklist_reason,
    }


def _contract_out(c) -> dict:
    from sqlalchemy.orm import object_session
    from app.modules.vendor.services.work_orders import money, procurement_limits, quotations_out, requirements, sanction_out
    live = [q for q in c.quotations if q.is_active]
    basis = (money(c.sanctioned_amount) if c.sanctioned_amount is not None
             else money(min(q.total_amount for q in live)) if live
             else money(c.annual_value) if c.annual_value is not None else None)
    return {
        "requirements": requirements(procurement_limits(object_session(c), c.society_id), basis),
        "id": str(c.id),
        "society_id": str(c.society_id),
        "contract_number": c.contract_number,
        "contract_name": c.contract_name,
        "vendor_id": str(c.vendor_id),
        "vendor_name": c.vendor.company_name if c.vendor else None,
        "category": c.category.value,
        "status": c.status.value,
        "start_date": c.start_date.isoformat(),
        "end_date": c.end_date.isoformat(),
        "days_to_expiry": c.days_to_expiry(society_today(object_session(c), c.society_id)),
        "service_frequency": c.service_frequency.value,
        "sla_response_hours": c.sla_response_hours,
        "scope_of_work": c.scope_of_work,
        "annual_value": str(c.annual_value) if c.annual_value is not None else None,
        "auto_renew": c.auto_renew,
        "renewal_notice_days": c.renewal_notice_days,
        "document_url": c.document_url,
        **sanction_out(c),
        "quotations": quotations_out(c.quotations),
    }

def _invoice_out(i) -> dict:
    return {
        "id": str(i.id),
        "society_id": str(i.society_id),
        "vendor_id": str(i.vendor_id),
        "vendor_name": i.vendor.company_name if i.vendor else None,
        "invoice_number": i.invoice_number,
        "invoice_date": i.invoice_date.isoformat(),
        "due_date": i.due_date.isoformat() if i.due_date else None,
        "amount": str(i.amount),
        "gst_amount": str(i.gst_amount),
        "gst_component": i.gst_component,
        "cgst_amount": str(i.cgst_amount),
        "sgst_amount": str(i.sgst_amount),
        "igst_amount": str(i.igst_amount),
        "total_amount": str(i.total_amount),
        "paid_amount": str(i.paid_amount),
        # What can still be paid to the vendor: the bill less the TDS held when it was booked and less what was paid.
        "outstanding": str(max(i.total_amount - (i.tds_amount or 0) - i.paid_amount, Decimal("0.00"))),
        "tds_amount": str(i.tds_amount if i.tds_amount is not None else Decimal("0.00")),
        "is_paid": i.is_paid,
        "is_cancelled": not i.is_active,
        "paid_date": i.paid_date.isoformat() if i.paid_date else None,
        "payment_mode": i.payment_mode.value if i.payment_mode else None,
        "payment_ref": i.payment_ref,
        "bank_name": i.bank_name,
        "description": i.description,
        "expense_account_id": str(i.expense_account_id) if i.expense_account_id else None,
        "work_order_id": str(i.work_order_id) if i.work_order_id else None,
        "wo_number": i.work_order.wo_number if i.work_order else None,
        "created_at": i.created_at.isoformat() if i.created_at else None,
        "payments": [{
            "id": str(p.id),
            "payment_number": p.payment_number,
            "payment_date": p.payment_date.isoformat(),
            "amount": str(p.amount),
            "payment_mode": p.payment_mode.value,
            "transaction_ref": p.transaction_ref,
            "bank_name": p.bank_name,
            "bank_account_id": str(p.bank_account_id) if p.bank_account_id else None,
            "remarks": p.remarks,
            "tds_amount": str(p.tds_amount if p.tds_amount is not None else Decimal("0.00")),
            "tds_rate": str(p.tds_rate if p.tds_rate is not None else Decimal("0")),
            "tds_section": p.tds_section,
            "tds_note": p.tds_note,
            "net_paid": str(p.amount - (p.tds_amount if p.tds_amount is not None else Decimal("0"))),
            "is_reversed": p.is_reversed,
            "reversed_at": p.reversed_at.isoformat() if p.reversed_at else None,
            "reversal_reason": p.reversal_reason,
        } for p in i.payments],
    }


# ── Inline schemas ────────────────────────────────────────────────────────────
_GST = re.compile(r"^\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]$")
_PAN = re.compile(r"^[A-Z]{5}\d{4}[A-Z]$")
_IFSC = re.compile(r"^[A-Z]{4}0[A-Z0-9]{6}$")


def _upper_match(pattern, message):
    def check(v):
        v = val.text(v)
        if v is None:
            return None
        v = v.replace(" ", "").upper()
        if not pattern.match(v):
            raise ValueError(message)
        return v
    return check


def _account(v):
    v = val.text(v)
    if v is None:
        return None
    v = v.replace(" ", "").replace("-", "")
    if not re.fullmatch(r"[0-9A-Za-z]{5,34}", v):
        raise ValueError("Enter a valid bank account number")
    return v


def _pincode(v):
    v = val.text(v)
    if v is not None and not re.fullmatch(r"\d{6}", v):
        raise ValueError("Enter a 6-digit pincode")
    return v


def _link(v):
    v = val.text(v)
    if v is None:
        return None
    if len(v) > 500 or not re.match(r"^https?://\S+$", v):
        raise ValueError("Enter a valid link starting with http:// or https://")
    return v


class VendorCreate(OrmBase):
    society_id: UUID; company_name: str = Field(max_length=255); mobile: str
    category: VendorCategory
    contact_person: Optional[str] = None; email: Optional[str] = None
    address: Optional[str] = None; city: Optional[str] = None; pincode: Optional[str] = None
    gst_number: Optional[str] = None; pan_number: Optional[str] = None
    bank_account: Optional[str] = None; bank_name: Optional[str] = None
    bank_ifsc: Optional[str] = None; notes: Optional[str] = None
    constitution: Optional[str] = None; tds_section: Optional[str] = None
    tds_lower_rate: Optional[Decimal] = Field(default=None, ge=0, le=30, max_digits=7, decimal_places=4)
    tds_lower_cert_no: Optional[str] = None
    tds_lower_valid_from: Optional[date] = None; tds_lower_valid_to: Optional[date] = None

    _company = field_validator("company_name", mode="before")(val.line_max(255, required=True))
    _pin = field_validator("pincode", mode="before")(_pincode)
    _mobile = field_validator("mobile", mode="before")(val.mobile_any)
    _person = field_validator("contact_person", mode="before")(val.line_max(255))
    _email = field_validator("email", mode="before")(val.email)
    _address = field_validator("address", mode="before")(val.note_max(1000))
    _city = field_validator("city", mode="before")(val.line_max(100))
    _gst = field_validator("gst_number", mode="before")(_upper_match(_GST, "Enter a valid 15-character GSTIN"))
    _pan = field_validator("pan_number", mode="before")(_upper_match(_PAN, "Enter a valid PAN, e.g. ABCDE1234F"))
    _account_no = field_validator("bank_account", mode="before")(_account)
    _bank = field_validator("bank_name", mode="before")(val.line_max(100))
    _ifsc = field_validator("bank_ifsc", mode="before")(_upper_match(_IFSC, "Enter a valid IFSC, e.g. HDFC0001234"))
    _notes = field_validator("notes", mode="before")(val.note_max(2000))
    _cert = field_validator("tds_lower_cert_no", mode="before")(val.line_max(50))

class VendorUpdate(OrmBase):
    company_name: Optional[str] = Field(default=None, max_length=255); mobile: Optional[str] = None
    category: Optional[VendorCategory] = None
    status: Optional[VendorStatus] = None
    contact_person: Optional[str] = None; email: Optional[str] = None
    address: Optional[str] = None; city: Optional[str] = None; pincode: Optional[str] = None
    gst_number: Optional[str] = None; pan_number: Optional[str] = None
    bank_account: Optional[str] = None; bank_name: Optional[str] = None
    bank_ifsc: Optional[str] = None; notes: Optional[str] = None
    constitution: Optional[str] = None; tds_section: Optional[str] = None
    tds_lower_rate: Optional[Decimal] = Field(default=None, ge=0, le=30, max_digits=7, decimal_places=4)
    tds_lower_cert_no: Optional[str] = None
    tds_lower_valid_from: Optional[date] = None; tds_lower_valid_to: Optional[date] = None

    _company = field_validator("company_name", mode="before")(val.line_max(255))
    _mobile = field_validator("mobile", mode="before")(val.mobile_any)
    _person = field_validator("contact_person", mode="before")(val.line_max(255))
    _email = field_validator("email", mode="before")(val.email)
    _address = field_validator("address", mode="before")(val.note_max(1000))
    _city = field_validator("city", mode="before")(val.line_max(100))
    _gst = field_validator("gst_number", mode="before")(_upper_match(_GST, "Enter a valid 15-character GSTIN"))
    _pan = field_validator("pan_number", mode="before")(_upper_match(_PAN, "Enter a valid PAN, e.g. ABCDE1234F"))
    _account_no = field_validator("bank_account", mode="before")(_account)
    _bank = field_validator("bank_name", mode="before")(val.line_max(100))
    _ifsc = field_validator("bank_ifsc", mode="before")(_upper_match(_IFSC, "Enter a valid IFSC, e.g. HDFC0001234"))
    _notes = field_validator("notes", mode="before")(val.note_max(2000))

    _pin = field_validator("pincode", mode="before")(_pincode)
    _cert = field_validator("tds_lower_cert_no", mode="before")(val.line_max(50))

    @field_validator("status")
    @classmethod
    def _no_blacklist_here(cls, v):
        if v == VendorStatus.BLACKLISTED:
            raise ValueError("Use Blacklist, which records the reason")
        return v

    @model_validator(mode="after")
    def _required_stay(self):
        for k in ("company_name", "mobile", "category", "status"):
            if k in self.model_fields_set and getattr(self, k) is None:
                raise ValueError(f"{k.replace('_', ' ').capitalize()} can't be cleared")
        return self

class VendorServiceCreate(OrmBase):
    service_name: str = Field(max_length=150); category: VendorCategory
    rate_per_visit: Optional[Decimal] = Field(default=None, ge=0, lt=100_000_000, decimal_places=2)
    rate_per_hour: Optional[Decimal] = Field(default=None, ge=0, lt=1_000_000, decimal_places=2)
    description: Optional[str] = None

    _name = field_validator("service_name", mode="before")(val.line_max(150, required=True))
    _description = field_validator("description", mode="before")(val.note_max(1000))

class BlacklistRequest(OrmBase):
    reason: str

    _reason = field_validator("reason", mode="before")(val.note_max(1000, required=True))

class ContractCreate(OrmBase):
    society_id: UUID; vendor_id: UUID
    contract_name: str = Field(max_length=255); category: VendorCategory
    start_date: date; end_date: date
    service_frequency: ServiceFrequency
    asset_id: Optional[UUID] = None
    sla_response_hours: Optional[int] = Field(default=None, ge=0, le=8760)
    scope_of_work: Optional[str] = None
    annual_value: Optional[Decimal] = Field(default=None, ge=0, max_digits=12, decimal_places=2)
    auto_renew: bool = False; renewal_notice_days: int = Field(default=30, ge=0, le=365)
    document_url: Optional[str] = None

    _name = field_validator("contract_name", mode="before")(val.line_max(255, required=True))
    _scope = field_validator("scope_of_work", mode="before")(val.note_max(5000))
    _url = field_validator("document_url", mode="before")(_link)
    _dates = field_validator("start_date", "end_date")(val.sane_date)

    @model_validator(mode="after")
    def _period(self):
        if self.end_date <= self.start_date:
            raise ValueError("The contract must end after it starts")
        return self

class SRCreate(OrmBase):
    society_id: UUID; title: str = Field(max_length=255); category: VendorCategory
    description: Optional[str] = None; location: Optional[str] = Field(default=None, max_length=255)
    priority: ServiceRequestPriority = ServiceRequestPriority.MEDIUM
    preferred_date: Optional[date] = None
    vendor_id: Optional[UUID] = None
    complaint_id: Optional[UUID] = None; asset_id: Optional[UUID] = None

    _title = field_validator("title", mode="before")(val.line_max(255, required=True))
    _location = field_validator("location", mode="before")(val.line_max(255))
    _description = field_validator("description", mode="before")(val.note_max(3000))
    _date = field_validator("preferred_date")(val.sane_date)

class AssignVendorRequest(OrmBase):
    vendor_id: UUID; scheduled_date: Optional[date] = None

    _date = field_validator("scheduled_date")(val.sane_date)

class SRStatusUpdate(OrmBase):
    status: ServiceRequestStatus
    notes: Optional[str] = None
    actual_cost: Optional[Decimal] = Field(default=None, ge=0, max_digits=10, decimal_places=2)

    _notes = field_validator("notes", mode="before")(val.note_max(1000))

class VisitLogCreate(OrmBase):
    request_id: Optional[UUID] = None; contract_id: Optional[UUID] = None
    society_id: UUID; vendor_id: Optional[UUID] = None
    visit_date: date; work_done: Optional[str] = None
    materials_used: Optional[str] = None
    check_in_time: Optional[datetime] = None; check_out_time: Optional[datetime] = None
    next_visit_date: Optional[date] = None
    photo_url: Optional[str] = None; is_satisfactory: bool = True

    _text = field_validator("work_done", "materials_used", mode="before")(val.note_max(3000))
    _photo = field_validator("photo_url", mode="before")(_link)
    _dates = field_validator("visit_date", "next_visit_date")(val.sane_date)

    @model_validator(mode="after")
    def _times(self):
        if self.check_in_time and self.check_out_time and self.check_out_time <= self.check_in_time:
            raise ValueError("Check-out must be after check-in")
        if self.next_visit_date and self.next_visit_date < self.visit_date:
            raise ValueError("The next visit can't be before this one")
        return self

class VendorInvoiceCreate(OrmBase):
    society_id: UUID; vendor_id: UUID
    contract_id: Optional[UUID] = None; request_id: Optional[UUID] = None
    invoice_number: str = Field(max_length=50); invoice_date: date; due_date: Optional[date] = None
    amount: Decimal = Field(gt=0, max_digits=12, decimal_places=2)
    gst_amount: Decimal = Field(default=Decimal(0), ge=0, max_digits=10, decimal_places=2)
    gst_component: Optional[Literal["CGST_SGST", "IGST"]] = None   # left out: worked out from the GSTINs
    total_amount: Decimal = Field(gt=0, max_digits=12, decimal_places=2)
    description: Optional[str] = None; doc_url: Optional[str] = None
    expense_account_id: Optional[UUID] = None  # accounts ledger; default by vendor category
    work_order_id: Optional[UUID] = None

    _number = field_validator("invoice_number", mode="before")(val.line_max(50, required=True))
    _description = field_validator("description", mode="before")(val.note_max(2000))
    _doc = field_validator("doc_url", mode="before")(_link)
    _dates = field_validator("invoice_date", "due_date")(val.sane_date)

    @model_validator(mode="after")
    def _totals(self):
        if self.total_amount != self.amount + self.gst_amount:
            raise ValueError("The total must equal the amount plus GST")
        if self.due_date and self.due_date < self.invoice_date:
            raise ValueError("The due date can't be before the invoice date")
        return self

class ReversePaymentRequest(OrmBase):
    reason: str = Field(min_length=3, max_length=1000)

class RecordPaymentRequest(OrmBase):
    amount: Decimal = Field(gt=0, max_digits=12, decimal_places=2)
    paid_date: date; payment_mode: VendorPaymentMode
    payment_ref: Optional[str] = None; bank_name: Optional[str] = None
    bank_account_id: Optional[UUID] = None        # the cash / bank ledger it is paid from (default: cash, or the default bank)

    _ref = field_validator("payment_ref", mode="before")(val.line_max(100))
    _bank = field_validator("bank_name", mode="before")(val.line_max(100))

    @field_validator("paid_date")
    @classmethod
    def _not_future(cls, v):
        # A loose guard only: the server's date can be a day behind the society's (India's morning hours), so today's
        # own date must pass here. The exact check, on the society's date, is made where the payment is recorded.
        if v > date.today() + timedelta(days=1):
            raise ValueError("The payment date can't be in the future")
        return val.sane_date(v)


_MONEY = dict(max_digits=12, decimal_places=2)


class QuotationCreate(OrmBase):
    vendor_id: UUID
    quotation_ref: Optional[str] = None
    quotation_date: date
    valid_until: Optional[date] = None
    amount: Decimal = Field(gt=0, **_MONEY)
    gst_amount: Decimal = Field(default=Decimal(0), ge=0, **_MONEY)
    total_amount: Decimal = Field(gt=0, **_MONEY)
    remarks: Optional[str] = None
    doc_url: Optional[str] = None

    _ref = field_validator("quotation_ref", mode="before")(val.line_max(50))
    _remarks = field_validator("remarks", mode="before")(val.note_max(2000))
    _doc = field_validator("doc_url", mode="before")(_link)
    _dates = field_validator("quotation_date", "valid_until")(val.sane_date)

    @model_validator(mode="after")
    def _total(self):
        if self.total_amount != self.amount + self.gst_amount:
            raise ValueError("The total must equal the amount plus GST")
        return self


class SanctionIn(OrmBase):
    quotation_id: UUID
    committee_resolution_no: str
    committee_meeting_date: date
    gb_resolution_no: Optional[str] = None
    gb_meeting_date: Optional[date] = None
    tenders_opened_on: Optional[date] = None
    selection_reason: Optional[str] = None
    no_interest_declared: bool = False

    _res = field_validator("committee_resolution_no", mode="before")(val.line_max(50, required=True))
    _gb = field_validator("gb_resolution_no", mode="before")(val.line_max(50))
    _reason = field_validator("selection_reason", mode="before")(val.note_max(1000))
    _dates = field_validator("committee_meeting_date", "gb_meeting_date", "tenders_opened_on")(val.sane_date)


class WorkOrderCreate(OrmBase):
    society_id: UUID
    title: str = Field(max_length=255)
    category: VendorCategory
    scope_of_work: Optional[str] = None
    location: Optional[str] = None
    estimated_cost: Optional[Decimal] = Field(default=None, ge=0, **_MONEY)
    service_request_id: Optional[UUID] = None
    complaint_id: Optional[UUID] = None
    asset_id: Optional[UUID] = None
    expense_account_id: Optional[UUID] = None
    start_date: Optional[date] = None
    due_date: Optional[date] = None
    payment_terms: Optional[str] = None
    advance_amount: Decimal = Field(default=Decimal(0), ge=0, **_MONEY)
    retention_pct: Decimal = Field(default=Decimal(0), ge=0, le=50, max_digits=5, decimal_places=2)
    defect_liability_months: int = Field(default=0, ge=0, le=120)

    _title = field_validator("title", mode="before")(val.line_max(255, required=True))
    _location = field_validator("location", mode="before")(val.line_max(255))
    _scope = field_validator("scope_of_work", mode="before")(val.note_max(5000))
    _terms = field_validator("payment_terms", mode="before")(val.note_max(2000))
    _dates = field_validator("start_date", "due_date")(val.sane_date)


class WorkOrderUpdate(OrmBase):
    title: Optional[str] = Field(default=None, max_length=255)
    category: Optional[VendorCategory] = None
    scope_of_work: Optional[str] = None
    location: Optional[str] = None
    estimated_cost: Optional[Decimal] = Field(default=None, ge=0, **_MONEY)
    expense_account_id: Optional[UUID] = None
    start_date: Optional[date] = None
    due_date: Optional[date] = None
    payment_terms: Optional[str] = None
    advance_amount: Optional[Decimal] = Field(default=None, ge=0, **_MONEY)
    retention_pct: Optional[Decimal] = Field(default=None, ge=0, le=50, max_digits=5, decimal_places=2)
    defect_liability_months: Optional[int] = Field(default=None, ge=0, le=120)

    _title = field_validator("title", mode="before")(val.line_max(255))
    _location = field_validator("location", mode="before")(val.line_max(255))
    _scope = field_validator("scope_of_work", mode="before")(val.note_max(5000))
    _terms = field_validator("payment_terms", mode="before")(val.note_max(2000))
    _dates = field_validator("start_date", "due_date")(val.sane_date)

    @model_validator(mode="after")
    def _required_stay(self):
        for k in ("title", "category", "advance_amount", "retention_pct", "defect_liability_months"):
            if k in self.model_fields_set and getattr(self, k) is None:
                raise ValueError(f"{k.replace('_', ' ').capitalize()} can't be cleared")
        return self


class ReviseSanctionIn(OrmBase):
    amount: Decimal = Field(gt=0, **_MONEY)
    reason: str
    committee_resolution_no: str
    committee_meeting_date: date
    gb_resolution_no: Optional[str] = None
    gb_meeting_date: Optional[date] = None

    _reason = field_validator("reason", mode="before")(val.note_max(1000, required=True))
    _res = field_validator("committee_resolution_no", mode="before")(val.line_max(50, required=True))
    _gb = field_validator("gb_resolution_no", mode="before")(val.line_max(50))
    _dates = field_validator("committee_meeting_date", "gb_meeting_date")(val.sane_date)


class IssueIn(OrmBase):
    issued_on: date = Field(default_factory=date.today)
    _date = field_validator("issued_on")(val.sane_date)


class CompleteIn(OrmBase):
    completed_on: date
    completion_notes: str
    certificate_ref: Optional[str] = None

    _notes = field_validator("completion_notes", mode="before")(val.note_max(2000, required=True))
    _cert = field_validator("certificate_ref", mode="before")(val.line_max(100))
    _date = field_validator("completed_on")(val.sane_date)


class ReleaseIn(OrmBase):
    released_on: date = Field(default_factory=date.today)
    _date = field_validator("released_on")(val.sane_date)


class CancelIn(OrmBase):
    reason: str
    _reason = field_validator("reason", mode="before")(val.note_max(1000, required=True))


class ProcurementIn(OrmBase):
    committee_limit: Optional[Decimal] = Field(default=None, gt=0, **_MONEY)
    tender_limit: Optional[Decimal] = Field(default=None, gt=0, **_MONEY)
    min_quotations: int = Field(default=3, ge=2, le=10)
    gb_resolution_no: Optional[str] = None
    gb_meeting_date: Optional[date] = None

    _gb = field_validator("gb_resolution_no", mode="before")(val.line_max(50))
    _date = field_validator("gb_meeting_date")(val.sane_date)


# ── Vendors ───────────────────────────────────────────────────────────────────
@router.post("/", status_code=201, dependencies=[Depends(admin_committee)])
def create_vendor(data: VendorCreate, request: Request, db: Session = Depends(get_db),
                  user: User = Depends(get_current_user)):
    return VendorService_(db).create_vendor(data.model_dump(), user, request)

# ── Vendor master in bulk: import from a file, and review every vendor's TDS setup ───────────────────────────
@router.get("/import-template", dependencies=[Depends(admin_committee)])
def vendor_import_template():
    """A CSV with every column the vendor import understands, and example rows."""
    from app.modules.vendor.services.vendor_import import template_csv
    return Response(content=template_csv().encode("utf-8-sig"), media_type="text/csv",
                    headers={"Content-Disposition": 'attachment; filename="vendors_import_template.csv"'})


@router.post("/import/{society_id}")
async def import_vendors(society_id: UUID, request: Request, file: UploadFile = File(...),
                         dry_run: bool = Form(True), mapping: Optional[str] = Form(None),
                         db: Session = Depends(get_db), user: User = Depends(admin_committee)):
    """Add vendors from an Excel (.xlsx) or CSV master. `dry_run=true` (the default) only checks the file and says
    what would be imported; send `dry_run=false` to add them. Columns are matched by their headings; `mapping` is an
    optional JSON object {heading: field or null}. Each vendor's TDS type and section are taken from the file, or
    worked out from its PAN, name and category."""
    import json
    from app.modules.vendor.services import vendor_import, vendor_master
    chosen = None
    if mapping:
        try:
            chosen = json.loads(mapping)
            assert isinstance(chosen, dict)
        except Exception:
            raise HTTPException(status_code=422, detail="mapping must be a JSON object of heading to field")
    data = await file.read(vendor_import.MAX_BYTES + 1)
    return vendor_master.import_vendors(db, society_id, data, file.filename or "", chosen, dry_run, user, request)


@router.get("/society/{society_id}/tds-review")
def vendor_tds_review(society_id: UUID, only_issues: bool = False, db: Session = Depends(get_db),
                      user: User = Depends(manager_above)):
    """Every vendor's TDS setup and what is wrong with it (no type, a type that disagrees with the PAN, no section,
    no PAN), with the fix that can be worked out."""
    from app.modules.vendor.services import vendor_master
    assert_society_access(user, society_id)
    return vendor_master.tds_review(db, society_id, only_issues)


class TdsFixItem(OrmBase):
    vendor_id: UUID
    constitution: Optional[str] = None
    tds_section: Optional[str] = None


class TdsFixIn(OrmBase):
    items: List[TdsFixItem] = []
    use_suggestions: bool = False


@router.post("/society/{society_id}/tds-review/apply")
def vendor_tds_review_apply(society_id: UUID, data: TdsFixIn, request: Request, db: Session = Depends(get_db),
                            user: User = Depends(admin_committee)):
    """Set vendors' type and TDS section: the ones listed, and with `use_suggestions` every vendor whose fix can be
    worked out from its PAN, name and category."""
    from app.modules.vendor.services import vendor_master
    assert_society_access(user, society_id)
    return vendor_master.apply_tds_review(db, society_id, [i.model_dump() for i in data.items], data.use_suggestions,
                                          user, request)


# ── TDS: the vendor types and sections, the society's rules, and what has been deducted ──────────────────────
@router.get("/tds/options", dependencies=[Depends(manager_above)])
def tds_options():
    """Vendor types and TDS sections for the vendor form, and the usual section for each kind of vendor."""
    from app.modules.vendor.services import vendor_tds
    return vendor_tds.options()


@router.get("/tds/rules/{society_id}")
def tds_rules(society_id: UUID, db: Session = Depends(get_db), user: User = Depends(manager_above)):
    """The society's TDS rates and limits (filled in with starting values the first time)."""
    from app.modules.accounts.models.taxes import TaxConfiguration
    from app.modules.vendor.services import vendor_tds
    assert_society_access(user, society_id)
    vendor_tds.ensure_default_rules(db, society_id)
    db.commit()
    rows = db.query(TaxConfiguration).filter(
        TaxConfiguration.society_id == society_id, TaxConfiguration.tax_type == "TDS").order_by(
        TaxConfiguration.section_code, TaxConfiguration.payee_class, TaxConfiguration.effective_from.desc()).all()
    return [{
        "id": str(r.id), "code": r.code, "name": r.name, "section": r.section_code, "payee_class": r.payee_class,
        "rate": str(r.rate), "yearly_limit": str(r.threshold_amount) if r.threshold_amount is not None else None,
        "single_limit": str(r.single_threshold) if r.single_threshold is not None else None,
        "effective_from": r.effective_from.isoformat(),
        "effective_to": r.effective_to.isoformat() if r.effective_to else None,
        "is_active": r.is_active, "notes": r.notes,
    } for r in rows]


class TdsRuleUpdate(OrmBase):
    rate: Optional[Decimal] = Field(default=None, ge=0, le=100, max_digits=7, decimal_places=4)
    yearly_limit: Optional[Decimal] = Field(default=None, ge=0, **dict(max_digits=14, decimal_places=2))
    single_limit: Optional[Decimal] = Field(default=None, ge=0, **dict(max_digits=14, decimal_places=2))
    is_active: Optional[bool] = None


@router.patch("/tds/rules/{rule_id}", dependencies=[Depends(admin_committee)])
def update_tds_rule(rule_id: UUID, data: TdsRuleUpdate, db: Session = Depends(get_db),
                    user: User = Depends(get_current_user)):
    """Correct a rate or limit (the law changes, or the chartered accountant says otherwise)."""
    from app.modules.accounts.models.taxes import TaxConfiguration
    r = db.query(TaxConfiguration).filter(TaxConfiguration.id == rule_id, TaxConfiguration.tax_type == "TDS").first()
    if not r:
        raise HTTPException(404, "TDS rule not found")
    assert_society_access(user, r.society_id)
    changes = data.model_dump(exclude_unset=True)
    if "rate" in changes and changes["rate"] is not None:
        r.rate = changes["rate"]
    if "yearly_limit" in changes:
        r.threshold_amount = changes["yearly_limit"]
    if "single_limit" in changes:
        r.single_threshold = changes["single_limit"]
    if "is_active" in changes and changes["is_active"] is not None:
        r.is_active = changes["is_active"]
    db.commit()
    return {"id": str(r.id), "code": r.code, "rate": str(r.rate)}


@router.get("/tds/register/{society_id}")
def tds_register(society_id: UUID, from_date: Optional[date] = None, to_date: Optional[date] = None,
                 db: Session = Depends(get_db), user: User = Depends(manager_above)):
    """TDS deducted on vendor payments, with the date each is due to be deposited, for the quarterly return."""
    from app.modules.vendor.models.vendor import VendorPaymentTransaction, Vendor
    assert_society_access(user, society_id)
    q = db.query(VendorPaymentTransaction).join(Vendor, Vendor.id == VendorPaymentTransaction.vendor_id).filter(
        VendorPaymentTransaction.society_id == society_id, VendorPaymentTransaction.tds_amount > 0,
        VendorPaymentTransaction.is_reversed == False)  # noqa: E712
    if from_date:
        q = q.filter(VendorPaymentTransaction.payment_date >= from_date)
    if to_date:
        q = q.filter(VendorPaymentTransaction.payment_date <= to_date)
    rows, total = [], Decimal("0")
    for p in q.order_by(VendorPaymentTransaction.payment_date, VendorPaymentTransaction.created_at).all():
        d = p.payment_date
        due = date(d.year, 4, 30) if d.month == 3 else date(d.year + (d.month == 12), d.month % 12 + 1, 7)
        total += p.tds_amount
        rows.append({
            "payment_number": p.payment_number, "payment_date": d.isoformat(), "vendor": p.vendor.company_name,
            "pan": p.vendor.pan_number, "constitution": constitution_label(p.vendor.constitution),
            "section": p.tds_section, "section_label": SECTION_LABELS.get(p.tds_section or ""),
            "amount_settled": str(p.amount), "tds_base": str(p.tds_base_amount), "rate": str(p.tds_rate),
            "tds_amount": str(p.tds_amount), "net_paid": str(p.amount - p.tds_amount),
            "deposit_due": due.isoformat(), "note": p.tds_note,
        })
    return {"rows": rows, "total_tds": str(total)}


@router.get("/{vendor_id}")
def get_vendor(vendor_id: UUID, db: Session = Depends(get_db), user: User = Depends(manager_or_entry_read)):
    return _vendor_out(VendorService_(db).get_vendor(vendor_id, user))

@router.patch("/{vendor_id}")
def update_vendor(vendor_id: UUID, data: VendorUpdate, request: Request, db: Session = Depends(get_db),
                  user: User = Depends(admin_committee)):
    return _vendor_out(VendorService_(db).update_vendor(vendor_id, data.model_dump(exclude_unset=True), user, request))

@router.delete("/{vendor_id}", status_code=204)
def delete_vendor(vendor_id: UUID, request: Request, db: Session = Depends(get_db), user: User = Depends(admin_committee)):
    """Remove a vendor entered by mistake. Refused (409) once it has bills, payments, work, contracts or vouchers."""
    VendorService_(db).delete_vendor(vendor_id, user, request)

@router.get("/society/{society_id}")
def list_vendors(society_id: UUID, skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=500),
                 db: Session = Depends(get_db), user: User = Depends(manager_or_entry_read)):
    assert_society_access(user, society_id)
    return [_vendor_out(v) for v in VendorService_(db).list_vendors(society_id, skip, limit)]

@router.get("/society/{society_id}/category/{category}")
def vendors_by_category(society_id: UUID, category: VendorCategory, db: Session = Depends(get_db),
                        user: User = Depends(admin_committee)):
    assert_society_access(user, society_id)
    return VendorService_(db).list_by_category(society_id, category)

@router.post("/{vendor_id}/blacklist", dependencies=[Depends(admin_committee)])
def blacklist_vendor(vendor_id: UUID, data: BlacklistRequest, db: Session = Depends(get_db),
                     user: User = Depends(get_current_user)):
    return _vendor_out(VendorService_(db).blacklist_vendor(vendor_id, data.reason, user))

@router.post("/{vendor_id}/services", status_code=201)
def add_service(vendor_id: UUID, data: VendorServiceCreate, db: Session = Depends(get_db),
                user: User = Depends(admin_committee)):
    return VendorService_(db).add_service(vendor_id, data.model_dump(), user)


# ── AMC Contracts ─────────────────────────────────────────────────────────────
@router.post("/contracts", status_code=201, dependencies=[Depends(manager_above)])
def create_contract(data: ContractCreate, request: Request, db: Session = Depends(get_db),
                    user: User = Depends(get_current_user)):
    return _contract_out(VendorService_(db).create_contract(data.model_dump(), user, request))

@router.get("/contracts/{contract_id}")
def get_contract(contract_id: UUID, db: Session = Depends(get_db), user: User = Depends(manager_above)):
    from app.modules.vendor.services.work_orders import ContractSanction
    return _contract_out(ContractSanction(db).get(contract_id, user))

@router.post("/contracts/{contract_id}/quotations", status_code=201)
def add_contract_quotation(contract_id: UUID, data: QuotationCreate, db: Session = Depends(get_db),
                           user: User = Depends(manager_above)):
    from app.modules.vendor.services.work_orders import ContractSanction
    q = ContractSanction(db).add_quotation(contract_id, data.model_dump(), user)
    return _contract_out(q.contract)

@router.delete("/contracts/{contract_id}/quotations/{quotation_id}")
def remove_contract_quotation(contract_id: UUID, quotation_id: UUID, db: Session = Depends(get_db),
                              user: User = Depends(manager_above)):
    from app.modules.vendor.services.work_orders import ContractSanction
    svc = ContractSanction(db)
    svc.remove_quotation(contract_id, quotation_id, user)
    return _contract_out(svc.get(contract_id, user))

@router.post("/contracts/{contract_id}/sanction")
def sanction_contract(contract_id: UUID, data: SanctionIn, request: Request, db: Session = Depends(get_db),
                      user: User = Depends(admin_committee)):
    from app.modules.vendor.services.work_orders import ContractSanction
    return _contract_out(ContractSanction(db).sanction(contract_id, data.model_dump(), user, request))

@router.post("/contracts/{contract_id}/activate", dependencies=[Depends(admin_committee)])
def activate_contract(contract_id: UUID, db: Session = Depends(get_db),
                       user: User = Depends(get_current_user)):
    return _contract_out(VendorService_(db).activate_contract(contract_id, user))

@router.post("/contracts/{contract_id}/generate-schedule", dependencies=[Depends(admin_committee)])
def generate_schedule(contract_id: UUID, db: Session = Depends(get_db),
                       user: User = Depends(get_current_user)):
    schedules = VendorService_(db).generate_schedule(contract_id, user)
    return {"schedules_generated": len(schedules), "contract_id": str(contract_id)}

@router.get("/contracts/society/{society_id}")
def list_contracts(society_id: UUID, skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=500),
                   db: Session = Depends(get_db), user: User = Depends(manager_above)):
    assert_society_access(user, society_id)
    return [_contract_out(c) for c in VendorService_(db).list_contracts(society_id, skip, limit)]

@router.get("/contracts/expiring/{society_id}")
def expiring_contracts(society_id: UUID,
                        days: int = Query(60, ge=1, le=3650, description="Look-ahead days"),
                        db: Session = Depends(get_db), user: User = Depends(manager_above)):
    assert_society_access(user, society_id)
    return [_contract_out(c) for c in VendorService_(db).get_expiring_contracts(society_id, days)]


# ── Service Requests ──────────────────────────────────────────────────────────
@router.post("/service-requests", status_code=201)
def create_sr(data: SRCreate, request: Request, db: Session = Depends(get_db),
              user: User = Depends(staff_above)):
    return VendorService_(db).create_service_request(data.model_dump(), user, request)

@router.get("/service-requests/{sr_id}")
def get_sr(sr_id: UUID, db: Session = Depends(get_db), user: User = Depends(staff_above)):
    return VendorService_(db).get_sr(sr_id, user)

@router.post("/service-requests/{sr_id}/assign-vendor")
def assign_vendor(sr_id: UUID, data: AssignVendorRequest, request: Request,
                  db: Session = Depends(get_db), user: User = Depends(admin_committee)):
    return VendorService_(db).assign_vendor(sr_id, data.vendor_id, data.scheduled_date, user, request)

@router.post("/service-requests/{sr_id}/status")
def update_sr_status(sr_id: UUID, data: SRStatusUpdate, request: Request,
                     db: Session = Depends(get_db), user: User = Depends(staff_above)):
    return VendorService_(db).update_sr_status(sr_id, data.status, data.notes or "", user, request, data.actual_cost)

@router.get("/service-requests/society/{society_id}")
def list_srs(society_id: UUID, skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=500),
             db: Session = Depends(get_db), user: User = Depends(admin_committee)):
    assert_society_access(user, society_id)
    return VendorService_(db).list_service_requests(society_id, skip, limit)

@router.get("/service-requests/open/{society_id}")
def open_srs(society_id: UUID, db: Session = Depends(get_db), user: User = Depends(admin_committee)):
    assert_society_access(user, society_id)
    return VendorService_(db).get_open_requests(society_id)


# ── Visit Logs ────────────────────────────────────────────────────────────────
@router.post("/visits", status_code=201, dependencies=[Depends(staff_above)])
def log_visit(data: VisitLogCreate, db: Session = Depends(get_db),
              user: User = Depends(get_current_user)):
    return VendorService_(db).log_visit(data.model_dump(), user)


# ── Vendor Invoices (bills owed to vendors) ────────────────────────────────────
@router.post("/invoices", status_code=201, dependencies=[Depends(manager_above)])
def create_invoice(data: VendorInvoiceCreate, db: Session = Depends(get_db),
                   user: User = Depends(get_current_user)):
    return _invoice_out(VendorService_(db).create_vendor_invoice(data.model_dump(), user))

@router.get("/invoices/{inv_id}")
def get_invoice(inv_id: UUID, db: Session = Depends(get_db), user: User = Depends(manager_or_entry_read)):
    return _invoice_out(VendorService_(db).get_vendor_invoice(inv_id, user))

@router.get("/invoices/{inv_id}/pdf")
def invoice_pdf(inv_id: UUID, db: Session = Depends(get_db), user: User = Depends(manager_or_entry_read)):
    """The vendor bill to print: vendor, amounts with GST and TDS, payments made, and signature lines."""
    from app.models.society import Society
    from app.modules.vendor.services.vendor_bill_pdf import render_vendor_bill_pdf
    inv = VendorService_(db).get_vendor_invoice(inv_id, user)
    society = db.query(Society).filter(Society.id == inv.society_id).first()
    filename = re.sub(r"[^A-Za-z0-9._-]+", "_", f"VendorBill-{inv.invoice_number}") + ".pdf"
    return Response(content=render_vendor_bill_pdf(inv, society), media_type="application/pdf",
                    headers={"Content-Disposition": f"inline; filename={filename}"})

@router.get("/invoices/{inv_id}/payment-preview")
def payment_preview(inv_id: UUID, amount: Decimal = Query(..., gt=0, max_digits=12, decimal_places=2),
                    paid_date: date = Query(default_factory=date.today),
                    db: Session = Depends(get_db), user: User = Depends(manager_or_entry_read)):
    """The TDS a payment would carry, from the vendor's type and section, so it is shown before it is made."""
    return VendorService_(db).payment_preview(inv_id, amount, paid_date, user)

@router.post("/invoices/{inv_id}/payments", dependencies=[Depends(manager_above)])
def record_payment(inv_id: UUID, data: RecordPaymentRequest, db: Session = Depends(get_db),
                    user: User = Depends(get_current_user)):
    inv = VendorService_(db).record_vendor_payment(
        inv_id, data.amount, data.paid_date, data.payment_mode,
        data.payment_ref, data.bank_name, user, data.bank_account_id)
    return _invoice_out(inv)

@router.get("/invoices/{inv_id}/payments")
def invoice_payments(inv_id: UUID, db: Session = Depends(get_db),
                     user: User = Depends(manager_or_entry_read)):
    inv = VendorService_(db).get_vendor_invoice(inv_id, user)
    return _invoice_out(inv)["payments"]


@router.post("/payments/{payment_id}/reverse", dependencies=[Depends(manager_above)])
def reverse_payment(payment_id: UUID, data: ReversePaymentRequest,
                    db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    inv = VendorService_(db).reverse_vendor_payment(payment_id, data.reason, user)
    return _invoice_out(inv)


class PayBillItem(OrmBase):
    invoice_id: UUID
    amount: Decimal = Field(gt=0, max_digits=12, decimal_places=2)


class PayBillsRequest(RecordPaymentRequest):
    amount: Optional[Decimal] = None              # the total is the sum of the bills chosen
    items: List[PayBillItem] = Field(min_length=1, max_length=100)


class CancelInvoiceRequest(OrmBase):
    reason: str = Field(min_length=3, max_length=1000)
    reverse_payments: bool = False        # also reverse every payment made on the bill (all or nothing)


@router.get("/invoices/vendor/{vendor_id}/open", dependencies=[Depends(manager_above)])
def vendor_open_bills(vendor_id: UUID, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """What the society still owes this vendor, bill by bill (oldest due first), for choosing the bills a payment
    settles."""
    return VendorService_(db).open_bills(vendor_id, user)


@router.post("/invoices/vendor/{vendor_id}/pay", dependencies=[Depends(manager_above)])
def pay_vendor_bills(vendor_id: UUID, data: PayBillsRequest, db: Session = Depends(get_db),
                     user: User = Depends(get_current_user)):
    """One cheque / transfer to a vendor settling the bills chosen — each is paid (with its TDS) and posted, or none."""
    return VendorService_(db).pay_bills(
        vendor_id, [{"invoice_id": i.invoice_id, "amount": i.amount} for i in data.items], data.paid_date,
        data.payment_mode, data.payment_ref, data.bank_name, user, data.bank_account_id)


@router.post("/invoices/{inv_id}/cancel", dependencies=[Depends(admin_committee)])
def cancel_invoice(inv_id: UUID, data: CancelInvoiceRequest, db: Session = Depends(get_db),
                   user: User = Depends(get_current_user)):
    """Take a wrongly entered bill out of the books and the payables. A bill with payments needs them reversed first,
    or `reverse_payments` to reverse them all and cancel the bill in one step."""
    return _invoice_out(VendorService_(db).cancel_invoice(inv_id, data.reason, user, data.reverse_payments))


@router.get("/invoices/vendor/{vendor_id}")
def vendor_invoices(vendor_id: UUID, db: Session = Depends(get_db), user: User = Depends(manager_or_entry_read)):
    return [_invoice_out(i) for i in VendorService_(db).get_vendor_invoices(vendor_id, user)]

@router.get("/invoices/society/{society_id}")
def list_society_invoices(
    society_id: UUID, is_paid: Optional[bool] = None,
    skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=500), db: Session = Depends(get_db),
    user: User = Depends(manager_or_entry_read),
):
    assert_society_access(user, society_id)
    rows = VendorService_(db).list_invoices_by_society(society_id, is_paid=is_paid, skip=skip, limit=limit)
    return [_invoice_out(i) for i in rows]


# ── Procurement limits (bye-law 157) ──────────────────────────────────────────
@router.get("/procurement-settings/{society_id}")
def get_procurement_settings(society_id: UUID, db: Session = Depends(get_db), user: User = Depends(manager_above)):
    from app.modules.vendor.services.work_orders import procurement_limits
    assert_society_access(user, society_id)
    return procurement_limits(db, society_id)

@router.put("/procurement-settings/{society_id}")
def save_procurement_settings(society_id: UUID, data: ProcurementIn, db: Session = Depends(get_db),
                              user: User = Depends(admin_committee)):
    from app.modules.vendor.services.work_orders import save_procurement_settings as save
    assert_society_access(user, society_id)
    return save(db, society_id, data.model_dump())


# ── Work orders ───────────────────────────────────────────────────────────────
def _wo(db, wo):
    from app.modules.vendor.services.work_orders import work_order_out
    return work_order_out(db, wo)


def _wos(db):
    from app.modules.vendor.services.work_orders import WorkOrderService
    return WorkOrderService(db)


@router.post("/work-orders", status_code=201)
def create_work_order(data: WorkOrderCreate, request: Request, db: Session = Depends(get_db),
                      user: User = Depends(manager_above)):
    return _wo(db, _wos(db).create(data.model_dump(), user, request))

@router.get("/work-orders/society/{society_id}")
def list_work_orders(society_id: UUID, status: Optional[str] = None, vendor_id: Optional[UUID] = None,
                     db: Session = Depends(get_db), user: User = Depends(manager_above)):
    from app.modules.vendor.models.vendor import WorkOrderStatus
    assert_society_access(user, society_id)
    try:
        st = WorkOrderStatus(status) if status else None
    except ValueError:
        raise HTTPException(422, "Unknown status")
    return [_wo(db, wo) for wo in _wos(db).list(society_id, st, vendor_id)]

@router.get("/work-orders/{wo_id}")
def get_work_order(wo_id: UUID, db: Session = Depends(get_db), user: User = Depends(manager_above)):
    return _wo(db, _wos(db).get(wo_id, user))

@router.patch("/work-orders/{wo_id}")
def update_work_order(wo_id: UUID, data: WorkOrderUpdate, db: Session = Depends(get_db),
                      user: User = Depends(manager_above)):
    return _wo(db, _wos(db).update(wo_id, data.model_dump(exclude_unset=True), user))

@router.post("/work-orders/{wo_id}/quotations", status_code=201)
def add_work_order_quotation(wo_id: UUID, data: QuotationCreate, db: Session = Depends(get_db),
                             user: User = Depends(manager_above)):
    svc = _wos(db)
    svc.add_quotation(wo_id, data.model_dump(), user)
    return _wo(db, svc.get(wo_id, user))

@router.delete("/work-orders/{wo_id}/quotations/{quotation_id}")
def remove_work_order_quotation(wo_id: UUID, quotation_id: UUID, db: Session = Depends(get_db),
                                user: User = Depends(manager_above)):
    svc = _wos(db)
    svc.remove_quotation(wo_id, quotation_id, user)
    return _wo(db, svc.get(wo_id, user))

@router.post("/work-orders/{wo_id}/sanction")
def sanction_work_order(wo_id: UUID, data: SanctionIn, request: Request, db: Session = Depends(get_db),
                        user: User = Depends(admin_committee)):
    return _wo(db, _wos(db).sanction(wo_id, data.model_dump(), user, request))

@router.post("/work-orders/{wo_id}/revise-sanction")
def revise_work_order_sanction(wo_id: UUID, data: ReviseSanctionIn, request: Request,
                               db: Session = Depends(get_db), user: User = Depends(admin_committee)):
    return _wo(db, _wos(db).revise_sanction(wo_id, data.model_dump(), user, request))

@router.post("/work-orders/{wo_id}/issue")
def issue_work_order(wo_id: UUID, data: IssueIn, request: Request, db: Session = Depends(get_db),
                     user: User = Depends(admin_committee)):
    return _wo(db, _wos(db).issue(wo_id, data.issued_on, user, request))

@router.post("/work-orders/{wo_id}/complete")
def complete_work_order(wo_id: UUID, data: CompleteIn, request: Request, db: Session = Depends(get_db),
                        user: User = Depends(admin_committee)):
    return _wo(db, _wos(db).complete(wo_id, data.model_dump(), user, request))

@router.post("/work-orders/{wo_id}/release-retention")
def release_work_order_retention(wo_id: UUID, data: ReleaseIn, request: Request, db: Session = Depends(get_db),
                                 user: User = Depends(admin_committee)):
    return _wo(db, _wos(db).release_retention(wo_id, data.released_on, user, request))

@router.post("/work-orders/{wo_id}/close")
def close_work_order(wo_id: UUID, request: Request, db: Session = Depends(get_db),
                     user: User = Depends(admin_committee)):
    return _wo(db, _wos(db).close(wo_id, user, request))

@router.post("/work-orders/{wo_id}/cancel")
def cancel_work_order(wo_id: UUID, data: CancelIn, request: Request, db: Session = Depends(get_db),
                      user: User = Depends(admin_committee)):
    return _wo(db, _wos(db).cancel(wo_id, data.reason, user, request))

@router.get("/work-orders/{wo_id}/pdf")
def work_order_pdf(wo_id: UUID, db: Session = Depends(get_db), user: User = Depends(manager_above)):
    from app.models.society import Society
    from app.modules.vendor.models.vendor import WorkOrderStatus
    from app.modules.vendor.services.work_order_pdf import render_work_order_pdf
    wo = _wos(db).get(wo_id, user)
    if wo.status in (WorkOrderStatus.DRAFT, WorkOrderStatus.CANCELLED):
        raise HTTPException(409, "A work order can be printed once it is sanctioned")
    society = db.query(Society).filter(Society.id == wo.society_id).first()
    return Response(content=render_work_order_pdf(wo, society), media_type="application/pdf",
                    headers={"Content-Disposition": f"inline; filename={wo.wo_number}.pdf"})
