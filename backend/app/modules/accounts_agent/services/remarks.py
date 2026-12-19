"""Uniform Accounts Agent remarks: one plain-language, evidence-backed, APPEND-ONLY record for every finding and every
step of a correction (proposed, approved/rejected, executed, failed, stale, verified).

* Deterministic: the text is built from the finding, the proposal, the person's decision and the execution result that
  actually happened. No LLM writes a remark (`generated_by == "deterministic"`).
* Not a second audit log: `AgentAuditLog` stays the technical trail; a remark is the readable explanation that points at
  the same finding / proposal.
* Written in the SAME session as the event it describes and committed by the caller with it, so a rolled-back event
  leaves no remark behind. `dedupe_key` names the event: writing it again (a retried step) is a no-op.
* A remark never changes a financial record, and a failure to write one never breaks monitoring or an approval (it is
  logged and skipped inside a savepoint).
"""
import logging
from typing import Optional
from uuid import UUID

from sqlalchemy.orm import Session

from app.models.user import User
from app.modules.accounts_agent.models.agent import (
    UNIFIED_CLASS, AgentFinding, AgentProposal, AgentRemark, REMARK_SOURCES,
)

logger = logging.getLogger(__name__)

# event types (the remark's category)
FINDING_DETECTED = "finding_detected"
FINDING_REOPENED = "finding_reopened"
FINDING_REVIEWED = "finding_reviewed"
FINDING_AUTO_RESOLVED = "finding_auto_resolved"
PROPOSAL_CREATED = "proposal_created"
PROPOSAL_APPROVED = "proposal_approved"
PROPOSAL_ACKNOWLEDGED = "proposal_acknowledged"
PROPOSAL_REJECTED = "proposal_rejected"
PROPOSAL_STALE = "proposal_stale"
APPROVAL_REFUSED = "approval_refused"
VERIFICATION_UNAVAILABLE = "verification_unavailable"
CORRECTION_EXECUTED = "correction_executed"
CORRECTION_FAILED = "correction_failed"
CORRECTION_VERIFIED = "correction_verified"
EVENT_TYPES = (FINDING_DETECTED, FINDING_REOPENED, FINDING_REVIEWED, FINDING_AUTO_RESOLVED, PROPOSAL_CREATED,
               PROPOSAL_APPROVED, PROPOSAL_ACKNOWLEDGED, PROPOSAL_REJECTED, PROPOSAL_STALE, APPROVAL_REFUSED,
               VERIFICATION_UNAVAILABLE, CORRECTION_EXECUTED, CORRECTION_FAILED, CORRECTION_VERIFIED)

ACTION_WORDS = {"cancel_voucher": "cancelled the voucher", "reverse_voucher": "reversed the voucher in the open year",
                "edit_voucher": "edited the voucher's ledger lines", "source_review": "recorded the source review",
                "remediation": "recorded the remediation decision"}
CERTAINTY = {"CONFIRMED_ACCOUNTING_ERROR": "a confirmed rule failure",
             "CONFIRMED_STATUTORY_VALIDATION_FAILURE": "a confirmed statutory validation failure"}
SNAPSHOT_KEY = "_voucher_at_detection"


def _iso(dt) -> str:
    return dt.isoformat() if dt is not None else "-"


def _clean(evidence) -> Optional[dict]:
    """The finding's own evidence, minus the internal voucher snapshot."""
    return {k: v for k, v in (evidence or {}).items() if not str(k).startswith("_")} or None


def _name(db: Session, user_id) -> str:
    u = db.get(User, user_id) if user_id else None
    return (u.full_name if u else None) or "an authorised user"


