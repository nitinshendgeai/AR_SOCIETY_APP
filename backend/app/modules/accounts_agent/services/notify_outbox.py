"""Durable notification outbox for the Accounts Agent.

An alert is first a ROW (`accounts_agent_notification_jobs`), written in the same transaction as the event that caused it
(a finding, a proposal, a correction step). It exists if and only if that event does: a rollback removes both, a commit makes
both durable. A worker then delivers it, so a crash at any later moment leaves a job that the next worker pass recovers.

Separate from `AgentEvent` (monitoring work). It reuses the worker's conventions: a lease (`locked_until`), `FOR UPDATE SKIP
LOCKED` on PostgreSQL, exponential back-off, MAX_ATTEMPTS and a `dead` state, retention in `worker.maintenance`.

Lifecycle   pending → processing → sent
                         ↘ failed (retry at next_attempt_at, back-off) → … → dead

Per recipient (`accounts_agent_notification_deliveries`): the recipients are resolved ONCE (Treasurer-first, `notify_routing`)
and stored; each has its own state, so a retry only goes to people who have not been told. A delivery is written in the same
transaction as the in-app notification row, so there is no "notified but not recorded" window; a leftover notification of the
same job (found by `extra_data.job_id`) is adopted, never duplicated.
"""
import logging
import os
from datetime import datetime, timedelta
from typing import List, Optional
from uuid import UUID, uuid4

from fastapi import HTTPException
from sqlalchemy import and_, or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.notification import Notification, NotificationStatus, NotificationType
from app.models.user import User, UserStatus
from app.modules.accounts_agent.models.agent import (
    AgentFinding, AgentNotificationDelivery as Delivery, AgentNotificationJob as Job, AgentProposal,
)
from app.modules.accounts_agent.services import audit

logger = logging.getLogger(__name__)
MODULE = "accounts_agent"
MAX_REQUEUES = 3
_PENDING_KEY = "agent_notify_jobs"


def _worker():
    from app.modules.accounts_agent import worker          # imported late: the worker imports this module's package
    return worker


def _uuids(values) -> set:
    out = set()
    for v in values or ():
        try:
            out.add(v if isinstance(v, UUID) else UUID(str(v)))
        except ValueError:
            continue
    return out


# ── writing a job (inside the caller's transaction) ─────────────────────────────────────────────────────────────

def enqueue(db: Session, society_id: UUID, *, dedupe: str, priority: str, category: str, kind: str = "message",
            title: Optional[str] = None, body: Optional[str] = None, ntype: str = "alert", action_url: Optional[str] = "/accounts-agent",
            payload: Optional[dict] = None, exclude=(), skip=(), token: Optional[str] = None, lease_from=None) -> Job:
    """Add the job to the caller's transaction (savepoint + flush, NO commit): the caller's commit makes the job and the event that
    caused it durable together; its rollback removes both. `token` makes the job idempotent for one occurrence (a retried event
    names itself); without it every call is a new occurrence and the delivery-time de-duplication (one unread notification per
    person and key) keeps repeats quiet. `lease_from`: an event the calling worker holds; the job is born leased to that worker
    for the same lease, so its own pass delivers it and no other worker steps in first (a crash lets the lease expire)."""
    now = datetime.utcnow()
    key = f"{dedupe}:{token or uuid4().hex}"[:200]
    job = Job(society_id=society_id, idempotency_key=key, dedupe=dedupe[:200], kind=kind, category=category, priority=priority,
              ntype=ntype, title=(title or None) and title[:255], body=body, action_url=action_url, payload=payload,
              exclude=sorted(str(u) for u in _uuids(exclude)), skip=sorted(str(u) for u in _uuids(skip)),
              status="pending", attempts=0, next_attempt_at=now)
    if lease_from is not None and getattr(lease_from, "locked_by", None) and getattr(lease_from, "locked_until", None) \
            and lease_from.locked_until > now:
        job.status, job.locked_by, job.locked_until = "processing", lease_from.locked_by, lease_from.locked_until
    try:
        with db.begin_nested():
            db.add(job)
            db.flush()
    except IntegrityError:                                   # the same occurrence was already recorded
        existing = db.query(Job).filter(Job.society_id == society_id, Job.idempotency_key == key).first()
        if existing is not None:
            return existing
        raise
    db.info.setdefault(_PENDING_KEY, []).append(job.id)
    return job


