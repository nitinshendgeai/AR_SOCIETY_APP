"""Accounts Agent alerts. WHAT is said lives here, WHO hears it in `notify_routing` (Treasurer first), and HOW it is delivered
in `notify_outbox`: every function below writes a durable job (in the caller's transaction when `commit=False`) and the worker
delivers it, with per-recipient state, retries and a dead-letter state. Grouped (one alert per batch) and de-duplicated (no
second unread one for the same key)."""
import logging
from typing import Iterable, List, Optional
from uuid import UUID

from sqlalchemy.orm import Session

from app.models.notification import Notification, NotificationType
from app.models.permission import Permission, RolePermission
from app.models.user import User, UserRole
from app.modules.accounts_agent.models.agent import AgentFinding, SEVERITY_RANK
from app.modules.accounts_agent.services import audit
from app.modules.accounts_agent.services.engine import get_settings, severity_at_least

logger = logging.getLogger(__name__)
MODULE = "accounts_agent"


def recipients(db: Session, society_id: UUID) -> List[UUID]:
    """Active admin/committee users of THIS society."""
    rows = (db.query(User.id).join(UserRole, UserRole.user_id == User.id)
            .join(RolePermission, RolePermission.role_id == UserRole.role_id)
            .join(Permission, Permission.id == RolePermission.permission_id)
            .filter(User.society_id == society_id, User.is_active == True, Permission.code == "admin_committee")  # noqa: E712
            .distinct().all())
    return [r[0] for r in rows]


PRIORITIES = ("critical", "high", "normal")


def priority_of_severity(severity: str) -> str:
    """The finding's own severity decides (no financial severity is invented): CRITICAL → critical, HIGH → high, else normal."""
    return {"CRITICAL": "critical", "HIGH": "high"}.get(severity, "normal")


def _society_name(db: Session, society_id: UUID) -> str:
    from app.models.society import Society
    s = db.get(Society, society_id)
    return (s.name if s else None) or "Society"


def _short(text: Optional[str], n: int = 160) -> str:
    t = " ".join((text or "").split())
    return t if len(t) <= n else t[: n - 1].rstrip() + "…"


def _send(db: Session, society_id: UUID, title: str, body: str, dedupe: str, *, ntype=NotificationType.ALERT,
          action_url: str = "/accounts-agent", priority: str = "normal", category: str = "finding",
          exclude: Iterable[UUID] = (), skip: Iterable[UUID] = (), commit: bool = True, extra: Optional[dict] = None,
          token: Optional[str] = None) -> int:
    """Record the alert as a durable job; recipients are chosen at delivery (Treasurer-first, see notify_routing).
    `exclude`: people who cannot act on this item (the next tier takes over); `skip`: people who must not be told (the actor).
    `commit=False`: the caller is inside its own transaction; the job joins it and is delivered by the worker (or by
    `deliver_pending` after the caller's commit). `commit=True`: the job is committed, then delivered at once (best effort).
    Returns the notifications written now. Never raises: a notification problem must not undo the work that caused it."""
    from app.modules.accounts_agent.services import notify_outbox as outbox
    if priority not in PRIORITIES:
        raise ValueError("unknown priority")
    try:
        outbox.enqueue(db, society_id, dedupe=dedupe, priority=priority, category=category, title=title,
                       body=f"{_society_name(db, society_id)}: {body}", ntype=ntype.value, action_url=action_url,
                       payload=extra, exclude=exclude, skip=skip, token=token)
        if commit:
            db.commit()
    except Exception:  # noqa: BLE001
        if commit:
            db.rollback()
        logger.exception("[accounts-agent] could not record a notification job society=%s key=%s", society_id, dedupe)
        return 0
    return outbox.deliver_pending(db) if commit else 0


def deliver_pending(db: Session) -> int:
    """After the caller's own commit: deliver now the alerts it recorded with commit=False (the worker does it otherwise)."""
    from app.modules.accounts_agent.services import notify_outbox as outbox
    return outbox.deliver_pending(db)


