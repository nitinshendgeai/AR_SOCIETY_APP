"""Controlled automatic correction.

The agent may apply a correction by itself ONLY when ALL of these hold, each checked here in plain code (never by a
model, never from a confidence score):

1. the correction type is on ALLOWLIST below, which lives in code and changes only through code review;
2. the deployment switch ACCOUNTS_AGENT_AUTO_CORRECTION is on (default off; anything unparseable counts as off);
3. the PLATFORM administrator switched it on for this society (`AgentSettings.auto_correction_enabled`, default off,
   never settable by the society);
4. the society's subscription is active (or in a running trial);
5. the proposal is still PENDING and its source (the parked monitoring event) is unchanged and was never retried.

Anything else keeps or sends the proposal to the existing approval process. Every journal, posting, debit/credit, balance, bank,
bill, receipt, fund, tax, vendor or ledger-mapping correction is MANUAL_ONLY, and an unknown type is manual too.

The one allowlisted type today is `requeue_event`: re-run the agent's OWN monitoring of one voucher after that job was parked
as dead. It touches only `accounts_agent_events` (reset to pending, at most once automatically, bounded overall by
event_recovery.MAX_REQUEUES); no accounting record is read for writing. It is reversible (the event can be acknowledged or
parked again) and idempotent (only a dead, unacknowledged, never-requeued event qualifies, under a row lock).
Success is reported only after the worker has re-processed the event (`verify_pending`).
"""
import logging
import os
from datetime import datetime, timedelta
from typing import Dict, Optional
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.society import AccountStatus, Society
from app.models.user import User
from app.modules.accounts_agent.models.agent import AgentEvent, AgentFinding, AgentProposal, AgentSettings
from app.modules.accounts_agent.services import audit, engine, event_recovery, remarks

logger = logging.getLogger(__name__)

ENV_SWITCH = "ACCOUNTS_AGENT_AUTO_CORRECTION"
VERIFY_TIMEOUT = timedelta(hours=24)
JOB_RULE = "R-JOB-01"

# ── The eligibility matrix (code is the single source of truth; docs/ACCOUNTS_AGENT_AUTO_CORRECTION.md mirrors it) ──────────
# Category A: may execute automatically (when every gate in the module docstring passes).
ALLOWLIST = frozenset({"requeue_event"})
# Category B: a person must decide. Never executed automatically.
MANUAL_ONLY = {
    "cancel_voucher": "it cancels a voucher, which removes its effect from the books",
    "reverse_voucher": "it posts a reversing journal entry",
    "edit_voucher": "it changes the ledger lines (debits, credits or ledger mapping) of a voucher",
    "source_review": "it records a person's review of the source document; it cannot be done on their behalf",
    "remediation": "it records a committee decision on a compliance finding",
}
ALLOWED_REASON = {"requeue_event": "it only re-runs the agent's own monitoring of one voucher and changes no accounting record"}


def classify(action_type: str) -> dict:
    """Deterministic eligibility of a correction TYPE. Unknown types are manual."""
    if action_type in ALLOWLIST:
        return {"category": "A", "allowlisted": True, "reason": ALLOWED_REASON.get(action_type, "allowlisted")}
    return {"category": "B", "allowlisted": False,
            "reason": MANUAL_ONLY.get(action_type, "it is not on the automatic-correction allowlist, so it needs a person's approval")}


def global_enabled() -> bool:
    """The deployment switch. Only an explicit true/1/yes/on enables it; missing or garbled means OFF."""
    return os.environ.get(ENV_SWITCH, "").strip().lower() in ("1", "true", "yes", "on")


def society_enabled(db: Session, society_id: UUID) -> bool:
    row = db.query(AgentSettings.auto_correction_enabled).filter(AgentSettings.society_id == society_id).first()
    return bool(row and row[0] is True)


def society_entitled(db: Session, society_id: UUID) -> bool:
    s = db.get(Society, society_id)
    if s is None:
        return False
    status = s.account_status.value if hasattr(s.account_status, "value") else str(s.account_status)
    if status == AccountStatus.ACTIVE.value:
        return True
    return status == AccountStatus.TRIAL.value and not (s.trial_end_date and s.trial_end_date < datetime.utcnow().date())


def status(db: Session, society_id: UUID) -> dict:
    return {"platform_switch_on": global_enabled(), "society_enabled": society_enabled(db, society_id),
            "society_entitled": society_entitled(db, society_id), "allowlist": sorted(ALLOWLIST),
            "manual_only": {k: v for k, v in MANUAL_ONLY.items()},
            "effective": global_enabled() and society_enabled(db, society_id) and society_entitled(db, society_id)}


