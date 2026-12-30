"""Society Gmail settings for bill email, and emailing one bill.

Who may do what is checked here by role and platform-admin flag, not by the editable `admin` permissions:
view: manager and above of the society; save and test: its Society Admin or a platform admin;
remove: its Society Admin only.
Sending, retrying and reading the send history: manager and above of the society, or a platform admin.
"""
from datetime import datetime
from typing import List, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import Field, SecretStr, field_validator
from sqlalchemy.orm import Session

from app.core.dependencies import _user_has_permission, get_current_user
from app.db.session import get_db
from app.models.society import Society
from app.models.user import User
from app.modules.billing.models.billing import BillingCycle
from app.modules.billing.services import bill_email as service
from app.modules.billing.services import bill_email_send as sending
from app.schemas import validators as val
from app.schemas.common import OrmBase

router = APIRouter(prefix="/billing", tags=["Bill Email"])


class EmailSettingsSave(OrmBase):
    gmail_address: str
    sender_name: str = Field(max_length=120)
    reply_to: Optional[str] = None
    app_password: Optional[SecretStr] = None          # write-only; left out keeps the stored one
    is_enabled: Optional[bool] = None
    daily_limit: Optional[int] = Field(default=None, ge=1, le=2000)

    _reply_to = field_validator("reply_to", mode="before")(val.email)

    @field_validator("gmail_address", mode="before")
    @classmethod
    def _address(cls, v):
        v = val.email(v)
        if v is None or not v.isascii():
            raise ValueError("Enter the Gmail or Google Workspace address")
        return v

    @field_validator("sender_name", mode="before")
    @classmethod
    def _sender(cls, v):
        v = val.text(v)                               # collapses line breaks, so none reaches a mail header
        if v is None or not v.isprintable():
            raise ValueError("Enter the name residents will see as the sender")
        return v

    @field_validator("app_password")
    @classmethod
    def _password(cls, v):
        if v is None:
            return None
        value = "".join(v.get_secret_value().split())     # Google shows it in groups of four
        if not value:
            return None
        if len(value) != 16 or not (value.isascii() and value.isalnum()):
            raise ValueError("An App Password is the 16-character code Google creates, not your normal password")
        return SecretStr(value)


class EmailSettingsOut(OrmBase):
    configured: bool
    gmail_address: Optional[str] = None
    sender_name: Optional[str] = None
    reply_to: Optional[str] = None
    is_enabled: bool = False
    daily_limit: int = 400
    has_password: bool = False
    last_test_at: Optional[datetime] = None
    last_test_ok: Optional[bool] = None
    last_test_error: Optional[str] = None


class EmailTestOut(OrmBase):
    ok: bool
    stage: Optional[str] = None           # where it failed: connect, tls, login or send
    message: str
    tested_at: datetime


def _is_society_admin(user: User, society_id: UUID) -> bool:
    return user.society_id == society_id and any(ur.role and ur.role.name == "Society Admin" for ur in user.user_roles)


def _require(allowed: bool, db: Session, society_id: UUID, detail: str) -> None:
    if not allowed:
        raise HTTPException(403, detail)
    if db.get(Society, society_id) is None:
        raise HTTPException(404, "Society not found")


def _out(row) -> EmailSettingsOut:
    if row is None:
        return EmailSettingsOut(configured=False)
    return EmailSettingsOut(configured=True, has_password=bool(row.app_password_encrypted), **{
        f: getattr(row, f) for f in ("gmail_address", "sender_name", "reply_to", "is_enabled", "daily_limit",
                                     "last_test_at", "last_test_ok", "last_test_error")})