def _fallback_audit(db: Session, society_id: UUID, dedupe: str, res) -> None:
    """Why the Treasurer was not the route, once a day per alert key."""
    from datetime import datetime, timedelta
    from app.modules.accounts_agent.models.agent import AgentAuditLog
    key = dedupe[:64]
    db.flush()
    seen = (db.query(AgentAuditLog.id).filter(AgentAuditLog.society_id == society_id, AgentAuditLog.action == "notification_fallback",
                                              AgentAuditLog.entity_id == key,
                                              AgentAuditLog.created_at > datetime.utcnow() - timedelta(days=1)).first())
    if not seen:
        audit.record(db, society_id, "notification_fallback", "notification", key, None,
                     {"route": res.route, "reason": res.reason, "recipients": len(res.user_ids)})


def _undeliverable(db: Session, society_id: UUID, title: str, dedupe: str) -> None:
    """The society has nobody who can receive agent alerts: record it in the audit trail (once a day per alert key) and in
    the log, and `status()` reports `no_alert_recipients`, so the gap is visible rather than silent."""
    from datetime import datetime, timedelta
    from app.modules.accounts_agent.models.agent import AgentAuditLog
    key = dedupe[:64]
    db.flush()                                  # an alert recorded a moment ago in this session counts too
    since = datetime.utcnow() - timedelta(days=1)
    seen = (db.query(AgentAuditLog.id).filter(AgentAuditLog.society_id == society_id, AgentAuditLog.action == "alert_undeliverable",
                                              AgentAuditLog.entity_id == key, AgentAuditLog.created_at > since).first())
    logger.warning("[accounts-agent] alert not delivered: society=%s has no administrator or committee member who can receive it", society_id)
    if not seen:
        audit.record(db, society_id, "alert_undeliverable", "notification", key, None, {"title": title[:120]})


def _cannot_act(db: Session, society_id: UUID, proposal) -> set:
    """People who may not approve this correction (maker-checker): its proposer and the voucher's maker/submitter/approver/editor.
    Only for corrections that change the books; the next routing tier then takes over."""
    if proposal.action_type not in ("cancel_voucher", "reverse_voucher", "edit_voucher"):
        return set()
    from app.modules.accounts_agent.services import engine
    out = {proposal.created_by} if proposal.created_by else set()
    v = engine.load_voucher(db, society_id, proposal.voucher_id) if proposal.voucher_id else None
    if v is not None:
        out |= {v.created_by, v.submitted_by, v.approved_by, v.edited_by}
    return {u for u in out if u}


def _remark_line(db: Session, society_id: UUID, proposal) -> str:
    """The latest append-only remark about the proposal (the explanation of record), shortened."""
    from app.modules.accounts_agent.models.agent import AgentRemark
    r = (db.query(AgentRemark.text).filter(AgentRemark.society_id == society_id, AgentRemark.proposal_id == proposal.id)
         .order_by(AgentRemark.created_at.desc(), AgentRemark.id.desc()).first())
    return _short(r[0], 200) if r else ""


def _ref(db: Session, proposal) -> str:
    f = db.get(AgentFinding, proposal.finding_id)
    return (f.transaction_ref if f and f.transaction_ref else None) or "a transaction"


def compose_findings(worth: List[AgentFinding]):
    """The wording of a findings alert (unchanged since Prompt 4): (title, body, dedupe, priority, extra). `worth` is sorted."""
    crit = sum(1 for f in worth if f.severity == "CRITICAL")
    high = sum(1 for f in worth if f.severity == "HIGH")
    prio = priority_of_severity(worth[0].severity)
    nxt = lambda f: _short(f.recommended_action, 140) or "Open the Accounts Agent to review."       # noqa: E731
    if len(worth) == 1:
        f = worth[0]
        title, dedupe = f"Accounts Agent: {f.severity.title()} — {f.title}"[:200], f"finding:{f.id}"
        body = f"{f.transaction_ref or 'A transaction'} ({f.severity.title()}, new): {_short(f.title, 120)}. Next: {nxt(f)}"
    else:
        title = f"Accounts Agent: {len(worth)} findings need review"
        body = (f"{crit} critical, {high} high-severity and {len(worth) - crit - high} other new finding(s). "
                f"Most serious: {worth[0].transaction_ref or 'a transaction'} — {_short(worth[0].title, 100)}.")
        dedupe = f"batch:{worth[0].id}"
    return title, body, dedupe, prio, {"finding_ids": [str(f.id) for f in worth][:20]}


