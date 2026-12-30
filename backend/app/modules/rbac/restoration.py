"""Sweeps open restoration obligations (R11 remediation, Revision 18 §9, Increment 4).

An emergency override's grant is reverted by rbac_purge_emergency_grant(obligation_id) — a SECURITY DEFINER
procedure (alembic/versions/c4d8e2a6f913_...) that makes the whole decision in one locked transaction: whether the
obligation's own activation has actually cleared, whether another still-open activation on the same (role,
permission) still needs the grant, and whether the current grant is even emergency-sourced. This module only finds
obligations to hand to it and records the outcome; it holds no part of that decision itself, so there is nothing
here for a race to catch.

Only PostgreSQL can run the procedure (it is raw SQL in a migration, not SQLAlchemy ORM metadata) — calling this
against SQLite raises, same as the Increment 3 procedures.
"""
import logging
from typing import Dict

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.models.rbac.emergency_override import RestorationObligation, EmergencyOverrideActivation, ClearanceState

logger = logging.getLogger("rbac.worker")

MILESTONE_IN_PROGRESS = "purge_in_progress"
MILESTONE_CONVERGED = "purge_converged"
MILESTONE_BLOCKED = "purge_blocked"

_CONVERGED_OUTCOMES = {"purged", "converged_independent_grant", "converged_already_absent"}


def _record_milestone(db: Session, obligation_id, milestone: str) -> None:
    db.execute(
        text("INSERT INTO restoration_obligation_activations (id, obligation_id, milestone, created_at, updated_at, is_active) "
             "VALUES (gen_random_uuid(), :oid, :m, now(), now(), true)"),
        {"oid": str(obligation_id), "m": milestone},
    )


def _claim_one(db: Session, exclude_ids) -> RestorationObligation | None:
    """One open obligation whose activation has cleared, locked for the rest of this transaction, skipping anything
    already handled earlier in this sweep (a 'blocked' outcome leaves resolved_at NULL on purpose — it needs a
    later sweep, not an immediate retry of the same unchanged state). SKIP LOCKED lets more than one worker process
    run this sweep at once without either blocking on, or double-handling, the same row — though the purge
    procedure's own lock on the obligation (and its own clearance check) would already make a second worker's
    attempt a safe no-op if this one somehow let it through."""
    q = (db.query(RestorationObligation)
         .join(EmergencyOverrideActivation, RestorationObligation.activation_id == EmergencyOverrideActivation.id)
         .filter(RestorationObligation.resolved_at.is_(None),
                 EmergencyOverrideActivation.clearance_state == ClearanceState.CLEARED))
    if exclude_ids:
        q = q.filter(RestorationObligation.id.notin_(exclude_ids))
    q = q.order_by(RestorationObligation.created_at)
    if db.get_bind().dialect.name == "postgresql":
        q = q.with_for_update(of=RestorationObligation, skip_locked=True)
    return q.first()


def resolve_one(db: Session, obligation: RestorationObligation) -> str:
    """Resolve one obligation; returns the procedure's outcome string. Converged outcomes mark the obligation
    resolved; 'blocked_still_needed' and 'blocked_not_cleared' leave it open for a later sweep."""
    _record_milestone(db, obligation.id, MILESTONE_IN_PROGRESS)
    outcome = db.execute(text("SELECT rbac_purge_emergency_grant(:oid)"), {"oid": str(obligation.id)}).scalar()
    if outcome in _CONVERGED_OUTCOMES:
        from datetime import datetime
        obligation.resolved_at = datetime.utcnow()
        _record_milestone(db, obligation.id, MILESTONE_CONVERGED)
    else:
        _record_milestone(db, obligation.id, MILESTONE_BLOCKED)
    db.commit()
    return outcome


def sweep_once(db: Session, limit: int = 200) -> Dict[str, int]:
    """Claim and resolve open, cleared obligations one at a time until none remain or `limit` is reached. Each
    obligation is its own transaction, so one failure never affects another."""
    counts = {"purged": 0, "converged": 0, "blocked": 0, "errors": 0}
    seen = set()
    for _ in range(limit):
        obligation = _claim_one(db, seen)
        if obligation is None:
            db.commit()  # release the (empty) read
            break
        seen.add(obligation.id)
        try:
            outcome = resolve_one(db, obligation)
        except Exception:  # noqa: BLE001 — one bad obligation must not stop the sweep
            db.rollback()
            logger.exception("[rbac-worker] obligation %s failed to resolve", obligation.id)
            counts["errors"] += 1
            continue
        if outcome == "purged":
            counts["purged"] += 1
        elif outcome in _CONVERGED_OUTCOMES:
            counts["converged"] += 1
        else:
            counts["blocked"] += 1
    return counts
