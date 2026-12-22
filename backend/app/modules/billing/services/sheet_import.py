"""Load a society's maintenance sheet (the budget its committee approved) onto its charge heads.

The sheet is read from a CSV or Excel file: a table with a head-name column ("Expense / Fund Head") and an annual
and/or monthly amount column, the amounts being the society's totals. Reading stops at the table's TOTAL row, so
any block below it (tower parking, notes) is ignored. Each row is matched to one of the society's maintenance elements
by name; nothing is guessed that is not close, and rows that match nothing are listed, never dropped silently.

How a matched row is billed (all of it future bills only; bills already generated are never recalculated):

  fund elements (repair / sinking / major repair / reserve ...)   a fixed rupee amount per flat per month:
                                                                  annual / 12 / flats, as the sheet's own per-flat column
  every other head                                                the annual budget, split equally over the flats

Amounts are taken from the sheet only: no element default is used or changed. A head that already exists for the
element is updated; otherwise one is created. The file is read again on apply, so what is applied is exactly what the
preview showed."""
import csv
import difflib
import io
import re
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import Dict, List, Optional
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.core.tenant_scope import assert_society_access
from app.models.flat import Flat
from app.models.user import User
from app.modules.accounts.models.accounts import Account
from app.modules.accounts.services.chart_of_accounts import link_default_elements, seed_society_defaults
from app.modules.billing.models.billing import ChargeBasis, MaintenanceChargeConfig, MaintenanceElement
from app.modules.billing.services.credit_ledger import FUND_CODES
from app.modules.billing.services.standard_elements import seed_standard_elements

MAX_BYTES = 2 * 1024 * 1024
MAX_ROWS = 200
CENT = Decimal("0.01")
ZERO = Decimal(0)

# Ordered: the first pattern that matches the sheet's wording wins, so the specific ones come first.
ALIASES = [
    (r"major\s+repair", "major_repair_fund"),
    (r"sinking", "sinking_fund"),
    (r"repair", "repair_fund"),
    (r"reserve", "reserve_fund"),
    (r"contingency", "contingency_fund"),
    (r"education", "education_fund"),
    (r"main\s*gate", "main_gate_security"),
    (r"security", "security"),
    (r"house\s*keeping", "housekeeping"),
    (r"electric", "common_electricity"),
    (r"\blifts?\b", "lift_maintenance"),
    (r"\bgym\b", "gym_maintenance"),
    (r"cctv", "cctv"),
    (r"\bfire\b", "fire_safety"),
    (r"\bac\b|air\s*condition", "ac_maintenance"),
    (r"legal", "legal_charges"),
    (r"water", "water_charges"),
    (r"audit", "audit_charges"),
    (r"petty", "petty_cash"),
    (r"property\s*tax", "property_tax"),
    (r"insurance", "insurance"),
    (r"lease|\bna\s*tax", "lease_rent_na_tax"),
    (r"amenit|club", "amenities"),
]
HEAD_HEADERS = ("expense", "head", "particular", "description", "item")
ANNUAL_HEADERS = ("annual amount", "annual", "yearly", "per annum")
MONTHLY_HEADERS = ("monthly amount", "monthly", "per month")

# An expense ledger moves to its own element only while it still points at Service Charges (or at nothing).
RELINK = {"audit_fees": "audit_charges", "legal_fees": "legal_charges", "office_expenses": "petty_cash"}


def _norm(text) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9]+", " ", str(text or "").lower())).strip()


def _amount(value) -> Optional[Decimal]:
    if value is None:
        return None
    text = str(value).replace(",", "").replace("₹", "").replace("Rs.", "").replace("Rs", "").strip()
    if not text or text in ("-", "–"):
        return None
    try:
        return Decimal(text).quantize(CENT)
    except (InvalidOperation, ValueError):
        raise ValueError(f"'{value}' is not a number")


@dataclass
class SheetRow:
    line: int
    label: str
    annual: Optional[Decimal] = None
    monthly: Optional[Decimal] = None


# ── Reading the file ─────────────────────────────────────────────────────────

def _cells(data: bytes, filename: str) -> List[List]:
    name = (filename or "").lower()
    if name.endswith((".xlsx", ".xlsm")) or data[:2] == b"PK":
        from openpyxl import load_workbook
        try:
            book = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        except Exception:
            raise HTTPException(422, "This Excel file could not be read. Save it as .xlsx or CSV and try again")
        sheet = book.worksheets[0]            # the first sheet is the calculation; further tabs are not read
        return [list(r) for r in sheet.iter_rows(values_only=True)]
    if name.endswith(".xls"):
        raise HTTPException(422, "Old .xls files are not supported: save the sheet as .xlsx or CSV")
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise HTTPException(422, "This file is neither an Excel (.xlsx) file nor a CSV in UTF-8")
    return [list(r) for r in csv.reader(io.StringIO(text))]