def enqueue_findings(db: Session, society_id: UUID, findings: List[AgentFinding], token: Optional[str] = None, lease_from=None):
    """Record ONE alert for the findings at or above the society's notification threshold (its existing preference), in the
    caller's transaction (no commit): the findings and their alert become durable together. A CRITICAL finding is never held
    back by the threshold. The text is written at delivery, from the findings, so a finding that was announced through its
    prepared correction is not announced twice. Returns the job, or None when nothing is worth an alert."""
    from app.modules.accounts_agent.services import notify_outbox as outbox
    minimum = get_settings(db, society_id).notify_min_severity
    worth = [f for f in findings if f.severity == "CRITICAL" or severity_at_least(f.severity, minimum)]
    if not worth:
        return None
    worth.sort(key=lambda f: SEVERITY_RANK[f.severity])
    return outbox.enqueue(db, society_id, kind="findings", dedupe="findings", priority=priority_of_severity(worth[0].severity),
                          category="finding", payload={"finding_ids": [str(f.id) for f in worth][:200]}, token=token, lease_from=lease_from)


def render_findings(db: Session, job) -> Optional[tuple]:
    """Fill a findings job's wording at delivery. Findings that already have a prepared correction are announced through it."""
    from app.modules.accounts_agent.models.agent import AgentProposal
    ids = [UUID(i) for i in (job.payload or {}).get("finding_ids", [])]
    covered = {r[0] for r in db.query(AgentProposal.finding_id).filter(AgentProposal.society_id == job.society_id,
                                                                       AgentProposal.finding_id.in_(ids))}
    worth = [f for f in db.query(AgentFinding).filter(AgentFinding.society_id == job.society_id, AgentFinding.id.in_(ids)).all()
             if f.id not in covered]
    if not worth:
        return None
    worth.sort(key=lambda f: SEVERITY_RANK[f.severity])
    title, body, dedupe, prio, extra = compose_findings(worth)
    job.title, job.body, job.dedupe, job.priority = title, f"{_society_name(db, job.society_id)}: {body}", dedupe, prio
    job.payload = {**(job.payload or {}), **extra}
    return title, body


def notify_findings(db: Session, society_id: UUID, findings: List[AgentFinding], commit: bool = True) -> int:
    """One grouped alert for the findings worth announcing (see enqueue_findings)."""
    from app.modules.accounts_agent.services import notify_outbox as outbox
    try:
        job = enqueue_findings(db, society_id, findings)
        if commit:
            db.commit()
    except Exception:  # noqa: BLE001
        if commit:
            db.rollback()
        logger.exception("[accounts-agent] could not record a findings alert society=%s", society_id)
        return 0
    return outbox.deliver_pending(db) if (commit and job is not None) else 0


def notify_proposal_needs_approval(db: Session, society_id: UUID, proposal, commit: bool = True) -> int:
    return _send(db, society_id, "Accounts Agent: correction awaiting approval",
                 f"{_ref(db, proposal)}: {_short(proposal.title, 120)} — status: waiting for approval. {_remark_line(db, society_id, proposal)}",
                 f"proposal:{proposal.id}", ntype=NotificationType.APPROVAL, commit=commit, priority="high", category="proposal",
                 action_url=f"/accounts-agent/proposals/{proposal.id}", exclude=_cannot_act(db, society_id, proposal),
                 extra={"proposal_id": str(proposal.id), "finding_id": str(proposal.finding_id)})


