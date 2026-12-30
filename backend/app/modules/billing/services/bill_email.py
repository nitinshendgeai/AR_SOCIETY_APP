"""A society's own Gmail account for emailing bills: saving, removing and testing it.

The App Password is stored only as ciphertext (app.core.secret_box). It never appears in a response, a log line, an
audit entry or an error message. Every change and every test writes an audit entry, or does not happen.
"""
from datetime import datetime, timedelta
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.utils import formataddr
from typing import Optional
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.core import secret_box
from app.models.audit_log import AuditAction
from app.modules.billing.models.email import BillEmailLog, SocietyEmailSettings
from app.services.audit_service import AuditService
from app.services.email_service import AccountDeliveryError, EmailService

GMAIL_HOST, GMAIL_PORT = "smtp.gmail.com", 587      # fixed: a user-chosen host would let the server be aimed anywhere
TEST_INTERVAL = timedelta(seconds=60)

_STAGE_MESSAGES = {
    "connect": "Could not connect to Gmail from the server.",
    "tls": "A secure connection to Gmail could not be verified.",
    "login": "Gmail did not accept the address and App Password.",
    "send": "Gmail accepted the login but refused the test message.",
}
_AUDITED = ("gmail_address", "sender_name", "reply_to", "is_enabled", "daily_limit")


def get_settings(db: Session, society_id: UUID) -> Optional[SocietyEmailSettings]:
    return db.query(SocietyEmailSettings).filter_by(society_id=society_id).first()


def _locked(db: Session, society_id: UUID) -> Optional[SocietyEmailSettings]:
    return db.query(SocietyEmailSettings).filter_by(society_id=society_id).with_for_update().first()


def _audit(db, user, request, action, society_id, *, old=None, new=None, notes=None):
    AuditService.log(db, action, "billing_email", entity_id=str(society_id), entity_type="SocietyEmailSettings",
                     old_values={"society_id": society_id, **old} if old is not None else None,
                     new_values={"society_id": society_id, **new} if new is not None else None,
                     notes=notes, user=user, request=request, commit=False, strict=True)


def _encrypt(password: str) -> str:
    try:
        return secret_box.encrypt(password)
    except secret_box.SecretBoxError as e:
        raise HTTPException(503, f"The mail password cannot be stored: {e}. Please contact support.")


def save_settings(db: Session, user, request, society_id: UUID, *, gmail_address: str, sender_name: str,
                  reply_to: Optional[str], app_password: Optional[str], is_enabled: Optional[bool],
                  daily_limit: Optional[int]) -> SocietyEmailSettings:
    """Create or replace the account. No password keeps the stored one; no is_enabled or daily_limit keeps them too."""
    row = _locked(db, society_id)
    if app_password is None and (row is None or row.gmail_address != gmail_address):
        raise HTTPException(400, "Enter the App Password for this Gmail address.")
    old = {f: getattr(row, f) for f in _AUDITED} if row else None
    created = row is None
    if created:
        row = SocietyEmailSettings(society_id=society_id, is_enabled=False, daily_limit=400)
        db.add(row)
    credential_changed = app_password is not None
    if credential_changed:
        row.app_password_encrypted = _encrypt(app_password)
        row.last_test_ok = row.last_test_error = None          # the earlier result was for another password
    row.gmail_address, row.sender_name, row.reply_to = gmail_address, sender_name, reply_to
    if is_enabled is not None:
        row.is_enabled = is_enabled
    if daily_limit is not None:
        row.daily_limit = daily_limit
    row.updated_by = user.id
    db.flush()
    _audit(db, user, request, AuditAction.CREATE if created else AuditAction.UPDATE, society_id, old=old,
           new={**{f: getattr(row, f) for f in _AUDITED}, "password_changed": credential_changed})
    db.commit()
    db.refresh(row)
    return row


def remove_settings(db: Session, user, request, society_id: UUID) -> None:
    """Delete the account and its password. Mail still waiting in the queue is cancelled; sent history stays."""
    row = _locked(db, society_id)
    if row is None:
        raise HTTPException(404, "No mail account is saved for this society.")
    old = {f: getattr(row, f) for f in _AUDITED}
    cancelled = db.query(BillEmailLog).filter_by(society_id=society_id, status="queued").update(
        {"status": "failed", "error_code": "cancelled", "error_message": "The society's mail account was removed.",
         "next_attempt_at": None}, synchronize_session=False)
    db.delete(row)
    _audit(db, user, request, AuditAction.DELETE, society_id, old=old, new={"cancelled_queued": cancelled})
    db.commit()


def test_connection(db: Session, user, request, society_id: UUID) -> dict:
    """Log in to Gmail with the stored password and send one message to the person asking."""
    row = get_settings(db, society_id)
    if row is None:
        raise HTTPException(404, "Save the mail account before testing it.")
    to = (user.email or "").strip()
    if not to or not to.isascii() or to.endswith("@duxos.local"):
        raise HTTPException(400, "Add an email address to your own account first: the test message is sent to it.")
    row_id, address, token = row.id, row.gmail_address, row.app_password_encrypted
    sender_name, reply_to = row.sender_name, row.reply_to
    now = datetime.utcnow()
    # One test a minute per society, claimed in the database so it holds across workers.
    claimed = db.query(SocietyEmailSettings).filter(
        SocietyEmailSettings.id == row_id,
        or_(SocietyEmailSettings.last_test_at.is_(None), SocietyEmailSettings.last_test_at <= now - TEST_INTERVAL),
    ).update({"last_test_at": now}, synchronize_session=False)
    if not claimed:           # nothing was changed
        raise HTTPException(429, "A test was run a moment ago. Wait a minute and try again.",
                            headers={"Retry-After": str(int(TEST_INTERVAL.total_seconds()))})
    _audit(db, user, request, AuditAction.ACCESS, society_id, new={"gmail_address": address, "sent_to": to},
           notes="Mail connection test started")          # recorded before the password is used
    db.commit()

    try:
        password = secret_box.decrypt(token)
    except secret_box.SecretBoxError as e:
        raise HTTPException(503, f"{e}. Enter the App Password again, or contact support.")
    message = MIMEMultipart()
    message["From"] = formataddr((sender_name, address))
    message["To"] = to
    message["Subject"] = "DuxOS Society: bill email test"
    if reply_to:
        message["Reply-To"] = reply_to
    message.attach(MIMEText(
        "This test message confirms that DuxOS Society can send email from this Gmail account.\n", "plain", "utf-8"))

    stage = error = None
    try:
        EmailService.deliver_with_account(message, host=GMAIL_HOST, port=GMAIL_PORT,
                                          username=address, password=password)
    except AccountDeliveryError as e:
        stage, error = e.stage, _STAGE_MESSAGES[e.stage]

    # Only if the password is still the one tested.
    db.query(SocietyEmailSettings).filter_by(id=row_id, app_password_encrypted=token).update(
        {"last_test_ok": error is None, "last_test_error": error}, synchronize_session=False)
    _audit(db, user, request, AuditAction.ACCESS, society_id,
           new={"gmail_address": address, "ok": error is None, "failed_stage": stage}, notes="Mail connection test")
    db.commit()
    return {"ok": error is None, "stage": stage, "message": error or f"Test message sent to {to}.",
            "tested_at": now}