# ── claiming (lease, row lock, back-off) ────────────────────────────────────────────────────────────────────────

def _due(now: datetime):
    return or_(and_(Job.status.in_(("pending", "failed")), Job.next_attempt_at <= now),
               and_(Job.status == "processing", Job.locked_until < now))


def claim(db: Session, worker_id: str, limit: int = 50, now: Optional[datetime] = None, ids=None, owned: bool = False) -> List[UUID]:
    """Lease up to `limit` due jobs: new ones, ones whose retry time has come, and ones a dead worker left behind (lease expired).
    `owned`: also the jobs born leased to THIS worker. PostgreSQL: FOR UPDATE SKIP LOCKED, so workers never take the same job."""
    w = _worker()
    now = now or datetime.utcnow()
    cond = or_(_due(now), and_(Job.status == "processing", Job.locked_by == worker_id)) if owned else _due(now)
    q = db.query(Job).filter(cond)
    if ids is not None:
        q = q.filter(Job.id.in_(list(ids)))
    q = q.order_by(Job.created_at).limit(limit)
    if db.get_bind().dialect.name == "postgresql":
        q = q.with_for_update(skip_locked=True)
    out: List[UUID] = []
    for j in q.all():
        j.attempts += 1
        if j.attempts > w.MAX_ATTEMPTS:                      # it keeps crashing its worker: park it, keep the reason
            _dead(db, j, j.last_error or "gave up after repeated worker crashes", now)
            continue
        j.status, j.locked_by, j.locked_until = "processing", worker_id, now + timedelta(seconds=w.LEASE_SECONDS)
        out.append(j.id)
    db.commit()
    return out


# ── delivering ──────────────────────────────────────────────────────────────────────────────────────────────────

def deliver_pending(db: Session) -> int:
    """After the caller's own commit: deliver, right away, the jobs this session enqueued. Best effort and never raises: whatever
    does not go out now stays a durable job that the worker delivers (and retries) later."""
    ids = db.info.pop(_PENDING_KEY, [])
    if not ids:
        return 0
    try:
        worker_id = f"inline:{os.getpid()}"
        return sum(deliver(db, jid, worker_id) for jid in claim(db, worker_id, ids=ids))
    except Exception:  # noqa: BLE001
        db.rollback()
        logger.exception("[accounts-agent] immediate notification delivery failed; the worker will deliver it")
        return 0


def deliver_due(db: Session, worker_id: str, limit: int = 50) -> int:
    """The worker's pass: everything due, plus the jobs this worker's own events created. Returns notifications written."""
    db.info.pop(_PENDING_KEY, None)
    total = 0
    try:
        for jid in claim(db, worker_id, limit, owned=True):
            total += deliver(db, jid, worker_id)
    except Exception:  # noqa: BLE001
        db.rollback()
        logger.exception("[accounts-agent] notification delivery pass failed")
    return total


def deliver(db: Session, job_id: UUID, worker_id: str) -> int:
    """Deliver one claimed job. Never raises. Returns the number of NEW in-app notifications written."""
    try:
        return _run(db, job_id, worker_id)
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        logger.warning("[accounts-agent] notification job %s failed: %s", job_id, type(exc).__name__)
        j = _load(db, job_id)
        if j is not None and j.status == "processing":
            _job_failed(db, j, f"{type(exc).__name__}: {str(exc)[:200]}")
        return 0


def _load(db: Session, job_id: UUID) -> Optional[Job]:
    return db.query(Job).filter(Job.id == job_id).populate_existing().first()


