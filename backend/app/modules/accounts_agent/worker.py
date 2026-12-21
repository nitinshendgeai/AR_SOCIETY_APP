"""Accounts Agent worker — a separate, independently recoverable process.

    python -m app.modules.accounts_agent.worker            # run forever
    python -m app.modules.accounts_agent.worker --once     # drain what is due, then exit (cron / tests)

Reliability model
* The API only writes outbox rows (same transaction as the voucher). It never starts threads for the agent.
* This worker claims rows with a lease (`locked_until`); PostgreSQL uses FOR UPDATE SKIP LOCKED so several workers can
  run side by side. A worker that dies leaves a `processing` row whose lease expires; the next claim recovers it.
* Each event is processed in its own transaction; findings are idempotent (unique dedupe key), so a retry — or a
  duplicate delivery — never creates a second finding.
* Failures back off exponentially; after MAX_ATTEMPTS the event is parked as `dead` and admins are notified.
* Nothing here can block or fail a financial transaction: the accounting side never waits for this process.
"""
import argparse
import logging
import os
import signal
import socket
import time
from datetime import datetime, timedelta
from typing import Dict, List, Optional
from uuid import UUID

from sqlalchemy import and_, or_
from sqlalchemy.orm import Session

from app.modules.accounts_agent.models.agent import AgentEvent, AgentLearningRun, AgentSettings
from app.modules.accounts_agent.services import audit, notify, notify_outbox, proposals
from app.modules.accounts_agent.services.engine import DetectorFailure, get_settings, process_event
from app.modules.accounts_agent.services.learning import learn_society

logger = logging.getLogger("accounts_agent.worker")

BATCH_SIZE = 50
LEASE_SECONDS = 120
MAX_ATTEMPTS = 6
POLL_SECONDS = 5
RELEARN_AFTER = timedelta(hours=24)
RETENTION = timedelta(days=30)
BACKOFF_BASE_SECONDS = 30
BACKOFF_CAP_SECONDS = 3600


def beat(db: Session, worker_id: str, now: Optional[datetime] = None) -> None:
    """Record that this worker process is alive (audit AA-02). A failure here must never stop the worker."""
    from app.modules.accounts_agent.models.agent import WorkerHeartbeat
    try:
        now = now or datetime.utcnow()
        row = db.query(WorkerHeartbeat).filter(WorkerHeartbeat.worker_id == worker_id).first()
        if row is None:
            db.add(WorkerHeartbeat(worker_id=worker_id, last_seen_at=now))
        else:
            row.last_seen_at = now
        db.commit()
    except Exception:  # noqa: BLE001
        db.rollback()
        logger.warning("[accounts-agent] heartbeat write failed", exc_info=True)


def backoff(attempts: int) -> timedelta:
    return timedelta(seconds=min(BACKOFF_CAP_SECONDS, BACKOFF_BASE_SECONDS * (2 ** max(0, attempts - 1))))


def claim_batch(db: Session, worker_id: str, limit: int = BATCH_SIZE, now: Optional[datetime] = None) -> List[UUID]:
    """Lease up to `limit` due events: new ones, ones whose retry time has come, and ones a dead worker left behind."""
    now = now or datetime.utcnow()
    q = db.query(AgentEvent).filter(_due_filter(now)).order_by(AgentEvent.created_at).limit(limit)
    if db.get_bind().dialect.name == "postgresql":
        q = q.with_for_update(skip_locked=True)
    ids = []
    for e in q.all():
        e.attempts += 1
        if e.attempts > MAX_ATTEMPTS:
            e.status, e.last_error, e.locked_until = "dead", (e.last_error or "gave up after repeated crashes"), None
            e.dead_at = now
            notify.notify_job_failure(db, e.society_id, e.id, e.attempts - 1, commit=False)      # committed with the dead state
            continue
        e.status, e.locked_by, e.locked_until = "processing", worker_id, now + timedelta(seconds=LEASE_SECONDS)
        ids.append(e.id)
    db.commit()
    return ids


def _due_filter(now: datetime):
    return or_(and_(AgentEvent.status.in_(("pending", "failed")), AgentEvent.next_attempt_at <= now),
               and_(AgentEvent.status == "processing", AgentEvent.locked_until < now))


