import re
from urllib.parse import quote
from typing import List, Literal, Optional
from uuid import UUID
from datetime import date, timedelta
from decimal import Decimal
from fastapi import APIRouter, Depends, Request, UploadFile, File, Form, HTTPException, Query
from pydantic import Field, field_validator, model_validator
from app.schemas import validators as val
from app.core.tenant_scope import assert_society_access
from fastapi.responses import Response, StreamingResponse
from io import BytesIO
from sqlalchemy.orm import Session, joinedload
from app.utils.local_time import society_today

from app.db.session import get_db
from app.core.dependencies import (
    get_current_user, require_roles, _user_has_permission,
    require_any_member, require_manager_above, require_admin_committee, require_admin,
)
from app.models.user import User
from app.models.flat import Flat
from app.modules.billing.models.billing import (
    ChargeType, BillStatus, PaymentMode, PenaltyCalculationType, CycleFrequency,
    ReconciliationStatus, ChargeBasis, FlatChargeKind, FlatChargeStatus,
)
from app.modules.billing.services.maintenance_calculator import cycle_months, money
from app.modules.billing.services.billing_service import BillingService, RESIDENT_VISIBLE_BILL_STATUSES
from app.modules.billing.services.bill_estimate import BillEstimateService
from app.modules.billing.services.bill_planner import BillPlannerService
from app.modules.shifting.services.wording import reads_like_shifting
from app.modules.billing.services.bill_pdf import bill_summary
from app.modules.billing.services.cycle_bills_xlsx import render_cycle_bills_xlsx
from app.modules.billing.services.budget_suggestions import suggest_budgets
from app.modules.billing.services.period_expenses import cycle_readiness
from app.modules.billing.services.flat_charges import FlatChargeService
from app.modules.billing.services.noc_check import noc_check
from app.modules.billing.services.credit_ledger import (
    ledger_kind, needs_choice, selectable_ledgers, still_open_to_choice,
)
from app.modules.billing.services.interest_waivers import InterestWaiverService
from app.modules.billing.services.credit_notes import CreditNoteService
from app.modules.billing.services.payment_claims import PaymentClaimService
from app.modules.billing.services.advance_import import AdvanceImportRequest, import_advances
from app.modules.billing.services.allocations import PaymentAllocator, allocated, payment_counts, unapplied
from app.schemas.common import OrmBase, TimestampSchema
from app.utils.money_input import MAX_NARRATION, MAX_REFERENCE, MONEY
from typing import Optional

router = APIRouter(prefix="/billing", tags=["Maintenance Billing & Finance"])

MAX_STATEMENT_BYTES = 8_000_000      # a bank statement PDF or CSV

# The whole maintenance module (periods, charge heads and elements, cycles,
# bills, payments, dues, interest rules) is open to Manager and above: the
# society's manager runs billing day to day, not only the committee.
any_member      = require_any_member
manager_above   = require_manager_above


# ── Inline schemas ────────────────────────────────────────────────────────────
class PeriodCreate(OrmBase):
    society_id: UUID; name: str; period_start: date; period_end: date

class ChargeConfigCreate(OrmBase):
    # With element_id, anything left out is taken from the element.
    society_id: UUID
    element_id: Optional[UUID] = None
    charge_type: Optional[ChargeType] = None; name: Optional[str] = None
    category_id: Optional[UUID] = None           # the society's own category; overrides `charge_type`
    default_amount: Optional[Decimal] = Field(default=None, ge=0, **MONEY); is_per_sqft: Optional[bool] = None
    basis: Optional[ChargeBasis] = None
    is_service_charge: Optional[bool] = None; gst_applicable: Optional[bool] = None
    is_mandatory: bool = True; tax_percent: Decimal = Field(default=Decimal(0), ge=0, le=100, max_digits=7, decimal_places=4)
    description: Optional[str] = None; effective_from: Optional[date] = None
    effective_to: Optional[date] = None          # both dates inclusive; see MaintenanceCalculator
    credit_ledger_id: Optional[UUID] = None      # for a head typed by hand (no element)
    auto_from_expenses: bool = False
    expense_months: int = Field(default=12, ge=1, le=36)
    expense_mode: Literal["trailing", "period"] = "trailing"
    two_wheeler_rate: Optional[Decimal] = Field(default=None, ge=0, **MONEY)
    parking_zone_id: Optional[UUID] = None      # bill only the holders of slots in this parking zone

class CycleCreate(OrmBase):
    society_id: UUID; name: str; cycle_start: date; cycle_end: date
    due_date: date; frequency: CycleFrequency = CycleFrequency.MONTHLY
    period_id: Optional[UUID] = None; notes: Optional[str] = None

class CycleDueDate(OrmBase):
    due_date: date

class CycleUpdate(OrmBase):
    name: Optional[str] = Field(default=None, min_length=1, max_length=150)
    cycle_start: Optional[date] = None
    cycle_end: Optional[date] = None
    notes: Optional[str] = Field(default=None, max_length=2000)

    @field_validator("name")
    @classmethod
    def _name(cls, v):
        if v is None:
            return v
        v = v.strip()
        if not v:
            raise ValueError("The cycle needs a name")
        return v

    @field_validator("cycle_start", "cycle_end")
    @classmethod
    def _dates(cls, v):
        return val.sane_date(v) if v is not None else v

class CancelBillRequest(OrmBase):
    reason: str

class PaymentCreate(OrmBase):
    bill_id: UUID; amount: Decimal = Field(gt=0, **MONEY); payment_date: date
    payment_mode: PaymentMode
    transaction_ref: Optional[str] = Field(default=None, max_length=MAX_REFERENCE)
    cheque_number:   Optional[str] = Field(default=None, max_length=MAX_REFERENCE)
    bank_name:       Optional[str] = Field(default=None, max_length=MAX_REFERENCE)
    notes:           Optional[str] = Field(default=None, max_length=MAX_NARRATION)
    is_advance:      bool = False

class PenaltyRuleCreate(OrmBase):
    society_id: UUID; name: str
    calc_type: PenaltyCalculationType = PenaltyCalculationType.PERCENTAGE
    rate: Decimal; grace_period_days: int = 10
    max_penalty_pct: Optional[Decimal] = None

class OnlinePaymentStatusUpdate(OrmBase):
    status: ReconciliationStatus
    review_notes: Optional[str] = None

class PaymentDateChange(OrmBase):
    payment_date: date
    reason: str = Field(min_length=3, max_length=500)

    _date = field_validator("payment_date")(val.sane_date)


class PaymentEdit(OrmBase):
    payment_date: date
    amount: Decimal = Field(gt=0, **MONEY)
    payment_mode: PaymentMode
    transaction_ref: Optional[str] = Field(None, max_length=MAX_REFERENCE)
    bank_name: Optional[str] = Field(None, max_length=MAX_REFERENCE)
    notes: Optional[str] = Field(None, max_length=MAX_NARRATION)
    reason: str = Field(min_length=3, max_length=500)

    _date = field_validator("payment_date")(val.sane_date)


class BankMatchConfirm(OrmBase):
    submission_id: UUID

class BankEntryIgnore(OrmBase):
    reason: Optional[str] = None


def _online_payment_out(s) -> dict:
    """Serialize an OnlinePaymentSubmission, deliberately excluding the
    binary screenshot_data column — that's served separately via the
    /screenshot endpoint so list/detail responses stay small."""
    return {
        "id": str(s.id),
        "society_id": str(s.society_id),
        "wing_id": str(s.wing_id) if s.wing_id else None,
        "wing_name": s.wing.name if s.wing else None,
        "flat_id": str(s.flat_id),
        "flat_number": s.flat.flat_number if s.flat else None,
        "bill_id": str(s.bill_id) if s.bill_id else None,
        "bill_invoice_number": s.bill.invoice_number if s.bill else None,
        "receipt_number": s.receipt_number,
        "amount": str(s.amount),
        "purpose": s.purpose.value,
        "payment_date": s.payment_date.isoformat(),
        "payment_mode": s.payment_mode.value,
        "transaction_ref": s.transaction_ref,
        "bank_name": s.bank_name,
        "deposit_account_id": str(s.deposit_account_id) if s.deposit_account_id else None,
        "deposit_account_name": s.deposit_account.name if s.deposit_account else None,
        "notes": s.notes,
        "status": s.status.value,
        "recorded_by": str(s.recorded_by) if s.recorded_by else None,
        "reviewed_by": str(s.reviewed_by) if s.reviewed_by else None,
        "reviewed_at": s.reviewed_at.isoformat() if s.reviewed_at else None,
        "review_notes": s.review_notes,
        "screenshot_mime_type": s.screenshot_mime_type,
        "screenshot_file_name": s.screenshot_file_name,
        "created_at": s.created_at.isoformat() if s.created_at else None,
        # Set off against the flat's bills; what's left is the member's advance
        "allocations": [{
            "bill_id": str(a.bill_id),
            "invoice_number": a.bill.invoice_number if a.bill else None,
            "bill_date": a.bill.bill_date.isoformat() if a.bill else None,
            "amount": str(a.amount),
            "allocated_at": a.created_at.isoformat() if a.created_at else None,
            "released_at": a.released_at.isoformat() if a.released_at else None,
            "released_reason": a.released_reason,
        } for a in s.allocations],
        "applied_amount": str(allocated(s)),
        "unapplied_amount": str(unapplied(s)),
    }


# ── Financial Periods ─────────────────────────────────────────────────────────
@router.post("/periods", status_code=201, dependencies=[Depends(manager_above)])
def create_period(data: PeriodCreate, db: Session = Depends(get_db),
                  user: User = Depends(get_current_user)):
    return BillingService(db).create_period(data.model_dump(), user)

@router.post("/periods/{period_id}/close", dependencies=[Depends(manager_above)])
def close_period(period_id: UUID, db: Session = Depends(get_db),
                 user: User = Depends(get_current_user)):
    return BillingService(db).close_period(period_id, user)

