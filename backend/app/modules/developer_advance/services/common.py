"""Shared helpers of the developer-advance module: money, periods, the approval history and the audit trail."""
import calendar
from datetime import date, datetime
from decimal import Decimal
from typing import Optional
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.models.audit_log import AuditAction
from app.models.user import User
from app.modules.developer_advance.models.developer_advance import DeveloperAdvanceEvent
from app.services.audit_service import AuditService

ZERO = Decimal("0.00")
CENT = Decimal("0.01")
MAX_AMOUNT = Decimal("100000000")
MODULE = "developer_advance"


def money(v) -> Decimal:
    return Decimal(str(v if v is not None else 0)).quantize(CENT)


def first_of_month(d: date) -> date:
    return date(d.year, d.month, 1)


def last_of_month(d: date) -> date:
    return date(d.year, d.month, calendar.monthrange(d.year, d.month)[1])


def parse_month(text) -> date:
    """'2026-07', '07/2026', 'Jul 2026', '2026-07-15' or a date → the first day of that month."""
    if isinstance(text, datetime):
        return first_of_month(text.date())
    if isinstance(text, date):
        return first_of_month(text)
    t = str(text or "").strip()
    if not t:
        raise ValueError("Period is required")
    for fmt in ("%Y-%m-%d", "%Y-%m", "%Y/%m", "%m/%Y", "%m-%Y", "%b %Y", "%B %Y", "%b %y", "%B %y", "%d/%m/%Y",
                "%d-%m-%Y", "%d-%b-%Y", "%d-%b-%y", "%b-%Y", "%b-%y", "%B-%Y", "%B-%y"):
        try:
            return first_of_month(datetime.strptime(t, fmt).date())
        except ValueError:
            continue
    raise ValueError(f"'{t}' is not a month (use 2026-07)")


def parse_date(text) -> date:
    if isinstance(text, datetime):
        return text.date()
    if isinstance(text, date):
        return text
    t = str(text or "").strip()
    if not t:
        raise ValueError("Date is required")
    for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y", "%d %b %Y", "%d %B %Y", "%d-%b-%Y",
                "%d-%b-%y", "%d %b %y", "%d/%m/%y", "%d-%m-%y", "%d.%m.%y", "%b %d, %Y", "%B %d, %Y"):
        try:
            return datetime.strptime(t, fmt).date()
        except ValueError:
            continue
    raise ValueError(f"'{t}' is not a date (use 2026-07-15, or 15-Jul-2026, or 15/07/2026 as day/month/year)")


def parse_amount(text, *, allow_zero: bool = False) -> Decimal:
    from decimal import InvalidOperation
    if text is None or str(text).strip() == "":
        raise ValueError("Amount is required")
    try:
        value = Decimal(str(text).replace(",", "").replace("₹", "").strip()).quantize(CENT)
    except (InvalidOperation, ValueError):
        raise ValueError("Amount must be a number")
    if value < 0 or (value == 0 and not allow_zero) or value > MAX_AMOUNT:
        raise ValueError("Amount must be more than zero" if not allow_zero else "Amount cannot be negative")
    return value


def record_event(db: Session, society_id: UUID, entity_type: str, entity_id: UUID, action: str, user: Optional[User],
                 from_status: Optional[str] = None, to_status: Optional[str] = None, note: Optional[str] = None) -> None:
    """The approval / workflow history: who did what to which record, from which status to which, and why."""
    db.add(DeveloperAdvanceEvent(society_id=society_id, entity_type=entity_type, entity_id=entity_id, action=action,
                                 from_status=from_status, to_status=to_status, note=note,
                                 user_id=user.id if user else None))


def audit(db: Session, action: AuditAction, entity_type: str, entity_id, user: Optional[User], request=None,
          new_values: Optional[dict] = None, old_values: Optional[dict] = None, notes: Optional[str] = None) -> None:
    """An audit-log row in the caller's own transaction. (AuditService.log commits, which would end the operation's
    all-or-nothing transaction half way, so the row is added here and committed or rolled back with the operation.)"""
    from app.models.audit_log import AuditLog
    from app.services.audit_service import _jsonable
    db.add(AuditLog(
        user_id=user.id if user else None, user_email=user.email if user else None, action=action, module=MODULE,
        entity_id=str(entity_id) if entity_id else None, entity_type=entity_type, old_values=_jsonable(old_values),
        new_values=_jsonable(new_values), notes=notes, ip_address=AuditService._get_ip(request),
        user_agent=AuditService._get_ua(request)))


def society_scope(user: User, society_id: Optional[UUID]) -> UUID:
    """The society a request works on. A society-scoped caller works on their own, and naming another is refused; a
    platform admin must name one."""
    from app.core.tenant_scope import resolve_create_society_id
    return resolve_create_society_id(user, society_id)


def flat_label(flat) -> str:
    if flat is None:
        return ""
    wing = getattr(flat, "wing", None)
    return f"{wing.name}-{flat.flat_number}" if wing is not None else str(flat.flat_number)


def require(cond: bool, message: str, code: int = 422) -> None:
    if not cond:
        raise HTTPException(code, message)