def _run(db: Session, job_id: UUID, worker_id: str) -> int:
    from app.modules.accounts_agent.services import notify, notify_routing as routing
    job = _load(db, job_id)
    if job is None or job.status != "processing" or job.locked_by != worker_id:
        return 0                                            # someone else holds it, or it is finished
    sid = job.society_id
    if job.kind == "findings" and job.title is None:
        rendered = notify.render_findings(db, job)
        if rendered is None:                                # every finding is announced through its prepared correction
            return _finish(db, job, 0)
    deliveries = db.query(Delivery).filter(Delivery.job_id == job.id).all()
    reresolve = bool((job.payload or {}).get("reresolve"))
    if not deliveries or reresolve:
        # First pass, or a requeue that cleared the unsent ones: choose the recipients now (Treasurer-first), once, and keep them.
        res = routing.resolve(db, sid, exclude=_uuids(job.exclude))
        told = {d.user_id for d in deliveries}
        targets = [u for u in res.user_ids if u not in _uuids(job.skip) and u not in told]
        if not res.user_ids:
            notify._undeliverable(db, sid, job.title or "Accounts Agent alert", job.dedupe)
            return _job_failed(db, job, "no eligible recipient: nobody in this society can receive Accounts Agent alerts")
        if not res.is_primary:
            notify._fallback_audit(db, sid, job.dedupe, res)
        if reresolve:
            job.payload = {k: v for k, v in (job.payload or {}).items() if k != "reresolve"}
        if not targets:
            return _finish(db, job, 0)                      # only the actor (or people already told) would be told
        for u in targets:
            db.add(Delivery(job_id=job.id, society_id=sid, user_id=u, stage="primary", route=res.route, fallback_reason=res.reason))
        db.commit()                                         # the recipients are fixed from here on
        job = _load(db, job_id)
    elif all(d.status == "sent" for d in deliveries):
        return _finish(db, job, 0)                          # a crash after the last delivery: nothing left to do
    created = _deliver_all(db, job)
    job = _load(db, job_id)
    created += _settle(db, job, routing)
    return created


def _deliver_all(db: Session, job: Job) -> int:
    created = 0
    for d in db.query(Delivery).filter(Delivery.job_id == job.id).order_by(Delivery.created_at).all():
        if d.status in ("pending", "failed"):
            created += _deliver_one(db, job, d.id)
    return created


def _deliver_one(db: Session, job: Job, delivery_id: UUID) -> int:
    w = _worker()
    q = db.query(Delivery).filter(Delivery.id == delivery_id).populate_existing()
    if db.get_bind().dialect.name == "postgresql":
        q = q.with_for_update()                             # a second worker waits here, then sees the finished delivery
    d = q.first()
    if d is None or d.status not in ("pending", "failed"):
        db.rollback()
        return 0
    user = db.get(User, d.user_id)
    if user is None or user.society_id != job.society_id or not user.is_active or user.status != UserStatus.ACTIVE:
        d.status, d.last_error = "dead", "the recipient is no longer an active member of this society"
        db.commit()
        return 0
    mine = [n for n in db.query(Notification).filter(Notification.user_id == d.user_id, Notification.module == MODULE,
                                                     Notification.entity_id == job.dedupe).all()
            if (n.extra_data or {}).get("job_id") == str(job.id)]
    if mine:                                                # crashed after the notification was written: adopt it, never duplicate
        d.status, d.notification_id, d.delivered_at, d.last_error = "sent", mine[0].id, datetime.utcnow(), None
        db.commit()
        return 0
    unread = (db.query(Notification).filter(Notification.user_id == d.user_id, Notification.module == MODULE,
                                            Notification.entity_id == job.dedupe, Notification.is_read == False).first())  # noqa: E712
    if unread is not None:                                  # the existing rule: no second unread alert for the same item
        d.status, d.notification_id, d.duplicate, d.delivered_at, d.last_error = "sent", unread.id, True, datetime.utcnow(), None
        db.commit()
        return 0
    meta = {"priority": job.priority, "category": job.category, "society_id": str(job.society_id), "route": d.route,
            "fallback_reason": d.fallback_reason, "job_id": str(job.id), **(job.payload or {})}
    from app.services.notification_service import NotificationService
    n = NotificationService.send(db, d.user_id, job.title, job.body, type=NotificationType(job.ntype), module=MODULE,
                                 entity_id=job.dedupe, action_url=job.action_url, metadata=meta, commit=False)
    if n is None or getattr(n.status, "value", n.status) == NotificationStatus.FAILED.value:
        d.attempts += 1
        d.last_error = "the in-app notification could not be saved" if n is None else "the notification channel rejected it"
        d.status = "dead" if d.attempts >= w.MAX_ATTEMPTS else "failed"
        db.commit()
        return 0
    d.status, d.notification_id, d.delivered_at, d.last_error = "sent", n.id, datetime.utcnow(), None
    db.commit()                                             # the notification and its delivery record become durable together
    if job.priority == "critical":
        try:
            from app.services.push_service import PushService
            PushService.send_to_user(db, d.user_id, job.title, job.body, route=job.action_url,
                                     data={"module": MODULE, "entity_id": job.dedupe}, urgent=True)
        except Exception:  # noqa: BLE001 — a push problem never undoes the in-app alert
            db.rollback()
    return 1


