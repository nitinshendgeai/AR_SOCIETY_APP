"""Emailing one maintenance bill from the society's Gmail account.

A row of bill_email_logs is one intent to send, identified by (bill_id, send_no). `queued` means nothing has been
handed to Gmail; `sending` is committed before anything is; a send whose fate is unknown becomes `unconfirmed` and is
never repeated without a person confirming it. A bill goes to one owner, never to a tenant or family member.
"""
import logging
import os
import socket
from dataclasses import dataclass
from datetime import datetime, timedelta
from email.mime.application import MIMEApplication
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.utils import formataddr
from typing import Optional
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core import secret_box
from app.models.audit_log import AuditAction
from app.models.flat import Flat
from app.models.resident import Resident
from app.models.society import AccountStatus, Society
from app.models.wing import Wing
from app.modules.billing.models.billing import BillStatus, MaintenanceBill
from app.modules.billing.models.email import BillEmailLog
from app.modules.billing.services.bill_email import GMAIL_HOST, GMAIL_PORT, get_settings
from app.modules.billing.services.bill_pdf import flat_label
from app.modules.billing.services.billing_service import BillingService
from app.schemas import validators as val
from app.services.audit_service import AuditService
from app.services.bill_email_preferences import OWNER_TYPES, address_key
from app.services.email_service import AccountDeliveryError, EmailService

SENDABLE = (BillStatus.ISSUED, BillStatus.PARTIALLY_PAID, BillStatus.OVERDUE, BillStatus.PAID)
logger = logging.getLogger(__name__)

LOCK_FOR = timedelta(minutes=5)     # a `sending` row older than this was abandoned mid-send
WORKER = f"{socket.gethostname()}:{os.getpid()}"[:60]

_MESSAGES = {
    "connect": "Could not connect to Gmail from the server.",
    "tls": "A secure connection to Gmail could not be verified.",
    "login": "Gmail did not accept the address and App Password.",
    "refused": "Gmail refused the message.",
    "unconfirmed": "The connection was lost while sending. It may or may not have arrived.",
    "pdf": "The bill PDF could not be prepared.",
    "key": "The saved App Password could not be read. Enter it again in the mail settings.",
    "cancelled": "Bill email was turned off before this was sent.",
}


@dataclass
class Recipient:
    resident: Optional[Resident] = None
    email: Optional[str] = None
    basis: Optional[str] = None              # primary_owner | authorised_alternate
    fallback_reason: Optional[str] = None    # primary_opted_out | primary_no_email
    skip_reason: Optional[str] = None


def _usable(email: Optional[str]) -> Optional[str]:
    try:
        value = val.email(email)
    except ValueError:
        return None
    if not value or not value.isascii() or value.endswith("@duxos.local"):
        return None
    return value


def choose_recipient(db: Session, flat_id: UUID) -> Recipient:
    """Who a flat's bill goes to now. The bill's own resident_id is not used: it can name a non-owner."""
    residents = (db.query(Resident).filter(Resident.flat_id == flat_id)
                 .order_by(Resident.created_at, Resident.id).all())
    owners = [r for r in residents
              if r.is_active and r.move_out_date is None and r.resident_type in OWNER_TYPES]
    primary = next((r for r in owners if r.is_primary), None)
    if primary is None:
        return Recipient(skip_reason="no_primary_owner")
    # An opt-out by any record of this flat blocks that address, so re-adding a person does not undo it.
    blocked = {address_key(r.email) for r in residents if r.bill_email_opt_out} - {""}

    def opted_out(r) -> bool:
        return bool(r.bill_email_opt_out) or address_key(r.email) in blocked

    if not opted_out(primary) and _usable(primary.email):
        return Recipient(primary, _usable(primary.email), "primary_owner")
    why = "primary_opted_out" if opted_out(primary) else "primary_no_email"
    for r in owners:
        if r.id != primary.id and r.is_billing_recipient and not opted_out(r) and _usable(r.email):
            return Recipient(r, _usable(r.email), "authorised_alternate", why)
    return Recipient(skip_reason="primary_opted_out_no_alternate" if why == "primary_opted_out"
                     else "no_email_no_alternate")


# ── helpers ──────────────────────────────────────────────────────────────────

def _bill_flat_society(db: Session, bill: MaintenanceBill) -> Optional[UUID]:
    return db.query(Wing.society_id).join(Flat, Flat.wing_id == Wing.id).filter(Flat.id == bill.flat_id).scalar()