def add(db: Session, society_id: UUID, dedupe_key: str, event_type: str, source: str, text: str, *,
        finding_id=None, proposal_id=None, actor_id=None, details: Optional[dict] = None) -> Optional[AgentRemark]:
    """Append one remark unless the event already has one. Never raises; the caller commits."""
    if source not in REMARK_SOURCES or event_type not in EVENT_TYPES:
        raise ValueError("unknown remark source or event type")           # a programming error, caught by the tests
    key = dedupe_key[:160]
    try:
        if db.query(AgentRemark.id).filter(AgentRemark.society_id == society_id, AgentRemark.dedupe_key == key).first():
            return None
        row = AgentRemark(society_id=society_id, finding_id=finding_id, proposal_id=proposal_id, event_type=event_type,
                          source=source, actor_id=actor_id, text=text[:4000], details=details, dedupe_key=key,
                          generated_by="deterministic")
        with db.begin_nested():
            db.add(row)
            db.flush()
        return row
    except Exception:  # noqa: BLE001 — a remark must never break monitoring or an approval
        logger.exception("[accounts-agent] could not write a remark society=%s event=%s", society_id, event_type)
        return None


# ── findings ────────────────────────────────────────────────────────────────────────────────────────────────────

def finding_detected(db: Session, f: AgentFinding) -> Optional[AgentRemark]:
    ref = f.transaction_ref or "a transaction"
    kind = CERTAINTY.get(UNIFIED_CLASS.get(f.finding_class, ""), "a suspicion or observation, not a proven error")
    parts = [f"Detected on {ref} ({f.category}, {f.severity.lower()} severity, rule {f.rule_code}): {f.title}.",
             f.explanation or "", f"This is {kind}."]
    if f.expected_behaviour or f.actual_behaviour:
        parts.append(f"Expected: {f.expected_behaviour or '-'}. Found: {f.actual_behaviour or '-'}.")
    parts.append(f"Recommended action: {f.recommended_action}" if f.recommended_action else
                 "Recommended action: review the entry and decide.")
    return add(db, f.society_id, f"finding:{f.id}:detected", FINDING_DETECTED, "agent", " ".join(p for p in parts if p),
               finding_id=f.id, details={
                   "transaction_ref": f.transaction_ref, "voucher_id": str(f.voucher_id) if f.voucher_id else None,
                   "rule_code": f.rule_code, "severity": f.severity, "classification": UNIFIED_CLASS.get(f.finding_class),
                   "confidence": f.confidence, "category": f.category, "evidence": _clean(f.evidence),
                   "expected": f.expected_behaviour, "actual": f.actual_behaviour,
                   "recommended_action": f.recommended_action, "engine": f.engine or "accounting"})


def finding_reopened(db: Session, f: AgentFinding) -> Optional[AgentRemark]:
    from datetime import datetime
    return add(db, f.society_id, f"finding:{f.id}:reopened:{datetime.utcnow().isoformat()}", FINDING_REOPENED, "agent",
               f"The compliance scan detected this again, so the finding was reopened: {f.title}.", finding_id=f.id,
               details={"rule_code": f.rule_code, "recommended_action": f.recommended_action})


def finding_auto_resolved(db: Session, f: AgentFinding, reason: str) -> Optional[AgentRemark]:
    return add(db, f.society_id, f"finding:{f.id}:auto_resolved:{_iso(f.resolved_at)}", FINDING_AUTO_RESOLVED, "agent",
               f"The agent closed this finding: {reason}. No books were changed by the agent.", finding_id=f.id,
               details={"reason": reason, "rule_code": f.rule_code, "transaction_ref": f.transaction_ref})


def finding_reviewed(db: Session, f: AgentFinding, user: User, old: str, new: str, note: Optional[str]):
    text = f"{_name(db, user.id)} changed the finding from {old} to {new}."
    if note:
        text += f" Comment: {note}"
    return add(db, f.society_id, f"finding:{f.id}:reviewed:{_iso(f.reviewed_at)}:{new}", FINDING_REVIEWED, "user", text,
               finding_id=f.id, actor_id=user.id, details={"from": old, "to": new, "comment": note})


# ── proposals ───────────────────────────────────────────────────────────────────────────────────────────────────