def due_societies(db: Session, limit: int = BATCH_SIZE, now: Optional[datetime] = None) -> List[UUID]:
    """Societies that have events due in the next batch (read only, no lease)."""
    now = now or datetime.utcnow()
    rows = db.query(AgentEvent.society_id, AgentEvent.created_at).filter(_due_filter(now)) \
        .order_by(AgentEvent.created_at).limit(limit).all()
    db.commit()                               # end the read transaction before learning starts its own work
    return list(dict.fromkeys(r[0] for r in rows))


def _ensure_profile(db: Session, society_id: UUID, done: set) -> None:
    """A society's first event bootstraps its learning profile; later runs refresh it daily."""
    if society_id in done:
        return
    done.add(society_id)
    last = (db.query(AgentLearningRun.started_at).filter(AgentLearningRun.society_id == society_id,
                                                         AgentLearningRun.status == "completed")
            .order_by(AgentLearningRun.started_at.desc()).first())
    if last is None or datetime.utcnow() - last[0] > RELEARN_AFTER:
        try:
            run = learn_society(db, society_id)
            audit.record(db, society_id, "learning_completed", "learning_run", run.id,
                         details={"vouchers": run.voucher_count, "confidence": run.confidence_label})
            if last is None:
                notify.notify_learning_complete(db, society_id, run, commit=False)        # committed with the learning run
            db.commit()
        except Exception:  # noqa: BLE001 — a failed learning run must not stop monitoring
            try:
                db.commit()                   # keep the run's "failed" record in the learning history
            except Exception:  # noqa: BLE001
                db.rollback()
            logger.exception("[accounts-agent] learning failed society=%s", society_id)
            try:
                s = get_settings(db, society_id)
                s.last_error = "learning failed; see worker log"
                db.commit()
            except Exception:  # noqa: BLE001
                db.rollback()


def _fail(db: Session, event_id: UUID, exc: Exception) -> None:
    db.rollback()
    e = db.get(AgentEvent, event_id)
    if e is None:
        return
    e.last_error = f"{type(exc).__name__}: {str(exc)[:300]}"          # no financial data in the error text
    e.locked_until = None
    if e.attempts >= MAX_ATTEMPTS:
        e.status, e.dead_at = "dead", datetime.utcnow()
        notify.notify_job_failure(db, e.society_id, e.id, e.attempts, commit=False)       # committed with the dead state
    else:
        e.status, e.next_attempt_at = "failed", datetime.utcnow() + backoff(e.attempts)
    try:
        s = get_settings(db, e.society_id)
        if isinstance(exc, DetectorFailure):
            s.last_error = ("verification incomplete: a check could not run; will retry" if e.status == "failed"
                            else "verification incomplete: a check kept failing; the job was parked")
        else:
            s.last_error = "monitoring job failed; will retry" if e.status == "failed" else "monitoring job parked after repeated failures"
    except Exception:  # noqa: BLE001
        pass
    db.commit()