def set_society_enabled(db: Session, society_id: UUID, enabled: bool, admin: User) -> dict:
    """Platform administrator only (the route enforces it). Audited in the agent's trail."""
    s = engine.get_settings(db, society_id)
    old, s.auto_correction_enabled = bool(s.auto_correction_enabled), bool(enabled)
    audit.record(db, society_id, "auto_correction_config_changed", "settings", s.id, admin.id,
                 {"enabled": bool(enabled), "was": old, "allowlist": sorted(ALLOWLIST)})
    db.flush()                                    # the session may not autoflush: status() below must see the new value
    return status(db, society_id)


def _tell(send) -> None:
    """Record the alert as a durable job in the step's own transaction (call it BEFORE the step's commit, with commit=False), so the
    alert exists exactly when the step does. A notification problem never undoes or hides the correction."""
    try:
        from app.modules.accounts_agent.services import notify
        send(notify)
    except Exception:  # noqa: BLE001
        logger.exception("[accounts-agent] notification after an automatic correction failed")


def _deliver(db: Session) -> None:
    """After the step's commit: deliver what it recorded now (best effort; the worker delivers the rest)."""
    from app.modules.accounts_agent.services import notify
    notify.deliver_pending(db)


# ── detection of what can be corrected ─────────────────────────────────────────────────────────────────────────

def process_dead_events(db: Session, limit: int = 50) -> Dict[str, int]:
    """For societies where automatic correction is effectively on: give each parked, never-retried monitoring event a
    finding and a proposal, then try to execute it. Does nothing at all when the feature is off."""
    out = {"proposed": 0, "executed": 0, "blocked": 0}
    if not global_enabled():
        return out
    sids = [r[0] for r in db.query(AgentSettings.society_id).filter(AgentSettings.auto_correction_enabled == True).all()]  # noqa: E712
    for sid in sids:
        if not (society_enabled(db, sid) and society_entitled(db, sid)):
            continue
        events = (db.query(AgentEvent).filter(AgentEvent.society_id == sid, AgentEvent.status == "dead",
                                              AgentEvent.acknowledged_at.is_(None), AgentEvent.requeue_count == 0)
                  .order_by(AgentEvent.created_at).limit(limit).all())
        for e in events:
            try:
                if _propose(db, sid, e) is not None:
                    out["proposed"] += 1
            except Exception:  # noqa: BLE001 — one event never stops the others
                db.rollback()
                logger.exception("[accounts-agent] automatic correction failed society=%s event=%s", sid, e.id)
        # (re)try every waiting proposal of this society: new ones, and ones blocked earlier whose condition may have cleared
        for (pid,) in db.query(AgentProposal.id).filter(AgentProposal.society_id == sid, AgentProposal.status == "PENDING",
                                                         AgentProposal.action_type == "requeue_event").limit(limit).all():
            try:
                result = execute(db, sid, pid)
                if result == "executed":
                    out["executed"] += 1
                elif result.startswith("blocked"):
                    out["blocked"] += 1
            except Exception:  # noqa: BLE001
                db.rollback()
                logger.exception("[accounts-agent] automatic correction failed society=%s proposal=%s", sid, pid)
    return out