def notify_correction_prepared(db: Session, society_id: UUID, finding: AgentFinding, proposal, commit: bool = True) -> int:
    """The agent found a certain error and has the correction ready: one alert with both, a tap from the approval."""
    prio = "critical" if finding.severity == "CRITICAL" else "high"
    return _send(db, society_id, f"Accounts Agent: {finding.title}, correction ready"[:200],
                 f"{finding.transaction_ref or 'A transaction'} ({finding.severity.title()}): {_short(finding.title, 100)}. Correction prepared: "
                 f"{_short(proposal.title, 100)} — status: waiting for approval. Nothing changes until an authorised person approves it.",
                 f"correction-ready:{proposal.id}", ntype=NotificationType.APPROVAL, commit=commit, priority=prio, category="proposal",
                 action_url=f"/accounts-agent/proposals/{proposal.id}", exclude=_cannot_act(db, society_id, proposal),
                 extra={"proposal_id": str(proposal.id), "finding_id": str(finding.id)})


def notify_proposal_decided(db: Session, society_id: UUID, proposal, outcome: str, actor_id: UUID, commit: bool = True) -> int:
    """A decision was made by a person: the Treasurer is told (not the person who just decided)."""
    return _send(db, society_id, f"Accounts Agent: proposal {outcome}", f"{_ref(db, proposal)}: '{_short(proposal.title, 100)}' was {outcome}.",
                 f"proposal-{outcome}:{proposal.id}", ntype=NotificationType.INFO, commit=commit, priority="normal", category="proposal",
                 action_url=f"/accounts-agent/proposals/{proposal.id}", skip=[actor_id] if actor_id else (),
                 extra={"proposal_id": str(proposal.id)})


def notify_correction_verified(db: Session, society_id: UUID, proposal, actor_id=None, commit: bool = True) -> int:
    return _send(db, society_id, "Accounts Agent: correction verified",
                 f"{_ref(db, proposal)}: '{_short(proposal.title, 100)}' was applied and the agent re-checked it — the issue is no longer detected.",
                 f"verified:{proposal.id}", ntype=NotificationType.INFO, commit=commit, priority="normal", category="proposal",
                 action_url=f"/accounts-agent/proposals/{proposal.id}", skip=[actor_id] if actor_id else (),
                 extra={"proposal_id": str(proposal.id)})


def notify_verification_failed(db: Session, society_id: UUID, proposal, incomplete: bool = False, commit: bool = True) -> int:
    why = "could not be fully re-checked" if incomplete else "is still detected after the correction"
    return _send(db, society_id, "Accounts Agent: correction needs a second look",
                 f"{_ref(db, proposal)}: '{_short(proposal.title, 100)}' was applied but the issue {why}. Next: review the finding.",
                 f"verification-failed:{proposal.id}", priority="high", category="proposal",
                 action_url=f"/accounts-agent/proposals/{proposal.id}", commit=commit, extra={"proposal_id": str(proposal.id)})


def notify_correction_failed(db: Session, society_id: UUID, proposal, error: str, commit: bool = True) -> int:
    return _send(db, society_id, "Accounts Agent: a correction failed",
                 f"{_ref(db, proposal)}: '{_short(proposal.title, 100)}' could not be applied — {_short(error, 120)}. "
                 "No books were changed. Next: review the finding or correct the entry in Accounts.",
                 f"correction-failed:{proposal.id}", priority="critical", category="proposal",
                 action_url=f"/accounts-agent/proposals/{proposal.id}", commit=commit, extra={"proposal_id": str(proposal.id)})


def notify_proposal_stale(db: Session, society_id: UUID, proposal, reason: str, commit: bool = True) -> int:
    return _send(db, society_id, "Accounts Agent: a proposal is no longer valid",
                 f"{_ref(db, proposal)}: '{_short(proposal.title, 100)}' was not applied — {_short(reason, 140)}",
                 f"proposal-stale:{proposal.id}", priority="high", category="proposal",
                 action_url=f"/accounts-agent/proposals/{proposal.id}", commit=commit, extra={"proposal_id": str(proposal.id)})


