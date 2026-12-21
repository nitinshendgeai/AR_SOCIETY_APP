from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, List, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, Response, UploadFile
from pydantic import BaseModel, Field, StringConstraints
from sqlalchemy import func
from sqlalchemy.orm import Session, joinedload, selectinload

from app.core.dependencies import get_current_user, require_accounts_access, require_admin_committee, require_manager_above
from app.core.tenant_scope import assert_society_access, resolve_create_society_id
from app.utils.local_time import society_today
from app.db.session import get_db
from app.models.flat import Flat
from app.models.society import Society
from app.models.user import User
from app.modules.accounts.models.accounts import VOUCHER_TYPES, Account, Voucher
from app.modules.accounts.models.posting_errors import AccountingPostingError
from app.modules.accounts.services.accounts_service import (
    AccountsService, dr_cr, fiscal_year, fiscal_year_start, money, voucher_scope,
)
from app.modules.accounts.services.bank_reconciliation import BankReconciliationService
from app.modules.accounts.services.expense_by_element import element_months, expenses_by_element
from app.modules.accounts.services.petty_cash import PettyCashService
from app.modules.accounts.services.recurring_expenses import RecurringExpenseService, first_of
from app.modules.accounts.services.postings import AccountPostings
from app.modules.accounts.services.posting_errors import AccountingPostingErrorService
from app.modules.accounts.services.member_ar import MemberARService
from app.modules.accounts.services.reports import REPORTS, FinancialReports
from app.modules.accounts.services.documents_pdf import (
    render_day_book_pdf, render_ledger_pdf, render_members_ledger_pdf, render_tds_ledger_pdf, render_voucher_pdf,
)
from app.modules.accounts.services.reports_pdf import render_report_pdf
from app.modules.accounts.services.tds_ledger import TdsLedgerService, summary_out as tds_ledger_out
from app.modules.accounts.services.outstanding import OutstandingService
from app.modules.accounts.services.registers import SCOPE_LABELS, RegistersService
from app.modules.accounts.services.voucher_documents import VoucherDocumentService, document_out
from app.modules.accounts.services.more_registers import REGISTERS, MoreRegistersService, register_to_csv
from app.modules.accounts.services.registers_pdf import (
    render_bills_register_pdf, render_cash_bank_pdf, render_invoice_register_pdf, render_outstanding_pdf,
    render_register_pdf,
)
from app.modules.billing.services.bill_pdf import flat_label, member_name

# The society's books are kept by those who run it: Admin, the committee
# (Treasurer, Secretary, Chairman…) and the Manager.
from app.utils.money_input import MAX_NARRATION, MONEY

router = APIRouter(prefix="/accounts", tags=["Accounts"], dependencies=[Depends(require_accounts_access)])


def _amount(v) -> str:
    return str(money(v))


def _pdf(content: bytes, filename: str) -> Response:
    return Response(content=content, media_type="application/pdf",
                    headers={"Content-Disposition": f"inline; filename={filename}"})


def _society(db: Session, society_id) -> Optional[Society]:
    return db.query(Society).filter(Society.id == society_id).first()


def _slug(text: str) -> str:
    return "".join(c if c.isalnum() else "-" for c in text).strip("-")


def _account_out(a: Account, balance: Optional[Decimal] = None) -> dict:
    out = {
        "id": str(a.id), "society_id": str(a.society_id), "group_id": str(a.group_id),
        "group_name": a.group.name if a.group else None, "nature": a.group.nature if a.group else None,
        "code": a.code, "name": a.name, "system_key": a.system_key, "description": a.description,
        "is_system": a.is_system, "is_active": a.is_active,
        "opening_balance": _amount(a.opening_balance), "opening_type": a.opening_type,
        "is_cash": a.is_cash, "is_bank": a.is_bank, "is_default_bank": a.is_default_bank,
        "bank_name": a.bank_name, "bank_account_number": a.bank_account_number,
        "bank_ifsc": a.bank_ifsc, "bank_branch": a.bank_branch,
        "maintenance_element_id": str(a.maintenance_element_id) if a.maintenance_element_id else None,
        "maintenance_element_name": a.maintenance_element_name,
    }
    if balance is not None:
        out["balance"] = _amount(balance)
        out["balance_dr_cr"] = dr_cr(balance)
    return out


def _voucher_for(v: Voucher, user: User, svc: "AccountsService", closed_years: frozenset = frozenset()) -> dict:
    """The voucher, plus what THIS person may do with it: an accounts data-entry person corrects only their own entries
    until they are approved, and never cancels."""
    out = _voucher_out(v, closed_years)
    entry_only = svc.is_entry_only(user)
    out["needs_treasurer"] = svc.entered_by_accounts_entry(v)
    out["you_can_cancel"] = not entry_only
    out["you_can_edit"] = (not entry_only) or (v.created_by == user.id and v.approval_status in ("pending", "rejected"))
    return out


def _voucher_out(v: Voucher, closed_years: frozenset = frozenset()) -> dict:
    locked = v.fiscal_year in closed_years
    return {
        "id": str(v.id), "society_id": str(v.society_id), "voucher_type": v.voucher_type,
        "voucher_type_label": VOUCHER_TYPES[v.voucher_type][1], "voucher_number": v.voucher_number,
        "voucher_date": v.voucher_date.isoformat(), "fiscal_year": v.fiscal_year,
        "amount": _amount(v.amount), "narration": v.narration, "reference": v.reference,
        "vendor_id": str(v.vendor_id) if v.vendor_id else None,
        "vendor_name": v.vendor.company_name if v.vendor else None,
        "source_type": v.source_type, "source_id": str(v.source_id) if v.source_id else None,
        "scope": voucher_scope(v),
        "is_auto": v.source_type is not None or v.voucher_type == "closing" or v.reversal_of_id is not None,
        "approval_status": v.approval_status,
        "submitted_at": v.submitted_at.isoformat() if v.submitted_at else None,
        "submitted_by_name": v.submitter.full_name if v.submitter else None,
        "approved_at": v.approved_at.isoformat() if v.approved_at else None,
        "approved_by_name": v.approver.full_name if v.approver else None,
        "approval_note": v.approval_note,
        "is_locked": locked, "is_reversed": v.reversed_at is not None,
        "reversal_of_id": str(v.reversal_of_id) if v.reversal_of_id else None,
        "is_cancelled": v.is_cancelled, "cancel_reason": v.cancel_reason,
        "cancelled_at": v.cancelled_at.isoformat() if v.cancelled_at else None,
        "created_by_name": v.creator.full_name if v.creator else None,
        "created_at": v.created_at.isoformat() if v.created_at else None,
        "edited_by_name": v.editor.full_name if v.editor else None,
        "edited_at": v.edited_at.isoformat() if v.edited_at else None,
        "revisions": [{
            "revision_no": r.revision_no, "reason": r.reason,
            "edited_at": r.created_at.isoformat() if r.created_at else None,
            "edited_by_name": r.editor.full_name if r.editor else None,
            "before": r.snapshot,
        } for r in reversed(v.revisions)],
        "entries": [{
            "id": str(e.id), "account_id": str(e.account_id),
            "account_name": e.account.name if e.account else None,
            "debit": _amount(e.debit), "credit": _amount(e.credit),
            "flat_id": str(e.flat_id) if e.flat_id else None,
            "flat_label": flat_label(e.flat) if e.flat else None,
            "vendor_id": str(e.vendor_id) if e.vendor_id else None,
            "vendor_name": e.vendor.company_name if e.vendor else None,
            "narration": e.narration,
        } for e in v.entries],
    }


# ── Schemas ───────────────────────────────────────────────────────────────────

# A name of spaces only would be trimmed to nothing.
NonBlankName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=150)]


class AccountCreate(BaseModel):
    society_id: UUID
    group_id: UUID
    name: NonBlankName
    code: Optional[str] = Field(default=None, max_length=20)
    description: Optional[str] = None
    opening_balance: Decimal = Field(default=Decimal(0), ge=0, **MONEY)
    opening_type: Optional[str] = Field(default=None, pattern="^(dr|cr)$")
    is_cash: bool = False
    is_bank: bool = False
    is_default_bank: bool = False
    bank_name: Optional[str] = None
    bank_account_number: Optional[str] = None
    bank_ifsc: Optional[str] = None
    bank_branch: Optional[str] = None
    maintenance_element_id: Optional[UUID] = None