def _propose(db: Session, society_id: UUID, e: AgentEvent) -> Optional[AgentProposal]:
    """One finding and one proposal per parked event (idempotent: the finding's dedupe key names the event)."""
    key = f"{JOB_RULE}:{e.id}"
    if db.query(AgentFinding.id).filter(AgentFinding.society_id == society_id, AgentFinding.dedupe_key == key).first():
        return None
    v = engine.load_voucher(db, society_id, e.voucher_id)
    if v is None:                                   # nothing to monitor any more: not worth correcting
        return None
    f = AgentFinding(society_id=society_id, voucher_id=v.id, transaction_ref=v.voucher_number, voucher_date=v.voucher_date,
                     category="monitoring", finding_class="informational", severity="LOW", confidence=1.0,
                     rule_code=JOB_RULE, dedupe_key=key, title=f"Monitoring of {v.voucher_number} stopped after repeated failures"[:200],
                     explanation=(f"The agent's check of voucher {v.voucher_number} ({e.event_type}) failed {e.attempts or 0} times and was "
                                  f"parked. Until it runs again this voucher is not fully verified. Last error: {(e.last_error or 'not recorded')[:200]}"),
                     expected_behaviour="Every posted voucher is checked by the agent.", actual_behaviour="The check was parked as failed.",
                     evidence={"event_id": str(e.id), "event_type": e.event_type, "attempts": e.attempts},
                     recommended_action="Re-run the check once. If it fails again an administrator should look at the monitoring status.",
                     status="NEW")
    try:
        with db.begin_nested():
            db.add(f)
            db.flush()
    except IntegrityError:
        return None
    remarks.finding_detected(db, f)
    p = AgentProposal(society_id=society_id, finding_id=f.id, voucher_id=v.id, action_type="requeue_event", status="PENDING",
                      voucher_fingerprint="-", title=f"Re-run the check of {v.voucher_number}"[:200],
                      explanation=("Put the parked monitoring job back in the queue once. This changes no accounting record; the result is "
                                   "confirmed when the agent has re-checked the voucher."),
                      before_values={"event_id": str(e.id), "event_status": "dead", "requeue_count": 0, "voucher_number": v.voucher_number},
                      after_values={"event_status": "pending"}, impact=[], executable=False, created_by=None)
    db.add(p)
    f.status = "UNDER_REVIEW"
    db.flush()
    audit.record(db, society_id, "proposal_created", "proposal", p.id, None,
                 {"finding": str(f.id), "action": "requeue_event", "prepared_by_agent": True})
    remarks.proposal_created(db, p, f, None, True)
    db.commit()
    return p


# ── execution ──────────────────────────────────────────────────────────────────────────────────────────────────

def _lock(db: Session, society_id: UUID, proposal_id: UUID) -> Optional[AgentProposal]:
    q = db.query(AgentProposal).filter(AgentProposal.id == proposal_id, AgentProposal.society_id == society_id)
    if db.get_bind().dialect.name == "postgresql":
        q = q.with_for_update()
    return q.first()


def _stale(db: Session, p: AgentProposal, reason: str) -> str:
    p.status, p.decided_at = "STALE", datetime.utcnow()
    p.decision_note = f"Not applied: {reason}"
    f = db.get(AgentFinding, p.finding_id)
    if f is not None and f.status in ("NEW", "UNDER_REVIEW"):
        f.status, f.resolved_at, f.resolution_note = "RESOLVED", datetime.utcnow(), f"No longer needed: {reason}"
    audit.record(db, p.society_id, "proposal_stale", "proposal", p.id, None, {"reason": reason, "automatic": True})
    remarks.proposal_stale(db, p, reason)
    _tell(lambda n: n.notify_proposal_stale(db, p.society_id, p, reason, commit=False))
    db.commit()
    _deliver(db)
    return "stale"


def _block(db: Session, p: AgentProposal, code: str, reason: str) -> str:
    if remarks.auto_blocked(db, p, code, reason) is not None:          # a retry of the same block adds nothing
        audit.record(db, p.society_id, "auto_correction_blocked", "proposal", p.id, None, {"reason_code": code, "reason": reason})
        _tell(lambda n: n.notify_auto_blocked(db, p.society_id, p, reason, commit=False))
    db.commit()
    _deliver(db)
    return f"blocked:{code}"


