"""One way to lock maintenance bills before their paid state is changed.

Issuing a bill locks its row (FOR UPDATE) and reads the status again under the lock (BillingService._lock_bill). A
payment, an advance set-off or release, a developer-advance adjustment and a cancellation all change the same columns
(paid_amount, outstanding, bill_status), so they take the same lock first: without it, one that read the bill before
another committed writes its stale figures over the other's.

Rules for a caller:
  * lock first, then validate and change - the checks must run on the committed values;
  * several bills are locked together, in id order (the order Issue All also uses), so two sessions cannot wait on each
    other;
  * nothing committed while a lock is held except the caller's own final commit; the lock goes with the transaction.

Session autoflush is off in this app, and the rows are re-read from the database (populate_existing), so pending changes
are flushed first or they would be thrown away."""
from typing import Dict, Iterable, Optional
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.modules.billing.models.billing import MaintenanceBill

# How long a request waits for a bill another request is changing, before it is told to try again. Changes to a bill
# are short (one commit per bill), so a wait this long means something is stuck, not busy.
LOCK_TIMEOUT_MS = 5000
LOCK_NOT_AVAILABLE = "55P03"            # PostgreSQL: lock_not_available (the lock timeout ran out)


def _wait_for(db: Session, what: str, run):
    """Run `run()` (a statement that may wait for a lock) with the lock timeout set, turning "gave up waiting" into a
    retryable 409. PostgreSQL only: SQLite has no row or advisory locks and a single writer, so `run` is not called."""
    if db.get_bind().dialect.name != "postgresql":
        return None
    try:
        db.execute(text(f"SET LOCAL lock_timeout = '{int(LOCK_TIMEOUT_MS)}ms'"))
        result = run()
        db.execute(text("RESET lock_timeout"))
        return result
    except OperationalError as exc:
        if getattr(exc.orig, "pgcode", None) == LOCK_NOT_AVAILABLE:
            raise HTTPException(409, f"{what} is being changed by someone else right now (a payment, an issue or a "
                                     f"cancellation). Nothing was changed. Please try again in a moment.") from exc
        raise


def lock_bills(db: Session, bill_ids: Iterable[Optional[UUID]]) -> Dict[UUID, MaintenanceBill]:
    """Lock these bills, in id order, and return them as committed ({id: bill}); a bill that does not exist is absent.
    Objects already loaded in the session are refreshed in place. Asking again for a bill this transaction has locked
    is free. Raises 409 when the lock is not granted within LOCK_TIMEOUT_MS (PostgreSQL; SQLite has no row locks)."""
    ids = sorted({i for i in bill_ids if i is not None}, key=str)
    if not ids:
        return {}
    db.flush()

    def read():
        return (db.query(MaintenanceBill).filter(MaintenanceBill.id.in_(ids)).order_by(MaintenanceBill.id)
                .with_for_update().populate_existing().all())

    if db.get_bind().dialect.name != "postgresql":
        return {b.id: b for b in read()}
    return {b.id: b for b in _wait_for(db, "This bill", read)}


def lock_receipt_series(db: Session, society_id: UUID) -> None:
    """Serialise the numbering of a society's receipts until the transaction ends.

    A payment receipt and an online payment share one numbered series ("RCP-<year>-<serial>") but live in two tables,
    each with its own uniqueness check, so two payments that read "the highest number so far" at the same moment either
    collide (one table) or, worse, repeat a number silently (one in each table). The next number is read and the receipt
    committed under this lock, so the second request reads the first one's number.

    Lock order: this lock first, then the bills (lock_bills). Every path that numbers a receipt takes them in that order,
    so no request holds a bill and waits for the series while another holds the series and waits for that bill."""
    key = f"receipt-series:{society_id}"
    _wait_for(db, "The receipt book", lambda: db.execute(
        text("select pg_advisory_xact_lock(hashtextextended(:key, 0))"), {"key": key}))