class AccountUpdate(BaseModel):
    group_id: Optional[UUID] = None
    name: Optional[NonBlankName] = None
    code: Optional[str] = Field(default=None, max_length=20)
    description: Optional[str] = None
    opening_balance: Optional[Decimal] = Field(default=None, ge=0, **MONEY)
    opening_type: Optional[str] = Field(default=None, pattern="^(dr|cr)$")
    is_default_bank: Optional[bool] = None
    is_active: Optional[bool] = None
    bank_name: Optional[str] = None
    bank_account_number: Optional[str] = None
    bank_ifsc: Optional[str] = None
    bank_branch: Optional[str] = None
    maintenance_element_id: Optional[UUID] = None   # null clears the link


class VoucherLineIn(BaseModel):
    account_id: UUID
    debit: Decimal = Field(default=Decimal(0), ge=0, **MONEY)
    credit: Decimal = Field(default=Decimal(0), ge=0, **MONEY)
    flat_id: Optional[UUID] = None
    vendor_id: Optional[UUID] = None
    narration: Optional[str] = Field(default=None, max_length=MAX_NARRATION)


class VoucherCreate(BaseModel):
    society_id: UUID
    voucher_type: str
    voucher_date: date
    narration: Optional[str] = Field(default=None, max_length=MAX_NARRATION)
    reference: Optional[str] = Field(default=None, max_length=100)
    vendor_id: Optional[UUID] = None          # who was paid (a payment), from the Vendor Master
    entries: List[VoucherLineIn] = Field(min_length=2)


class VoucherUpdate(BaseModel):
    voucher_date: date
    narration: Optional[str] = Field(default=None, max_length=MAX_NARRATION)
    reference: Optional[str] = Field(default=None, max_length=100)
    vendor_id: Optional[UUID] = None
    entries: List[VoucherLineIn] = Field(min_length=2)
    reason: str = Field(min_length=3)


class RecurringExpenseCreate(BaseModel):
    society_id: Optional[UUID] = None
    name: str = Field(min_length=1, max_length=150)
    expense_account_id: UUID
    paid_from_id: Optional[UUID] = None
    amount: Optional[Decimal] = Field(default=None, ge=0, **MONEY)     # blank: it changes every month
    day_of_month: int = Field(default=1, ge=1, le=31)
    start_month: Optional[date] = None
    end_month: Optional[date] = None
    payee: Optional[str] = Field(default=None, max_length=255)
    vendor_id: Optional[UUID] = None          # from the Vendor Master; its name becomes the payee
    note: Optional[str] = None


class RecurringExpenseUpdate(BaseModel):
    """Only fields sent change; send null to clear an optional one."""
    name: Optional[str] = Field(default=None, max_length=150)
    expense_account_id: Optional[UUID] = None
    paid_from_id: Optional[UUID] = None
    amount: Optional[Decimal] = Field(default=None, ge=0, **MONEY)
    day_of_month: Optional[int] = Field(default=None, ge=1, le=31)
    start_month: Optional[date] = None
    end_month: Optional[date] = None
    payee: Optional[str] = Field(default=None, max_length=255)
    vendor_id: Optional[UUID] = None
    note: Optional[str] = None
    is_active: Optional[bool] = None


class RecurringRecordIn(BaseModel):
    month: date
    amount: Optional[Decimal] = Field(default=None, ge=0, **MONEY)     # needed when the expense has no fixed amount
    voucher_date: Optional[date] = None                         # default: today
    paid_from_id: Optional[UUID] = None                         # default: the expense's, else cash in hand
    reference: Optional[str] = Field(default=None, max_length=100)
    note: Optional[str] = None


class RecurringSkipIn(BaseModel):
    month: date
    reason: Optional[str] = None


class CancelRequest(BaseModel):
    reason: str = Field(min_length=3)


class ApprovalNote(BaseModel):
    note: Optional[str] = Field(default=None, max_length=2000)


class RejectVoucherRequest(BaseModel):
    reason: str = Field(min_length=3, max_length=2000)


class ResolvePostingErrorRequest(BaseModel):
    note: str = Field(min_length=3, max_length=2000)


# ── Chart of accounts ─────────────────────────────────────────────────────────

@router.get("/chart/{society_id}")
def chart_of_accounts(society_id: UUID, as_of: Optional[date] = None, db: Session = Depends(get_db),
                      user: User = Depends(get_current_user)):
    """Groups with their ledgers and balances, in Balance Sheet then
    Income & Expenditure order."""
    assert_society_access(user, society_id)
    svc = AccountsService(db)
    rows = svc.chart(society_id, as_of)
    db.commit()  # the standard chart, if this was the first visit
    return [{
        "id": str(r["group"].id), "name": r["group"].name, "nature": r["group"].nature,
        "system_key": r["group"].system_key, "total": _amount(r["total"]), "total_dr_cr": dr_cr(r["total"]),
        "accounts": [_account_out(a, bal) for a, bal in r["accounts"]],
    } for r in rows]


@router.get("/ledgers/{society_id}")
def list_ledgers(society_id: UUID, include_inactive: bool = False, db: Session = Depends(get_db),
                 user: User = Depends(get_current_user)):
    assert_society_access(user, society_id)
    rows = AccountsService(db).list_accounts(society_id, include_inactive)
    db.commit()
    return [_account_out(a) for a in rows]