def _audit(db, user, request, bill, row_new: dict, notes: str, strict=True):
    AuditService.log(db, AuditAction.EXPORT, "billing_email", entity_id=str(bill.id), entity_type="MaintenanceBill",
                     new_values={"society_id": bill.society_id, "invoice_number": bill.invoice_number, **row_new},
                     notes=notes, user=user, request=request, commit=False, strict=strict)


def expire_abandoned(db: Session, society_id: UUID) -> None:
    """A send that was never finished: it may have left, so it is `unconfirmed`, never queued again."""
    if db.query(BillEmailLog).filter(
            BillEmailLog.society_id == society_id, BillEmailLog.status == "sending",
            BillEmailLog.locked_until < datetime.utcnow()).update(
            {"status": "unconfirmed", "error_code": "unconfirmed", "error_message": _MESSAGES["unconfirmed"]},
            synchronize_session=False):
        db.commit()


def _ready(db: Session, bill: MaintenanceBill) -> None:
    """Refuse before anything is recorded if this bill cannot be emailed at all."""
    if bill.bill_status not in SENDABLE:
        raise HTTPException(409, f"A {bill.bill_status.value} bill cannot be emailed. Issue it first."
                            if bill.bill_status != BillStatus.CANCELLED else "A cancelled bill cannot be emailed.")
    if _bill_flat_society(db, bill) != bill.society_id:
        raise HTTPException(409, "This bill's flat does not belong to its society. Please contact support.")
    status = db.query(Society.account_status).filter(Society.id == bill.society_id).scalar()
    if status in (AccountStatus.SUSPENDED, AccountStatus.CANCELLED):
        raise HTTPException(403, "This society's account is closed, so no mail is sent.")
    account = get_settings(db, bill.society_id)
    if account is None:
        raise HTTPException(409, "Save the society's Gmail account before emailing bills.")
    if not account.is_enabled:
        raise HTTPException(409, "Bill email is turned off for this society.")


def _locked_bill(db: Session, bill_id: UUID, society_id: Optional[UUID]) -> MaintenanceBill:
    """The bill, locked so two requests for it take turns. 404 for another society's bill."""
    query = db.query(MaintenanceBill).filter(MaintenanceBill.id == bill_id,
                                             MaintenanceBill.is_active == True)          # noqa: E712
    if society_id is not None:
        query = query.filter(MaintenanceBill.society_id == society_id)
    bill = query.with_for_update().first()
    if bill is None:
        raise HTTPException(404, "Bill not found")
    return bill


def _latest(db: Session, bill: MaintenanceBill) -> Optional[BillEmailLog]:
    return (db.query(BillEmailLog)
            .filter(BillEmailLog.bill_id == bill.id, BillEmailLog.society_id == bill.society_id,
                    BillEmailLog.send_no.isnot(None))
            .order_by(BillEmailLog.send_no.desc()).first())


def _address_row(row: BillEmailLog, to: Recipient) -> None:
    row.resident_id = to.resident.id if to.resident else None
    row.recipient_email, row.recipient_basis = to.email, to.basis
    row.fallback_reason, row.skip_reason = to.fallback_reason, to.skip_reason


def _queue(db, user, request, bill, *, row: Optional[BillEmailLog], send_no: int, notes: str,
           resend_of: Optional[BillEmailLog] = None, reason: Optional[str] = None) -> tuple:
    """Record the intent to send: a new row, or `row` again. Returns (row, True if it is waiting to be sent)."""
    to = choose_recipient(db, bill.flat_id)
    previous = None
    if row is None:
        row = BillEmailLog(society_id=bill.society_id, bill_id=bill.id, invoice_number=bill.invoice_number,
                           attempts=0, send_no=None if to.skip_reason else send_no)
        db.add(row)
    else:
        previous = {"status": row.status, "error_code": row.error_code, "skip_reason": row.skip_reason,
                    "resend_reason": row.resend_reason}
    _address_row(row, to)
    row.status = "skipped" if to.skip_reason else "queued"
    row.error_code = row.error_message = None
    row.requested_by = user.id
    if resend_of is not None:
        row.resend_of_id, row.resend_reason = resend_of.id, reason
    elif reason is not None:
        row.resend_reason = reason
    db.flush()
    _audit(db, user, request, bill, {
        "log_id": row.id, "send_no": row.send_no, "status": row.status, "resident_id": row.resident_id,
        "skip_reason": row.skip_reason, "reason": reason, "previous": previous}, notes)
    return row, row.status == "queued"


# ── delivery ─────────────────────────────────────────────────────────────────