def proposal_created(db: Session, p: AgentProposal, f: AgentFinding, actor_id, auto: bool) -> Optional[AgentRemark]:
    who = ("The agent prepared this itself" if auto else f"{_name(db, actor_id)} asked for it")
    ledgers = sorted({r.get("account") for r in (p.impact or []) if r.get("account")})
    if p.executable:
        approval = ("Approval is required: a second authorised person (maker-checker) must approve it, and it is applied only "
                    "if the voucher is unchanged since this proposal.")
    else:
        approval = "It executes nothing: approving only records the decision; any correction is made separately by an authorised person."
    parts = [f"{who} to address the finding '{f.title}' ({f.rule_code}). Proposed: {p.title}. {p.explanation}",
             f"Affects voucher {f.transaction_ref}." if f.transaction_ref else "",
             f"Ledgers affected: {', '.join(ledgers)}." if ledgers else "", approval]
    return add(db, p.society_id, f"proposal:{p.id}:created", PROPOSAL_CREATED, "agent" if auto else "user",
               " ".join(x for x in parts if x), finding_id=f.id, proposal_id=p.id, actor_id=None if auto else actor_id,
               details={"action_type": p.action_type, "executable": p.executable, "approval_required": True,
                        "prepared_by_agent": auto, "voucher_id": str(p.voucher_id) if p.voucher_id else None,
                        "transaction_ref": f.transaction_ref, "ledgers": ledgers, "impact": p.impact,
                        "limitations": ("Nothing changes until approved." if p.executable else "Records a decision only.")})


def proposal_decided(db: Session, p: AgentProposal, user: User, decision: str, note: Optional[str]):
    """decision: approved | acknowledged | rejected"""
    ev = {"approved": PROPOSAL_APPROVED, "acknowledged": PROPOSAL_ACKNOWLEDGED, "rejected": PROPOSAL_REJECTED}[decision]
    text = f"{decision.capitalize()} by {_name(db, user.id)} on {_iso(p.decided_at)}: {p.title}."
    if note:
        text += f" Comment: {note}"
    if decision == "approved":
        text += " The correction is applied next; see the execution remark for the result."
    return add(db, p.society_id, f"proposal:{p.id}:{decision}:{_iso(p.decided_at)}", ev, "user", text,
               finding_id=p.finding_id, proposal_id=p.id, actor_id=user.id,
               details={"decision": decision, "comment": note, "decided_at": _iso(p.decided_at),
                        "proposed_by": str(p.created_by) if p.created_by else "agent"})


def approval_refused(db: Session, p: AgentProposal, user: User, reason: str, text: str):
    """A required approval is missing or not allowed (maker-checker). Each refusal is its own event."""
    from datetime import datetime
    return add(db, p.society_id, f"proposal:{p.id}:refused:{user.id}:{datetime.utcnow().isoformat()}", APPROVAL_REFUSED,
               "user", f"{_name(db, user.id)} could not approve this proposal: {text} Nothing was changed.",
               finding_id=p.finding_id, proposal_id=p.id, actor_id=user.id, details={"reason": reason})


def verification_unavailable(db: Session, p: AgentProposal, user: User):
    from datetime import datetime
    return add(db, p.society_id, f"proposal:{p.id}:unverified:{user.id}:{datetime.utcnow().isoformat()}",
               VERIFICATION_UNAVAILABLE, "agent",
               "The agent could not re-check the voucher before applying the correction (one of its checks failed), so nothing "
               "was applied and the proposal is still waiting. Next: try again in a few minutes.",
               finding_id=p.finding_id, proposal_id=p.id, actor_id=user.id, details={"stage": "before_approval"})


def proposal_stale(db: Session, p: AgentProposal, reason: str, *, duplicate: bool = False, actor_id=None):
    return add(db, p.society_id, f"proposal:{p.id}:stale:{_iso(p.decided_at)}", PROPOSAL_STALE,
               "user" if actor_id else "agent",
               f"This proposal was not applied: {reason} Next: ask the agent to re-check the finding if it still matters.",
               finding_id=p.finding_id, proposal_id=p.id, actor_id=actor_id,
               details={"reason": reason, "duplicate_no_longer_holds": duplicate, "applied": False})