@router.get("/email-settings/{society_id}", response_model=EmailSettingsOut)
def read_email_settings(society_id: UUID, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    _require(user.is_superadmin or (user.society_id == society_id and _user_has_permission(user, "manager_above")),
             db, society_id, "Only the society's office can view its mail settings")
    return _out(service.get_settings(db, society_id))


@router.put("/email-settings/{society_id}", response_model=EmailSettingsOut)
def save_email_settings(society_id: UUID, data: EmailSettingsSave, request: Request,
                        db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    _require(user.is_superadmin or _is_society_admin(user, society_id), db, society_id,
             "Only the Society Admin can change the mail account")
    password = data.app_password.get_secret_value() if data.app_password else None
    return _out(service.save_settings(
        db, user, request, society_id, gmail_address=data.gmail_address, sender_name=data.sender_name,
        reply_to=data.reply_to, app_password=password, is_enabled=data.is_enabled, daily_limit=data.daily_limit))


@router.delete("/email-settings/{society_id}", status_code=204)
def remove_email_settings(society_id: UUID, request: Request,
                          db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    _require(not user.is_superadmin and _is_society_admin(user, society_id), db, society_id,
             "Only the Society Admin can remove the mail account")
    service.remove_settings(db, user, request, society_id)


@router.post("/email-settings/{society_id}/test", response_model=EmailTestOut)
def test_email_settings(society_id: UUID, request: Request,
                        db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    _require(user.is_superadmin or _is_society_admin(user, society_id), db, society_id,
             "Only the Society Admin can test the mail account")
    return service.test_connection(db, user, request, society_id)


# ── emailing bills ───────────────────────────────────────────────────────────

class BillEmailSend(OrmBase):
    """Empty for a first send. A resend names the send it repeats, says why, and confirms."""
    resend_of: Optional[UUID] = None
    reason: Optional[str] = Field(default=None, max_length=300)
    confirm: bool = False


class BulkEmailSend(OrmBase):
    wing_id: Optional[UUID] = None
    bill_ids: Optional[List[UUID]] = None            # only these bills of the cycle


class BulkEmailOut(OrmBase):
    batch_id: UUID
    queued: int
    skipped: int
    left_alone: int                                  # sent, waiting or failed already


class SkippedBillOut(OrmBase):
    bill_id: UUID
    invoice_number: str
    flat_label: str
    reason: str


class BulkEmailPreviewOut(OrmBase):
    to_send: int
    waiting: int
    failed: int
    unconfirmed: int
    sent: int
    skipped: List[SkippedBillOut]
    daily_limit: int
    used_today: int
    over_limit: int                                  # how many would wait for tomorrow
    enabled: bool


class BillEmailLogOut(OrmBase):
    id: UUID
    bill_id: Optional[UUID] = None
    invoice_number: str
    flat_label: Optional[str] = None
    resident_id: Optional[UUID] = None
    recipient_name: Optional[str] = None
    recipient_email: Optional[str] = None
    recipient_basis: Optional[str] = None
    fallback_reason: Optional[str] = None
    skip_reason: Optional[str] = None
    status: str
    send_no: Optional[int] = None
    resend_of_id: Optional[UUID] = None
    resend_reason: Optional[str] = None
    attempts: int
    error_code: Optional[str] = None
    error_message: Optional[str] = None
    sent_at: Optional[datetime] = None
    created_at: datetime


def _office(user: User) -> Optional[UUID]:
    """The society whose bills this person may email; None for a platform admin, who may email any."""
    if user.is_superadmin:
        return None
    if user.society_id is None or not _user_has_permission(user, "manager_above"):
        raise HTTPException(403, "Only the society's office can email bills")
    return user.society_id


def _one(db: Session, log_id: UUID) -> dict:
    db.expire_all()
    row = db.get(sending.BillEmailLog, log_id)
    return sending.log_rows(db, row.society_id, log_id=log_id)[0]


@router.post("/bills/{bill_id}/email", response_model=BillEmailLogOut)
def email_bill(bill_id: UUID, request: Request, data: Optional[BillEmailSend] = None,
               db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    society_id = _office(user)
    data = data or BillEmailSend()
    reason = (data.reason or "").strip() or None
    if data.resend_of is not None and not (data.confirm and reason):
        raise HTTPException(422, "Confirm the resend and say why the bill is being sent again")
    return _one(db, sending.send_bill(db, user, request, bill_id, society_id,
                                      resend_of=data.resend_of, reason=reason))


@router.post("/email-logs/{log_id}/retry", response_model=BillEmailLogOut)
def retry_bill_email(log_id: UUID, request: Request,
                     db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return _one(db, sending.retry(db, user, request, log_id, _office(user)))


@router.get("/cycles/{cycle_id}/email-log", response_model=List[BillEmailLogOut])
def bill_email_log(cycle_id: UUID, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    society_id = _office(user)
    cycle = db.get(BillingCycle, cycle_id)
    if cycle is None or (society_id is not None and cycle.society_id != society_id):
        raise HTTPException(404, "Billing cycle not found")
    sending.expire_abandoned(db, cycle.society_id)
    return sending.log_rows(db, cycle.society_id, cycle_id=cycle_id)


def _cycle(db: Session, user: User, cycle_id: UUID) -> BillingCycle:
    """The cycle, if this person's office may email it."""
    society_id = _office(user)
    cycle = db.get(BillingCycle, cycle_id)
    if cycle is None or (society_id is not None and cycle.society_id != society_id):
        raise HTTPException(404, "Billing cycle not found")
    return cycle


@router.get("/cycles/{cycle_id}/email-preview", response_model=BulkEmailPreviewOut)
def bulk_email_preview(cycle_id: UUID, wing_id: Optional[UUID] = None, db: Session = Depends(get_db),
                       user: User = Depends(get_current_user)):
    """How many bills a bulk send would queue, how many it would skip and why. Sends nothing."""
    return sending.preview(db, _cycle(db, user, cycle_id), wing_id)


@router.post("/cycles/{cycle_id}/email", response_model=BulkEmailOut)
def email_cycle(cycle_id: UUID, request: Request, data: Optional[BulkEmailSend] = None,
                db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Queue the cycle's bills (one wing with `wing_id`); the background sender delivers them."""
    data = data or BulkEmailSend()
    return sending.queue_cycle(db, user, request, _cycle(db, user, cycle_id), data.wing_id, data.bill_ids)


@router.post("/cycles/{cycle_id}/email/retry-failed", response_model=BulkEmailOut)
def retry_failed_emails(cycle_id: UUID, request: Request, data: Optional[BulkEmailSend] = None,
                        db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    data = data or BulkEmailSend()
    return sending.retry_failed(db, user, request, _cycle(db, user, cycle_id), data.wing_id)