def _message(db, bill, account, to: str, pdf: bytes) -> tuple:
    society = db.query(Society.name).filter(Society.id == bill.society_id).scalar() or "your society"
    society = " ".join(society.split())
    subject = f"Maintenance bill {bill.invoice_number} - {society}"[:255]
    message = MIMEMultipart()
    message["From"] = formataddr((account.sender_name, account.gmail_address))
    message["To"] = to
    message["Subject"] = subject
    if account.reply_to:
        message["Reply-To"] = account.reply_to
    message.attach(MIMEText(
        f"Dear resident,\n\nAttached is maintenance bill {bill.invoice_number} for flat {flat_label(bill.flat)} "
        f"of {society}, due on {bill.due_date:%d %b %Y}.\n\nIf you have questions, please contact the society office."
        "\n", "plain", "utf-8"))
    attachment = MIMEApplication(pdf, "pdf")
    name = BillingService.bill_file_name(bill, bill.cycle)
    attachment.add_header("Content-Disposition", "attachment",
                          filename=name if name.isascii() else ("utf-8", "", name))
    message.attach(attachment)
    return message, subject


def _finish(db: Session, row_id: UUID, status: str, code: Optional[str] = None, **values) -> None:
    states = ("sending", "unconfirmed") if status == "sent" else ("sending",)
    db.query(BillEmailLog).filter(BillEmailLog.id == row_id, BillEmailLog.locked_by == WORKER,
                                  BillEmailLog.status.in_(states)).update(
        {"status": status, "error_code": code, "error_message": _MESSAGES.get(code), "locked_until": None,
         **values}, synchronize_session=False)
    db.commit()


def deliver(db: Session, row_id: UUID) -> None:
    """Send one queued row, if nobody else has taken it. Eligibility is checked again just before handover."""
    claimed = db.query(BillEmailLog).filter(BillEmailLog.id == row_id, BillEmailLog.status == "queued").update(
        {"status": "sending", "locked_until": datetime.utcnow() + LOCK_FOR, "locked_by": WORKER,
         "attempts": BillEmailLog.attempts + 1}, synchronize_session=False)
    db.commit()                                       # `sending` is on record before anything is handed over
    if not claimed:
        return
    db.expire_all()
    row = db.get(BillEmailLog, row_id)
    bill = db.get(MaintenanceBill, row.bill_id) if row.bill_id else None
    account = get_settings(db, row.society_id)
    if account is None or not account.is_enabled or bill is None or bill.society_id != row.society_id \
            or bill.bill_status not in SENDABLE:
        return _finish(db, row_id, "failed", "cancelled")
    try:
        pdf = BillingService(db).generate_bill_pdf(bill.id)
        password = secret_box.decrypt(account.app_password_encrypted)
    except secret_box.SecretBoxError:
        return _finish(db, row_id, "failed", "key")
    except Exception as e:                            # nothing has left yet, so this is a plain failure
        logger.error(f"[bill-email] could not prepare bill {bill.id}: {type(e).__name__}")
        db.rollback()
        return _finish(db, row_id, "failed", "pdf")

    db.expire_all()                                   # an opt-out made while the PDF was built must count
    to = choose_recipient(db, bill.flat_id)
    if to.skip_reason or to.resident.id != row.resident_id or to.email != row.recipient_email:
        return _finish(db, row_id, "skipped", skip_reason="no_longer_eligible")
    message, subject = _message(db, bill, account, to.email, pdf)
    username = account.gmail_address
    db.commit()                                       # no transaction held open while talking to Gmail
    try:
        EmailService.deliver_with_account(message, host=GMAIL_HOST, port=GMAIL_PORT,
                                          username=username, password=password)
    except AccountDeliveryError as e:
        if e.stage != "send":
            return _finish(db, row_id, "failed", e.stage, subject=subject)
        if e.refused:
            return _finish(db, row_id, "failed", "refused", subject=subject)
        return _finish(db, row_id, "unconfirmed", "unconfirmed", subject=subject)
    _finish(db, row_id, "sent", subject=subject, sent_at=datetime.utcnow())


# ── requests ─────────────────────────────────────────────────────────────────

def send_bill(db: Session, user, request, bill_id: UUID, society_id: Optional[UUID], *,
              resend_of: Optional[UUID] = None, reason: Optional[str] = None) -> UUID:
    """The first send of a bill, or with `resend_of` a confirmed repeat. Returns the log row that answers the request;
    a repeated or concurrent request gets the row that already exists."""
    bill = _locked_bill(db, bill_id, society_id)
    expire_abandoned(db, bill.society_id)             # may commit, which releases the lock
    bill = _locked_bill(db, bill_id, society_id)
    _ready(db, bill)
    latest = _latest(db, bill)
    try:
        if resend_of is None:
            row, waiting = _first_send(db, user, request, bill, latest)
        else:
            row, waiting = _resend(db, user, request, bill, latest, resend_of, reason)
        row_id = row.id
        db.commit()
    except IntegrityError:                            # another request recorded the same send first
        db.rollback()
        latest = _latest(db, _locked_bill(db, bill_id, society_id))
        if latest is None:
            raise HTTPException(409, "This bill is already being emailed. Check its status.")
        return latest.id
    if waiting:
        deliver(db, row_id)
    return row_id