def run_once(db: Session, worker_id: Optional[str] = None, limit: int = BATCH_SIZE) -> Dict[str, int]:
    """Claim and process one batch. Returns counts. Safe to call from tests or cron."""
    worker_id = worker_id or f"{socket.gethostname()}:{os.getpid()}"
    learned: set = set()
    # Refresh learning profiles BEFORE leasing anything: a long learning run must not outlast the leases of the batch
    # (another worker would then re-claim and re-process those events).
    for sid in due_societies(db, limit):
        _ensure_profile(db, sid, learned)
    ids = claim_batch(db, worker_id, limit)
    out = {"claimed": len(ids), "done": 0, "failed": 0, "findings": 0}
    by_society: Dict[UUID, list] = {}
    for eid in ids:
        e = db.get(AgentEvent, eid)
        if e is None or e.status != "processing" or e.locked_by != worker_id:
            continue
        try:
            _ensure_profile(db, e.society_id, learned)        # no-op unless the society was not due before the claim
            new = process_event(db, e)
            db.commit()
            out["done"] += 1
            out["findings"] += len(new)
            by_society.setdefault(e.society_id, []).extend(new)
        except DetectorFailure as exc:
            # Verification was incomplete: a rule did not run. Keep what the other rules found (and the audit row that says
            # so), announce those findings, and fail the event so it is retried with back-off, then parked as dead.
            logger.warning("[accounts-agent] event %s not fully verified: %s", eid, ", ".join(exc.failed))
            db.commit()
            if exc.new:
                by_society.setdefault(e.society_id, []).extend(exc.new)
            _fail(db, eid, exc)
            out["failed"] += 1
            out["findings"] += len(exc.new)
        except Exception as exc:  # noqa: BLE001
            logger.warning("[accounts-agent] event %s failed: %s", eid, type(exc).__name__)
            _fail(db, eid, exc)
            out["failed"] += 1
    for sid, findings in by_society.items():
        try:
            # A certain error gets its correction prepared at once, and is announced together with it (that alert is recorded
            # with the proposal). The findings' own alerts were recorded with the findings and are delivered below, so
            # a crash here loses nothing: the alert is a durable job.
            proposals.auto_prepare(db, sid, findings)
        except Exception:  # noqa: BLE001
            db.rollback()
            logger.exception("[accounts-agent] could not prepare the corrections society=%s", sid)
    out["notified"] = notify_outbox.deliver_due(db, worker_id)
    return out


MAX_DRAIN_PASSES = 1000          # a hard stop for --once: 1,000 batches of BATCH_SIZE events


def drain(db: Session, worker_id: Optional[str] = None, limit: int = BATCH_SIZE,
          max_passes: int = MAX_DRAIN_PASSES) -> Dict[str, int]:
    """Process every event that is due NOW, batch by batch, until a claim comes back empty (D-08 of the functional
    audit: `--once` used to stop after one batch). It cannot loop forever on a failing event: a failure sets the event's
    next attempt in the future (backoff), so it is not due again during this drain, and the number of passes is capped."""
    total = {"claimed": 0, "done": 0, "failed": 0, "findings": 0, "passes": 0}
    for _ in range(max_passes):
        counts = run_once(db, worker_id, limit)
        total["passes"] += 1
        for k in ("claimed", "done", "failed", "findings"):
            total[k] += counts.get(k, 0)
        if not counts.get("claimed"):
            break
    return total


SCAN_EVERY = timedelta(hours=24)
SCAN_MAX_PARTIAL = 6          # consecutive incomplete scans before the retries are parked until the next day


def scan_attempts(db: Session, society_id: UUID):
    """(last complete scan time, [times of the incomplete scans since it, newest first])."""
    from app.modules.accounts_agent.legal.compliance import SCAN_COMPLETE, SCAN_PARTIAL
    from app.modules.accounts_agent.models.agent import AgentAuditLog
    ok = (db.query(AgentAuditLog.created_at).filter(AgentAuditLog.society_id == society_id, AgentAuditLog.action == SCAN_COMPLETE)
          .order_by(AgentAuditLog.created_at.desc()).first())
    last_ok = ok[0] if ok else None
    q = db.query(AgentAuditLog.created_at).filter(AgentAuditLog.society_id == society_id, AgentAuditLog.action == SCAN_PARTIAL)
    if last_ok:
        q = q.filter(AgentAuditLog.created_at > last_ok)
    return last_ok, [r[0] for r in q.order_by(AgentAuditLog.created_at.desc()).all()]


