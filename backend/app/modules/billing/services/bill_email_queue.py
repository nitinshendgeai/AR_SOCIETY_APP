"""The background sender of queued bill emails: one daemon thread in the web process.

It sends one mail at a time for each society with something waiting, a few seconds apart, so one society's run does
not starve another. Claiming a row is a conditional update (bill_email_send.deliver), so two processes cannot send
the same one.

A wrong App Password pauses a society's queue: the failure is noted on its mail account, and the sender leaves that
society alone until somebody asks to send again or a connection test passes.
"""
import logging
import threading
import time
from datetime import datetime
from uuid import UUID

from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.session import get_session_factory
from app.modules.billing.models.email import BillEmailLog, SocietyEmailSettings

logger = logging.getLogger(__name__)

PACE_SECONDS = 4            # between two mails of one society
IDLE_SECONDS = 60           # how often the queue is looked at when nobody wakes the sender
_wake = threading.Event()
_started = False
_last_sent: dict = {}


def running() -> bool:
    return _started


def wake() -> None:
    _wake.set()


def pause(db: Session, society_id: UUID, message: str) -> None:
    db.query(SocietyEmailSettings).filter(SocietyEmailSettings.society_id == society_id).update(
        {"last_test_ok": False, "last_test_at": datetime.utcnow(), "last_test_error": message},
        synchronize_session=False)
    db.commit()


def resume(db: Session, society_id: UUID, message: str) -> None:
    """Somebody asked to send again, so one more attempt is made with the saved password."""
    if db.query(SocietyEmailSettings).filter(
            SocietyEmailSettings.society_id == society_id, SocietyEmailSettings.last_test_ok.is_(False),
            SocietyEmailSettings.last_test_error == message).update(
            {"last_test_ok": None, "last_test_error": None}, synchronize_session=False):
        db.commit()


def run_pass(db: Session) -> int:
    """Send at most one waiting mail for each society that is due one. Returns how many rows were taken up."""
    from app.modules.billing.services import bill_email_send as sending

    message = sending._MESSAGES["login"]
    now = datetime.utcnow()
    for (society_id,) in db.query(BillEmailLog.society_id).filter(BillEmailLog.status == "sending").distinct().all():
        sending.expire_abandoned(db, society_id)
    due = or_(BillEmailLog.next_attempt_at.is_(None), BillEmailLog.next_attempt_at <= now)
    societies = [s for (s,) in db.query(BillEmailLog.society_id)
                 .filter(BillEmailLog.status == "queued", due).distinct().all()]
    taken = 0
    for society_id in societies:
        if time.monotonic() - _last_sent.get(society_id, float("-inf")) < PACE_SECONDS:
            continue
        paused = db.query(SocietyEmailSettings.id).filter(
            SocietyEmailSettings.society_id == society_id, SocietyEmailSettings.last_test_ok.is_(False),
            SocietyEmailSettings.last_test_error == message).first()
        if paused:
            continue
        row_id = db.query(BillEmailLog.id).filter(
            BillEmailLog.society_id == society_id, BillEmailLog.status == "queued", due
        ).order_by(BillEmailLog.created_at, BillEmailLog.id).limit(1).scalar()
        if row_id is None:
            continue
        _last_sent[society_id] = time.monotonic()
        sending.deliver(db, row_id, auto_retry=True)
        taken += 1
    return taken


def _loop() -> None:
    time.sleep(20)      # let the app finish starting
    while True:
        db = get_session_factory()()
        busy = 0
        try:
            busy = run_pass(db)
        except Exception as e:  # noqa: BLE001 — the loop must outlive one bad row; the text could quote a recipient
            logger.error(f"[bill-email] sending pass failed: {type(e).__name__}")
        finally:
            db.close()
        _wake.wait(PACE_SECONDS if busy else IDLE_SECONDS)
        _wake.clear()


def start() -> None:
    global _started
    if _started or not settings.SCHEDULER_ENABLED:
        return
    _started = True
    threading.Thread(target=_loop, name="bill-email", daemon=True).start()
    logger.info("[bill-email] sender started")