@router.post("/ledgers", status_code=201)
def create_ledger(data: AccountCreate, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    assert_society_access(user, data.society_id)
    return _account_out(AccountsService(db).create_account(data.model_dump(), user))


@router.patch("/ledgers/{account_id}")
def update_ledger(account_id: UUID, data: AccountUpdate, db: Session = Depends(get_db),
                  user: User = Depends(get_current_user)):
    svc = AccountsService(db)
    assert_society_access(user, svc.get_account(account_id).society_id)
    return _account_out(svc.update_account(account_id, data.model_dump(exclude_unset=True), user))


@router.get("/ledgers/{account_id}/statement")
def ledger_statement(account_id: UUID, date_from: Optional[date] = None, date_to: Optional[date] = None,
                     flat_id: Optional[UUID] = None, vendor_id: Optional[UUID] = None,
                     scope: Optional[str] = Query(None, pattern="^(members|society)$"),
                     format: str = Query("json", pattern="^(json|pdf)$"),
                     db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """A ledger's postings in a period with the running balance — or, with
    `flat_id` / `vendor_id`, a member's or vendor's account. `scope`: only the residents' vouchers (members) or
    only the society's own (society); the ledger's own opening balance is then left out. ?format=pdf: the
    printed ledger account."""
    svc = AccountsService(db)
    account = svc.get_account(account_id)
    assert_society_access(user, account.society_id)
    st = svc.ledger_statement(account_id, date_from, date_to, flat_id, vendor_id, scope)
    out = _statement_out(st, date_from, date_to)
    out["scope"] = scope
    if format == "pdf":
        title = None
        if flat_id:
            flat = (db.query(Flat).options(joinedload(Flat.wing), selectinload(Flat.residents))
                    .filter(Flat.id == flat_id).first())
            title = f"{flat_label(flat)} · {member_name(flat)}" if flat else None
        elif vendor_id:
            from app.modules.vendor.models.vendor import Vendor
            vendor = db.query(Vendor).filter(Vendor.id == vendor_id).first()
            title = vendor.company_name if vendor else None
        heading = title or account.name
        return _pdf(render_ledger_pdf(out, _society(db, account.society_id), title=title),
                    f"Ledger-{_slug(heading)}.pdf")
    return out


def _statement_out(st: dict, date_from: Optional[date], date_to: Optional[date]) -> dict:
    return {
        "account": _account_out(st["account"]),
        "date_from": date_from.isoformat() if date_from else None,
        "date_to": date_to.isoformat() if date_to else None,
        "opening": _amount(st["opening"]), "opening_dr_cr": dr_cr(st["opening"]),
        "total_debit": _amount(st["total_debit"]), "total_credit": _amount(st["total_credit"]),
        "closing": _amount(st["closing"]), "closing_dr_cr": dr_cr(st["closing"]),
        "lines": [{
            **{k: (str(v) if k == "voucher_id" else v) for k, v in l.items()
               if k not in ("debit", "credit", "balance", "date", "cleared_date")},
            "date": l["date"].isoformat(), "debit": _amount(l["debit"]), "credit": _amount(l["credit"]),
            "cleared_date": l["cleared_date"].isoformat() if l.get("cleared_date") else None,
            "balance": _amount(l["balance"]), "balance_dr_cr": dr_cr(l["balance"]),
        } for l in st["lines"]],
    }


# ── Registers ─────────────────────────────────────────────────────────────────

def _span(date_from: Optional[date], date_to: Optional[date]) -> str:
    return "-".join(d.isoformat() for d in (date_from, date_to) if d) or "all"


@router.get("/tds-ledger/{society_id}")
def tds_ledger(society_id: UUID, date_from: Optional[date] = None, date_to: Optional[date] = None,
               format: str = Query("json", pattern="^(json|pdf)$"),
               db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """What the society must deposit with the government (TDS Payable) and what it can claim back (TDS Receivable),
    from the two TDS ledgers: headline amounts, quarter-wise totals and each ledger's postings. Opens on the current
    financial year. Read-only. ?format=pdf: the printed report."""
    assert_society_access(user, society_id)
    if date_from is None:
        date_from = fiscal_year_start(society_today(db, society_id))
    if date_to is None:
        date_to = society_today(db, society_id)
    if date_from > date_to:
        raise HTTPException(422, "The start date is after the end date")
    out = tds_ledger_out(TdsLedgerService(db).report(society_id, date_from, date_to), date_from, date_to)
    db.commit()
    if format == "pdf":
        return _pdf(render_tds_ledger_pdf(out, _society(db, society_id)), f"TDS-Ledger-{_span(date_from, date_to)}.pdf")
    return out


@router.get("/registers/cash-bank/{society_id}")
def cash_bank_book(society_id: UUID, date_from: Optional[date] = None, date_to: Optional[date] = None,
                   account_id: Optional[UUID] = None, scope: Optional[str] = Query(None, pattern="^(members|society)$"),
                   format: str = Query("json", pattern="^(json|pdf)$"),
                   db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """The cash and bank book: each cash and bank account's receipts and payments with the running balance and
    who entered and who approved each. `scope`: only the residents' vouchers (members) or only the society's own
    (society, the operations). ?format=pdf: the printed book."""
    assert_society_access(user, society_id)
    book = RegistersService(db).cash_bank_book(society_id, date_from, date_to, account_id, scope)
    db.commit()
    if format == "pdf":
        return _pdf(render_cash_bank_pdf(book, _society(db, society_id)),
                    f"Cash-Bank-Book-{_span(date_from, date_to)}.pdf")
    return book


@router.get("/registers/invoices/{society_id}")
def invoice_register(society_id: UUID, date_from: Optional[date] = None, date_to: Optional[date] = None,
                     status: Optional[str] = Query(None, pattern="^(generated|issued|partially_paid|paid|overdue|cancelled)$"),
                     q: Optional[str] = None, format: str = Query("json", pattern="^(json|pdf)$"),
                     db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Maintenance invoices raised on members, with who generated each. ?format=pdf: the printed register."""
    assert_society_access(user, society_id)
    reg = RegistersService(db).invoice_register(society_id, date_from, date_to, status, q)
    if format == "pdf":
        return _pdf(render_invoice_register_pdf(reg, _society(db, society_id)),
                    f"Invoice-Register-{_span(date_from, date_to)}.pdf")
    return reg


@router.get("/registers/bills/{society_id}")
def bills_register(society_id: UUID, date_from: Optional[date] = None, date_to: Optional[date] = None,
                   vendor_id: Optional[UUID] = None,
                   status: Optional[str] = Query(None, pattern="^(unpaid|part_paid|paid)$"),
                   q: Optional[str] = None, format: str = Query("json", pattern="^(json|pdf)$"),
                   db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Bills received from vendors, with who entered each. ?format=pdf: the printed register."""
    assert_society_access(user, society_id)
    reg = RegistersService(db).bills_register(society_id, date_from, date_to, vendor_id, status, q)
    if format == "pdf":
        return _pdf(render_bills_register_pdf(reg, _society(db, society_id)),
                    f"Bills-Register-{_span(date_from, date_to)}.pdf")
    return reg


@router.get("/registers/{kind}/{society_id}")
def more_register(kind: str, society_id: UUID, date_from: Optional[date] = None, date_to: Optional[date] = None,
                  status: Optional[str] = None, q: Optional[str] = None,
                  month: Optional[str] = Query(None, pattern=r"^\d{4}-(0[1-9]|1[0-2])$"),
                  scope: Optional[str] = Query(None, pattern="^(members|society)$"),
                  format: str = Query("json", pattern="^(json|pdf|csv)$"),
                  db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """The rental, receipts and staff attendance registers, in one shape (columns, rows, totals) the app draws and the
    PDF and spreadsheet reuse. `kind`: rental | receipts | attendance | petty_cash. `status` filters (a department for attendance);
    receipts take a date range, attendance a `month` (2026-11). ?format=pdf or csv: the printout or the spreadsheet."""
    if kind not in REGISTERS:
        raise HTTPException(404, "No such register")
    assert_society_access(user, society_id)
    svc = MoreRegistersService(db)
    try:
        if kind == "rental":
            reg = svc.rental_register(society_id, status, q)
        elif kind == "receipts":
            reg = svc.receipts_register(society_id, date_from, date_to, status, q)
        elif kind == "petty_cash":
            reg = PettyCashService(db).book_register(society_id, date_from, date_to)
        elif kind == "expenses":
            reg = svc.expenses_register(society_id, date_from, date_to, status, q, scope)
            if scope:
                reg["scope"] = scope
                reg["subtitle"] = f"{reg['subtitle']} · {SCOPE_LABELS[scope]}"
        else:
            reg = svc.attendance_register(society_id, month, status, q)
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    span = month if kind == "attendance" else _span(date_from, date_to)
    if format == "pdf":
        return _pdf(render_register_pdf(reg, _society(db, society_id)), f"{reg['title'].replace(' ', '-')}-{span}.pdf")
    if format == "csv":
        return Response(content=register_to_csv(reg), media_type="text/csv",
                        headers={"Content-Disposition": f"attachment; filename={reg['title'].replace(' ', '-')}-{span}.csv"})
    return reg


# ── Outstandings ──────────────────────────────────────────────────────────────

@router.get("/outstanding/{society_id}")
def outstanding(society_id: UUID, kind: str = Query("receivable", pattern="^(receivable|payable)$"),
                format: str = Query("json", pattern="^(json|pdf)$"),
                db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """What members owe the society (receivable) or the society owes vendors (payable), as on today, aged in days
    past the due date: party by party with the bills behind each. ?format=pdf: the printed statement."""
    assert_society_access(user, society_id)
    rep = OutstandingService(db).report(society_id, kind)
    if format == "pdf":
        return _pdf(render_outstanding_pdf(rep, _society(db, society_id)), f"Outstanding-{kind}-{rep['as_of']}.pdf")
    return rep


# ── Members' ledger ───────────────────────────────────────────────────────────

@router.get("/members/{society_id}")
def member_balances(society_id: UUID, as_of: Optional[date] = None,
                    format: str = Query("json", pattern="^(json|pdf)$"),
                    db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Every flat's account: dues, advance paid ahead, and the balance (Dr: owes the society, Cr: paid in
    advance). ?format=pdf: the printed list with totals."""
    assert_society_access(user, society_id)
    svc = AccountsService(db)
    rows = svc.member_balances(society_id, as_of)
    dues = svc.system_account(society_id, "members_dues")
    db.commit()
    if format == "pdf":
        members = [{"flat_label": flat_label(r["flat"]), "member_name": member_name(r["flat"]),
                    "balance": _amount(r["balance"]), "dues": _amount(r["dues"]), "advance": _amount(r["advance"])}
                   for r in rows]
        as_of = as_of or society_today(db, society_id)
        return _pdf(render_members_ledger_pdf(members, _society(db, society_id), as_of),
                    f"Members-Ledger-{as_of.isoformat()}.pdf")
    return {
        "account_id": str(dues.id),
        "members": [{
            "flat_id": str(r["flat"].id), "flat_label": flat_label(r["flat"]),
            "member_name": member_name(r["flat"]),
            "balance": _amount(r["balance"]), "balance_dr_cr": dr_cr(r["balance"]),
            "dues": _amount(r["dues"]), "advance": _amount(r["advance"]),
        } for r in rows],
    }




# ── Member AR subledger & reconciliation ─────────────────────────────────────

@router.get("/members/{society_id}/ar-reconciliation")
def member_ar_reconciliation(society_id: UUID, date_from: Optional[date] = None,
                            date_to: Optional[date] = None,
                            db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Society-wide reconciliation of formal member AR against billing outstanding."""
    assert_society_access(user, society_id)
    return MemberARService(db).society_reconciliation(society_id, date_from, date_to)


@router.get("/members/{society_id}/{flat_id}/ar-statement")
def member_ar_statement(society_id: UUID, flat_id: UUID,
                        date_from: Optional[date] = None, date_to: Optional[date] = None,
                        db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Formal member AR ledger with bill-wise operational reconciliation."""
    assert_society_access(user, society_id)
    try:
        return MemberARService(db).statement(society_id, flat_id, date_from, date_to)
    except ValueError as exc:
        raise HTTPException(404, str(exc))


# ── Vouchers ──────────────────────────────────────────────────────────────────

@router.get("/vouchers/society/{society_id}")
def list_vouchers(society_id: UUID, voucher_type: Optional[str] = None,
                  date_from: Optional[date] = None, date_to: Optional[date] = None,
                  include_cancelled: bool = True, skip: int = 0, limit: int = Query(100, le=500),
                  vendor_id: Optional[UUID] = None, scope: Optional[str] = Query(None, pattern="^(members|society)$"),
                  db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """The day book (`vendor_id`: only what was paid to that vendor; `scope`: only the members' vouchers, or only the
    society's own)."""
    assert_society_access(user, society_id)
    svc = AccountsService(db)
    rows = svc.list_vouchers(society_id, voucher_type, date_from, date_to, include_cancelled, skip, limit, vendor_id, scope)
    closed = frozenset(svc.closed_years(society_id))
    return [_voucher_out(v, closed) for v in rows]


@router.get("/vouchers/next-number/{society_id}")
def next_voucher_number(society_id: UUID, voucher_type: str, on: Optional[date] = None,
                        db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """The number the next voucher of this type will carry, so a form can show it before it is saved. The number
    itself is fixed when the voucher is saved."""
    assert_society_access(user, society_id)
    if voucher_type not in VOUCHER_TYPES:
        raise HTTPException(422, f"Voucher type must be one of: {', '.join(VOUCHER_TYPES)}")
    return {"voucher_number": AccountsService(db)._next_number(society_id, voucher_type, on or society_today(db, society_id))}


@router.get("/day-book/{society_id}/pdf")
def day_book_pdf(society_id: UUID, voucher_type: Optional[str] = None,
                 date_from: Optional[date] = None, date_to: Optional[date] = None,
                 include_cancelled: bool = True, include_reversed: bool = True,
                 scope: Optional[str] = Query(None, pattern="^(members|society)$"),
                 db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """The printed day book: every voucher of the period, oldest first, with its lines. `include_cancelled=false` leaves
    out cancelled vouchers; `include_reversed=false` leaves out vouchers reversed in a closed year and their reversal
    entries (the screen hides all of these by default)."""
    assert_society_access(user, society_id)
    svc = AccountsService(db)
    rows = svc.list_vouchers(society_id, voucher_type, date_from, date_to, include_cancelled, 0, None, None, scope)
    if not include_reversed:
        rows = [v for v in rows if v.reversed_at is None and v.reversal_of_id is None]
    rows.sort(key=lambda v: (v.voucher_date, v.created_at or datetime.min))
    label = VOUCHER_TYPES[voucher_type][1] if voucher_type in VOUCHER_TYPES else None
    pdf = render_day_book_pdf([_voucher_out(v) for v in rows], _society(db, society_id), date_from, date_to,
                              type_label=label)
    span = "-".join(d.isoformat() for d in (date_from, date_to) if d) or "all"
    return _pdf(pdf, f"Day-Book-{span}.pdf")


@router.post("/vouchers", status_code=201)
def create_voucher(data: VoucherCreate, request: Request, db: Session = Depends(get_db),
                   user: User = Depends(get_current_user)):
    assert_society_access(user, data.society_id)
    svc = AccountsService(db)
    v = svc.create_manual_voucher(data.model_dump(), user, request)
    return _voucher_for(v, user, svc)


@router.get("/vouchers/{society_id}/pending-approvals")
def pending_voucher_approvals(society_id: UUID, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Vouchers waiting for approval, oldest first. `can_approve` is false for the caller's own entries when
    another admin or committee member could approve them instead."""
    assert_society_access(user, society_id)
    svc = AccountsService(db)
    rows = (db.query(Voucher).options(*svc._voucher_loads(), joinedload(Voucher.approver), joinedload(Voucher.submitter))
            .filter(Voucher.society_id == society_id, Voucher.approval_status == "pending",
                    Voucher.is_cancelled == False)  # noqa: E712
            .order_by(Voucher.voucher_date, Voucher.created_at).all())
    others = svc.other_approver_exists(society_id, user.id) if rows else False
    by_entry = {c: svc.is_entry_only(creator) for c, creator in
                {v.created_by: v.creator for v in rows if v.created_by and v.creator}.items()}
    return [{**_voucher_out(v), "can_approve": svc.can_approve(v, user, others),
             # entered by the accounts data-entry person: only the Committee Treasurer decides it
             "needs_treasurer": bool(by_entry.get(v.created_by))} for v in rows]


class ApprovePendingIn(BaseModel):
    date_from: Optional[date] = None
    date_to: Optional[date] = None


@router.post("/vouchers/{society_id}/approve-pending", dependencies=[Depends(require_admin_committee)])
def approve_pending_vouchers(society_id: UUID, data: ApprovePendingIn, db: Session = Depends(get_db),
                             user: User = Depends(get_current_user)):
    """Approve every payment waiting for approval (optionally only those dated within a range), skipping the
    caller's own entries when another admin or committee member could approve them."""
    assert_society_access(user, society_id)
    return AccountsService(db).approve_pending_payments(society_id, user, data.date_from, data.date_to)


@router.post("/vouchers/{voucher_id}/approve", dependencies=[Depends(require_admin_committee)])
def approve_voucher(voucher_id: UUID, data: ApprovalNote, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    svc = AccountsService(db)
    v = svc.get_voucher(voucher_id)
    assert_society_access(user, v.society_id)
    return _voucher_out(svc.approve_manual_voucher(voucher_id, user, data.note))


@router.post("/vouchers/{voucher_id}/reject", dependencies=[Depends(require_admin_committee)])
def reject_voucher(voucher_id: UUID, data: RejectVoucherRequest, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    svc = AccountsService(db)
    v = svc.get_voucher(voucher_id)
    assert_society_access(user, v.society_id)
    return _voucher_out(svc.reject_manual_voucher(voucher_id, user, data.reason))


@router.get("/vouchers/{voucher_id}")
def get_voucher(voucher_id: UUID, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    svc = AccountsService(db)
    v = svc.get_voucher(voucher_id)
    assert_society_access(user, v.society_id)
    out = _voucher_for(v, user, svc, frozenset(svc.closed_years(v.society_id)))
    out["documents"] = [document_out(d) for d in VoucherDocumentService(db).list_for(v.id)]
    return out


@router.post("/vouchers/{voucher_id}/documents", status_code=201)
def add_voucher_document(voucher_id: UUID, file: UploadFile = File(...), db: Session = Depends(get_db),
                         user: User = Depends(get_current_user)):
    """File a bill, receipt or photo against a voucher (PDF, JPG, PNG, WEBP or HEIC; up to 8 MB; ten a voucher)."""
    svc = AccountsService(db)
    v = svc.get_voucher(voucher_id)
    assert_society_access(user, v.society_id)
    if svc.is_entry_only(user):
        svc.assert_entry_may_change(v, user)
    data = file.file.read(8 * 1024 * 1024 + 1)
    return document_out(VoucherDocumentService(db).add(v, file.filename, file.content_type, data, user))


@router.get("/voucher-documents/{document_id}/file")
def open_voucher_document(document_id: UUID, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """The filed document itself."""
    doc = VoucherDocumentService(db).get(document_id)
    assert_society_access(user, doc.society_id)
    safe = doc.file_name.replace('"', "")
    return Response(content=doc.data, media_type=doc.mime_type,
                    headers={"Content-Disposition": f'inline; filename="{safe}"'})


@router.delete("/voucher-documents/{document_id}", status_code=204)
def remove_voucher_document(document_id: UUID, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    svc = VoucherDocumentService(db)
    doc = svc.get(document_id)
    assert_society_access(user, doc.society_id)
    accounts = AccountsService(db)
    if accounts.is_entry_only(user):
        accounts.assert_entry_may_change(accounts.get_voucher(doc.voucher_id), user)
    svc.remove(doc)
    return Response(status_code=204)


@router.get("/vouchers/{voucher_id}/pdf")
def voucher_pdf(voucher_id: UUID, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """The voucher printed on half a sheet, with signature boxes."""
    svc = AccountsService(db)
    v = svc.get_voucher(voucher_id)
    assert_society_access(user, v.society_id)
    return _pdf(render_voucher_pdf(_voucher_out(v), _society(db, v.society_id)),
                f"{_slug(v.voucher_number)}.pdf")


@router.put("/vouchers/{voucher_id}")
def update_voucher(voucher_id: UUID, data: VoucherUpdate, request: Request, db: Session = Depends(get_db),
                   user: User = Depends(get_current_user)):
    """Correct a voucher the society entered, in an open year. The version
    before the edit is kept in the voucher's history."""
    svc = AccountsService(db)
    assert_society_access(user, svc.get_voucher(voucher_id).society_id)
    v = svc.update_manual_voucher(voucher_id, data.model_dump(), user, request)
    return _voucher_for(v, user, svc, frozenset(svc.closed_years(v.society_id)))


@router.post("/vouchers/{voucher_id}/cancel")
def cancel_voucher(voucher_id: UUID, data: CancelRequest, request: Request, db: Session = Depends(get_db),
                   user: User = Depends(get_current_user)):
    svc = AccountsService(db)
    assert_society_access(user, svc.get_voucher(voucher_id).society_id)
    return _voucher_out(svc.cancel_manual_voucher(voucher_id, data.reason, user, request))


@router.get("/posting-errors/{society_id}")
def posting_errors(society_id: UUID, status: Optional[str] = None, limit: int = Query(100, le=500),
                   db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    assert_society_access(user, society_id)
    try:
        rows = AccountingPostingErrorService(db).list(society_id, status, limit)
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    return [{
        "id": str(r.id), "society_id": str(r.society_id), "source_type": r.source_type,
        "source_id": str(r.source_id), "operation": r.operation, "error_code": r.error_code,
        "error_message": r.error_message, "first_failed_at": r.first_failed_at.isoformat(),
        "last_failed_at": r.last_failed_at.isoformat(), "retry_count": r.retry_count,
        "status": r.status, "resolved_at": r.resolved_at.isoformat() if r.resolved_at else None,
        "resolution_note": r.resolution_note, "last_voucher_id": str(r.last_voucher_id) if r.last_voucher_id else None,
    } for r in rows]


@router.post("/posting-errors/{error_id}/resolve", dependencies=[Depends(require_admin_committee)])
def resolve_posting_error(error_id: UUID, data: ResolvePostingErrorRequest,
                          db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    row = db.query(AccountingPostingError).filter(AccountingPostingError.id == error_id).first()
    if not row:
        raise HTTPException(404, "Posting exception not found")
    assert_society_access(user, row.society_id)
    if row.status == "RESOLVED":
        raise HTTPException(409, "Posting exception is already resolved")
    row.status = "RESOLVED"
    row.resolved_at = datetime.utcnow()
    row.resolved_by = user.id
    row.resolution_note = data.note
    db.commit()
    return {"id": str(row.id), "status": row.status, "resolution_note": row.resolution_note}


# ── Summary & automatic postings ──────────────────────────────────────────────

@router.get("/summary/{society_id}")
def accounts_summary(society_id: UUID, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    assert_society_access(user, society_id)
    svc = AccountsService(db)
    s = svc.summary(society_id)
    pending = AccountPostings(db, svc).pending_count(society_id)
    waiting = (db.query(func.count(Voucher.id))
               .filter(Voucher.society_id == society_id, Voucher.approval_status == "pending",
                       Voucher.is_cancelled == False).scalar() or 0)  # noqa: E712
    db.commit()
    return {
        "fy": s["fy"],
        "cash": _amount(s["cash"]), "bank": _amount(s["bank"]),
        "members_dues": _amount(s["members_dues"]), "members_dues_dr_cr": dr_cr(s["members_dues"]),
        "creditors": _amount(s["creditors"]),
        "fy_income": _amount(s["fy_income"]), "fy_expense": _amount(s["fy_expense"]),
        "fy_surplus": _amount(s["fy_income"] - s["fy_expense"]),
        "cash_bank_accounts": [_account_out(a, bal) for a, bal in s["cash_bank_accounts"]],
        "pending_postings": pending,
        "pending_approvals": waiting,         # payments and journals waiting for the committee or admin
        "warnings": [{"code": w["code"], "message": w["message"],
                      "account_id": str(w["account_id"]) if w["account_id"] else None}
                     for w in s["warnings"]],
    }


@router.get("/expenses-by-element/{society_id}")
def expenses_by_element_report(society_id: UUID, date_from: Optional[date] = None, date_to: Optional[date] = None,
                               db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """What was spent on each maintenance element between two dates (default: this month): per element and
    ledger, plus spend on expense ledgers that no element covers. Reads the books, so every voucher, vendor bill and
    journal counts."""
    assert_society_access(user, society_id)
    today = society_today(db, society_id)          # the society's date, which is also the date its vouchers carry
    start = date_from or today.replace(day=1)
    end = date_to or today
    if end < start:
        raise HTTPException(status_code=422, detail="The end date can't be before the start date")
    AccountsService(db).ensure_chart(society_id)        # the books are opened the first time anyone looks
    db.commit()
    return expenses_by_element(db, society_id, start, end)


@router.get("/expenses-by-element/{society_id}/monthly")
def expenses_by_element_monthly(society_id: UUID, date_from: Optional[date] = None, date_to: Optional[date] = None,
                                db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Element-wise expenses month by month (default: the financial year so far): every element's spend from the
    accounts in each month, beside what the bills charged for it, with totals."""
    from app.modules.accounts.services.expense_by_element import monthly_by_element
    assert_society_access(user, society_id)
    today = society_today(db, society_id)
    start = (date_from or fiscal_year_start(today)).replace(day=1)
    end = date_to or today
    if end < start:
        raise HTTPException(status_code=422, detail="The end date can't be before the start date")
    if (end.year - start.year) * 12 + end.month - start.month >= 24:
        raise HTTPException(status_code=422, detail="Pick at most 24 months")
    AccountsService(db).ensure_chart(society_id)
    db.commit()
    return monthly_by_element(db, society_id, start, end)


@router.get("/expenses-by-element/{society_id}/months")
def expenses_by_element_months(society_id: UUID, element_id: str = Query(..., pattern="^(none|[0-9a-fA-F-]{36})$"),
                               date_from: Optional[date] = None, date_to: Optional[date] = None,
                               db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """One element's spend month by month between two dates (default: the financial year so far), with the ledgers
    behind each month. `element_id` is "none" for the expense ledgers no element covers."""
    assert_society_access(user, society_id)
    today = society_today(db, society_id)
    start = date_from or fiscal_year_start(today)
    end = date_to or today
    if end < start:
        raise HTTPException(status_code=422, detail="The end date can't be before the start date")
    if (end.year - start.year) * 12 + end.month - start.month > 36:
        raise HTTPException(status_code=422, detail="Pick at most three years")
    AccountsService(db).ensure_chart(society_id)
    db.commit()
    try:
        return element_months(db, society_id, element_id, start, end)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.get("/pending-postings/{society_id}")
def pending_postings(society_id: UUID, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """The documents the Accounts banner counts, one by one, with why each is waiting."""
    assert_society_access(user, society_id)
    items = AccountPostings(db).pending_documents(society_id)
    return {"count": len(items), "items": items}


@router.post("/sync/{society_id}")
def sync_postings(society_id: UUID, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Post every bill, payment and vendor bill not yet in the books."""
    assert_society_access(user, society_id)
    counts = AccountPostings(db).sync_society(society_id, user)
    db.commit()
    return counts


# ── Bank reconciliation ───────────────────────────────────────────────────────

class ClearLinesIn(BaseModel):
    entry_ids: List[UUID] = Field(min_length=1, max_length=500)
    cleared_date: date


class UnclearLinesIn(BaseModel):
    entry_ids: List[UUID] = Field(min_length=1, max_length=500)


class ResetIn(BaseModel):
    account_id: Optional[UUID] = None
    date_from: Optional[date] = None
    date_to: Optional[date] = None
    include_ignored: bool = True
    dry_run: bool = False


class MatchLineIn(BaseModel):
    entry_id: UUID


class MatchSelectedIn(BaseModel):
    row_ids: List[UUID] = Field(min_length=1, max_length=200)
    entry_ids: List[UUID] = Field(min_length=1, max_length=200)


class OpeningItemIn(BaseModel):
    account_id: Optional[UUID] = None
    item_date: date
    direction: str = Field(pattern="^(payment|deposit)$")
    amount: Decimal = Field(gt=0)
    reference: Optional[str] = Field(default=None, max_length=100)
    description: Optional[str] = Field(default=None, max_length=300)


class StatementBalanceIn(BaseModel):
    account_id: Optional[UUID] = None
    as_on: date
    balance: Decimal


class BookRowIn(BaseModel):
    account_id: UUID                       # the ledger the money belongs to (bank charges, interest ...)
    narration: Optional[str] = Field(default=None, max_length=500)


def _statement_row_out(row) -> dict:
    return {
        "id": str(row.id), "txn_date": row.txn_date.isoformat(), "description": row.description,
        "reference": row.reference, "amount": str(row.amount), "direction": row.direction,
        "bank_account_id": str(row.bank_account_id) if row.bank_account_id else None,
        "match_status": row.match_status.value,
        # the line of the books it cleared -- or the opening uncleared item, which the app treats the same way
        "matched_entry_id": str(row.matched_entry_id or row.matched_opening_item_id)
        if (row.matched_entry_id or row.matched_opening_item_id) else None,
        "matched_submission_receipt_number": row.matched_submission.receipt_number if row.matched_submission else None,
        "ignore_reason": row.ignore_reason,
    }


@router.get("/bank-reconciliation/{society_id}")
def bank_reconciliation_statement(society_id: UUID, account_id: Optional[UUID] = None, as_on: Optional[date] = None,
                                  bank_balance: Optional[Decimal] = None,
                                  db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """The Bank Reconciliation Statement of a bank ledger (default: the default bank) as on a date: the balance in the
    books, the payments and deposits the bank has not cleared yet, and the balance the bank statement should show --
    checked against the balance the bank's statement does show (`bank_balance`, else the one stored for that day)."""
    assert_society_access(user, society_id)
    data = BankReconciliationService(db).statement(society_id, account_id, as_on, bank_balance)
    db.commit()                                   # the standard chart, if this was the first visit
    return data


@router.get("/bank-reconciliation/{society_id}/rows")
def bank_reconciliation_rows(society_id: UUID, account_id: Optional[UUID] = None,
                             match_status: Optional[str] = Query(None, pattern="^(unmatched|matched|ignored)$"),
                             skip: int = Query(0, ge=0),
                             limit: int = Query(500, ge=1, le=1000),
                             db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """The imported statement rows of one bank ledger (default: the default bank), each line once."""
    assert_society_access(user, society_id)
    rows = BankReconciliationService(db).rows_for(society_id, account_id, match_status, limit, skip)
    return [_statement_row_out(r) for r in rows]


@router.get("/bank-reconciliation/{society_id}/cleared")
def bank_reconciliation_cleared(society_id: UUID, account_id: Optional[UUID] = None,
                                date_from: Optional[date] = None, date_to: Optional[date] = None,
                                db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    assert_society_access(user, society_id)
    return BankReconciliationService(db).cleared_lines(society_id, account_id, date_from, date_to)


@router.post("/bank-reconciliation/{society_id}/clear", dependencies=[Depends(require_admin_committee)])
def bank_reconciliation_clear(society_id: UUID, data: ClearLinesIn, db: Session = Depends(get_db),
                              user: User = Depends(get_current_user)):
    """Mark lines of a bank ledger as cleared by the bank on a date."""
    assert_society_access(user, society_id)
    return {"cleared": BankReconciliationService(db).clear(society_id, data.entry_ids, data.cleared_date, user)}


@router.post("/bank-reconciliation/{society_id}/unclear", dependencies=[Depends(require_admin_committee)])
def bank_reconciliation_unclear(society_id: UUID, data: UnclearLinesIn, db: Session = Depends(get_db),
                                user: User = Depends(get_current_user)):
    assert_society_access(user, society_id)
    return {"uncleared": BankReconciliationService(db).unclear(society_id, data.entry_ids, user)}


@router.get("/bank-reconciliation/{society_id}/rows/{row_id}/suggestions")
def bank_statement_row_suggestions(society_id: UUID, row_id: UUID, db: Session = Depends(get_db),
                                   user: User = Depends(get_current_user)):
    """The books' lines a statement row could be (same amount, opposite side, not cleared, dated nearby)."""
    assert_society_access(user, society_id)
    return BankReconciliationService(db).suggestions(society_id, row_id)


@router.post("/bank-reconciliation/{society_id}/rows/{row_id}/match", dependencies=[Depends(require_admin_committee)])
def bank_statement_row_match(society_id: UUID, row_id: UUID, data: MatchLineIn, db: Session = Depends(get_db),
                             user: User = Depends(get_current_user)):
    assert_society_access(user, society_id)
    return _statement_row_out(BankReconciliationService(db).confirm_match(society_id, row_id, data.entry_id, user))


@router.post("/bank-reconciliation/{society_id}/rows/{row_id}/unmatch",
             dependencies=[Depends(require_admin_committee)])
def bank_statement_row_unmatch(society_id: UUID, row_id: UUID, db: Session = Depends(get_db),
                               user: User = Depends(get_current_user)):
    assert_society_access(user, society_id)
    return _statement_row_out(BankReconciliationService(db).unmatch(society_id, row_id, user))


@router.post("/bank-reconciliation/{society_id}/rows/{row_id}/unignore",
             dependencies=[Depends(require_admin_committee)])
def bank_statement_row_unignore(society_id: UUID, row_id: UUID, db: Session = Depends(get_db),
                                user: User = Depends(get_current_user)):
    """Bring back a row that was ignored, to match or book it."""
    assert_society_access(user, society_id)
    return _statement_row_out(BankReconciliationService(db).unignore(society_id, row_id, user))


@router.post("/bank-reconciliation/{society_id}/reset", dependencies=[Depends(require_admin_committee)])
def bank_reconciliation_reset(society_id: UUID, data: ResetIn, db: Session = Depends(get_db),
                              user: User = Depends(get_current_user)):
    """Start a bank ledger's reconciliation over (optionally between two dates). Nothing is deleted; use dry_run to see
    what would be undone."""
    assert_society_access(user, society_id)
    return BankReconciliationService(db).reset(society_id, data.account_id, user, data.date_from, data.date_to,
                                               data.include_ignored, data.dry_run)


@router.post("/bank-reconciliation/{society_id}/match-selected", dependencies=[Depends(require_admin_committee)])
def bank_reconciliation_match_selected(society_id: UUID, data: MatchSelectedIn, db: Session = Depends(get_db),
                                       user: User = Depends(get_current_user)):
    """Match the lines of the books and the bank statement rows the treasurer ticked (same side, same total)."""
    assert_society_access(user, society_id)
    return BankReconciliationService(db).match_selected(society_id, data.row_ids, data.entry_ids, user)


@router.get("/bank-reconciliation/{society_id}/opening-items")
def bank_reconciliation_opening_items(society_id: UUID, account_id: Optional[UUID] = None,
                                      db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Cheques issued and deposits made before the books started that the bank had not cleared by then."""
    assert_society_access(user, society_id)
    return BankReconciliationService(db).opening_items(society_id, account_id)


@router.post("/bank-reconciliation/{society_id}/opening-items", status_code=201,
             dependencies=[Depends(require_admin_committee)])
def bank_reconciliation_add_opening_item(society_id: UUID, data: OpeningItemIn, db: Session = Depends(get_db),
                                         user: User = Depends(get_current_user)):
    assert_society_access(user, society_id)
    return BankReconciliationService(db).add_opening_item(
        society_id, data.account_id, data.item_date, data.direction, data.amount, data.reference, data.description, user)


@router.delete("/bank-reconciliation/{society_id}/opening-items/{item_id}", status_code=204,
               dependencies=[Depends(require_admin_committee)])
def bank_reconciliation_delete_opening_item(society_id: UUID, item_id: UUID, db: Session = Depends(get_db),
                                            user: User = Depends(get_current_user)):
    assert_society_access(user, society_id)
    BankReconciliationService(db).delete_opening_item(society_id, item_id, user)
    return Response(status_code=204)


@router.put("/bank-reconciliation/{society_id}/statement-balance", dependencies=[Depends(require_admin_committee)])
def bank_reconciliation_statement_balance(society_id: UUID, data: StatementBalanceIn, db: Session = Depends(get_db),
                                          user: User = Depends(get_current_user)):
    """Keep the closing balance the bank statement shows on a day (a PDF import stores it by itself)."""
    assert_society_access(user, society_id)
    row = BankReconciliationService(db).set_statement_balance(society_id, data.account_id, data.as_on, data.balance, user)
    return {"account_id": str(row.bank_account_id), "as_on": row.as_on.isoformat(), "balance": str(row.balance)}


@router.post("/bank-reconciliation/{society_id}/rows/{row_id}/book", dependencies=[Depends(require_admin_committee)])
def bank_statement_row_book(society_id: UUID, row_id: UUID, data: BookRowIn, db: Session = Depends(get_db),
                            user: User = Depends(get_current_user)):
    """Record a bank-only row (charges, interest, a direct credit) in the books against `account_id`, cleared at once."""
    assert_society_access(user, society_id)
    return _statement_row_out(BankReconciliationService(db).book_row(
        society_id, row_id, data.account_id, user, data.narration))


@router.post("/bank-reconciliation/{society_id}/auto-match", dependencies=[Depends(require_admin_committee)])
def bank_reconciliation_auto_match(society_id: UUID, account_id: Optional[UUID] = None,
                                   db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Match every statement row that can only mean one line of the books; the rest are left for a person."""
    assert_society_access(user, society_id)
    return BankReconciliationService(db).auto_match(society_id, account_id, user)


@router.get("/bank-reconciliation/{society_id}/report/{kind}")
def bank_reconciliation_report(society_id: UUID, kind: str, account_id: Optional[UUID] = None,
                               as_on: Optional[date] = None, date_from: Optional[date] = None,
                               format: str = Query("json", pattern="^(json|pdf|xlsx)$"),
                               db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """The reports the bank is tallied with (kind: brs, uncleared, bank-only, monthly) as on a date, in the shared
    register shape; ?format=pdf prints it, ?format=xlsx gives an Excel sheet."""
    from app.modules.accounts.services.bank_reconciliation_reports import BankReconciliationReports, register_xlsx
    assert_society_access(user, society_id)
    reg = BankReconciliationReports(db).build(kind, society_id, account_id, as_on, date_from)
    db.commit()                                   # the standard chart, if this was the first visit
    name = f"{_slug(reg['title'])}-{reg['as_on']}"
    if format == "pdf":
        return _pdf(render_register_pdf(reg, _society(db, society_id)), f"{name}.pdf")
    if format == "xlsx":
        society = _society(db, society_id)
        return Response(register_xlsx(reg, society.name if society else ""),
                        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        headers={"Content-Disposition": f"attachment; filename={name}.xlsx"})
    return reg


# ── Financial statements & year-end closing ───────────────────────────────────

class CloseYearRequest(BaseModel):
    reserve_pct: Decimal = Field(default=Decimal(0), ge=0, le=100)
    notes: Optional[str] = None


class ReopenYearRequest(BaseModel):
    reason: str = Field(min_length=3)


@router.get("/reports/{society_id}/{report}")
def financial_report(society_id: UUID, report: str, fy: Optional[str] = None,
                     scope: Optional[str] = Query(None, pattern="^(members|society)$"),
                     format: str = Query("json", pattern="^(json|pdf)$"),
                     db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Trial Balance, Income & Expenditure, Balance Sheet, Receipts &
    Payments or Schedule of Funds for a financial year ('2026-27'; default:
    the current one) — as data, or ?format=pdf in the printed format. `scope` (members or society) limits the Trial
    Balance, Income & Expenditure and Receipts & Payments to the residents' vouchers or the society's own."""
    assert_society_access(user, society_id)
    fy = fy or fiscal_year(society_today(db, society_id))
    data = FinancialReports(db, scope=scope).report(society_id, report, fy)
    if format == "pdf":
        society = db.query(Society).filter(Society.id == society_id).first()
        name = REPORTS[report].replace("&", "and").replace(" ", "-")
        return Response(content=render_report_pdf(data, society), media_type="application/pdf",
                        headers={"Content-Disposition": f"inline; filename={name}-FY-{fy}.pdf"})
    return data


@router.get("/maintenance-financial-report/{society_id}", dependencies=[Depends(require_manager_above)])
def maintenance_financial_report(society_id: UUID, date_from: Optional[date] = None, date_to: Optional[date] = None,
                                 db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """The Maintenance & Financial Report as an Excel workbook (Executive Summary, Expense Details, Maintenance Details,
    Other Receipts). Defaults to the current financial year up to today. Names owners, so managers and above only."""
    from app.modules.accounts.services.maintenance_financial_report import build_report, report_xlsx
    assert_society_access(user, society_id)
    today = society_today(db, society_id)
    date_to = date_to or today
    date_from = date_from or fiscal_year_start(date_to)
    if date_from > date_to:
        raise HTTPException(422, "From date is after the to date")
    try:
        data = build_report(db, society_id, date_from, date_to)
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    return Response(report_xlsx(data), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition":
                             f"attachment; filename=Maintenance-Financial-Report-{date_to.strftime('%d-%b-%Y')}.xlsx"})


@router.get("/years/{society_id}")
def financial_years(society_id: UUID, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    assert_society_access(user, society_id)
    years = FinancialReports(db).years(society_id)
    db.commit()
    return years


@router.post("/years/{society_id}/{fy}/close", dependencies=[Depends(require_admin_committee)])
def close_financial_year(society_id: UUID, fy: str, data: CloseYearRequest, db: Session = Depends(get_db),
                         user: User = Depends(get_current_user)):
    """Close the books of a year that is over: transfer income and
    expenditure to the Income & Expenditure Account, carry the chosen share
    of a surplus to the Reserve Fund, and lock the year. Admin and the
    committee only."""
    assert_society_access(user, society_id)
    rec = FinancialReports(db).close_year(society_id, fy, data.reserve_pct, data.notes, user)
    return {"fy": rec.fiscal_year, "surplus": str(rec.surplus), "reserve_transfer": str(rec.reserve_transfer),
            "closing_voucher_id": str(rec.closing_voucher_id) if rec.closing_voucher_id else None}


@router.post("/years/{society_id}/{fy}/reopen", dependencies=[Depends(require_admin_committee)])
def reopen_financial_year(society_id: UUID, fy: str, data: ReopenYearRequest, db: Session = Depends(get_db),
                          user: User = Depends(get_current_user)):
    assert_society_access(user, society_id)
    rec = FinancialReports(db).reopen_year(society_id, fy, data.reason, user)
    return {"fy": rec.fiscal_year, "reopened_at": rec.reopened_at.isoformat()}


# ── Recurring monthly expenses ────────────────────────────────────────────────

def _element_name(db: Session, account) -> Optional[str]:
    if account is None or account.maintenance_element_id is None:
        return None
    from app.modules.billing.models.billing import MaintenanceElement
    el = db.query(MaintenanceElement).filter(MaintenanceElement.id == account.maintenance_element_id).first()
    return el.name if el else None


def _recurring_out(db: Session, r, today_months: int = 0) -> dict:
    return {
        "id": str(r.id), "society_id": str(r.society_id), "name": r.name,
        "expense_account_id": str(r.expense_account_id),
        "expense_account_name": r.expense_account.name if r.expense_account else None,
        "element_name": _element_name(db, r.expense_account),
        "paid_from_id": str(r.paid_from_id) if r.paid_from_id else None,
        "paid_from_name": r.paid_from.name if r.paid_from else None,
        "amount": _amount(r.amount) if r.amount is not None else None,
        "day_of_month": r.day_of_month,
        "start_month": r.start_month.isoformat(),
        "end_month": r.end_month.isoformat() if r.end_month else None,
        "payee": r.payee, "vendor_id": str(r.vendor_id) if r.vendor_id else None,
        "note": r.note, "is_active": r.is_active,
        "due_months": today_months,
    }


@router.post("/recurring-expenses", status_code=201)
def create_recurring_expense(data: RecurringExpenseCreate, request: Request, db: Session = Depends(get_db),
                             user: User = Depends(get_current_user)):
    body = data.model_dump()
    body["society_id"] = resolve_create_society_id(user, data.society_id)
    svc = RecurringExpenseService(db)
    r = svc.create(body, user, request)
    return _recurring_out(db, r, len(svc.due_months(r, svc._today(r.society_id))))


@router.get("/recurring-expenses/{society_id}")
def list_recurring_expenses(society_id: UUID, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    assert_society_access(user, society_id)
    svc = RecurringExpenseService(db)
    today = svc._today(society_id)
    return [_recurring_out(db, r, len(svc.due_months(r, today))) for r in svc.list(society_id)]


@router.get("/recurring-expenses/{society_id}/due")
def recurring_expenses_due(society_id: UUID, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """The months that have come due and nobody has recorded or skipped, oldest first."""
    assert_society_access(user, society_id)
    out = []
    for row in RecurringExpenseService(db).due(society_id):
        r = row["recurring"]
        out.append({
            "recurring_id": str(r.id), "name": r.name, "month": row["month"].isoformat(),
            "due_date": row["due_date"].isoformat(), "days_late": row["days_late"],
            "amount": _amount(r.amount) if r.amount is not None else None,
            "expense_account_id": str(r.expense_account_id),
            "expense_account_name": r.expense_account.name if r.expense_account else None,
            "element_name": _element_name(db, r.expense_account),
            "paid_from_id": str(r.paid_from_id) if r.paid_from_id else None,
            "payee": r.payee, "vendor_id": str(r.vendor_id) if r.vendor_id else None,
        })
    return out


@router.patch("/recurring-expenses/{recurring_id}")
def update_recurring_expense(recurring_id: UUID, data: RecurringExpenseUpdate, request: Request,
                             db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    svc = RecurringExpenseService(db)
    r = svc.update(recurring_id, data.model_dump(exclude_unset=True), user, request)
    return _recurring_out(db, r, len(svc.due_months(r, svc._today(r.society_id))))


@router.post("/recurring-expenses/{recurring_id}/record", status_code=201)
def record_recurring_expense(recurring_id: UUID, data: RecurringRecordIn, request: Request,
                             db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Record a due month as a payment voucher."""
    v = RecurringExpenseService(db).record(recurring_id, data.model_dump(), user, request)
    return _voucher_out(v)


@router.post("/recurring-expenses/{recurring_id}/skip")
def skip_recurring_expense(recurring_id: UUID, data: RecurringSkipIn, request: Request,
                           db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    RecurringExpenseService(db).skip(recurring_id, data.month, data.reason, user, request)
    return {"skipped": first_of(data.month).isoformat()}


# ── Petty cash ────────────────────────────────────────────────────────────────

class PettyCashSettingsIn(BaseModel):
    """Only fields sent change; send null to clear one."""
    float_amount: Optional[Decimal] = Field(default=None, ge=0, **MONEY)
    expense_limit: Optional[Decimal] = Field(default=None, ge=0, **MONEY)
    custodian_name: Optional[str] = Field(default=None, max_length=150)


class PettyCashTopUpIn(BaseModel):
    society_id: UUID
    amount: Decimal = Field(gt=0, **MONEY)
    voucher_date: Optional[date] = None                 # default: today
    from_account_id: Optional[UUID] = None              # default: the society's default bank
    reference: Optional[str] = Field(default=None, max_length=100)
    note: Optional[str] = None


class PettyCashItemIn(BaseModel):
    expense_account_id: UUID
    amount: Decimal = Field(gt=0, **MONEY)
    note: Optional[str] = None


class PettyCashExpensesIn(BaseModel):
    society_id: UUID
    voucher_date: Optional[date] = None                 # default: today
    reference: Optional[str] = Field(default=None, max_length=100)
    items: List[PettyCashItemIn] = Field(min_length=1, max_length=50)


class PettyCashCountIn(BaseModel):
    society_id: UUID
    counted_amount: Decimal = Field(ge=0, **MONEY)
    count_date: Optional[date] = None                   # default: today
    note: Optional[str] = None


@router.get("/petty-cash/{society_id}")
def petty_cash_overview(society_id: UUID, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """The petty cash box: what the books say is in it, what is free to spend, the float and the limit."""
    assert_society_access(user, society_id)
    return PettyCashService(db).overview(society_id)


@router.put("/petty-cash/{society_id}/settings", dependencies=[Depends(require_admin_committee)])
def petty_cash_settings(society_id: UUID, data: PettyCashSettingsIn, request: Request, db: Session = Depends(get_db),
                        user: User = Depends(get_current_user)):
    assert_society_access(user, society_id)
    PettyCashService(db).update_settings(society_id, data.model_dump(exclude_unset=True), user, request)
    return PettyCashService(db).overview(society_id)


@router.post("/petty-cash/top-up", status_code=201)
def petty_cash_top_up(data: PettyCashTopUpIn, request: Request, db: Session = Depends(get_db),
                      user: User = Depends(get_current_user)):
    """Move money from the bank into the petty cash box (a Contra voucher)."""
    assert_society_access(user, data.society_id)
    v = PettyCashService(db).top_up(data.society_id, data.model_dump(), user, request)
    return _voucher_out(v)


@router.post("/petty-cash/expenses", status_code=201)
def petty_cash_expenses(data: PettyCashExpensesIn, request: Request, db: Session = Depends(get_db),
                        user: User = Depends(get_current_user)):
    """A day's petty expenses as one Payment voucher: each against its own expense head, all paid from petty cash.
    It follows the society's usual approval rule for payments."""
    assert_society_access(user, data.society_id)
    v = PettyCashService(db).spend(data.society_id, data.model_dump(), user, request)
    return _voucher_out(v)


@router.post("/petty-cash/counts", status_code=201)
def petty_cash_count(data: PettyCashCountIn, request: Request, db: Session = Depends(get_db),
                     user: User = Depends(get_current_user)):
    """Record the cash counted in the box; the answer says whether it tallies with the books."""
    assert_society_access(user, data.society_id)
    row = PettyCashService(db).count(data.society_id, data.model_dump(), user, request)
    return PettyCashService._count_out(row)


@router.get("/petty-cash/{society_id}/counts")
def petty_cash_counts(society_id: UUID, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    assert_society_access(user, society_id)
    return PettyCashService(db).counts(society_id)
