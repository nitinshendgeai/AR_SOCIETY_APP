"""Notifications through the app's existing NotificationService. Recipients are the society's own admin/committee
members. Grouped (one notification per batch per society) and de-duplicated (no second unread one for the same key)."""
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
from app.services.notification_service import NotificationService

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


DELIVERY_ATTEMPTS = 3          # tries per person before a delivery counts as failed (the existing NotificationService has no queue of its own)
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


def _deliver(db: Session, uid, title, body, dedupe, ntype, action_url, push, meta, commit):
    """One person, up to DELIVERY_ATTEMPTS tries. A failed try is rolled back by the service; nothing is broadcast to anyone else."""
    for _ in range(DELIVERY_ATTEMPTS):
        n = NotificationService.send(db, uid, title, body, type=ntype, module=MODULE, entity_id=dedupe, action_url=action_url,
                                     metadata=meta, push=push, urgent=push, commit=commit)
        if n is not None and getattr(n.status, "value", n.status) != "failed":
            return n
    return None


def _send(db: Session, society_id: UUID, title: str, body: str, dedupe: str, *, ntype=NotificationType.ALERT,
          action_url: str = "/accounts-agent", priority: str = "normal", category: str = "finding",
          only: Optional[Iterable[UUID]] = None, exclude: Iterable[UUID] = (), skip: Iterable[UUID] = (),
          commit: bool = True, extra: Optional[dict] = None) -> int:
    """Treasurer-first delivery (see notify_routing). `exclude`: people who cannot act on this item (the next tier takes over);
    `skip`: people who must not be told (the actor), with no fallback. `commit=False` for a caller inside its own transaction."""
    from app.modules.accounts_agent.services import notify_routing as routing
    if priority not in PRIORITIES:
        raise ValueError("unknown priority")
    res = None
    if only is not None:
        targets = [u for u in dict.fromkeys(only)]
    else:
        res = routing.resolve(db, society_id, exclude=exclude)
        targets = [u for u in res.user_ids if u not in set(skip)]
        if not res.user_ids:
            _undeliverable(db, society_id, title, dedupe)      # P1-11: nobody to tell is itself worth recording
            return 0
        if not res.is_primary:
            _fallback_audit(db, society_id, dedupe, res)
    meta = {"priority": priority, "category": category, "society_id": str(society_id),
            "route": res.route if res else "explicit", "fallback_reason": res.reason if res else None, **(extra or {})}
    full = f"{_society_name(db, society_id)}: {body}"
    push = priority == "critical"
    sent, failed = 0, []
    for uid in targets:
        already = (db.query(Notification.id).filter(Notification.user_id == uid, Notification.module == MODULE,
                                                    Notification.entity_id == dedupe, Notification.is_read == False).first())  # noqa: E712
        if already:
            continue
        if _deliver(db, uid, title, full, dedupe, ntype, action_url, push, meta, commit) is not None:
            sent += 1
        else:
            failed.append(uid)
    if failed:
        _delivery_failed(db, society_id, dedupe, failed, priority, commit)
        # The ONE escalation rule: a CRITICAL item whose every intended recipient could not be reached after the retries goes
        # once to the fallback tier. A normal/high item is only recorded; a single failure never broadcasts to the committee.
        if priority == "critical" and sent == 0 and res is not None and res.is_primary:
            esc = routing.resolve(db, society_id, exclude=set(exclude) | set(failed), skip_treasurer=True)
            for uid in esc.user_ids:
                if _deliver(db, uid, title, full, dedupe, ntype, action_url, push, {**meta, "route": esc.route,
                                                                                    "fallback_reason": "delivery_failed"}, commit):
                    sent += 1
            audit.record(db, society_id, "notification_escalated", "notification", dedupe[:64], None,
                         {"to": esc.route, "recipients": len(esc.user_ids), "reason": "delivery_failed"})
            if commit:
                db.commit()
    return sent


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


def _delivery_failed(db: Session, society_id: UUID, dedupe: str, users, priority: str, commit: bool) -> None:
    logger.warning("[accounts-agent] notification not delivered after %d tries society=%s recipients=%d", DELIVERY_ATTEMPTS, society_id, len(users))
    audit.record(db, society_id, "notification_delivery_failed", "notification", dedupe[:64], None,
                 {"recipients": len(users), "attempts": DELIVERY_ATTEMPTS, "priority": priority})
    if commit:
        db.commit()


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


def notify_findings(db: Session, society_id: UUID, findings: List[AgentFinding], commit: bool = True) -> int:
    """One grouped notification for the findings at or above the society's notification threshold (its existing preference).
    The highest severity in the batch sets the priority; a CRITICAL finding is never held back by the threshold."""
    minimum = get_settings(db, society_id).notify_min_severity
    worth = [f for f in findings if f.severity == "CRITICAL" or severity_at_least(f.severity, minimum)]
    if not worth:
        return 0
    worth.sort(key=lambda f: SEVERITY_RANK[f.severity])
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
    return _send(db, society_id, title, body, dedupe, priority=prio, category="finding", commit=commit,
                 extra={"finding_ids": [str(f.id) for f in worth][:20]})