def execute(db: Session, society_id: UUID, proposal_id: UUID) -> str:
    """Try to apply one allowlisted proposal automatically. Returns 'executed', 'stale', 'blocked:<code>' or a skip reason.
    Safe to call repeatedly and concurrently: the proposal row is locked and only a PENDING one proceeds."""
    p = _lock(db, society_id, proposal_id)
    if p is None:
        return "not_found"                                   # another society's (or no) proposal: nothing is read or changed
    if p.status != "PENDING":
        db.rollback()
        return f"skipped:{p.status.lower()}"                 # duplicate / concurrent execution: nothing happens, nothing is remarked
    cls = classify(p.action_type)
    if not cls["allowlisted"]:
        return _block(db, p, "not_allowlisted", f"automatic correction is not permitted: {cls['reason']}.")
    if not global_enabled():
        return _block(db, p, "disabled_platform", "automatic correction is switched off for this deployment.")
    if not society_enabled(db, society_id):
        return _block(db, p, "disabled_society", "automatic correction is not enabled for this society.")
    if not society_entitled(db, society_id):
        return _block(db, p, "not_entitled", "the society's subscription is not active.")
    try:
        event_id = UUID((p.before_values or {}).get("event_id", ""))
    except (ValueError, TypeError):
        return _stale(db, p, "the proposal does not name its monitoring event.")
    q = db.query(AgentEvent).filter(AgentEvent.id == event_id, AgentEvent.society_id == society_id)
    if db.get_bind().dialect.name == "postgresql":
        q = q.with_for_update()
    e = q.first()
    if e is None:
        return _stale(db, p, "the monitoring event no longer exists.")
    if e.status != "dead" or e.acknowledged_at is not None or (e.requeue_count or 0) > 0:
        return _stale(db, p, "the monitoring event is no longer waiting (it was retried, acknowledged or processed).")
    v = engine.load_voucher(db, society_id, e.voucher_id)
    if v is None:
        return _stale(db, p, "the voucher it monitors no longer exists in this society.")
    try:
        event_recovery.requeue(db, society_id, e.id, None, commit=False)
        p.status, p.decided_at = "VERIFYING", datetime.utcnow()
        p.decided_by, p.decision_note = None, "Applied automatically (allowlisted, non-financial)."
        p.result = {"executed": True, "automatic": True, "event_id": str(e.id), "verification": {"state": "pending"}}
        audit.record(db, society_id, "auto_correction_executed", "proposal", p.id, None,
                     {"action": p.action_type, "event_id": str(e.id), "voucher": v.voucher_number})
        remarks.auto_executed(db, p, f"re-queued the monitoring check of voucher {v.voucher_number}",
                              {"event_id": str(e.id), "voucher_number": v.voucher_number})
        _tell(lambda n: n.notify_auto_executed(db, society_id, p, commit=False))
        db.commit()
        _deliver(db)
        return "executed"
    except Exception as exc:  # noqa: BLE001 — roll the WHOLE step back, then record a controlled failure
        db.rollback()
        detail = str(exc.detail) if isinstance(exc, HTTPException) else type(exc).__name__
        p = _lock(db, society_id, proposal_id)
        p.status, p.decided_at = "FAILED", datetime.utcnow()
        p.result = {"executed": False, "automatic": True, "error": detail[:300]}
        audit.record(db, society_id, "proposal_failed", "proposal", p.id, None, {"error": detail[:200], "automatic": True})
        remarks.correction_failed(db, p, None, detail[:300])
        _tell(lambda n: n.notify_correction_failed(db, society_id, p, detail, commit=False))
        db.commit()
        _deliver(db)
        return "failed"


def approve_manually(db: Session, society_id: UUID, p: AgentProposal, user: User, note: Optional[str]) -> AgentProposal:
    """A person approves a `requeue_event` proposal the agent was not allowed (or not able) to apply itself. Same effect and
    the same verification; it is not a financial correction, so maker-checker (which guards the books) does not apply."""
    try:
        e = db.query(AgentEvent).filter(AgentEvent.id == UUID((p.before_values or {}).get("event_id", "")),
                                        AgentEvent.society_id == society_id).first()
    except (ValueError, TypeError):
        e = None
    if e is None or e.status != "dead" or e.acknowledged_at is not None:
        p.status, p.decided_by, p.decided_at = "STALE", user.id, datetime.utcnow()
        p.decision_note = "The monitoring event is no longer waiting; nothing was applied."
        audit.record(db, society_id, "proposal_stale", "proposal", p.id, user.id, {"reason": "event no longer dead"})
        remarks.proposal_stale(db, p, "the monitoring event is no longer waiting.", actor_id=user.id)
        db.commit()
        raise HTTPException(409, "The monitoring event is no longer waiting. Nothing was applied.")
    try:
        event_recovery.requeue(db, society_id, e.id, user, commit=False)
    except HTTPException as exc:
        db.rollback()
        p = _lock(db, society_id, p.id)
        p.status, p.decided_by, p.decided_at = "FAILED", user.id, datetime.utcnow()
        p.result = {"executed": False, "error": str(exc.detail)[:300]}
        audit.record(db, society_id, "proposal_failed", "proposal", p.id, user.id, {"error": str(exc.detail)[:200]})
        remarks.proposal_decided(db, p, user, "approved", note)
        remarks.correction_failed(db, p, user, str(exc.detail)[:300])
        db.commit()
        raise
    p.status, p.decided_by, p.decided_at, p.decision_note = "VERIFYING", user.id, datetime.utcnow(), note
    p.result = {"executed": True, "automatic": False, "event_id": str(e.id), "verification": {"state": "pending"}}
    audit.record(db, society_id, "proposal_approved", "proposal", p.id, user.id, {"action": p.action_type, "event_id": str(e.id)})
    remarks.proposal_decided(db, p, user, "approved", note)
    remarks.correction_executed(db, p, (p.before_values or {}).get("voucher_number", "?"), user)
    db.commit()
    return p