def _first_send(db, user, request, bill, latest) -> tuple:
    if latest is None:
        return _queue(db, user, request, bill, row=None, send_no=1, notes="Bill email queued")
    if latest.status == "queued":
        return latest, True                           # recorded but never taken up
    if latest.status == "failed":
        raise HTTPException(409, "The last attempt failed. Use Retry.")
    if latest.status == "skipped":
        if latest.send_no > 1:
            raise HTTPException(409, "This bill was emailed before. Confirm a resend to send it again.")
        return _queue(db, user, request, bill, row=latest, send_no=1, notes="Bill email queued again")
    return latest, False                              # sending, sent or unconfirmed: nothing new


def _resend(db, user, request, bill, latest, resend_of: UUID, reason: str) -> tuple:
    if latest is None:
        raise HTTPException(409, "This bill has not been emailed yet, so there is nothing to resend.")
    if latest.resend_of_id == resend_of and latest.status in ("queued", "sending", "sent", "unconfirmed"):
        return latest, latest.status == "queued"      # the same confirmation arriving twice
    if latest.id != resend_of:
        raise HTTPException(409, "There is a newer send of this bill. Check its status first.")
    if latest.status in ("sent", "unconfirmed"):
        return _queue(db, user, request, bill, row=None, send_no=latest.send_no + 1, resend_of=latest,
                      reason=reason, notes="Bill email resend confirmed")
    if latest.status == "skipped" and latest.send_no > 1:
        return _queue(db, user, request, bill, row=latest, send_no=latest.send_no, reason=reason,
                      notes="Bill email resend confirmed")
    if latest.status == "failed":
        raise HTTPException(409, "The last attempt failed. Use Retry.")
    raise HTTPException(409, "This bill has not been sent yet, so there is nothing to resend.")


def retry(db: Session, user, request, log_id: UUID, society_id: Optional[UUID]) -> UUID:
    """Try a failed send again, on the same row and number, with the recipient rules applied afresh."""
    query = db.query(BillEmailLog).filter(BillEmailLog.id == log_id)
    if society_id is not None:
        query = query.filter(BillEmailLog.society_id == society_id)
    row = query.first()
    if row is None or row.bill_id is None:
        raise HTTPException(404, "Send not found")
    bill = _locked_bill(db, row.bill_id, row.society_id)
    _ready(db, bill)
    db.refresh(row)
    if row.status != "failed":
        raise HTTPException(409, f"Only a failed send can be retried. This one is {row.status}.")
    row, waiting = _queue(db, user, request, bill, row=row, send_no=row.send_no, notes="Bill email retry")
    row_id = row.id
    db.commit()
    if waiting:
        deliver(db, row_id)
    return row_id


def log_rows(db: Session, society_id: UUID, *, cycle_id: Optional[UUID] = None,
             log_id: Optional[UUID] = None) -> list:
    """Send history with the flat and recipient named, newest first."""
    query = (db.query(BillEmailLog, Resident.full_name, Flat.flat_number, Wing.name)
             .outerjoin(Resident, Resident.id == BillEmailLog.resident_id)
             .outerjoin(MaintenanceBill, MaintenanceBill.id == BillEmailLog.bill_id)
             .outerjoin(Flat, Flat.id == MaintenanceBill.flat_id)
             .outerjoin(Wing, Wing.id == Flat.wing_id)
             .filter(BillEmailLog.society_id == society_id))
    if cycle_id is not None:
        query = query.filter(MaintenanceBill.cycle_id == cycle_id, MaintenanceBill.society_id == society_id)
    if log_id is not None:
        query = query.filter(BillEmailLog.id == log_id)
    fields = ("id", "bill_id", "invoice_number", "resident_id", "recipient_email", "recipient_basis",
              "fallback_reason", "skip_reason", "status", "send_no", "resend_of_id", "resend_reason", "attempts",
              "error_code", "error_message", "sent_at", "created_at")
    return [{**{f: getattr(log, f) for f in fields}, "recipient_name": name,
             "flat_label": f"{wing}-{number}" if wing else number}
            for log, name, number, wing in query.order_by(BillEmailLog.created_at.desc(), BillEmailLog.id).all()]