@router.get("/periods/{society_id}", dependencies=[Depends(manager_above)])
def list_periods(society_id: UUID, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    assert_society_access(user, society_id)
    return BillingService(db).list_periods(society_id)


# ── Charge Config ─────────────────────────────────────────────────────────────
class ChargeConfigUpdate(OrmBase):
    name: Optional[str] = None
    charge_type: Optional[ChargeType] = None
    category_id: Optional[UUID] = None                                  # null goes back to the built-in type
    default_amount: Optional[Decimal] = Field(default=None, ge=0, **MONEY)
    is_per_sqft: Optional[bool] = None
    basis: Optional[ChargeBasis] = None
    is_service_charge: Optional[bool] = None
    gst_applicable: Optional[bool] = None
    tax_percent: Optional[Decimal] = Field(default=None, ge=0, le=100, max_digits=7, decimal_places=4)
    description: Optional[str] = None
    is_active: Optional[bool] = None
    auto_from_expenses: Optional[bool] = None
    expense_months: Optional[int] = Field(default=None, ge=1, le=36)
    expense_mode: Optional[Literal["trailing", "period"]] = None
    two_wheeler_rate: Optional[Decimal] = Field(default=None, ge=0, **MONEY)     # null clears it
    parking_zone_id: Optional[UUID] = None                              # null clears it
    effective_from: Optional[date] = None                               # null clears it
    effective_to: Optional[date] = None                                 # null clears it
    credit_ledger_id: Optional[UUID] = None                             # null clears it


def _charge_out(c) -> dict:
    return {
        "id": str(c.id),
        "society_id": str(c.society_id),
        "charge_type": c.charge_type.value,
        "category_id": str(c.category_id) if c.category_id else None,
        "category_name": c.custom_category.name if c.custom_category else None,
        "name": c.name,
        "description": c.description,
        "default_amount": str(c.default_amount) if c.default_amount is not None else None,
        "is_per_sqft": c.is_per_sqft,
        "basis": (c.basis or ChargeBasis.FIXED).value,
        "is_service_charge": c.is_service_charge,
        "gst_applicable": c.gst_applicable,
        "is_mandatory": c.is_mandatory,
        "tax_percent": str(c.tax_percent),
        "element_id": str(c.element_id) if c.element_id else None,
        "element_name": c.element.name if c.element else None,
        "auto_from_expenses": bool(c.auto_from_expenses),
        "expense_months": c.expense_months or 12,
        "expense_mode": c.expense_mode or "trailing",
        "two_wheeler_rate": str(c.two_wheeler_rate) if c.two_wheeler_rate is not None else None,
        "parking_zone_id": str(c.parking_zone_id) if c.parking_zone_id else None,
        "parking_zone_name": c.parking_zone.name if c.parking_zone else None,
        "effective_from": c.effective_from.isoformat() if c.effective_from else None,
        "effective_to": c.effective_to.isoformat() if c.effective_to else None,
        "credit_ledger_id": str(c.credit_ledger_id) if c.credit_ledger_id else None,
        "is_active": c.is_active,
    }

@router.post("/charges", status_code=201, dependencies=[Depends(manager_above)])
def create_charge(data: ChargeConfigCreate, db: Session = Depends(get_db),
                  user: User = Depends(get_current_user)):
    values = data.model_dump()
    _check_may_classify(user, values)
    return _charge_out(BillingService(db).create_charge_config(values, user))

@router.get("/charges/{society_id}", dependencies=[Depends(manager_above)])
def list_charges(society_id: UUID, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    assert_society_access(user, society_id)
    return [_charge_out(c) for c in BillingService(db).list_charge_configs(society_id)]

@router.get("/charges/{society_id}/budget-suggestions", dependencies=[Depends(manager_above)])
def budget_suggestions(society_id: UUID, months: int = Query(12, ge=1, le=36),
                       db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Suggested charge-head amounts from what the last `months` cost on the
    expense ledgers linked to each element (see services/budget_suggestions.py).
    Read-only."""
    assert_society_access(user, society_id)
    return suggest_budgets(db, society_id, months)

class BillActualExpensesIn(OrmBase):
    charge_ids: List[UUID] = Field(default_factory=list, max_length=100)
    # Elements with spend but no head: one is made (or the existing one switched)
    element_ids: List[UUID] = Field(default_factory=list, max_length=100)

    @model_validator(mode="after")
    def _something_chosen(self):
        if not (self.charge_ids or self.element_ids):
            raise ValueError("Choose at least one charge head or element")
        return self


@router.post("/charges/{society_id}/bill-actual-expenses", dependencies=[Depends(manager_above)])
def bill_actual_expenses(society_id: UUID, data: BillActualExpensesIn, db: Session = Depends(get_db),
                         user: User = Depends(get_current_user)):
    """Switch the chosen charge heads to bill the actual expenses of each billing cycle, in one step. A head that
    cannot (no element, a basis that is not spend-based, or another head already bills that element) is skipped
    with the reason; the rest are changed."""
    assert_society_access(user, society_id)
    changed, skipped = BillingService(db).bill_actual_expenses(society_id, data.charge_ids, user, data.element_ids)
    return {"changed": [_charge_out(c) for c in changed], "skipped": skipped}


@router.patch("/charges/{config_id}", dependencies=[Depends(manager_above)])
def update_charge(config_id: UUID, data: ChargeConfigUpdate, db: Session = Depends(get_db),
                  user: User = Depends(get_current_user)):
    changes = data.model_dump(exclude_unset=True)
    for key in ("auto_from_expenses", "expense_months", "expense_mode"):
        if key in changes and changes[key] is None:
            del changes[key]
    service = BillingService(db)
    _check_may_classify(user, changes, service.get_charge_config(config_id))
    return _charge_out(service.update_charge_config(config_id, changes, user))


class ChangeRateFrom(OrmBase):
    from_date: date                                     # the first day of a billing cycle
    default_amount: Decimal = Field(..., ge=0, **MONEY)  # the new amount, from that cycle on


@router.post("/charges/{config_id}/change-rate", dependencies=[Depends(manager_above)])
def change_rate_from(config_id: UUID, data: ChangeRateFrom, db: Session = Depends(get_db),
                     user: User = Depends(get_current_user)):
    """Change a charge head's amount from a billing cycle's start. The head in force is ended the day before, and a
    new head with the same settings and the new amount starts that day, so each cycle bills exactly one rate."""
    old, new = BillingService(db).change_rate_from(config_id, data.from_date, data.default_amount, user)
    return {"ended": _charge_out(old), "started": _charge_out(new)}


# ── Parking billing set up in one form ───────────────────────────────────────
class ParkingItemIn(OrmBase):
    code: str
    enabled: bool = True
    mode: Literal["actual", "monthly", "per_slot"] = "actual"
    amount: Optional[Decimal] = Field(default=None, ge=0, **MONEY)


class ParkingSetupIn(OrmBase):
    zone_id: UUID
    car_rate: Optional[Decimal] = Field(default=None, ge=0, **MONEY)     # fixed car-parking charge per slot per month
    bike_rate: Optional[Decimal] = Field(default=None, ge=0, **MONEY)    # once per flat (one bike per flat)
    items: List[ParkingItemIn] = Field(default_factory=list, max_length=10)


@router.get("/parking-setup/{society_id}", dependencies=[Depends(manager_above)])
def get_parking_setup(society_id: UUID, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """The parking billing form as it stands: the zone, the car and bike rates and each shared parking cost."""
    assert_society_access(user, society_id)
    from app.modules.billing.services.parking_setup import get_setup
    return get_setup(db, society_id)


@router.put("/parking-setup/{society_id}", dependencies=[Depends(manager_above)])
def save_parking_setup(society_id: UUID, data: ParkingSetupIn, db: Session = Depends(get_db),
                       user: User = Depends(get_current_user)):
    """Save the whole parking billing form in one step. Writes the ordinary charge heads and the zone's car rate, so the
    next billing cycle adds parking to the maintenance bill."""
    assert_society_access(user, society_id)
    from app.modules.billing.services.parking_setup import save_setup
    return save_setup(db, society_id, data.model_dump(mode="python"), user)


# ── Maintenance element master ────────────────────────────────────────────────
class ElementCreate(OrmBase):
    society_id: UUID
    name: str = Field(..., min_length=1, max_length=150)
    category: ChargeType = ChargeType.OTHER
    category_id: Optional[UUID] = None                  # the society's own category; overrides `category`
    default_basis: ChargeBasis = ChargeBasis.FIXED
    default_amount: Optional[Decimal] = Field(None, ge=0, **MONEY)
    is_service_charge: bool = False
    gst_applicable: bool = True
    description: Optional[str] = None
    bye_law_ref: Optional[str] = Field(None, max_length=150)
    is_fund_contribution: Optional[bool] = None
    credit_ledger_id: Optional[UUID] = None


class ElementUpdate(OrmBase):
    name: Optional[str] = Field(None, min_length=1, max_length=150)
    category: Optional[ChargeType] = None
    category_id: Optional[UUID] = None                  # null goes back to the built-in `category`
    default_basis: Optional[ChargeBasis] = None
    default_amount: Optional[Decimal] = Field(None, ge=0, **MONEY)
    is_service_charge: Optional[bool] = None
    gst_applicable: Optional[bool] = None
    description: Optional[str] = None
    bye_law_ref: Optional[str] = Field(None, max_length=150)
    sort_order: Optional[int] = None
    is_active: Optional[bool] = None
    is_fund_contribution: Optional[bool] = None
    credit_ledger_id: Optional[UUID] = None                             # null clears it


class ChargesFromElementsItem(OrmBase):
    element_id: UUID
    amount: Optional[Decimal] = Field(None, ge=0, **MONEY)


class ChargesFromElements(OrmBase):
    society_id: UUID
    items: List[ChargesFromElementsItem] = Field(..., min_length=1)


def _check_may_classify(user: User, values: dict, current=None) -> None:
    """Which ledger a standing charge's money goes to is an accounting decision: admin or committee, as for the
    Accounts Agent's element review. A manager may still edit the rest, and may send these back unchanged."""
    changed = [k for k in ("is_fund_contribution", "credit_ledger_id")
               if k in values and values[k] != (getattr(current, k) if current is not None else None)]
    if changed and not _user_has_permission(user, "admin_committee"):
        raise HTTPException(403, "Only an admin or committee member can set whether a charge is a fund and its ledger")


def _element_out(e) -> dict:
    return {
        "id": str(e.id),
        "society_id": str(e.society_id),
        "code": e.code,
        "name": e.name,
        "description": e.description,
        "bye_law_ref": e.bye_law_ref,
        "category": e.category.value,
        "category_id": str(e.category_id) if e.category_id else None,
        "category_name": e.custom_category.name if e.custom_category else None,
        "default_basis": e.default_basis.value,
        "default_amount": str(e.default_amount) if e.default_amount is not None else None,
        "is_service_charge": e.is_service_charge,
        "gst_applicable": e.gst_applicable,
        "is_fund_contribution": e.is_fund_contribution,
        "credit_ledger_id": str(e.credit_ledger_id) if e.credit_ledger_id else None,
        "sort_order": e.sort_order,
        "is_system": e.is_system,
        "is_active": e.is_active,
    }

class CategoryCreate(OrmBase):
    society_id: UUID
    name: str = Field(..., min_length=1, max_length=100)
    behaves_like: ChargeType = ChargeType.OTHER


class CategoryUpdate(OrmBase):
    name: Optional[str] = Field(None, min_length=1, max_length=100)
    is_active: Optional[bool] = None


def _category_out(c) -> dict:
    return {"id": str(c.id), "name": c.name, "behaves_like": c.behaves_like, "is_active": c.is_active}


@router.get("/categories/{society_id}", dependencies=[Depends(manager_above)])
def list_categories(society_id: UUID, include_inactive: bool = False, db: Session = Depends(get_db),
                    user: User = Depends(get_current_user)):
    assert_society_access(user, society_id)
    from app.modules.billing.services import categories
    return [_category_out(c) for c in categories.list_categories(db, society_id, include_inactive)]


@router.post("/categories", status_code=201, dependencies=[Depends(manager_above)])
def create_category(data: CategoryCreate, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    from app.modules.billing.services import categories
    return _category_out(categories.create_category(db, data.society_id, data.name, data.behaves_like, user))


@router.patch("/categories/{category_id}", dependencies=[Depends(manager_above)])
def update_category(category_id: UUID, data: CategoryUpdate, db: Session = Depends(get_db),
                    user: User = Depends(get_current_user)):
    from app.modules.billing.services import categories
    return _category_out(categories.update_category(db, category_id, data.model_dump(exclude_unset=True), user))


@router.get("/elements/{society_id}", dependencies=[Depends(manager_above)])
def list_elements(society_id: UUID, include_inactive: bool = False, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    assert_society_access(user, society_id)
    from app.modules.billing.services.element_sync import marks
    elements = BillingService(db).list_elements(society_id, include_inactive)
    billing = marks(db, society_id, elements)
    return [{**_element_out(e), **billing[e.id]} for e in elements]


class HeadSyncIn(OrmBase):
    head_ids: List[UUID] = Field(min_length=1, max_length=200)


@router.get("/elements/{society_id}/head-sync", dependencies=[Depends(manager_above)])
def head_sync_preview(society_id: UUID, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """The charge heads whose basis or amount differs from their element's default (what "Update charge heads" would
    change). Read-only."""
    assert_society_access(user, society_id)
    from app.modules.billing.services.element_sync import preview
    return preview(db, society_id)


@router.post("/elements/{society_id}/head-sync", dependencies=[Depends(manager_above)])
def head_sync_apply(society_id: UUID, data: HeadSyncIn, db: Session = Depends(get_db),
                    user: User = Depends(get_current_user)):
    """Copy the element's default basis and amount onto the chosen charge heads. Future bills only: bills already
    generated keep their lines. Heads billed from actual expenses or tied to a parking zone are skipped, with the reason."""
    assert_society_access(user, society_id)
    from app.modules.billing.services.element_sync import apply
    return apply(db, society_id, data.head_ids, user)

MAX_SHEET_BYTES = 2 * 1024 * 1024


@router.post("/elements/{society_id}/sheet-import", dependencies=[Depends(manager_above)])
async def import_maintenance_sheet(
    society_id: UUID, sheet: UploadFile = File(...),
    apply: bool = Query(False, description="False: only show what would change. True: make the changes"),
    db: Session = Depends(get_db), user: User = Depends(get_current_user),
):
    """Load the society's approved maintenance sheet (CSV or Excel: a head column and an annual / monthly amount
    column) onto its charge heads. Rows are matched to elements by name; funds bill a fixed amount per flat, every
    other head its annual budget split equally. Future bills only. The file is read again on apply."""
    from starlette.concurrency import run_in_threadpool
    from app.modules.billing.services.sheet_import import import_sheet
    data = await sheet.read(MAX_SHEET_BYTES + 1)
    if len(data) > MAX_SHEET_BYTES:
        raise HTTPException(413, "The file is too large")
    return await run_in_threadpool(import_sheet, db, society_id, data, sheet.filename or "", apply, user)


@router.post("/elements/{society_id}/apply-standard-links", dependencies=[Depends(manager_above)])
def apply_standard_links(society_id: UUID, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Add the standard elements and ledgers a society is missing and link every standard expense ledger that has no
    link yet to the element it pays for. Existing links are never changed."""
    return BillingService(db).apply_standard_links(society_id, user)

@router.post("/elements", status_code=201, dependencies=[Depends(manager_above)])
def create_element(data: ElementCreate, db: Session = Depends(get_db),
                   user: User = Depends(get_current_user)):
    values = data.model_dump()
    _check_may_classify(user, values)
    return _element_out(BillingService(db).create_element(values, user))

@router.patch("/elements/{element_id}", dependencies=[Depends(manager_above)])
def update_element(element_id: UUID, data: ElementUpdate, db: Session = Depends(get_db),
                   user: User = Depends(get_current_user)):
    changes = data.model_dump(exclude_unset=True)
    service = BillingService(db)
    element = service.get_element(element_id)
    _check_may_classify(user, changes, element)
    return _element_out(service.update_element(element_id, changes, user))

@router.post("/charges/from-elements", status_code=201, dependencies=[Depends(manager_above)])
def create_charges_from_elements(data: ChargesFromElements, db: Session = Depends(get_db),
                                 user: User = Depends(get_current_user)):
    items = [i.model_dump() for i in data.items]
    created = BillingService(db).create_charges_from_elements(data.society_id, items, user)
    return [_charge_out(c) for c in created]


# ── Maintenance rules ─────────────────────────────────────────────────────────
class MaintenanceSettingsUpdate(OrmBase):
    construction_cost_per_sqft: Optional[Decimal] = Field(None, ge=0, **MONEY)
    # Simple interest on arrears: the 2026 MCS amendment caps it at 12%
    # p.a.; 21% is the older model bye-law ceiling some societies and
    # states still use, so that's the hard limit here.
    interest_rate_pct: Optional[Decimal] = Field(None, ge=0, le=21)
    interest_grace_days: Optional[int] = Field(None, ge=0, le=90)
    # Non-occupancy charges may not exceed 10% of service charges.
    non_occupancy_pct: Optional[Decimal] = Field(None, ge=0, le=10)
    gst_enabled: Optional[bool] = None
    gst_rate_pct: Optional[Decimal] = Field(None, ge=0, le=28)
    gst_threshold_monthly: Optional[Decimal] = Field(None, ge=0, **MONEY)
    # Payment details printed on bills. Empty text clears a field.
    bank_account_name: Optional[str] = Field(None, max_length=150)
    bank_name: Optional[str] = Field(None, max_length=100)
    bank_account_number: Optional[str] = Field(None, max_length=40)
    bank_ifsc: Optional[str] = Field(None, max_length=20)
    upi_id: Optional[str] = Field(None, max_length=100)
    bill_notes: Optional[str] = Field(None, max_length=1000)
    # How the bill prints: the standard layout, or the classic one (every head on its own line, a receipt slip at the foot)
    bill_layout: Optional[Literal["standard", "classic", "boxed", "boxed_plain", "adda"]] = None
    # The order the Boxed bill lists its particulars in: the society's element order, or the largest amount first
    particulars_order: Optional[Literal["elements", "amount"]] = None
    # Billing in this app starts on (empty clears it: every cycle then bills its own period only)
    billing_start_date: Optional[date] = None
    # Post a payment entered by an admin / committee member as approved at once (no second approver)
    auto_approve_admin_expenses: Optional[bool] = None
    # Round each bill to the whole rupee (the difference is shown on the bill and posted to Rounding Off)
    round_to_rupee: Optional[bool] = None
    # Round each bill UP to the next multiple of this (50), or 0 for not (replaces the rupee rounding when set)
    round_up_step: Optional[Literal[0, 50]] = None

    @field_validator("billing_start_date")
    @classmethod
    def _start_sane(cls, v):
        if v is not None and not (date(1990, 1, 1) <= v <= date.today() + timedelta(days=366)):
            raise ValueError("Billing start date must be between 1990 and a year from today")
        return v

    @field_validator("bank_account_name", "bank_name", "bank_account_number",
                     "bank_ifsc", "upi_id", "bill_notes")
    @classmethod
    def _blank_is_none(cls, v):
        return (v.strip() or None) if isinstance(v, str) else v

    @field_validator("bank_account_number")
    @classmethod
    def _account_number(cls, v):
        if v and not re.fullmatch(r"\d{6,20}", v.replace(" ", "")):
            raise ValueError("Account number should be 6-20 digits")
        return v.replace(" ", "") if v else v

    @field_validator("bank_ifsc")
    @classmethod
    def _ifsc(cls, v):
        if v and not re.fullmatch(r"[A-Z]{4}0[A-Z0-9]{6}", v.upper()):
            raise ValueError("IFSC should look like SBIN0001234")
        return v.upper() if v else v

    @field_validator("upi_id")
    @classmethod
    def _upi(cls, v):
        if v and not re.fullmatch(r"[\w.\-]{2,}@[A-Za-z][\w.]*", v):
            raise ValueError("UPI ID should look like society@okaxis")
        return v


def _settings_out(st) -> dict:
    return {
        "society_id": str(st.society_id),
        "construction_cost_per_sqft": str(st.construction_cost_per_sqft) if st.construction_cost_per_sqft is not None else None,
        "interest_rate_pct": str(st.interest_rate_pct),
        "interest_grace_days": st.interest_grace_days,
        "non_occupancy_pct": str(st.non_occupancy_pct),
        "gst_enabled": st.gst_enabled,
        "gst_rate_pct": str(st.gst_rate_pct),
        "gst_threshold_monthly": str(st.gst_threshold_monthly),
        "bank_account_name": st.bank_account_name,
        "bank_name": st.bank_name,
        "bank_account_number": st.bank_account_number,
        "bank_ifsc": st.bank_ifsc,
        "upi_id": st.upi_id,
        "bill_notes": st.bill_notes,
        "bill_layout": st.bill_layout or "standard",
        "particulars_order": st.particulars_order or "amount",
        "billing_start_date": st.billing_start_date.isoformat() if st.billing_start_date else None,
        "auto_approve_admin_expenses": bool(st.auto_approve_admin_expenses),
        "round_to_rupee": bool(st.round_to_rupee),
        "round_up_step": int(st.round_up_step or 0),
    }

@router.get("/maintenance-settings/{society_id}", dependencies=[Depends(manager_above)])
def get_maintenance_settings(society_id: UUID, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    assert_society_access(user, society_id)
    return _settings_out(BillingService(db).get_maintenance_settings(society_id))

@router.put("/maintenance-settings/{society_id}", dependencies=[Depends(manager_above)])
def update_maintenance_settings(society_id: UUID, data: MaintenanceSettingsUpdate,
                                db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    changes = data.model_dump(exclude_unset=True)
    return _settings_out(BillingService(db).update_maintenance_settings(society_id, changes, user))


# ── Billing Cycles ────────────────────────────────────────────────────────────
def _cycle_out(cy, today: Optional[date] = None) -> dict:
    live = [b for b in cy.bills if b.is_active and b.bill_status != BillStatus.CANCELLED]
    # Bills made but not yet sent to residents (GENERATED) are a preview: nobody owes them yet. The cycle's own
    # totals below include them (so the cycle can be checked before it is issued); the `issued_*` figures leave them
    # out and are what the dashboards and the Billing screen's header add up.
    issued = [b for b in live if b.bill_status != BillStatus.GENERATED]
    today = today or date.today()
    return {
        "id": str(cy.id),
        "society_id": str(cy.society_id),
        "name": cy.name,
        "cycle_start": cy.cycle_start.isoformat(),
        "cycle_end": cy.cycle_end.isoformat(),
        "due_date": cy.due_date.isoformat(),
        "frequency": cy.frequency.value,
        "is_finalized": cy.is_finalized,
        "notes": cy.notes,
        "can_regenerate": BillingService.can_regenerate(cy),
        # not billed: nothing issued yet (the server checks payments too), so the cycle can be deleted
        "can_delete": all(b.issued_at is None and b.bill_status in (BillStatus.DRAFT, BillStatus.GENERATED, BillStatus.CANCELLED)
                          for b in cy.bills),
        "bills_count": len(live),
        "generated_count": sum(1 for b in live if b.bill_status == BillStatus.GENERATED),
        # Paid means nothing is left to pay on an issued bill - judged on the balance, which already has payments and
        # advance adjustments taken off, so a bill settled by an advance counts even if its status never moved.
        "paid_count": sum(1 for b in issued if b.outstanding <= 0),
        "overdue_count": sum(1 for b in live if _is_overdue(b, today)),
        "total_billed": str(sum((b.total_amount for b in live), Decimal(0))),
        "total_collected": str(sum((b.paid_amount for b in live), Decimal(0))),
        "total_outstanding": str(sum((b.outstanding for b in live), Decimal(0))),
        "issued_count": len(issued),
        "issued_billed": str(sum((b.total_amount for b in issued), Decimal(0))),
        "issued_collected": str(sum((b.paid_amount for b in issued), Decimal(0))),
        "issued_outstanding": str(sum((b.outstanding for b in issued), Decimal(0))),
    }

@router.post("/cycles", status_code=201, dependencies=[Depends(manager_above)])
def create_cycle(data: CycleCreate, request: Request, db: Session = Depends(get_db),
                 user: User = Depends(get_current_user)):
    if data.cycle_end < data.cycle_start:
        raise HTTPException(422, "Cycle end date must be on or after the start date")
    return _cycle_out(BillingService(db).create_cycle(data.model_dump(), user, request))

@router.patch("/cycles/{cycle_id}", dependencies=[Depends(manager_above)])
def update_cycle(cycle_id: UUID, data: CycleUpdate, request: Request, db: Session = Depends(get_db),
                 user: User = Depends(get_current_user)):
    """Correct a cycle's name, notes or period, e.g. one made under the wrong month. The bills' periods move with it
    (see BillingService.update_cycle)."""
    changes = {k: getattr(data, k) for k in data.model_fields_set
               if getattr(data, k) is not None or k == "notes"}          # notes may be cleared; the rest may not
    cycle, moved, own = BillingService(db).update_cycle(cycle_id, changes, user, request)
    return {**_cycle_out(cycle, society_today(db, cycle.society_id)), "bills_period_moved": moved,
            "bills_with_own_period": own}

@router.patch("/cycles/{cycle_id}/due-date", dependencies=[Depends(manager_above)])
def set_cycle_due_date(cycle_id: UUID, data: CycleDueDate, request: Request, db: Session = Depends(get_db),
                       user: User = Depends(get_current_user)):
    """Correct the due date of a cycle and of all its bills."""
    return _cycle_out(BillingService(db).set_cycle_due_date(cycle_id, data.due_date, user, request))

@router.delete("/cycles/{cycle_id}", dependencies=[Depends(manager_above)])
def delete_cycle(cycle_id: UUID, request: Request, db: Session = Depends(get_db),
                 user: User = Depends(get_current_user)):
    """Delete a cycle that has not been billed: no bill issued, none paid. Any bills made for it are removed with it."""
    return BillingService(db).delete_cycle(cycle_id, user, request)

@router.get("/cycles/{society_id}", dependencies=[Depends(manager_above)])
def list_cycles(society_id: UUID, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    assert_society_access(user, society_id)
    today = society_today(db, society_id)
    return [_cycle_out(c, today) for c in BillingService(db).list_cycles(society_id)]

@router.get("/cycles/detail/{cycle_id}", dependencies=[Depends(manager_above)])
def get_cycle(cycle_id: UUID, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    cycle = BillingService(db).get_cycle(cycle_id)
    assert_society_access(user, cycle.society_id)
    return _cycle_out(cycle, society_today(db, cycle.society_id))

@router.get("/cycles/{cycle_id}/tower-parking-preview", dependencies=[Depends(manager_above)])
def tower_parking_preview(cycle_id: UUID, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """The parking part of a cycle's bills, for the flats that hold slots in a zone with its own charge heads (Tower
    Parking AMC, meter electricity, wallet, fire AMC...). Same calculation as the preview; nothing is written."""
    from app.modules.parking.models.parking import ParkingZone
    cycle = BillingService(db).get_cycle(cycle_id)
    assert_society_access(user, cycle.society_id)
    calc = BillingService(db).preview_cycle(cycle_id)
    zone_heads: dict = {}
    for c in calc.charges:
        if c.parking_zone_id:
            zone_heads.setdefault(c.parking_zone_id, []).append(c)
    names = dict(db.query(ParkingZone.id, ParkingZone.name).filter(ParkingZone.id.in_(list(zone_heads))).all()) \
        if zone_heads else {}
    head_names = {c.name for heads in zone_heads.values() for c in heads}
    flats, zone_totals = [], {}
    for d in sorted(calc.drafts, key=lambda d: (d.flat.wing.name if d.flat.wing else "", d.flat.flat_number)):
        for zone_id in zone_heads:
            slots = calc.zone_slots.get(zone_id, {}).get(d.flat.id, 0)
            if not slots:
                continue
            lines = [l for l in d.lines if l.charge_type == ChargeType.PARKING]
            total = sum((l.total for l in lines), Decimal(0))
            flats.append({
                "flat_id": str(d.flat.id),
                "flat_label": f"{d.flat.wing.name if d.flat.wing else ''} / {d.flat.flat_number}".strip(" /"),
                "zone_id": str(zone_id), "zone_name": names.get(zone_id),
                "slots": slots,
                "lines": [{"description": l.description, "amount": str(l.amount),
                           "tax_amount": str(l.tax_amount), "total": str(l.total), "calc": l.calc,
                           "source": l.source, "is_zone_head": l.description in head_names} for l in lines],
                "total": str(money(total)),
            })
            zt = zone_totals.setdefault(zone_id, {"holders": 0, "slots": 0, "total": Decimal(0)})
            zt["holders"] += 1; zt["slots"] += slots; zt["total"] += total
    return {
        "cycle_id": str(cycle_id), "cycle_name": cycle.name,
        "cycle_start": cycle.cycle_start.isoformat(), "cycle_end": cycle.cycle_end.isoformat(),
        "months": cycle_months(calc.cycle),
        "zones": [{"zone_id": str(zid), "zone_name": names.get(zid),
                   "heads": [c.name for c in heads],
                   "holders": zone_totals.get(zid, {}).get("holders", 0),
                   "slots": zone_totals.get(zid, {}).get("slots", 0),
                   "total": str(money(zone_totals.get(zid, {}).get("total", Decimal(0))))}
                  for zid, heads in zone_heads.items()],
        "flats": flats,
        "total": str(money(sum((z["total"] for z in zone_totals.values()), Decimal(0)))),
        "warnings": [w for w in calc.warnings if any(w.startswith(n) for n in head_names)],
    }


class EstimateAdjustment(OrmBase):
    element: str = Field(min_length=1, max_length=150)
    percent: Optional[Decimal] = Field(default=None, ge=-100, le=1000)        # raise (+) or lower (-) the element by this
    target_total: Optional[Decimal] = Field(default=None, ge=0)               # or: the monthly total wanted from it
    per_sqft: Optional[Decimal] = Field(default=None, ge=0, le=100000)        # or: bill it at this rate per sq ft
    by_area: bool = False                       # spread its total (as it stands, raised or set) over the flats by area


class EstimateRequest(OrmBase):
    society_id: UUID
    month: Optional[str] = Field(default=None, pattern=r"^\d{4}-(0[1-9]|1[0-2])$")      # default: next month
    adjustments: List[EstimateAdjustment] = Field(default_factory=list, max_length=40)


@router.post("/estimate", dependencies=[Depends(manager_above)])
def estimate_bills(data: EstimateRequest, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """What next month's (or any month's) bills would be, flat by flat and element by element, with what-if changes to
    elements: the bill each flat would get and the rate per sq ft. The same calculation as the real bills, on a cycle
    that is never saved."""
    assert_society_access(user, data.society_id)
    adjustments = [a.model_dump() for a in data.adjustments]
    for a in adjustments:
        given = [k for k in ("percent", "target_total", "per_sqft") if a[k] is not None]
        if len(given) > 1 or (not given and not a["by_area"]):
            raise HTTPException(422, f"Give {a['element']} one change: a percentage, a monthly total, a rate per "
                                     f"sq ft, or just 'by area'")
        if a["per_sqft"] is not None and a["by_area"]:
            raise HTTPException(422, f"{a['element']}: a rate per sq ft is already by area; leave 'by area' off")
    try:
        return BillEstimateService(db).estimate(data.society_id, data.month, adjustments,
                                                society_today(db, data.society_id))
    except ValueError as exc:
        raise HTTPException(422, str(exc))


class PlanLine(OrmBase):
    name: str = Field(min_length=1, max_length=150)
    amount: Decimal = Field(ge=0, le=Decimal("1000000000"))                    # what it costs the society each month
    split: Literal["area", "equal"] = "area"                                   # shared by flat area, or equally
    period: Literal["month", "quarter", "year"] = "month"                      # what the amount covers


class PlanRequest(OrmBase):
    society_id: UUID
    lines: List[PlanLine] = Field(min_length=1, max_length=60)
    month: Optional[str] = Field(default=None, pattern=r"^\d{4}-(0[1-9]|1[0-2])$")   # the month to compare with
    compare: bool = True
    total_area_sqft: Optional[Decimal] = Field(default=None, gt=0, le=Decimal("100000000"))   # else the flats' areas


@router.post("/estimate/plan", dependencies=[Depends(manager_above)])
def plan_maintenance(data: PlanRequest, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """A budget planner: the monthly cost of each element or common area, shared over the flats by area (or equally),
    giving the total, the rate per sq ft and each flat's share, beside what the charge heads would bill it now.
    Nothing is saved."""
    assert_society_access(user, data.society_id)
    try:
        return BillPlannerService(db).plan(data.society_id, [l.model_dump() for l in data.lines], data.month,
                                           data.compare, society_today(db, data.society_id), data.total_area_sqft)
    except ValueError as exc:
        raise HTTPException(422, str(exc))


def _draft_interest(draft) -> list:
    """The interest-on-arrears amounts on one flat's draft bill."""
    return [l.amount for l in draft.lines
            if l.charge_type == ChargeType.PENALTY and l.description.startswith("Interest on arrears")]


def _interest_figures(calc) -> dict:
    """What the drafts charge as interest on arrears: the total, the flats it falls on, and the rate."""
    amounts = [a for d in calc.drafts for a in _draft_interest(d)]
    rate = calc.settings.interest_rate_pct
    return {"total": str(money(sum(amounts, Decimal(0)))), "flats": len(amounts),
            "rate_pct": str(rate.normalize()) if rate else None}


@router.get("/cycles/{cycle_id}/preview", dependencies=[Depends(manager_above)])
def preview_cycle(cycle_id: UUID, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    cycle = BillingService(db).get_cycle(cycle_id)
    assert_society_access(user, cycle.society_id)
    calc = BillingService(db).preview_cycle(cycle_id)
    flats = []
    for d in sorted(calc.drafts, key=lambda d: (
            d.flat.wing.name if d.flat.wing else "", d.flat.flat_number)):
        flats.append({
            "flat_id": str(d.flat.id),
            "flat_label": f"{d.flat.wing.name if d.flat.wing else ''} / {d.flat.flat_number}".strip(" /"),
            "area_sqft": d.flat.area_sqft,
            "occupancy": d.flat.occupancy_status.value if d.flat.occupancy_status else None,
            "previous_dues": str(d.previous_dues),
            # Interest on arrears inside this flat's bill, so a choice of some flats can say what it would charge
            "interest": str(money(sum(_draft_interest(d), Decimal(0)))),
            "period_start": d.period_start.isoformat() if d.period_start else None,
            "period_end": d.period_end.isoformat() if d.period_end else None,
            "months": str(d.months.normalize()) if d.months else None,
            "lines": [{
                "charge_type": l.charge_type.value,
                "description": l.description,
                "amount": str(l.amount),
                "tax_percent": str(l.tax_percent),
                "tax_amount": str(l.tax_amount),
                "total": str(l.total),
                "calc": l.calc,
                "source": l.source,
            } for l in d.lines],
            "subtotal": str(d.subtotal),
            "tax": str(d.tax),
            "round_off": str(d.round_off),
            "total": str(d.total),
        })
    readiness = cycle_readiness(db, cycle.society_id, cycle, calc.charges, calc.allocations)
    # What the checklist shows as rows is not repeated in the plain warnings
    warnings = ([w for w in calc.warnings if w not in calc.checklist_warnings] if readiness["applies"]
                else calc.warnings)
    return {
        "cycle_id": str(cycle_id),
        "cycle_start": calc.cycle.cycle_start.isoformat(),
        "cycle_end": calc.cycle.cycle_end.isoformat(),
        "due_date": calc.cycle.due_date.isoformat(),      # the latest a chosen bill date may be
        "months": cycle_months(calc.cycle),
        "flats_count": len(flats),
        "total": str(money(sum((d.total for d in calc.drafts), Decimal(0)))),
        # The interest on arrears these bills would carry (already in the totals above): so the person making the
        # bills can be asked whether to charge it.
        "interest": _interest_figures(calc),
        "warnings": warnings,
        # Why Generate would be refused: a fund charge with no valid ledger, or a charge already billed
        "blockers": calc.blockers,
        "readiness": readiness,
        # How every active head bills, so the preview can say which follow the books (a head set to bill actual
        # expenses that found no spend in the period puts no line on any bill: billed false)
        "heads": sorted(({
            "name": c.name, "source": calc.source_of(c), "element_name": c.element.name if c.element else None,
            "billed": (c.id in calc.allocations) if calc.source_of(c) == "actual" else True,
            "zone": bool(c.parking_zone_id),
        } for c in calc.charges), key=lambda h: (h["source"] != "actual", h["name"].lower())),
        "expense_allocations": [{
            "charge_id": str(a.charge.id),
            "charge_name": a.charge.name,
            "element_name": a.element_name,
            "method": a.method,
            "period_start": a.period_start.isoformat(),
            "period_end": a.period_end.isoformat(),
            "pool_amount": str(a.pool),
            "allocated_amount": str(a.allocated),
            "eligible_flats": a.eligible_flats,
            "total_weight": str(a.total_weight.quantize(Decimal("0.0001"))),
            "rate": str(a.rate.quantize(Decimal("0.0001"))),
            "pending_amount": str(a.pending),
            "sources": [{
                "voucher_number": s.voucher_number, "voucher_date": s.voucher_date.isoformat(),
                "ledger_name": s.ledger_name, "amount": str(s.amount),
            } for s in a.sources],
        } for a in calc.allocations.values()],
        "flats": flats,
    }

@router.post("/cycles/{cycle_id}/generate-bills", dependencies=[Depends(manager_above)])
def generate_bills(cycle_id: UUID, request: Request, charge_interest: bool = True, bill_date: Optional[date] = None,
                   db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Make the cycle's bills. `charge_interest=false`: the arrears are carried on the bills but no interest is charged
    on them (the app asks, and says how much it would be); nothing is marked as counted, so a later cycle can still
    charge it. Left out, interest is charged as before."""
    bills = BillingService(db).generate_bills_for_cycle(cycle_id, user, request, charge_interest, bill_date)
    return {"bills_generated": len(bills), "cycle_id": str(cycle_id)}

class GenerateSelected(OrmBase):
    flat_ids: Optional[List[UUID]] = None     # the flats to bill; left out = every flat that has no bill yet
    bill_date: Optional[date] = None          # the date on the bills; left out = the cycle's start (or today)

@router.post("/cycles/{cycle_id}/generate-selected", dependencies=[Depends(manager_above)])
def generate_selected_bills(cycle_id: UUID, data: GenerateSelected, request: Request, charge_interest: bool = True,
                            db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Make the bills of one flat, several flats, or (flat_ids left out) every flat that has no bill in this cycle.
    A flat that already has a bill here is refused when chosen, and skipped when all are asked for."""
    bills = BillingService(db).generate_selected_bills(cycle_id, data.flat_ids, user, request, charge_interest,
                                                       data.bill_date)
    return {"bills_generated": len(bills), "cycle_id": str(cycle_id),
            "flat_ids": [str(b.flat_id) for b in bills]}

@router.post("/cycles/{cycle_id}/delete-bills", dependencies=[Depends(manager_above)])
def delete_unissued_bills(cycle_id: UUID, request: Request, db: Session = Depends(get_db),
                          user: User = Depends(get_current_user)):
    """Delete the cycle's bills that were never issued or paid, with what making them did (dues, one-off charges,
    interest, expense working). The cycle stays, so its bills can be made again. Refused if any bill was issued."""
    return BillingService(db).delete_unissued_bills(cycle_id, user, request)

@router.post("/cycles/{cycle_id}/regenerate-bills", dependencies=[Depends(manager_above)])
def regenerate_bills(cycle_id: UUID, request: Request, charge_interest: bool = True,
                     bill_date: Optional[date] = None,
                     db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Delete the cycle's unissued and cancelled bills and make them again from today's charges, rules and expenses.
    Bills that are issued or paid stay as they are; if the new bills cannot be made the old ones stay."""
    replaced, created, kept = BillingService(db).regenerate_bills_for_cycle(cycle_id, user, request, charge_interest,
                                                                           bill_date)
    return {"bills_replaced": replaced, "bills_generated": len(created), "bills_kept": kept,
            "cycle_id": str(cycle_id)}

@router.post("/cycles/{cycle_id}/issue-all", dependencies=[Depends(manager_above)])
def issue_all_bills(cycle_id: UUID, request: Request, wing_id: Optional[UUID] = None, db: Session = Depends(get_db),
                    user: User = Depends(get_current_user)):
    """`wing_id` issues only that wing's bills."""
    outcome = BillingService(db).issue_all_bills(cycle_id, user, request, wing_id)
    return {"bills_issued": outcome["issued"], "cycle_id": str(cycle_id), **outcome}

@router.get("/cycles/{cycle_id}/payment-check", dependencies=[Depends(manager_above)])
def cycle_payment_check(cycle_id: UUID, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """For every bill of the cycle that still owes something, why: no advance recorded, an advance that falls short,
    payments set off against other bills, or money recorded but not set off (which "Apply advances" settles)."""
    from app.modules.billing.services.payment_check import payment_check
    cycle = BillingService(db).get_cycle(cycle_id)
    assert_society_access(user, cycle.society_id)
    return payment_check(db, cycle_id)

@router.get("/cycles/{cycle_id}/bills", dependencies=[Depends(manager_above)])
def cycle_bills(cycle_id: UUID, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    cycle = BillingService(db).get_cycle(cycle_id)
    assert_society_access(user, cycle.society_id)
    bills = BillingService(db).list_cycle_bills(cycle_id)
    # Every bill's flat and wing in one go (the list sorts and labels by them), not a query per bill
    flats = db.query(Flat).options(joinedload(Flat.wing)).filter(Flat.id.in_([b.flat_id for b in bills])).all()  # noqa: F841
    # (held in `flats` so the session keeps them while the list is built)
    bills.sort(key=lambda b: (
        b.flat.wing.name if b.flat and b.flat.wing else "",
        b.flat.flat_number if b.flat else "",
    ))
    due = BillingService(db).total_due_by_bill(bills)
    return [{**_bill_out(b), "total_due": str(due[b.id])} for b in bills]


@router.get("/cycles/{cycle_id}/bills.pdf", dependencies=[Depends(manager_above)])
def cycle_bills_pdf(cycle_id: UUID, wing_id: Optional[UUID] = None, status: Optional[str] = None,
                    with_receipts: bool = True, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """All the cycle's bills in one PDF to print or share, flat by flat. Optional: only one wing, or only bills
    with one status (cancelled bills are left out otherwise). `with_receipts=false` leaves out the receipts towards
    each flat's previous bill."""
    svc = BillingService(db)
    cycle = svc.get_cycle(cycle_id)
    assert_society_access(user, cycle.society_id)
    pdf_bytes, count = svc.generate_cycle_bills_pdf(cycle_id, wing_id, status, with_receipts)
    safe = "".join(c if c.isalnum() or c in "-_" else "-" for c in cycle.name).strip("-") or "cycle"
    return Response(
        content=pdf_bytes, media_type="application/pdf",
        headers={"Content-Disposition": f"inline; filename=Bills-{safe}.pdf", "X-Bill-Count": str(count)},
    )


@router.get("/cycles/{cycle_id}/bills.zip", dependencies=[Depends(manager_above)])
def cycle_bills_zip(cycle_id: UUID, wing_id: Optional[UUID] = None, status: Optional[str] = None,
                    with_receipts: bool = True, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Every bill of the cycle as its own PDF in one ZIP, each named Wing_Flat_Cycle.pdf. Same options as
    bills.pdf: one wing, one status, with or without the previous bill's receipts."""
    svc = BillingService(db)
    cycle = svc.get_cycle(cycle_id)
    assert_society_access(user, cycle.society_id)
    zip_bytes, count = svc.generate_cycle_bills_zip(cycle_id, wing_id, status, with_receipts)
    safe = "".join(c if c.isalnum() or c in "-_" else "-" for c in cycle.name).strip("-") or "cycle"
    return Response(
        content=zip_bytes, media_type="application/zip",
        headers={"Content-Disposition": f"attachment; filename=Bills-{safe}.zip", "X-Bill-Count": str(count)},
    )


@router.get("/cycles/{cycle_id}/bills.xlsx", dependencies=[Depends(manager_above)])
def cycle_bills_xlsx(cycle_id: UUID, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """The cycle's bills as an Excel sheet: cycle, flat, resident, total, paid and outstanding, flat by flat with
    a totals row. Cancelled bills are left out."""
    svc = BillingService(db)
    cycle = svc.get_cycle(cycle_id)
    assert_society_access(user, cycle.society_id)
    bills = [b for b in svc.list_cycle_bills(cycle_id) if b.bill_status != BillStatus.CANCELLED]
    flats = db.query(Flat).options(joinedload(Flat.wing)).filter(Flat.id.in_([b.flat_id for b in bills])).all()  # noqa: F841
    bills.sort(key=lambda b: (b.flat.wing.name if b.flat and b.flat.wing else "",
                              b.flat.flat_number if b.flat else ""))
    safe = "".join(c if c.isascii() and (c.isalnum() or c in "-_") else "-" for c in cycle.name).strip("-") or "cycle"
    return Response(
        content=render_cycle_bills_xlsx(cycle.name, bills),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename=Bills-{safe}.xlsx", "X-Bill-Count": str(len(bills))},
    )


# ── Bills ─────────────────────────────────────────────────────────────────────
def _is_overdue(b, today: date) -> bool:
    return (b.outstanding > 0 and b.due_date < today
            and b.bill_status not in (BillStatus.CANCELLED, BillStatus.PAID, BillStatus.GENERATED))

def _bill_out(b) -> dict:
    flat = b.flat
    return {
        "id": str(b.id),
        "cycle_id": str(b.cycle_id),
        "cycle_name": b.cycle.name if b.cycle else None,
        "flat_id": str(b.flat_id),
        "flat_number": flat.flat_number if flat else None,
        "wing_id": str(flat.wing_id) if flat else None,
        "wing_name": flat.wing.name if flat and flat.wing else None,
        "resident_name": b.resident.full_name if b.resident else None,
        "invoice_number": b.invoice_number,
        "bill_status": b.bill_status.value,
        "is_overdue": _is_overdue(b, date.today()),
        "bill_date": b.bill_date.isoformat(),
        "due_date": b.due_date.isoformat(),
        "subtotal": str(b.subtotal),
        "tax_amount": str(b.tax_amount),
        "penalty_amount": str(b.penalty_amount),
        "discount_amount": str(b.discount_amount),
        "total_amount": str(b.total_amount),
        "paid_amount": str(b.paid_amount),
        "outstanding": str(b.outstanding),
        "cancellation_reason": b.cancellation_reason,
        "previous_dues": str(b.previous_dues or 0),
        "round_off": str(b.round_off or 0),
    }

def _bill_detail_out(b, db: Session) -> dict:
    out = _bill_out(b)
    out["line_items"] = [{
        "charge_type": li.charge_type.value,
        "description": li.description,
        "amount": str(li.amount),
        "tax_percent": str(li.tax_percent),
        "tax_amount": str(li.tax_amount),
        "total": str(li.total),
    } for li in b.line_items]
    # Payments land in two tables depending on how they were recorded:
    # PaymentReceipt (POST /payments) and OnlinePaymentSubmission (the
    # Record Payment form), set off against this bill through
    # PaymentAllocation — only the part set off here is listed.
    payments = [{
        "receipt_number": r.receipt_number,
        "payment_date": r.payment_date.isoformat(),
        "amount": str(r.amount),
        "payment_mode": r.payment_mode.value,
        "transaction_ref": r.transaction_ref,
    } for r in b.receipts if not r.is_reversed]
    payments += [{
        "receipt_number": a.payment.receipt_number,
        "payment_date": a.payment.payment_date.isoformat(),
        "amount": str(a.amount),
        "payment_mode": a.payment.payment_mode.value,
        "transaction_ref": a.payment.transaction_ref,
    } for a in b.allocations if a.is_live and payment_counts(a.payment)]
    out["payments"] = sorted(payments, key=lambda p: p["payment_date"])
    # Settled (wholly or partly) from an advance paid to the developer: no receipt, shown as its own settlement method
    from app.modules.developer_advance.services.adjustment import AdjustmentEngine
    out["developer_advance"] = AdjustmentEngine(db).bill_settlement(b)
    out["total_due"] = str(BillingService(db).total_due_by_bill([b])[b.id])
    # The bill as its printed table gives it (heads largest first, totals), for the bill screen
    ctx = BillingService(db)._bill_print_context(b, with_receipts=False)
    out["summary"] = bill_summary(b, ctx["element_codes"], ctx["accumulated_interest"], ctx["advance"])
    advance = ctx["advance"]
    out["advance"] = None if advance is None or not advance.rows else {
        "projected": advance.projected,
        "receipts": [{
            "reference": r.reference,
            "paid_on": r.paid_on.isoformat() if r.paid_on else None,
            "received": str(r.received) if r.received is not None else None,
            "adjusted": str(r.adjusted),
            "balance": str(r.balance) if r.balance is not None else None,
            "bills": [{"invoice_number": b.invoice_number, "month": b.month, "amount": str(b.amount),
                       "this_bill": b.this_bill} for b in r.bills],
        } for r in advance.rows],
    }
    return out

def _ensure_can_view_flat(db: Session, user: User, flat_id) -> None:
    """Managers and above see every flat in their own society; anyone else
    (residents, staff) only the flats they're an active resident of.
    404 rather than 403 so bill/flat IDs can't be probed."""
    flat = db.get(Flat, flat_id)
    if flat is None or flat.wing is None:
        raise HTTPException(404, "Bill not found")
    assert_society_access(user, flat.wing.society_id)
    if _user_has_permission(user, "manager_above"):
        return
    if flat_id not in BillingService(db).resident_flat_ids(user):
        raise HTTPException(404, "Bill not found")

def _get_viewable_bill(db: Session, user: User, bill_id: UUID):
    bill = BillingService(db).get_bill(bill_id)
    _ensure_can_view_flat(db, user, bill.flat_id)
    if (not _user_has_permission(user, "manager_above")
            and bill.bill_status not in RESIDENT_VISIBLE_BILL_STATUSES):
        raise HTTPException(404, "Bill not found")
    return bill

@router.get("/bills/me", dependencies=[Depends(any_member)])
def my_bills(flat_id: Optional[UUID] = None, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """My bills for every flat I live in, or for one of them with `flat_id`."""
    svc = BillingService(db)
    if flat_id is not None and flat_id not in svc.resident_flat_ids(user):
        raise HTTPException(404, "Flat not found")
    bills = svc.get_my_bills(user)
    if flat_id is not None:
        bills = [b for b in bills if b.flat_id == flat_id]
    today = date.today()
    open_bills = [b for b in bills if b.outstanding > 0]
    return {
        "total_outstanding": str(sum((b.outstanding for b in open_bills), Decimal(0))),
        "open_count": len(open_bills),
        "overdue_count": sum(1 for b in open_bills if _is_overdue(b, today)),
        "bills": [_bill_out(b) for b in bills],
    }

LEDGER_RECENT_LINES = 15


@router.get("/bills/me/ledger", dependencies=[Depends(any_member)])
def my_ledger(flat_id: Optional[UUID] = None, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """My account with the society, for every flat I live in (or one of them with `flat_id`): what I owe, any advance I
    have paid ahead, the balance (Dr: I owe the society, Cr: I am in credit) and the latest ledger lines. Read-only,
    from the books the office keeps; it shows nothing of any other flat, and none of the office's reconciliation."""
    from app.modules.accounts.services.member_ar import MemberARService, _money
    svc = BillingService(db)
    mine = svc.resident_flat_ids(user)
    if flat_id is not None and flat_id not in mine:
        raise HTTPException(404, "Flat not found")
    wanted = [flat_id] if flat_id is not None else sorted(mine, key=str)
    ar = MemberARService(db)
    flats = []
    for fid in wanted:
        flat = db.query(Flat).filter(Flat.id == fid, Flat.is_active == True).first()  # noqa: E712
        if flat is None or flat.wing.society_id != user.society_id:
            continue
        try:
            st = ar.statement(user.society_id, fid)
        except ValueError:                     # no bill or payment has touched this flat's account yet
            dues = advance = Decimal("0.00")
            lines = []
        else:
            dues, advance = _money(st["closing_ar"]), _money(st["advance_balance"])
            lines = [{"date": l["date"], "narration": l["narration"], "debit": l["debit"], "credit": l["credit"],
                      "balance": l["balance"], "balance_dr_cr": l["balance_dr_cr"]}
                     for l in st["lines"][-LEDGER_RECENT_LINES:]][::-1]       # latest first; no voucher or source ids
        balance = _money(dues - advance)
        flats.append({
            "flat_id": str(fid),
            "flat_label": f"{flat.wing.name}-{flat.flat_number}" if flat.wing else flat.flat_number,
            "dues": str(dues), "advance": str(advance),
            "balance": str(abs(balance)), "balance_dr_cr": "Dr" if balance >= 0 else "Cr",
            "lines": lines,
        })
    return {"as_of": date.today().isoformat(), "flats": flats}


@router.get("/bills/{bill_id}", dependencies=[Depends(any_member)])
def get_bill(bill_id: UUID, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return _bill_detail_out(_get_viewable_bill(db, user, bill_id), db)

@router.get("/bills/{bill_id}/pdf", dependencies=[Depends(any_member)])
def get_bill_pdf(bill_id: UUID, with_receipts: bool = True, db: Session = Depends(get_db),
                 user: User = Depends(get_current_user)):
    bill = _get_viewable_bill(db, user, bill_id)
    pdf_bytes = BillingService(db).generate_bill_pdf(bill.id, with_receipts)
    name = BillingService.bill_file_name(bill, bill.cycle)
    return Response(
        content=pdf_bytes, media_type="application/pdf",
        # filename* carries a cycle named in Hindi or Marathi; a header itself can only hold ASCII
        headers={"Content-Disposition":
                 f"inline; filename={bill.invoice_number}.pdf; filename*=UTF-8''{quote(name)}"},
    )

@router.post("/bills/{bill_id}/issue", dependencies=[Depends(manager_above)])
def issue_bill(bill_id: UUID, request: Request, db: Session = Depends(get_db),
               user: User = Depends(get_current_user)):
    return _bill_detail_out(BillingService(db).issue_bill(bill_id, user, request), db)

@router.post("/bills/{bill_id}/cancel", dependencies=[Depends(manager_above)])
def cancel_bill(bill_id: UUID, data: CancelBillRequest, db: Session = Depends(get_db),
                user: User = Depends(get_current_user)):
    return _bill_detail_out(BillingService(db).cancel_bill(bill_id, data.reason, user), db)

@router.get("/bills/flat/{flat_id}", dependencies=[Depends(any_member)])
def flat_bills(flat_id: UUID, outstanding_only: bool = False, skip: int = 0, limit: int = 50,
                db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    _ensure_can_view_flat(db, user, flat_id)
    bills = BillingService(db).get_flat_bills(flat_id, skip, limit)
    if not _user_has_permission(user, "manager_above"):
        bills = [b for b in bills if b.bill_status in RESIDENT_VISIBLE_BILL_STATUSES]
    if outstanding_only:
        bills = [b for b in bills if b.outstanding > 0 and b.bill_status != BillStatus.CANCELLED]
    return [_bill_out(b) for b in bills]

@router.get("/bills/overdue/{society_id}", dependencies=[Depends(manager_above)])
def overdue_bills(society_id: UUID, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    assert_society_access(user, society_id)
    return [_bill_out(b) for b in BillingService(db).get_overdue_bills(society_id)]

@router.get("/bills/outstanding/{society_id}", dependencies=[Depends(manager_above)])
def outstanding_bills(society_id: UUID, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    assert_society_access(user, society_id)
    return [_bill_out(b) for b in BillingService(db).get_outstanding_bills(society_id)]


# ── Payments & Receipts ───────────────────────────────────────────────────────
@router.post("/payments", status_code=201, dependencies=[Depends(manager_above)])
def record_payment(data: PaymentCreate, request: Request, db: Session = Depends(get_db),
                   user: User = Depends(get_current_user)):
    return BillingService(db).record_payment(data.model_dump(), user, request)

@router.get("/receipts/flat/{flat_id}", dependencies=[Depends(any_member)])
def flat_receipts(flat_id: UUID, skip: int = 0, limit: int = 50, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    _ensure_can_view_flat(db, user, flat_id)
    return BillingService(db).get_flat_receipts(flat_id, skip, limit)

@router.get("/receipts/{receipt_number}/pdf", dependencies=[Depends(any_member)])
def get_receipt_pdf(receipt_number: str, db: Session = Depends(get_db),
                    user: User = Depends(get_current_user)):
    """The receipt for one payment — on billing or on account — as its own
    document (receipts are never printed on the maintenance bill). Members
    get the receipts of their own flats."""
    svc = BillingService(db)
    try:
        payment = svc.get_payment_by_receipt_number(receipt_number, user.society_id)
    except HTTPException:
        # the one receipt series also numbers the shifting charges, which are kept outside billing
        from app.modules.shifting.routes.shifting import receipt_response
        from app.modules.shifting.services.payments import ShiftingPaymentService
        return receipt_response(db, ShiftingPaymentService(db).by_receipt_number(receipt_number, user))
    try:
        _ensure_can_view_flat(db, user, payment.flat_id)
    except HTTPException:
        raise HTTPException(404, "Receipt not found")
    return Response(
        content=svc.generate_receipt_pdf(payment), media_type="application/pdf",
        headers={"Content-Disposition": f"inline; filename=Receipt-{receipt_number}.pdf"},
    )


# ── Dues ──────────────────────────────────────────────────────────────────────
@router.get("/dues/flat/{flat_id}/{society_id}", dependencies=[Depends(any_member)])
def flat_dues(flat_id: UUID, society_id: UUID, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    assert_society_access(user, society_id)
    flat = db.get(Flat, flat_id)
    if flat is None or flat.wing is None or flat.wing.society_id != society_id:
        raise HTTPException(404, "Flat not found")
    _ensure_can_view_flat(db, user, flat_id)
    return BillingService(db).get_flat_due(flat_id, society_id)

@router.get("/dues/outstanding/{society_id}", dependencies=[Depends(manager_above)])
def all_outstanding_dues(society_id: UUID, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    assert_society_access(user, society_id)
    return BillingService(db).get_all_outstanding_dues(society_id)


# ── Penalty Rules ─────────────────────────────────────────────────────────────
@router.post("/penalty-rules", status_code=201, dependencies=[Depends(manager_above)])
def create_penalty_rule(data: PenaltyRuleCreate, db: Session = Depends(get_db),
                         user: User = Depends(get_current_user)):
    return BillingService(db).create_penalty_rule(data.model_dump(), user)

@router.get("/penalty-rules/{society_id}", dependencies=[Depends(manager_above)])
def list_penalty_rules(society_id: UUID, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    assert_society_access(user, society_id)
    return BillingService(db).list_penalty_rules(society_id)


# ── Payment Receipts (on-bill or on-account, single form) ────────────────────
# FMC Manager records a resident's payment against an existing bill
# (applied immediately, same accounting as /payments above) or on account
# (no bill yet). Either way a receipt is issued immediately; bank
# reconciliation for non-cash modes happens later via the status endpoint
# below — see OnlinePaymentSubmission's docstring.

MAX_SCREENSHOT_BYTES = 8 * 1024 * 1024

@router.post("/online-payments", status_code=201, dependencies=[Depends(manager_above)])
def submit_online_payment(
    flat_id: UUID = Form(...),
    amount: Decimal = Form(..., gt=0, **MONEY),
    payment_date: date = Form(...),
    payment_mode: PaymentMode = Form(...),
    bill_id: Optional[UUID] = Form(None),
    purpose: ChargeType = Form(ChargeType.MAINTENANCE),
    transaction_ref: Optional[str] = Form(None, max_length=MAX_REFERENCE),
    bank_name: Optional[str] = Form(None, max_length=MAX_REFERENCE),
    notes: Optional[str] = Form(None, max_length=MAX_NARRATION),
    deposit_account_id: Optional[UUID] = Form(None),
    screenshot: Optional[UploadFile] = File(None),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    screenshot_bytes = None
    content_type = None
    if screenshot is not None and screenshot.filename:
        content_type = screenshot.content_type or "application/octet-stream"
        screenshot_bytes = screenshot.file.read()
        if len(screenshot_bytes) > MAX_SCREENSHOT_BYTES:
            raise HTTPException(422, f"Screenshot exceeds the {MAX_SCREENSHOT_BYTES // (1024*1024)}MB limit")
    submission = BillingService(db).create_online_payment_submission(
        flat_id=flat_id, amount=amount, payment_date=payment_date,
        payment_mode=payment_mode, bill_id=bill_id, purpose=purpose,
        transaction_ref=transaction_ref, bank_name=bank_name, notes=notes,
        screenshot_bytes=screenshot_bytes, screenshot_mime_type=content_type,
        screenshot_file_name=screenshot.filename if screenshot else None, user=user,
        deposit_account_id=deposit_account_id,
    )
    return _online_payment_out(submission)

@router.post("/advance-import", dependencies=[Depends(manager_above)])
def import_advance_maintenance(data: AdvanceImportRequest, db: Session = Depends(get_db),
                               user: User = Depends(get_current_user)):
    """Record maintenance members paid in advance, many flats at once: each row is a payment on account, kept as the
    flat's advance (ledger: Advance Maintenance from Members) and set off against its bills as they are raised.
    `dry_run` checks every row and writes nothing."""
    return import_advances(db, data.society_id, data.rows, data.dry_run, user)


@router.get("/online-payments/society/{society_id}", dependencies=[Depends(manager_above)])
def list_online_payments(
    society_id: UUID,
    status: Optional[ReconciliationStatus] = None,
    wing_id: Optional[UUID] = None,
    flat_id: Optional[UUID] = None,
    skip: int = 0, limit: int = 50,
    db: Session = Depends(get_db), user: User = Depends(get_current_user),
):
    assert_society_access(user, society_id)
    rows = BillingService(db).list_online_payment_submissions(
        society_id, status=status, wing_id=wing_id, flat_id=flat_id, skip=skip, limit=limit)
    return [_online_payment_out(r) for r in rows]

@router.get("/online-payments/society/{society_id}/export", dependencies=[Depends(manager_above)])
def export_online_payments(
    society_id: UUID,
    status: Optional[ReconciliationStatus] = None,
    wing_id: Optional[UUID] = None,
    flat_id: Optional[UUID] = None,
    db: Session = Depends(get_db), user: User = Depends(get_current_user),
):
    assert_society_access(user, society_id)
    csv_text = BillingService(db).export_online_payments_csv(
        society_id, status=status, wing_id=wing_id, flat_id=flat_id)
    return StreamingResponse(
        BytesIO(csv_text.encode("utf-8")), media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=online_payments.csv"},
    )

@router.get("/online-payments/society/{society_id}/unapplied", dependencies=[Depends(manager_above)])
def unapplied_payments(society_id: UUID, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Money members have paid that isn't set off against a bill yet: an
    advance, or (for payments recorded before set-off) one that could
    settle a bill that is still open."""
    from app.core.tenant_scope import assert_society_access
    assert_society_access(user, society_id)
    alloc = PaymentAllocator(db)
    rows = alloc.society_unapplied(society_id)
    settleable = {f: amt for f, amt in rows.items() if alloc.open_bills(f)}
    return {
        "flats": len(rows), "amount": str(sum(rows.values(), Decimal("0.00"))),
        "flats_with_open_bills": len(settleable),
        "amount_against_open_bills": str(sum(settleable.values(), Decimal("0.00"))),
    }


@router.post("/online-payments/society/{society_id}/apply", dependencies=[Depends(manager_above)])
def apply_unapplied_payments(society_id: UUID, db: Session = Depends(get_db),
                             user: User = Depends(get_current_user)):
    """Set every flat's unapplied payments off against its open bills,
    oldest first."""
    from app.core.tenant_scope import assert_society_access
    assert_society_access(user, society_id)
    result = PaymentAllocator(db).apply_society(society_id, user)
    db.commit()
    return result


@router.post("/online-payments/society/{society_id}/convert-voucher-advances", dependencies=[Depends(manager_above)])
def convert_voucher_advances_route(society_id: UUID, dry_run: bool = False, db: Session = Depends(get_db),
                                   user: User = Depends(get_current_user)):
    """Advances entered in Accounts as Receipt vouchers become Billing payments, set off against the flats' bills."""
    from app.core.tenant_scope import assert_society_access
    from app.modules.billing.services.voucher_advances import convert_voucher_advances
    assert_society_access(user, society_id)
    result = convert_voucher_advances(db, society_id, user, dry_run=dry_run)
    db.commit()
    return result


@router.get("/online-payments/{submission_id}", dependencies=[Depends(manager_above)])
def get_online_payment(submission_id: UUID, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    assert_society_access(user, BillingService(db).get_online_payment_submission(submission_id).society_id)
    return _online_payment_out(BillingService(db).get_online_payment_submission(submission_id))

@router.get("/online-payments/{submission_id}/screenshot", dependencies=[Depends(manager_above)])
def get_online_payment_screenshot(submission_id: UUID, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    s = BillingService(db).get_online_payment_submission(submission_id, user)
    if not s.screenshot_data:
        raise HTTPException(404, "This payment has no screenshot attached")
    return Response(content=s.screenshot_data, media_type=s.screenshot_mime_type)

@router.get("/online-payments/{submission_id}/receipt", dependencies=[Depends(manager_above)])
def get_online_payment_receipt(submission_id: UUID, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    assert_society_access(user, BillingService(db).get_online_payment_submission(submission_id).society_id)
    pdf_bytes = BillingService(db).generate_online_payment_receipt_pdf(submission_id)
    return Response(
        content=pdf_bytes, media_type="application/pdf",
        headers={"Content-Disposition": "inline; filename=receipt.pdf"},
    )

@router.patch("/online-payments/{submission_id}/status", dependencies=[Depends(manager_above)])
def update_online_payment_status(
    submission_id: UUID, data: OnlinePaymentStatusUpdate,
    db: Session = Depends(get_db), user: User = Depends(get_current_user),
):
    submission = BillingService(db).update_online_payment_status(
        submission_id, data.status, data.review_notes, user)
    return _online_payment_out(submission)


@router.put("/online-payments/{submission_id}", dependencies=[Depends(require_admin)])
def edit_online_payment(
    submission_id: UUID, data: PaymentEdit, request: Request,
    db: Session = Depends(get_db), user: User = Depends(get_current_user),
):
    """Correct an advance that is not yet set off against any bill (society admin only). Its accounting entry is
    cancelled and posted again; see BillingService.edit_online_payment."""
    changes = data.model_dump(exclude={"reason"})
    for key in ("transaction_ref", "bank_name", "notes"):
        changes[key] = (changes[key] or "").strip() or None
    submission = BillingService(db).edit_online_payment(submission_id, changes, data.reason.strip(), user, request)
    return _online_payment_out(submission)


@router.patch("/online-payments/{submission_id}/date", dependencies=[Depends(require_admin_committee)])
def change_online_payment_date(
    submission_id: UUID, data: PaymentDateChange, request: Request,
    db: Session = Depends(get_db), user: User = Depends(get_current_user),
):
    """Correct the date a payment was received on (committee or admin). What it settled is released and set off again
    and its receipt voucher is cancelled and posted on the new date; see BillingService.change_online_payment_date."""
    submission = BillingService(db).change_online_payment_date(
        submission_id, data.payment_date, data.reason.strip(), user, request)
    return _online_payment_out(submission)


# ── Bank Reconciliation ───────────────────────────────────────────────────────
#
# Imports a bank statement (as CSV) and suggests matches against PENDING
# online payment submissions by amount + nearby date. Confirming a match
# is the only thing that flips a submission to RECONCILED via this path —
# see BillingService's Bank Reconciliation section for the full rationale.

def _bank_entry_out(e) -> dict:
    return {
        "id": str(e.id),
        "society_id": str(e.society_id),
        "txn_date": e.txn_date.isoformat(),
        "description": e.description,
        "reference": e.reference,
        "amount": str(e.amount),
        "direction": e.direction,
        "bank_account_id": str(e.bank_account_id) if e.bank_account_id else None,
        "matched_entry_id": str(e.matched_entry_id) if e.matched_entry_id else None,
        "match_status": e.match_status.value,
        "matched_submission_id": str(e.matched_submission_id) if e.matched_submission_id else None,
        "matched_submission_receipt_number": e.matched_submission.receipt_number if e.matched_submission else None,
        "matched_at": e.matched_at.isoformat() if e.matched_at else None,
        "ignore_reason": e.ignore_reason,
        "created_at": e.created_at.isoformat() if e.created_at else None,
    }

@router.post("/bank-reconciliation/society/{society_id}/import", status_code=201,
             dependencies=[Depends(manager_above)])
async def import_bank_statement(
    society_id: UUID, statement: UploadFile = File(...),
    include_debits: bool = Query(False, description="Keep the statement's debits too (to reconcile payments)"),
    bank_account_id: Optional[UUID] = Query(None, description="The bank ledger the statement belongs to"),
    detail: bool = Query(False, description="Answer with {entries, summary} instead of just the entries"),
    db: Session = Depends(get_db), user: User = Depends(get_current_user),
):
    """Import a bank statement: the generic CSV (Date, Description, Amount or Debit/Credit, optional Reference), or the
    bank's own "Account Statement" PDF. A PDF is read, then proved against its own running balances and printed
    totals before anything is stored; one that does not add up is refused whole."""
    data = await statement.read(MAX_STATEMENT_BYTES + 1)
    if len(data) > MAX_STATEMENT_BYTES:
        raise HTTPException(413, "The statement file is too large")
    service = BillingService(db)
    if data[:5] == b"%PDF-":
        from starlette.concurrency import run_in_threadpool
        from app.modules.billing.services.bank_statement_pdf import StatementError, parse_statement_pdf
        assert_society_access(user, society_id)
        try:
            parsed = await run_in_threadpool(parse_statement_pdf, data)
        except StatementError as e:
            raise HTTPException(422, str(e))
        entries, summary = service.import_bank_statement_pdf(
            society_id, parsed, user, include_debits=include_debits, bank_account_id=bank_account_id)
    else:
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            raise HTTPException(422, "This file is neither a PDF statement nor a CSV in UTF-8")
        entries = service.import_bank_statement_csv(
            society_id, text, user, include_debits=include_debits, bank_account_id=bank_account_id)
        summary = {"file_type": "csv", "imported": len(entries),
                   "skipped_duplicates": getattr(service, "skipped_duplicates", 0)}
    out = [_bank_entry_out(e) for e in entries]
    return {"entries": out, "summary": summary} if detail else out

@router.get("/bank-reconciliation/society/{society_id}", dependencies=[Depends(manager_above)])
def list_bank_statement_entries(
    society_id: UUID,
    match_status: Optional[str] = None,
    skip: int = 0, limit: int = 100,
    db: Session = Depends(get_db), user: User = Depends(get_current_user),
):
    assert_society_access(user, society_id)
    from app.modules.billing.models.billing import BankStatementMatchStatus
    status_enum = BankStatementMatchStatus(match_status) if match_status else None
    rows = BillingService(db).list_bank_statement_entries(
        society_id, match_status=status_enum, skip=skip, limit=limit)
    return [_bank_entry_out(e) for e in rows]

@router.get("/bank-reconciliation/{entry_id}/candidates", dependencies=[Depends(manager_above)])
def get_bank_match_candidates(entry_id: UUID, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    entry = BillingService(db).get_bank_statement_entry(entry_id)
    assert_society_access(user, entry.society_id)
    candidates = BillingService(db).suggest_matches(entry_id, user)
    return [_online_payment_out(c) for c in candidates]

@router.post("/bank-reconciliation/{entry_id}/confirm", dependencies=[Depends(manager_above)])
def confirm_bank_match(
    entry_id: UUID, data: BankMatchConfirm,
    db: Session = Depends(get_db), user: User = Depends(get_current_user),
):
    entry = BillingService(db).confirm_bank_match(entry_id, data.submission_id, user)
    return _bank_entry_out(entry)

@router.post("/bank-reconciliation/{entry_id}/ignore", dependencies=[Depends(manager_above)])
def ignore_bank_entry(
    entry_id: UUID, data: BankEntryIgnore,
    db: Session = Depends(get_db), user: User = Depends(get_current_user),
):
    entry = BillingService(db).ignore_bank_entry(entry_id, data.reason, user)
    return _bank_entry_out(entry)


# ── Members' dues & defaulters ────────────────────────────────────────────────
#
# Each flat's maintenance dues aged from the bills' due dates, and the list
# of defaulters (dues outstanding longer than the limit — 3 months by
# default) the committee reviews, puts up for the general body and sends
# reminders from.

class DuesReminderRequest(OrmBase):
    flat_ids: Optional[List[UUID]] = None   # None: every defaulter
    min_months: int = Field(default=3, ge=1, le=24)
    wing: Optional[str] = Field(default=None, max_length=100)   # with no flat_ids: only this wing's defaulters


def _defaulters_payload(db: Session, society_id: UUID, min_months: int, include_all: bool,
                        wing: Optional[str] = None) -> dict:
    from app.modules.billing.services.bill_pdf import flat_label
    from app.modules.billing.services.defaulters import (
        AGE_BUCKETS, MemberDues, bill_label, member_contact, months_before,
    )

    as_of = society_today(db, society_id)
    cutoff = months_before(as_of, min_months)
    dues = MemberDues(db).flats(society_id, as_of)
    # every wing with dues, so the picker keeps them all while one is chosen
    wings = sorted({fd.flat.wing.name for fd in dues if fd.flat.wing}, key=_natural)
    if wing:
        dues = [fd for fd in dues if fd.flat.wing and fd.flat.wing.name == wing]
    settings = BillingService(db).get_maintenance_settings(society_id)
    flats, totals = [], {k: Decimal(0) for k, _, _ in AGE_BUCKETS}
    total_outstanding = in_default = defaulters_amount = Decimal(0)
    defaulters = 0
    for fd in dues:
        buckets = fd.by_bucket()
        beyond = fd.overdue_beyond(cutoff)
        total_outstanding += fd.total
        for k, v in buckets.items():
            totals[k] += v
        if beyond > 0:
            defaulters += 1
            defaulters_amount += fd.total
            in_default += beyond
        if not include_all and beyond <= 0:
            continue
        name, phone = member_contact(fd.flat)
        oldest = fd.oldest
        flats.append({
            "flat_id": str(fd.flat.id), "flat_label": flat_label(fd.flat),
            "wing": fd.flat.wing.name if fd.flat.wing else None, "flat_number": fd.flat.flat_number,
            "member_name": name, "phone": phone,
            "total": str(money(fd.total)), "in_default": str(money(beyond)), "is_defaulter": beyond > 0,
            "buckets": {k: str(money(v)) for k, v in buckets.items()},
            "oldest_due_date": oldest.bill.due_date.isoformat(), "days_overdue": oldest.days_overdue,
            "unpaid_bills": len(fd.bills), "on_account": str(money(fd.on_account)),
            "last_payment_date": fd.last_payment_date.isoformat() if fd.last_payment_date else None,
            "last_payment_amount": str(money(fd.last_payment_amount)) if fd.last_payment_amount is not None else None,
            "last_reminded_at": fd.last_reminded_at.isoformat() if fd.last_reminded_at else None,
            "bills": [{
                "bill_id": str(b.bill.id), "invoice_number": b.bill.invoice_number, "period": bill_label(b.bill),
                "bill_date": b.bill.bill_date.isoformat(), "due_date": b.bill.due_date.isoformat(),
                "outstanding": str(money(b.outstanding)), "days_overdue": b.days_overdue, "bucket": b.bucket,
            } for b in fd.bills],
        })
    flats.sort(key=lambda r: ((r["wing"] or ""), _natural(r["flat_number"])))
    return {
        "summary": {
            "as_of": as_of.isoformat(), "min_months": min_months, "include_all": include_all,
            "wing": wing, "wings": wings,
            "default_cutoff": cutoff.isoformat(),
            "flats_with_dues": len(dues), "total_outstanding": str(money(total_outstanding)),
            "defaulters": defaulters, "defaulters_outstanding": str(money(defaulters_amount)),
            "in_default": str(money(in_default)),
            "buckets": [{"key": k, "label": label, "amount": str(money(totals[k]))} for k, label, _ in AGE_BUCKETS],
            "interest_rate_pct": str(settings.interest_rate_pct) if settings and settings.interest_rate_pct else None,
        },
        "flats": flats,
    }


def _natural(s: str):
    return [int(p) if p.isdigit() else p.lower() for p in re.split(r"(\d+)", s or "")]


@router.get("/advance-report/{society_id}", dependencies=[Depends(manager_above)])
def advance_report_route(society_id: UUID, wing: Optional[str] = Query(None, max_length=100),
                         db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Per flat: the advance received and, month by month, what was billed and adjusted against it."""
    from app.modules.billing.services.advance_report import advance_report
    assert_society_access(user, society_id)
    return advance_report(db, society_id, wing or None)


@router.get("/defaulters/{society_id}", dependencies=[Depends(manager_above)])
def defaulters_list(society_id: UUID, min_months: int = Query(3, ge=1, le=24), include_all: bool = False,
                    wing: Optional[str] = Query(None, max_length=100),
                    format: str = Query("json", pattern="^(json|pdf)$"),
                    db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Defaulters — flats with dues outstanding more than `min_months`
    after the due date — or, with include_all, every flat with dues; `wing`
    keeps one wing's flats (the summary follows). JSON,
    or ?format=pdf for the printed list."""
    from app.core.tenant_scope import assert_society_access
    assert_society_access(user, society_id)
    data = _defaulters_payload(db, society_id, min_months, include_all, wing or None)
    if format == "pdf":
        from app.models.society import Society
        from app.modules.billing.services.defaulters_pdf import render_defaulters_pdf
        society = db.query(Society).filter(Society.id == society_id).first()
        return Response(content=render_defaulters_pdf(data, society), media_type="application/pdf",
                        headers={"Content-Disposition": f"inline; filename=Defaulters-{data['summary']['as_of']}.pdf"})
    return data


@router.post("/defaulters/{society_id}/remind", dependencies=[Depends(manager_above)])
def remind_defaulters(society_id: UUID, data: DuesReminderRequest, db: Session = Depends(get_db),
                      user: User = Depends(get_current_user)):
    """Remind the chosen flats — or every defaulter — of their dues, by app
    notification to the members who have a login."""
    from app.core.tenant_scope import assert_society_access
    from app.modules.billing.services.defaulters import MemberDues
    assert_society_access(user, society_id)
    return MemberDues(db).remind(society_id, data.flat_ids, data.min_months, user, wing=data.wing or None)


# ── Ledgers a charge can be credited to ──────────────────────────────────────

@router.get("/credit-ledgers/{society_id}", dependencies=[Depends(manager_above)])
def list_credit_ledgers(society_id: UUID, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """The fund and income ledgers to choose from for a levy, an additional charge or a maintenance element."""
    assert_society_access(user, society_id)
    out = selectable_ledgers(db, society_id)
    db.commit()                                   # the standard chart, the first time it is opened
    return out


# ── Fines and additional charges on a flat ────────────────────────────────────

class FlatChargeCreate(OrmBase):
    society_id: UUID
    flat_id: UUID
    kind: FlatChargeKind = FlatChargeKind.FINE
    title: str = Field(max_length=150)
    reason: Optional[str] = None
    amount: Decimal = Field(gt=0, lt=Decimal(100_000_000), max_digits=12, decimal_places=2)
    gst_applicable: bool = False
    effective_date: date
    recurring: bool = False
    end_date: Optional[date] = None
    credit_ledger_id: Optional[UUID] = None      # required for an additional charge; ignored on a fine

    _title = field_validator("title", mode="before")(val.line_max(150, required=True))
    _reason = field_validator("reason", mode="before")(val.note_max(1000))
    _dates = field_validator("effective_date", "end_date")(val.sane_date)

    @model_validator(mode="after")
    def _period(self):
        if self.end_date and self.end_date < self.effective_date:
            raise ValueError("The end date can't be before the effective date")
        return self


class FlatChargeUpdate(OrmBase):
    """The whole charge as it should now read; its flat and kind can't be changed."""
    title: str = Field(max_length=150)
    reason: Optional[str] = None
    amount: Decimal = Field(gt=0, lt=Decimal(100_000_000), max_digits=12, decimal_places=2)
    gst_applicable: bool = False
    effective_date: date
    recurring: bool = False
    end_date: Optional[date] = None
    credit_ledger_id: Optional[UUID] = None

    _title = field_validator("title", mode="before")(val.line_max(150, required=True))
    _reason = field_validator("reason", mode="before")(val.note_max(1000))
    _dates = field_validator("effective_date", "end_date")(val.sane_date)

    @model_validator(mode="after")
    def _period(self):
        if self.end_date and self.end_date < self.effective_date:
            raise ValueError("The end date can't be before the effective date")
        return self


class FlatChargeCancel(OrmBase):
    reason: str

    _reason = field_validator("reason", mode="before")(val.note_max(1000, required=True))


def _flat_charge_out(c) -> dict:
    return {
        "id": str(c.id), "society_id": str(c.society_id), "flat_id": str(c.flat_id),
        "flat_number": c.flat_number, "wing_name": c.wing_name,
        "kind": c.kind.value, "title": c.title, "reason": c.reason, "amount": str(c.amount),
        "gst_applicable": c.gst_applicable, "effective_date": c.effective_date.isoformat(),
        "recurring": c.recurring, "end_date": c.end_date.isoformat() if c.end_date else None,
        "status": c.status.value, "bill_id": str(c.bill_id) if c.bill_id else None,
        "invoice_number": c.invoice_number, "cancel_reason": c.cancel_reason,
        "charge_type": c.charge_type.value if c.charge_type else None, "source_type": c.source_type,
        "credit_ledger_id": str(c.credit_ledger_id) if c.credit_ledger_id else None,
        "credit_ledger_name": c.credit_ledger.name if c.credit_ledger else None,
        "credit_kind": ledger_kind(c.credit_ledger),
        # nothing says whether it is a fund or income, so no bill can be made with it until a ledger is chosen
        "needs_ledger": needs_choice(c) and still_open_to_choice(c),
        "created_at": c.created_at.isoformat() if c.created_at else None,
    }


# Said, never enforced: a shifting charge billed here bypasses the request, its approval and its receipt.
SHIFTING_WARNING = ("This reads like a shifting charge. Shifting charges are now raised as shifting requests; billing it "
                    "here as well may charge the flat twice.")


@router.post("/flat-charges", status_code=201)
def create_flat_charge(data: FlatChargeCreate, request: Request, db: Session = Depends(get_db),
                       user: User = Depends(manager_above)):
    """A fine or additional charge on one flat; goes on its next bill."""
    assert_society_access(user, data.society_id)
    out = _flat_charge_out(FlatChargeService(db).create(data.model_dump(), user, request))
    if reads_like_shifting(out["title"]):
        out["warning"] = SHIFTING_WARNING
    return out


class FlatChargeBulk(OrmBase):
    """The same fine or additional charge on many flats: the flats named in `flat_ids`, or (`rented`) every let-out flat,
    optionally one wing's. `dry_run` only reports what would be added."""
    society_id: UUID
    flat_ids: Optional[List[UUID]] = None
    rented: bool = False
    wing_id: Optional[UUID] = None
    kind: FlatChargeKind = FlatChargeKind.EXTRA
    title: str = Field(max_length=150)
    reason: Optional[str] = None
    amount: Decimal = Field(gt=0, lt=Decimal(100_000_000), max_digits=12, decimal_places=2)
    gst_applicable: bool = False
    effective_date: date
    recurring: bool = False
    end_date: Optional[date] = None
    dry_run: bool = False
    credit_ledger_id: Optional[UUID] = None      # required for an additional charge; ignored on a fine

    _title = field_validator("title", mode="before")(val.line_max(150, required=True))
    _reason = field_validator("reason", mode="before")(val.note_max(1000))
    _dates = field_validator("effective_date", "end_date")(val.sane_date)

    @model_validator(mode="after")
    def _period(self):
        if self.end_date and self.end_date < self.effective_date:
            raise ValueError("The end date can't be before the effective date")
        return self


@router.post("/flat-charges/bulk")
def create_flat_charges_bulk(data: FlatChargeBulk, request: Request, db: Session = Depends(get_db),
                             user: User = Depends(manager_above)):
    """The same fine or additional charge on many flats at once (named, or all let-out flats). Each goes on its
    flat's next bill. A flat that already has it waiting is skipped. `dry_run` writes nothing."""
    assert_society_access(user, data.society_id)
    body = data.model_dump(exclude={"flat_ids", "rented", "wing_id", "dry_run"})
    out = FlatChargeService(db).create_bulk(body, data.flat_ids, data.rented, data.wing_id, data.dry_run, user, request)
    if reads_like_shifting(data.title):
        out["warning"] = SHIFTING_WARNING
    return out


@router.get("/flat-charges/society/{society_id}")
def list_flat_charges(society_id: UUID, status: Optional[FlatChargeStatus] = None, flat_id: Optional[UUID] = None,
                      skip: int = Query(0, ge=0), limit: int = Query(100, ge=1, le=500),
                      db: Session = Depends(get_db), user: User = Depends(manager_above)):
    assert_society_access(user, society_id)
    return [_flat_charge_out(c) for c in FlatChargeService(db).list_for_society(society_id, status, flat_id, skip, limit)]


@router.get("/noc-check/society/{society_id}")
def non_occupancy_check(society_id: UUID, db: Session = Depends(get_db), user: User = Depends(manager_above)):
    """Each let-out flat and why its latest bill has, or has no, non-occupancy charge. Changes nothing."""
    assert_society_access(user, society_id)
    return noc_check(db, society_id)


@router.get("/flat-charges/flat/{flat_id}")
def flat_flat_charges(flat_id: UUID, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """A flat's fines and additional charges (not the cancelled ones): managers
    see any flat's, a member only their own."""
    flat = db.get(Flat, flat_id)
    if flat is None or (user.society_id is not None and flat.wing.society_id != user.society_id):
        raise HTTPException(404, "Flat not found")
    _ensure_can_view_flat(db, user, flat_id)
    return [_flat_charge_out(c) for c in FlatChargeService(db).list_for_flat(flat_id)]


@router.put("/flat-charges/{charge_id}")
def update_flat_charge(charge_id: UUID, data: FlatChargeUpdate, request: Request, db: Session = Depends(get_db),
                       user: User = Depends(manager_above)):
    """Edit a fine or additional charge that is waiting for a bill."""
    return _flat_charge_out(FlatChargeService(db).update(charge_id, data.model_dump(), user, request))


class FlatChargeLedger(OrmBase):
    credit_ledger_id: UUID


@router.post("/flat-charges/{charge_id}/ledger")
def set_flat_charge_ledger(charge_id: UUID, data: FlatChargeLedger, request: Request, db: Session = Depends(get_db),
                           user: User = Depends(manager_above)):
    """Say which fund or income ledger an additional charge that is not yet on a bill is for. Bills already made keep
    the ledger fixed on their lines."""
    return _flat_charge_out(FlatChargeService(db).set_ledger(charge_id, data.credit_ledger_id, user, request))


@router.post("/flat-charges/{charge_id}/cancel")
def cancel_flat_charge(charge_id: UUID, data: FlatChargeCancel, request: Request, db: Session = Depends(get_db),
                       user: User = Depends(manager_above)):
    return _flat_charge_out(FlatChargeService(db).cancel(charge_id, data.reason, user, request))


# ── Interest waivers ──────────────────────────────────────────────────────────

class CreditNoteCreate(OrmBase):
    society_id: UUID
    flat_id: UUID
    head: str = Field(min_length=1, max_length=200)
    ledger_id: UUID
    amount: Decimal = Field(gt=0, **MONEY)
    reason: str
    bill_reference: Optional[str] = Field(default=None, max_length=60)

    _reason = field_validator("reason", mode="before")(val.note_max(1000, required=True))


class InterestWaiverCreate(OrmBase):
    society_id: UUID
    flat_id: UUID
    mode: str = Field(pattern="^(waive|rate)$")
    rate_pct: Optional[Decimal] = Field(default=None, ge=0, le=21)
    from_date: date
    to_date: Optional[date] = None
    reason: str

    _reason = field_validator("reason", mode="before")(val.note_max(1000, required=True))
    _dates = field_validator("from_date", "to_date")(val.sane_date)

    @model_validator(mode="after")
    def _check(self):
        if self.mode == "rate" and self.rate_pct is None:
            raise ValueError("Enter the interest rate to charge instead")
        if self.to_date and self.to_date < self.from_date:
            raise ValueError("The end date can't be before the start date")
        return self


def _credit_note_out(n, user: User, db: Session) -> dict:
    live = [a for a in n.adjustments if a.reversed_at is None]
    used = sum((a.amount for a in live), Decimal("0.00"))
    refused = CreditNoteService(db).may_decide(n, user) if n.status == "pending" else None
    return {
        "id": str(n.id), "society_id": str(n.society_id), "flat_id": str(n.flat_id),
        "flat_number": n.flat_number, "wing_name": n.wing_name, "number": n.number, "head": n.head,
        "ledger_name": n.ledger.name if n.ledger else None,
        "amount": str(n.amount), "tax_amount": str(n.tax_amount),
        "reason": n.reason, "bill_reference": n.bill_reference, "status": n.status,
        "adjusted": str(used),
        "remaining": str(n.amount - used) if n.status == "approved" else "0.00",
        "adjustments": [{"invoice_number": a.bill.invoice_number, "amount": str(a.amount),
                         "adjusted_on": a.adjusted_on.isoformat()} for a in live],
        "created_by_name": n.creator.full_name if n.creator else None,
        "decided_by_name": n.decider.full_name if n.decider else None,
        "approved_on": n.approved_on.isoformat() if n.approved_on else None,
        "close_reason": n.close_reason,
        "can_approve": n.status == "pending" and refused is None and _user_has_permission(user, "admin_committee"),
        "approve_blocked": refused,
        "created_at": n.created_at.isoformat() + "Z" if n.created_at else None,
    }


@router.get("/credit-notes/society/{society_id}")
def list_credit_notes(society_id: UUID, status: Optional[str] = Query(None, pattern="^(pending|approved|rejected|cancelled)$"),
                      flat_id: Optional[UUID] = None, db: Session = Depends(get_db),
                      user: User = Depends(manager_above)):
    assert_society_access(user, society_id)
    return [_credit_note_out(n, user, db) for n in CreditNoteService(db).list_for_society(society_id, status, flat_id)]


@router.get("/credit-notes/society/{society_id}/creditable")
def creditable_charges(society_id: UUID, flat_id: UUID, db: Session = Depends(get_db),
                       user: User = Depends(manager_above)):
    """The charges billed to the flat and how much of each can still be credited."""
    assert_society_access(user, society_id)
    service = CreditNoteService(db)
    service._flat(society_id, flat_id)
    rows = service.creditable(society_id, flat_id)
    db.commit()           # a standard ledger added while reading is kept
    return [{"head": r["head"], "ledger_id": str(r["ledger_id"]), "ledger_name": r["ledger_name"],
             "billed": str(r["billed"]), "credited": str(r["credited"]), "available": str(r["available"]),
             "bills": sorted(set(r["bills"]))} for r in rows]


@router.post("/credit-notes", status_code=201)
def create_credit_note(data: CreditNoteCreate, request: Request, db: Session = Depends(get_db),
                       user: User = Depends(manager_above)):
    """Raise a credit note. Nothing changes until a different admin or committee member approves it."""
    assert_society_access(user, data.society_id)
    return _credit_note_out(CreditNoteService(db).create(data.model_dump(), user, request), user, db)


@router.post("/credit-notes/{note_id}/approve")
def approve_credit_note(note_id: UUID, request: Request, db: Session = Depends(get_db),
                        user: User = Depends(require_admin_committee)):
    return _credit_note_out(CreditNoteService(db).approve(note_id, user, request), user, db)


@router.post("/credit-notes/{note_id}/reject")
def reject_credit_note(note_id: UUID, data: FlatChargeCancel, request: Request, db: Session = Depends(get_db),
                       user: User = Depends(require_admin_committee)):
    return _credit_note_out(CreditNoteService(db).reject(note_id, data.reason, user, request), user, db)


@router.post("/credit-notes/{note_id}/cancel")
def cancel_credit_note(note_id: UUID, data: FlatChargeCancel, request: Request, db: Session = Depends(get_db),
                       user: User = Depends(require_admin_committee)):
    return _credit_note_out(CreditNoteService(db).cancel(note_id, data.reason, user, request), user, db)


def _waiver_out(w) -> dict:
    return {
        "id": str(w.id), "society_id": str(w.society_id), "flat_id": str(w.flat_id),
        "flat_number": w.flat_number, "wing_name": w.wing_name, "mode": w.mode,
        "rate_pct": str(w.rate_pct) if w.rate_pct is not None else None,
        "from_date": w.from_date.isoformat(), "to_date": w.to_date.isoformat() if w.to_date else None,
        "reason": w.reason, "status": w.status, "cancel_reason": w.cancel_reason,
        "created_at": w.created_at.isoformat() + "Z" if w.created_at else None,
    }


@router.post("/interest-waivers", status_code=201)
def create_interest_waiver(data: InterestWaiverCreate, request: Request, db: Session = Depends(get_db),
                           user: User = Depends(require_admin_committee)):
    """Waive the interest on one flat's arrears, or charge a lower rate, for a stretch of days. Applies from the
    flat's next bill; committee or admin only, with a reason."""
    assert_society_access(user, data.society_id)
    return _waiver_out(InterestWaiverService(db).create(data.model_dump(), user, request))


@router.get("/interest-waivers/society/{society_id}")
def list_interest_waivers(society_id: UUID, status: Optional[str] = Query(None, pattern="^(active|cancelled)$"),
                          flat_id: Optional[UUID] = None, db: Session = Depends(get_db),
                          user: User = Depends(manager_above)):
    assert_society_access(user, society_id)
    return [_waiver_out(w) for w in InterestWaiverService(db).list_for_society(society_id, status, flat_id)]


@router.post("/interest-waivers/{waiver_id}/cancel")
def cancel_interest_waiver(waiver_id: UUID, data: FlatChargeCancel, request: Request, db: Session = Depends(get_db),
                           user: User = Depends(require_admin_committee)):
    return _waiver_out(InterestWaiverService(db).cancel(waiver_id, data.reason, user, request))


# ── Resident payment claims ("I have paid") ───────────────────────────────────
# A resident reports a payment with its reference and screenshot; the office checks it against the bank and confirms
# (which records it through the same path as a payment the office enters) or rejects it with a reason.

class ClaimConfirm(OrmBase):
    deposit_account_id: Optional[UUID] = None
    notes: Optional[str] = Field(None, max_length=500)

class ClaimReject(OrmBase):
    reason: str = Field(min_length=1, max_length=500)

@router.get("/payment-info", dependencies=[Depends(any_member)])
def payment_info(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Where to pay: the society's UPI id and bank details, as printed on every bill."""
    return PaymentClaimService(db).payment_info(user)

@router.post("/payment-claims", status_code=201, dependencies=[Depends(any_member)])
def create_payment_claim(
    amount: Decimal = Form(..., gt=0, **MONEY),
    payment_date: date = Form(...),
    payment_mode: PaymentMode = Form(...),
    flat_id: Optional[UUID] = Form(None),
    bill_id: Optional[UUID] = Form(None),
    transaction_ref: Optional[str] = Form(None, max_length=100),
    bank_name: Optional[str] = Form(None, max_length=100),
    notes: Optional[str] = Form(None, max_length=500),
    screenshot: Optional[UploadFile] = File(None),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    data = mime = name = None
    if screenshot is not None and screenshot.filename:
        mime = screenshot.content_type or "application/octet-stream"
        data = screenshot.file.read(MAX_SCREENSHOT_BYTES + 1)
        name = screenshot.filename
    svc = PaymentClaimService(db)
    return svc.out(svc.create(
        user, amount=amount, payment_date=payment_date, payment_mode=payment_mode, flat_id=flat_id, bill_id=bill_id,
        transaction_ref=transaction_ref, bank_name=bank_name, notes=notes,
        screenshot_bytes=data, screenshot_mime_type=mime, screenshot_file_name=name))

@router.get("/payment-claims/mine", dependencies=[Depends(any_member)])
def my_payment_claims(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    svc = PaymentClaimService(db)
    return [svc.out(c) for c in svc.mine(user)]

@router.get("/payment-claims/society/{society_id}", dependencies=[Depends(manager_above)])
def society_payment_claims(society_id: UUID, status: Optional[Literal["pending", "confirmed", "rejected"]] = None,
                           db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    svc = PaymentClaimService(db)
    return [svc.out(c) for c in svc.list_for_society(society_id, user, status)]

@router.get("/payment-claims/{claim_id}/screenshot", dependencies=[Depends(any_member)])
def payment_claim_screenshot(claim_id: UUID, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    svc = PaymentClaimService(db)
    office = _user_has_permission(user, "manager_above")
    claim = svc.get_for(claim_id, user, office=office)
    if not claim.screenshot_data:
        raise HTTPException(404, "No screenshot was attached")
    return Response(content=claim.screenshot_data, media_type=claim.screenshot_mime_type or "application/octet-stream")

@router.post("/payment-claims/{claim_id}/confirm", dependencies=[Depends(manager_above)])
def confirm_payment_claim(claim_id: UUID, data: ClaimConfirm, db: Session = Depends(get_db),
                          user: User = Depends(get_current_user)):
    svc = PaymentClaimService(db)
    return svc.out(svc.confirm(claim_id, user, deposit_account_id=data.deposit_account_id, notes=data.notes))

@router.post("/payment-claims/{claim_id}/reject", dependencies=[Depends(manager_above)])
def reject_payment_claim(claim_id: UUID, data: ClaimReject, db: Session = Depends(get_db),
                         user: User = Depends(get_current_user)):
    svc = PaymentClaimService(db)
    return svc.out(svc.reject(claim_id, user, data.reason))