# ── verification ───────────────────────────────────────────────────────────────────────────────────────────────

def verify_pending(db: Session, limit: int = 100, now: Optional[datetime] = None) -> Dict[str, int]:
    """Confirm the result of every re-queued event: processed → verified; parked again, or still unprocessed after
    VERIFY_TIMEOUT → NOT fixed (stays open for a person). Until then the proposal is VERIFYING, never 'fixed'."""
    now = now or datetime.utcnow()
    out = {"verified": 0, "failed": 0, "waiting": 0}
    for p in db.query(AgentProposal).filter(AgentProposal.status == "VERIFYING", AgentProposal.action_type == "requeue_event") \
            .order_by(AgentProposal.decided_at).limit(limit).all():
        try:
            e = db.query(AgentEvent).filter(AgentEvent.id == UUID((p.result or {}).get("event_id")),
                                            AgentEvent.society_id == p.society_id).first()
            f = db.get(AgentFinding, p.finding_id)
            if e is not None and e.status in ("done", "skipped"):
                state, msg = "verified", "Verified: the agent re-ran the check and it completed. The voucher is monitored again. No further action."
            elif e is None or e.status == "dead" or (p.decided_at and now - p.decided_at > VERIFY_TIMEOUT):
                state, msg = "still_detected", ("Verification failed: the re-run did not complete (it failed again or did not finish in time), "
                                                "so the voucher is still not fully verified. Next: an administrator should check the monitoring status.")
            else:
                out["waiting"] += 1
                continue
            p.result = {**(p.result or {}), "verification": {"state": state, "finding_cleared": state == "verified"}}
            if state == "verified":
                p.status = "EXECUTED"
                if f is not None and f.status in ("NEW", "UNDER_REVIEW", "APPROVED"):
                    f.status, f.resolved_at, f.resolution_note = "RESOLVED", now, "Monitoring resumed after an automatic re-run."
                out["verified"] += 1
            else:
                p.status = "FAILED"
                if f is not None and f.status == "UNDER_REVIEW":
                    f.status = "NEW"                       # back on the people's list
                out["failed"] += 1
            audit.record(db, p.society_id, "proposal_verified" if state == "verified" else "verification_failed", "proposal",
                         p.id, None, {"state": state, "automatic": True})
            remarks.auto_verified(db, p, state, msg)
            _tell(lambda n: n.notify_correction_verified(db, p.society_id, p, commit=False) if state == "verified"
                  else n.notify_verification_failed(db, p.society_id, p, commit=False))
            db.commit()
            _deliver(db)
        except Exception:  # noqa: BLE001
            db.rollback()
            logger.exception("[accounts-agent] verification of an automatic correction failed")
    return out


def overview(db: Session, society_id: UUID, limit: int = 50) -> dict:
    """What management sees: the switches, the matrix, and automatic / blocked corrections with their remarks."""
    items = []
    q = (db.query(AgentProposal).filter(AgentProposal.society_id == society_id, AgentProposal.action_type.in_(tuple(ALLOWLIST)))
         .order_by(AgentProposal.created_at.desc()).limit(limit))
    for p in q:
        rs = remarks.list_for(db, society_id, proposal_id=p.id)
        blocked = [r for r in rs if r["event_type"] == remarks.AUTO_CORRECTION_BLOCKED]
        automatic = bool((p.result or {}).get("automatic"))
        items.append({"proposal_id": str(p.id), "finding_id": str(p.finding_id), "action_type": p.action_type, "status": p.status,
                      "automatic": automatic, "blocked_reason": blocked[-1]["details"]["reason"] if blocked and p.status == "PENDING" else None,
                      "execution": "executed" if (p.result or {}).get("executed") else "not_executed",
                      "verification": ((p.result or {}).get("verification") or {}).get("state"),
                      "created_at": p.created_at.isoformat(), "decided_at": p.decided_at.isoformat() if p.decided_at else None,
                      "actor": "agent" if automatic else (str(p.decided_by) if p.decided_by else None), "remarks": rs})
    return {**status(db, society_id), "matrix": {**{t: classify(t) for t in sorted(ALLOWLIST)}, **{t: classify(t) for t in MANUAL_ONLY}},
            "corrections": items}