def _settle(db: Session, job: Job, routing) -> int:
    """Decide the job's state from its deliveries: done, retry (only the unsent), escalate (critical), or dead."""
    w = _worker()
    now = datetime.utcnow()
    ds = db.query(Delivery).filter(Delivery.job_id == job.id).all()
    waiting = [d for d in ds if d.status in ("pending", "failed")]
    sent = [d for d in ds if d.status == "sent"]
    dead = [d for d in ds if d.status == "dead"]
    if waiting:
        job.status, job.locked_by, job.locked_until = "failed", None, None
        job.next_attempt_at = now + w.backoff(max(d.attempts for d in waiting))
        job.last_error = (waiting[0].last_error or "delivery failed")[:300]
        db.commit()
        return 0
    if not dead:
        return _finish(db, job, 0)
    # Every recipient not yet told has run out of attempts.
    if (job.priority == "critical" and job.escalated_at is None and not sent
            and all(d.route == "treasurer" for d in ds)):
        # The ONE escalation rule: a critical alert nobody received goes once to the fallback tier (never the whole committee).
        esc = routing.resolve(db, job.society_id, exclude=_uuids(job.exclude) | {d.user_id for d in ds}, skip_treasurer=True)
        new = [u for u in esc.user_ids if u not in _uuids(job.skip)]
        audit.record(db, job.society_id, "notification_escalated", "notification", job.dedupe[:64], None,
                     {"to": esc.route, "recipients": len(new), "reason": "delivery_failed"})
        if new:
            for u in new:
                db.add(Delivery(job_id=job.id, society_id=job.society_id, user_id=u, stage="escalation", route=esc.route,
                                fallback_reason="delivery_failed"))
            job.escalated_at, job.attempts = now, 0
            db.commit()
            created = _deliver_all(db, _load(db, job.id))
            return created + _settle(db, _load(db, job.id), routing)
        db.commit()
    reasons = "; ".join(sorted({d.last_error or "delivery failed" for d in dead}))[:300]
    return _dead(db, job, reasons, now, delivered=len(sent), recipients=len(dead))


def _finish(db: Session, job: Job, created: int) -> int:
    job.status, job.sent_at, job.locked_by, job.locked_until, job.last_error = "sent", datetime.utcnow(), None, None, None
    db.commit()
    return created


def _job_failed(db: Session, job: Job, error: str) -> int:
    """A job-level problem (no recipient, unexpected error): retry with back-off; park it after MAX_ATTEMPTS. Never a success."""
    w = _worker()
    now = datetime.utcnow()
    job.last_error = error[:300]
    if job.attempts >= w.MAX_ATTEMPTS:
        return _dead(db, job, error, now)
    job.status, job.locked_by, job.locked_until = "failed", None, None
    job.next_attempt_at = now + w.backoff(job.attempts)
    db.commit()
    return 0


def _dead(db: Session, job: Job, error: str, now: datetime, delivered: int = 0, recipients: int = 0) -> int:
    job.status, job.dead_at, job.last_error, job.locked_by, job.locked_until = "dead", now, (error or "")[:300], None, None
    logger.warning("[accounts-agent] notification job %s parked as dead society=%s", job.id, job.society_id)
    audit.record(db, job.society_id, "notification_delivery_failed", "notification", job.dedupe[:64], None,
                 {"job_id": str(job.id), "priority": job.priority, "attempts": job.attempts, "recipients": recipients,
                  "delivered": delivered, "error": (error or "")[:200]})
    db.commit()
    return 0


# ── maintenance, visibility, recovery ───────────────────────────────────────────────────────────────────────────