def notify_auto_blocked(db: Session, society_id: UUID, proposal, reason: str, commit: bool = True) -> int:
    return _send(db, society_id, "Accounts Agent: needs your approval (not applied automatically)",
                 f"{_ref(db, proposal)}: '{_short(proposal.title, 100)}' could not be applied automatically — {_short(reason, 140)} "
                 "Status: waiting for approval.",
                 f"auto-blocked:{proposal.id}", ntype=NotificationType.APPROVAL, commit=commit, priority="high", category="proposal",
                 action_url=f"/accounts-agent/proposals/{proposal.id}", extra={"proposal_id": str(proposal.id)})


def notify_auto_executed(db: Session, society_id: UUID, proposal, commit: bool = True) -> int:
    return _send(db, society_id, "Accounts Agent: applied automatically",
                 f"{_ref(db, proposal)}: '{_short(proposal.title, 100)}' was applied automatically (no accounting record touched). "
                 "Status: verifying; you will be told the result.",
                 f"auto-executed:{proposal.id}", ntype=NotificationType.INFO, commit=commit, priority="normal", category="proposal",
                 action_url=f"/accounts-agent/proposals/{proposal.id}", extra={"proposal_id": str(proposal.id)})


def notify_job_failure(db: Session, society_id: UUID, event_id, attempts: int, commit: bool = True) -> int:
    return _send(db, society_id, "Accounts Agent: monitoring job is failing",
                 f"A monitoring job failed {attempts} times and has been parked (more may follow; they share this alert). Findings may be delayed; an administrator should check the worker.",
                 f"job-failed:{society_id}", commit=commit, priority="high", category="monitoring")       # one unread alert per society (P2-01)


def notify_learning_complete(db: Session, society_id: UUID, run, commit: bool = True) -> int:
    return _send(db, society_id, "Accounts Agent: learning completed",
                 f"Learned from {run.voucher_count} vouchers ({run.window_start:%d %b %Y} – {run.window_end:%d %b %Y}); "
                 f"confidence: {run.confidence_label}.", f"learning:{run.id}", ntype=NotificationType.INFO, commit=commit, priority="normal", category="monitoring")


def notify_scan_incomplete(db: Session, society_id: UUID, failed_checks: List[str], parked: bool = False, commit: bool = True) -> int:
    """The compliance scan could not run every check. Existing findings were left unchanged; told once (while the previous alert is
    unread), and again if the retries have been parked."""
    n = len(failed_checks)
    if parked:
        return _send(db, society_id, "Accounts Agent: compliance scan keeps failing",
                     f"{n} compliance check(s) failed in repeated scans, so the scan is paused until tomorrow. Your existing "
                     "findings are unchanged. An administrator should check the monitoring status.",
                     f"scan-parked:{society_id}", commit=commit, priority="high", category="monitoring")
    return _send(db, society_id, "Accounts Agent: compliance scan incomplete",
                 f"{n} compliance check(s) could not run. Your existing findings were left unchanged and the scan will be "
                 "retried automatically.", f"scan-incomplete:{society_id}", priority="high", category="monitoring")


def notify_ai_budget(db: Session, society_id: UUID, level: int, month: str, spent: int, budget: int, commit: bool = True) -> int:
    """The AI allowance has passed 75%, 90% or 100% of the month's budget. One job per society, month and level (the token makes
    it idempotent), so the same warning is never sent twice."""
    pct = {75: "75%", 90: "90%", 100: "100%"}.get(level, f"{level}%")
    if level >= 100:
        title = "Accounts Agent: AI allowance used up"
        body = (f"The AI allowance for {month} is used up ({spent:,} of {budget:,} tokens). AI answers pause until it renews or "
                "is raised; monitoring, findings and answers from your own records keep working.")
    else:
        title = f"Accounts Agent: {pct} of the AI allowance used"
        body = (f"{spent:,} of {budget:,} tokens of the {month} AI allowance are used ({pct} reached). "
                "The committee can adjust its monthly budget in Learning & settings.")
    return _send(db, society_id, title, body, f"ai-budget:{month}:{level}", ntype=NotificationType.INFO, commit=commit,
                 priority="high" if level >= 90 else "normal", category="monitoring", token=f"{month}:{level}")