# ── execution and verification ──────────────────────────────────────────────────────────────────────────────────

def correction_executed(db: Session, p: AgentProposal, voucher_number: str, user: User, reversal_number: Optional[str] = None):
    """Added in the SAME transaction as the accounting change (the service commits both), so it exists only if the change
    was committed. It does not claim the issue is fixed: the verification remark does that."""
    word = ACTION_WORDS.get(p.action_type, p.action_type)
    text = f"Executed: {word} {voucher_number}" + (f" (mirror journal {reversal_number})" if reversal_number else "") + \
           f", approved by {_name(db, user.id)}. The agent now re-checks the result."
    return add(db, p.society_id, f"proposal:{p.id}:executed:{_iso(p.decided_at)}", CORRECTION_EXECUTED, "correction", text,
               finding_id=p.finding_id, proposal_id=p.id, actor_id=user.id,
               details={"outcome": "executed", "action_taken": p.action_type, "execution_reference": str(p.id),
                        "voucher_number": voucher_number, "reversal_voucher": reversal_number, "before": p.before_values and
                        {k: p.before_values.get(k) for k in ("voucher_number", "amount", "is_cancelled")},
                        "impact": p.impact, "verification": "pending"})


def correction_failed(db: Session, p: AgentProposal, user: User, error: str):
    return add(db, p.society_id, f"proposal:{p.id}:failed:{_iso(p.decided_at)}", CORRECTION_FAILED, "correction",
               f"Not executed: {error} No books were changed. Next: read the reason; if the voucher still needs correcting, "
               "ask the agent to re-check the finding or correct it in Accounts.",
               finding_id=p.finding_id, proposal_id=p.id, actor_id=user.id,
               details={"outcome": "failed", "action_attempted": p.action_type, "error": error[:300], "books_changed": False,
                        "further_action_required": True})


def correction_verified(db: Session, p: AgentProposal, verification: dict):
    cleared, incomplete = verification.get("finding_cleared"), bool(verification.get("verification_incomplete"))
    if incomplete:
        text, outcome, more = ("Verification incomplete: the correction was applied, but one of the agent's checks could not run, so "
                               "the finding stays open. Next: review the finding or check the monitoring status.",
                               "verification_incomplete", True)
    elif cleared:
        text, outcome, more = "Verified: the agent re-checked the voucher and the issue is no longer detected. No further action.", "verified", False
    else:
        rules = ", ".join(verification.get("remaining_rules") or []) or "the same rule"
        text, outcome, more = (f"Verification failed: the correction was applied but the issue is still detected ({rules}). "
                               "Next: review the finding.", "still_detected", True)
    return add(db, p.society_id, f"proposal:{p.id}:verified:{_iso(p.decided_at)}", CORRECTION_VERIFIED, "agent", text,
               finding_id=p.finding_id, proposal_id=p.id,
               details={"outcome": outcome, "verification": verification, "further_action_required": more})


# ── reading ─────────────────────────────────────────────────────────────────────────────────────────────────────

def remark_dict(r: AgentRemark) -> dict:
    return {"id": str(r.id), "event_type": r.event_type, "source": r.source, "actor_id": str(r.actor_id) if r.actor_id else None,
            "finding_id": str(r.finding_id) if r.finding_id else None, "proposal_id": str(r.proposal_id) if r.proposal_id else None,
            "text": r.text, "details": r.details, "generated_by": r.generated_by, "created_at": r.created_at.isoformat()}


def list_for(db: Session, society_id: UUID, *, finding_id=None, proposal_id=None, limit: int = 200) -> list:
    """Remarks of ONE society, oldest first. A finding's list includes its proposals' remarks."""
    q = db.query(AgentRemark).filter(AgentRemark.society_id == society_id)
    if finding_id is not None:
        q = q.filter(AgentRemark.finding_id == finding_id)
    if proposal_id is not None:
        q = q.filter(AgentRemark.proposal_id == proposal_id)
    return [remark_dict(r) for r in q.order_by(AgentRemark.created_at, AgentRemark.id).limit(limit).all()]