def read_sheet(data: bytes, filename: str) -> List[SheetRow]:
    if len(data) > MAX_BYTES:
        raise HTTPException(413, "The file is too large")
    grid = _cells(data, filename)
    header_at, cols = None, {}
    for i, row in enumerate(grid[:40]):
        names = [_norm(c) for c in row]
        short = lambda n: n and len(n) <= 40                      # a title or a note is not a column heading   # noqa: E731
        head = next((j for j, n in enumerate(names) if short(n) and any(h in n for h in HEAD_HEADERS)), None)
        ann = next((j for j, n in enumerate(names) if short(n) and any(n.startswith(h) for h in ANNUAL_HEADERS)
                    and "per flat" not in n and "per sq" not in n), None)
        mon = next((j for j, n in enumerate(names) if short(n) and any(n.startswith(h) for h in MONTHLY_HEADERS)
                    and "per flat" not in n and "per sq" not in n), None)
        if head is not None and (ann is not None or mon is not None) and head not in (ann, mon):
            header_at, cols = i, {"head": head, "annual": ann, "monthly": mon}
            break
    if header_at is None:
        raise HTTPException(422, "Could not find the table: it needs a head column (e.g. 'Expense / Fund Head') and an "
                                 "'Annual Amount' or 'Monthly Amount' column")
    rows: List[SheetRow] = []
    for i in range(header_at + 1, len(grid)):
        row = grid[i]
        cell = lambda key: row[cols[key]] if cols.get(key) is not None and cols[key] < len(row) else None   # noqa: E731
        label = str(cell("head") or "").strip()
        if _norm(label) in ("total", "grand total", "sub total", "subtotal"):
            break                                          # everything below the total is not part of the budget
        if not label:
            if rows and all(c in (None, "") for c in row):
                break                                      # the blank line that ends the table
            continue
        try:
            annual, monthly = _amount(cell("annual")), _amount(cell("monthly"))
        except ValueError as e:
            rows.append(SheetRow(i + 1, label))
            rows[-1].annual = rows[-1].monthly = None
            rows[-1].label = f"{label}\u0000{e}"           # carried to the preview as that row's error
            continue
        if annual is None and monthly is None:
            continue                                       # a heading or note row inside the table
        rows.append(SheetRow(i + 1, label, annual, monthly))
        if len(rows) > MAX_ROWS:
            raise HTTPException(422, f"More than {MAX_ROWS} rows")
    if not rows:
        raise HTTPException(422, "The table has no rows with an amount")
    return rows


# ── Matching and working out each head ───────────────────────────────────────

def match_element(label: str, elements: Dict[str, MaintenanceElement]) -> tuple:
    """(element or None, how). Exact name first, then the wording patterns, then a close spelling of an element name."""
    text = _norm(label)
    by_name = {_norm(e.name): e for e in elements.values()}
    if text in by_name:
        return by_name[text], "name"
    for pattern, code in ALIASES:
        if re.search(pattern, text) and code in elements:
            return elements[code], "wording"
    close = difflib.get_close_matches(text, list(by_name), n=1, cutoff=0.82)
    if close:
        return by_name[close[0]], "spelling"
    return None, ""


def _is_fund(el: MaintenanceElement) -> bool:
    if el.is_fund_contribution is not None:
        return bool(el.is_fund_contribution)
    return el.code in FUND_CODES or "fund" in (el.name or "").lower()


def _label(basis, amount) -> str:
    b = basis.value if hasattr(basis, "value") else basis
    if amount is None:
        return "amount not set"
    return f"₹{Decimal(amount):,.2f} " + ("per flat per month" if b == "fixed" else "a year, split equally")


@dataclass
class Plan:
    rows: List[dict] = field(default_factory=list)
    flats: int = 0
    total_monthly: Decimal = ZERO
    relinks: List[dict] = field(default_factory=list)


def _seed(db: Session, society_id: UUID) -> None:
    seed_society_defaults(db, society_id)
    seed_standard_elements(db, society_id)
    link_default_elements(db, society_id)
    db.flush()


def _relink(db: Session, society_id: UUID, elements: Dict[str, MaintenanceElement], plan: Plan) -> List[Account]:
    out = []
    service = elements.get("service_charges")
    for key, code in RELINK.items():
        acct = db.query(Account).filter(Account.society_id == society_id, Account.system_key == key).first()
        target = elements.get(code)
        if acct is None or target is None or acct.maintenance_element_id == target.id:
            continue
        if acct.maintenance_element_id is None or (service is not None and acct.maintenance_element_id == service.id):
            plan.relinks.append({"ledger": acct.name, "element": target.name})
            out.append((acct, target))
    return out