def notify_proposal_needs_approval(db: Session, society_id: UUID, proposal) -> int:
    return _send(db, society_id, "Accounts Agent: correction awaiting approval",
                 f"{_ref(db, proposal)}: {_short(proposal.title, 120)} — status: waiting for approval. {_remark_line(db, society_id, proposal)}",
                 f"proposal:{proposal.id}", ntype=NotificationType.APPROVAL, priority="high", category="proposal",
                 action_url=f"/accounts-agent/proposals/{proposal.id}", exclude=_cannot_act(db, society_id, proposal),
                 extra={"proposal_id": str(proposal.id), "finding_id": str(proposal.finding_id)})


def notify_correction_prepared(db: Session, society_id: UUID, finding: AgentFinding, proposal) -> int:
    """The agent found a certain error and has the correction ready: one alert with both, a tap from the approval."""
    prio = "critical" if finding.severity == "CRITICAL" else "high"
    return _send(db, society_id, f"Accounts Agent: {finding.title}, correction ready"[:200],
                 f"{finding.transaction_ref or 'A transaction'} ({finding.severity.title()}): {_short(finding.title, 100)}. Correction prepared: "
                 f"{_short(proposal.title, 100)} — status: waiting for approval. Nothing changes until an authorised person approves it.",
                 f"correction-ready:{proposal.id}", ntype=NotificationType.APPROVAL, priority=prio, category="proposal",
                 action_url=f"/accounts-agent/proposals/{proposal.id}", exclude=_cannot_act(db, society_id, proposal),
                 extra={"proposal_id": str(proposal.id), "finding_id": str(finding.id)})


def notify_proposal_decided(db: Session, society_id: UUID, proposal, outcome: str, actor_id: UUID) -> int:
    """A decision was made by a person: the Treasurer is told (not the person who just decided)."""
    return _send(db, society_id, f"Accounts Agent: proposal {outcome}", f"{_ref(db, proposal)}: '{_short(proposal.title, 100)}' was {outcome}.",
                 f"proposal-{outcome}:{proposal.id}", ntype=NotificationType.INFO, priority="normal", category="proposal",
                 action_url=f"/accounts-agent/proposals/{proposal.id}", skip=[actor_id] if actor_id else (),
                 extra={"proposal_id": str(proposal.id)})


def notify_correction_verified(db: Session, society_id: UUID, proposal, actor_id=None) -> int:
    return _send(db, society_id, "Accounts Agent: correction verified",
                 f"{_ref(db, proposal)}: '{_short(proposal.title, 100)}' was applied and the agent re-checked it — the issue is no longer detected.",
                 f"verified:{proposal.id}", ntype=NotificationType.INFO, priority="normal", category="proposal",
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


def notify_auto_blocked(db: Session, society_id: UUID, proposal, reason: str) -> int:
    return _send(db, society_id, "Accounts Agent: needs your approval (not applied automatically)",
                 f"{_ref(db, proposal)}: '{_short(proposal.title, 100)}' could not be applied automatically — {_short(reason, 140)} "
                 "Status: waiting for approval.",
                 f"auto-blocked:{proposal.id}", ntype=NotificationType.APPROVAL, priority="high", category="proposal",
                 action_url=f"/accounts-agent/proposals/{proposal.id}", extra={"proposal_id": str(proposal.id)})


def notify_auto_executed(db: Session, society_id: UUID, proposal) -> int:
    return _send(db, society_id, "Accounts Agent: applied automatically",
                 f"{_ref(db, proposal)}: '{_short(proposal.title, 100)}' was applied automatically (no accounting record touched). "
                 "Status: verifying; you will be told the result.",
                 f"auto-executed:{proposal.id}", ntype=NotificationType.INFO, priority="normal", category="proposal",
                 action_url=f"/accounts-agent/proposals/{proposal.id}", extra={"proposal_id": str(proposal.id)})


def notify_job_failure(db: Session, society_id: UUID, event_id, attempts: int) -> int:
    return _send(db, society_id, "Accounts Agent: monitoring job is failing",
                 f"A monitoring job failed {attempts} times and has been parked (more may follow; they share this alert). Findings may be delayed; an administrator should check the worker.",
                 f"job-failed:{society_id}", priority="high", category="monitoring")       # one unread alert per society (P2-01)


def notify_learning_complete(db: Session, society_id: UUID, run) -> int:
    return _send(db, society_id, "Accounts Agent: learning completed",
                 f"Learned from {run.voucher_count} vouchers ({run.window_start:%d %b %Y} – {run.window_end:%d %b %Y}); "
                 f"confidence: {run.confidence_label}.", f"learning:{run.id}", ntype=NotificationType.INFO, priority="normal", category="monitoring")


def notify_scan_incomplete(db: Session, society_id: UUID, failed_checks: List[str], parked: bool = False) -> int:
    """The compliance scan could not run every check. Existing findings were left unchanged; told once (while the previous alert is
    unread), and again if the retries have been parked."""
    n = len(failed_checks)
    if parked:
        return _send(db, society_id, "Accounts Agent: compliance scan keeps failing",
                     f"{n} compliance check(s) failed in repeated scans, so the scan is paused until tomorrow. Your existing "
                     "findings are unchanged. An administrator should check the monitoring status.",
                     f"scan-parked:{society_id}", priority="high", category="monitoring")
    return _send(db, society_id, "Accounts Agent: compliance scan incomplete",
                 f"{n} compliance check(s) could not run. Your existing findings were left unchanged and the scan will be "
                 "retried automatically.", f"scan-incomplete:{society_id}", priority="high", category="monitoring")