def scan_due(db: Session, limit: int = 20) -> int:
    """The daily society-wide compliance scan (Engine B). One society at a time, each in its own transaction, so a
    failure in one society never affects another and no society's data is read for another.

    A scan in which a check failed is PARTIAL: it keeps every existing finding, tells the administrators, and is retried
    at the next pass (hourly). After SCAN_MAX_PARTIAL incomplete scans in a row it is parked until the next day (the
    scan-level dead letter) and the administrators are told again."""
    from app.modules.accounts_agent.legal import compliance
    from app.modules.accounts_agent.models.agent import AgentSettings
    cutoff = datetime.utcnow() - SCAN_EVERY
    done = 0
    for (sid,) in db.query(AgentSettings.society_id).filter(AgentSettings.monitoring_enabled == True).all():  # noqa: E712
        if done >= limit:
            break
        last_ok, partials = scan_attempts(db, sid)
        if last_ok and last_ok > cutoff:
            continue
        if len(partials) >= SCAN_MAX_PARTIAL and partials[0] > cutoff:
            continue                                      # parked: failed repeatedly; try again tomorrow
        try:
            out = compliance.run_scan(db, sid)
            created = out.pop("_created")
            # The alerts join the scan's transaction (durable jobs): the scan's findings and their alerts commit together.
            try:                                           # a notification problem is not a failed scan (P1-12): the scan is kept
                if out["status"] == "partial":
                    notify.notify_scan_incomplete(db, sid, out["failed_checks"], parked=len(partials) + 1 >= SCAN_MAX_PARTIAL, commit=False)
                notify.notify_findings(db, sid, created, commit=False)
            except Exception:  # noqa: BLE001
                logger.exception("[accounts-agent] compliance scan completed but notifying failed society=%s", sid)
            db.commit()
            done += 1
        except Exception:  # noqa: BLE001
            db.rollback()
            logger.exception("[accounts-agent] compliance scan failed society=%s", sid)
            continue
        # The scan is committed. A notification problem is not a failed scan (P1-12): log it as what it is.
        notify.deliver_pending(db)
    return done


def maintenance(db: Session) -> int:
    """Drop old finished outbox rows (findings keep the record), and prepare the correction for any certain finding that
    was raised before the agent did that by itself."""
    try:
        proposals.auto_prepare_backlog(db)
    except Exception:  # noqa: BLE001
        db.rollback()
        logger.exception("[accounts-agent] could not prepare the waiting corrections")
    cutoff = datetime.utcnow() - RETENTION
    n = (db.query(AgentEvent).filter(AgentEvent.status.in_(("done", "skipped")), AgentEvent.processed_at < cutoff)
         .delete(synchronize_session=False))
    db.commit()
    notify_outbox.purge(db, RETENTION)                  # delivered notification jobs; dead and waiting ones are kept
    return n


def auto_pass(db: Session) -> None:
    """Controlled automatic correction (off unless the deployment and the society both switched it on), then confirm the
    result of earlier ones. Never raises: it runs beside monitoring."""
    from app.modules.accounts_agent.services import auto_correction
    try:
        auto_correction.process_dead_events(db)
        auto_correction.verify_pending(db)
    except Exception:  # noqa: BLE001
        db.rollback()
        logger.exception("[accounts-agent] automatic correction pass failed")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Accounts Agent monitoring worker")
    ap.add_argument("--once", action="store_true",
                    help="process every event that is due now, batch by batch, then exit")
    ap.add_argument("--scan", action="store_true", help="run the due daily compliance scans, then exit")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    import app.models  # noqa: F401 — register every model
    from app.db.session import get_session_factory
    stop = {"flag": False}
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: stop.update(flag=True))
    worker_id = f"{socket.gethostname()}:{os.getpid()}"
    if args.scan:
        db = get_session_factory()()
        try:
            logger.info("[accounts-agent] compliance scans run: %d", scan_due(db, limit=10_000))
        finally:
            db.close()
        return 0
    logger.info("[accounts-agent] worker %s started", worker_id)
    last_maint = 0.0
    while not stop["flag"]:
        db = get_session_factory()()
        try:
            beat(db, worker_id)
            if args.once:
                counts = drain(db, worker_id)
                logger.info("[accounts-agent] drained: %s", counts)
                break
            counts = run_once(db, worker_id)
            auto_pass(db)
            notify_outbox.deliver_due(db, worker_id)        # alerts recorded by the automatic-correction pass
            if time.time() - last_maint > 3600:
                maintenance(db)
                scan_due(db)
                last_maint = time.time()
        except Exception:  # noqa: BLE001 — the loop itself must survive a database blip
            logger.exception("[accounts-agent] worker pass failed")
            counts = {"claimed": 0}
        finally:
            db.close()
        if args.once:
            break
        if not counts.get("claimed"):
            time.sleep(POLL_SECONDS)
    logger.info("[accounts-agent] worker stopped")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