def purge(db: Session, older_than: timedelta) -> int:
    """Retention: delivered jobs go after `older_than`. Dead and waiting ones are never purged."""
    ids = [r[0] for r in db.query(Job.id).filter(Job.status == "sent", Job.sent_at < datetime.utcnow() - older_than).all()]
    if not ids:
        return 0
    db.query(Delivery).filter(Delivery.job_id.in_(ids)).delete(synchronize_session=False)
    n = db.query(Job).filter(Job.id.in_(ids)).delete(synchronize_session=False)
    db.commit()
    return n


def counts(db: Session, society_id: UUID) -> dict:
    rows = db.query(Job.status, Job.created_at, Job.last_error, Job.dead_at).filter(Job.society_id == society_id,
                                                                                    Job.status.in_(("pending", "processing", "failed", "dead"))).all()
    waiting = [r for r in rows if r[0] in ("pending", "processing")]
    last = sorted((r for r in rows if r[0] in ("failed", "dead") and r[2]), key=lambda r: r[1], reverse=True)
    return {"pending": len(waiting), "failed": sum(1 for r in rows if r[0] == "failed"), "dead": sum(1 for r in rows if r[0] == "dead"),
            "oldest_pending_at": min(r[1] for r in waiting).isoformat() if waiting else None,
            "last_error": last[0][2] if last else None}


def job_dict(db: Session, j: Job) -> dict:
    """Management view. No title, body, payload or recipient identity: only state, counts and the (generic) failure reason."""
    ds = db.query(Delivery.status).filter(Delivery.job_id == j.id).all()
    return {"id": str(j.id), "kind": j.kind, "category": j.category, "priority": j.priority, "status": j.status,
            "attempts": j.attempts, "last_error": j.last_error, "created_at": j.created_at.isoformat() if j.created_at else None,
            "next_attempt_at": j.next_attempt_at.isoformat() if j.next_attempt_at else None,
            "sent_at": j.sent_at.isoformat() if j.sent_at else None, "dead_at": j.dead_at.isoformat() if j.dead_at else None,
            "escalated": j.escalated_at is not None, "requeue_count": j.requeue_count or 0,
            "requeues_left": max(MAX_REQUEUES - (j.requeue_count or 0), 0),
            "recipients": {"total": len(ds), **{s: sum(1 for r in ds if r[0] == s) for s in ("sent", "pending", "failed", "dead")}}}


def list_jobs(db: Session, society_id: UUID, status: Optional[str] = None) -> List[dict]:
    q = db.query(Job).filter(Job.society_id == society_id)
    q = q.filter(Job.status == status) if status else q.filter(Job.status.in_(("failed", "dead")))
    return [job_dict(db, j) for j in q.order_by(Job.created_at.desc()).limit(200)]


def requeue(db: Session, society_id: UUID, job_id: UUID, user) -> Job:
    """Administrative retry of a dead job (same society only, audited, bounded). Idempotent: repeating it while the job is
    already waiting changes nothing; a delivered job cannot be requeued. People already told are never told again; the
    recipients not yet told are chosen afresh (Treasurer-first)."""
    q = db.query(Job).filter(Job.id == job_id, Job.society_id == society_id)
    if db.get_bind().dialect.name == "postgresql":
        q = q.with_for_update()
    j = q.first()
    if j is None:
        raise HTTPException(404, "Notification job not found")
    if j.status == "sent":
        raise HTTPException(409, "This notification was already delivered.")
    if j.status != "dead":
        db.rollback()
        return j                                            # already waiting, retrying or being delivered: nothing more to do
    if (j.requeue_count or 0) >= MAX_REQUEUES:
        raise HTTPException(409, f"This notification was already requeued {MAX_REQUEUES} times and keeps failing. "
                                 "Check the society's alert recipients and the worker, then report it to support.")
    db.query(Delivery).filter(Delivery.job_id == j.id, Delivery.status != "sent").delete(synchronize_session=False)
    j.payload = {**(j.payload or {}), "reresolve": True}
    j.status, j.attempts, j.next_attempt_at = "pending", 0, datetime.utcnow()
    j.locked_by = j.locked_until = j.dead_at = j.escalated_at = None
    j.requeue_count = (j.requeue_count or 0) + 1
    audit.record(db, society_id, "notification_requeued", "notification", j.dedupe[:64], user.id,
                 {"job_id": str(j.id), "requeue_count": j.requeue_count, "last_error": (j.last_error or "")[:200]})
    db.commit()
    return j