def build_plan(db: Session, society_id: UUID, rows: List[SheetRow]) -> tuple:
    """(plan, [(row dict, element, basis, amount, name)]) - nothing is written."""
    flats = db.query(Flat).filter(Flat.wing.has(society_id=society_id), Flat.is_active == True).count()  # noqa: E712
    if flats == 0:
        raise HTTPException(422, "This society has no active flats, so a per-flat amount cannot be worked out")
    # Switched-off elements are matched too: a head on the sheet is a head to bill, so applying switches its element on.
    elements = {e.code: e for e in db.query(MaintenanceElement).filter(MaintenanceElement.society_id == society_id)}
    heads = {}
    for h in db.query(MaintenanceChargeConfig).filter(
            MaintenanceChargeConfig.society_id == society_id, MaintenanceChargeConfig.is_active == True,  # noqa: E712
            MaintenanceChargeConfig.element_id.isnot(None)).order_by(MaintenanceChargeConfig.created_at):
        heads.setdefault(h.element_id, h)

    plan, todo, seen = Plan(flats=flats), [], {}
    for r in rows:
        label, _, problem = r.label.partition("\u0000")
        out = {"line": r.line, "label": label, "element_code": None, "element_name": None, "basis": None,
               "amount": None, "per_flat_month": None, "action": "skip", "current": None, "note": None}
        plan.rows.append(out)
        if problem:
            out["note"] = problem
            continue
        element, how = match_element(label, elements)
        if element is None:
            out["note"] = "No maintenance element matches this name. Add the element, then import again"
            continue
        if element.code in seen:
            out["note"] = f"Another row ({seen[element.code]}) already sets {element.name}"
            continue
        seen[element.code] = label
        annual = r.annual if r.annual is not None else (r.monthly * 12).quantize(CENT)
        notes = []
        if r.annual is not None and r.monthly is not None and abs(r.annual - r.monthly * 12) > Decimal(1):
            notes.append(f"annual ({r.annual:,.2f}) is not 12 × monthly ({r.monthly:,.2f}); the annual amount is used")
        if how == "spelling":
            notes.append(f"read as {element.name}")
        if not element.is_active:
            notes.append("the element is switched off; importing switches it on")
        if annual <= 0:
            out["note"] = "The amount must be more than zero"
            continue
        if _is_fund(element):
            basis, amount = ChargeBasis.FIXED, (annual / 12 / flats).quantize(CENT)
            per_flat = amount
        else:
            basis, amount = ChargeBasis.BUDGET_EQUAL, annual
            per_flat = (annual / 12 / flats).quantize(CENT)
        head = heads.get(element.id)
        same = (head is not None and (head.basis or ChargeBasis.FIXED) == basis
                and head.default_amount is not None and Decimal(head.default_amount) == amount
                and not head.auto_from_expenses and not head.parking_zone_id and element.is_active)
        if head is not None and head.parking_zone_id:
            out["note"] = "This head is billed to a parking zone: set it in Parking billing"
            continue
        out.update(element_code=element.code, element_name=element.name, basis=basis.value, amount=str(amount),
                   per_flat_month=str(per_flat),
                   action="unchanged" if same else ("update" if head is not None else "create"),
                   current=_label(head.basis, head.default_amount) if head is not None else None,
                   note="; ".join(notes) or None)
        plan.total_monthly += per_flat * flats
        tidy = label.strip() if label.strip() != label.strip().lower() else label.strip().title()
        name = tidy if how == "wording" else element.name
        todo.append((out, element, basis, amount, name, head))
    return plan, todo


def import_sheet(db: Session, society_id: UUID, data: bytes, filename: str, apply: bool, user: User) -> dict:
    from app.core.dependencies import _user_has_permission
    from app.modules.billing.services.billing_service import BillingService
    assert_society_access(user, society_id)
    rows = read_sheet(data, filename)
    # A preview seeds the standard elements it needs inside a savepoint and throws them away again: it writes nothing.
    savepoint = None if apply else db.begin_nested()
    _seed(db, society_id)                       # the standard elements and ledgers the society lacks (rolled back on a preview)
    plan, todo = build_plan(db, society_id, rows)
    elements = {e.code: e for e in db.query(MaintenanceElement).filter(MaintenanceElement.society_id == society_id)}
    pending_links = _relink(db, society_id, elements, plan)
    can_classify = _user_has_permission(user, "admin_committee")
    changed = 0
    if apply:
        svc = BillingService(db)
        for out, element, basis, amount, name, head in todo:
            if out["action"] == "unchanged":
                continue
            if not element.is_active:
                svc.update_element(element.id, {"is_active": True}, user)
            values = {"name": name, "basis": basis, "default_amount": amount, "is_service_charge": element.is_service_charge,
                      "auto_from_expenses": False}
            if head is None:
                svc.create_charge_config({"society_id": society_id, "element_id": element.id, **values}, user)
            else:
                svc.update_charge_config(head.id, values, user)
            changed += 1
        if can_classify:
            for acct, target in pending_links:
                acct.maintenance_element_id = target.id
        db.commit()
    result = {
        "applied": apply, "flats": plan.flats, "rows": plan.rows, "changed": changed,
        "total_monthly": str(plan.total_monthly.quantize(CENT)),
        "total_per_flat_month": str((plan.total_monthly / plan.flats).quantize(CENT)),
        "ledger_links": plan.relinks if can_classify else [],
        "ledger_links_need_admin": bool(plan.relinks) and not can_classify,
        "summary": {s: sum(1 for r in plan.rows if r["action"] == s) for s in ("create", "update", "unchanged", "skip")},
    }
    if savepoint is not None:
        savepoint.rollback()
    return result
