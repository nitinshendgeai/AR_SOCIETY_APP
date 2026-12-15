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


def _send(db: Session, society_id: UUID, title: str, body: str, dedupe: str, *, ntype=NotificationType.ALERT,
          action_url: str = "/accounts-agent", push: bool = False, only: Optional[Iterable[UUID]] = None) -> int:
    sent = 0
    targets = list(only) if only is not None else recipients(db, society_id)
    if not targets and only is None:
        _undeliverable(db, society_id, title, dedupe)           # P1-11: nobody to tell is itself worth recording
    for uid in targets:
        already = (db.query(Notification.id).filter(Notification.user_id == uid, Notification.module == MODULE,
                                                    Notification.entity_id == dedupe, Notification.is_read == False).first())  # noqa: E712
        if already:
            continue
        if NotificationService.send(db, uid, title, body, type=ntype, module=MODULE, entity_id=dedupe,
                                    action_url=action_url, push=push, urgent=push):
            sent += 1
    return sent


def _undeliverable(db: Session, society_id: UUID, title: str, dedupe: str) -> None:
    """The society has nobody who can receive agent alerts: record it in the audit trail (once a day per alert key) and in
    the log, and `status()` reports `no_alert_recipients`, so the gap is visible rather than silent."""
    from datetime import datetime, timedelta
    from app.modules.accounts_agent.models.agent import AgentAuditLog
    from app.modules.accounts_agent.services import audit
    key = dedupe[:64]
    db.flush()                                  # an alert recorded a moment ago in this session counts too
    since = datetime.utcnow() - timedelta(days=1)
    seen = (db.query(AgentAuditLog.id).filter(AgentAuditLog.society_id == society_id, AgentAuditLog.action == "alert_undeliverable",
                                              AgentAuditLog.entity_id == key, AgentAuditLog.created_at > since).first())
    logger.warning("[accounts-agent] alert not delivered: society=%s has no administrator or committee member who can receive it", society_id)
    if not seen:
        audit.record(db, society_id, "alert_undeliverable", "notification", key, None, {"title": title[:120]})


def notify_findings(db: Session, society_id: UUID, findings: List[AgentFinding]) -> int:
    """One grouped notification for the findings at or above the society's notification threshold."""
    minimum = get_settings(db, society_id).notify_min_severity
    worth = [f for f in findings if severity_at_least(f.severity, minimum)]
    if not worth:
        return 0
    worth.sort(key=lambda f: SEVERITY_RANK[f.severity])
    crit = sum(1 for f in worth if f.severity == "CRITICAL")
    high = sum(1 for f in worth if f.severity == "HIGH")
    if len(worth) == 1:
        f = worth[0]
        title, dedupe = f"Accounts Agent: {f.severity.title()} — {f.title}"[:200], f"finding:{f.id}"
        body = f"{f.transaction_ref or 'A transaction'}: {f.title}. Open the Accounts Agent to review."
    else:
        title = f"Accounts Agent: {len(worth)} findings need review"
        body = f"{crit} critical, {high} high-severity and {len(worth) - crit - high} other finding(s) were detected."
        dedupe = f"batch:{worth[0].id}"
    return _send(db, society_id, title, body, dedupe, push=bool(crit))


def notify_proposal_needs_approval(db: Session, society_id: UUID, proposal) -> int:
    return _send(db, society_id, "Accounts Agent: correction awaiting approval",
                 f"A correction proposal for {proposal.title} needs your approval.", f"proposal:{proposal.id}",
                 ntype=NotificationType.APPROVAL, action_url=f"/accounts-agent/proposals/{proposal.id}")


def notify_correction_prepared(db: Session, society_id: UUID, finding: AgentFinding, proposal) -> int:
    """The agent found a certain error and has the correction ready: one alert with both, a tap from the approval."""
    return _send(db, society_id, f"Accounts Agent: {finding.title}, correction ready"[:200],
                 f"{finding.transaction_ref or 'A transaction'}: {finding.title}. The agent prepared this correction for you "
                 f"to approve: {proposal.title}. Nothing changes until someone approves it.",
                 f"correction-ready:{proposal.id}", ntype=NotificationType.APPROVAL,
                 action_url=f"/accounts-agent/proposals/{proposal.id}", push=finding.severity in ("CRITICAL", "HIGH"))


def notify_proposal_decided(db: Session, society_id: UUID, proposal, outcome: str, actor_id: UUID) -> int:
    return _send(db, society_id, f"Accounts Agent: proposal {outcome}", f"The proposal '{proposal.title}' was {outcome}.",
                 f"proposal-{outcome}:{proposal.id}", ntype=NotificationType.INFO,
                 action_url=f"/accounts-agent/proposals/{proposal.id}", only=[u for u in recipients(db, society_id)])


def notify_job_failure(db: Session, society_id: UUID, event_id, attempts: int) -> int:
    return _send(db, society_id, "Accounts Agent: monitoring job is failing",
                 f"A monitoring job failed {attempts} times and has been parked (more may follow; they share this alert). Findings may be delayed; an administrator should check the worker.",
                 f"job-failed:{society_id}")       # one unread alert per society, not one per parked event (P2-01)


def notify_learning_complete(db: Session, society_id: UUID, run) -> int:
    return _send(db, society_id, "Accounts Agent: learning completed",
                 f"Learned from {run.voucher_count} vouchers ({run.window_start:%d %b %Y} – {run.window_end:%d %b %Y}); "
                 f"confidence: {run.confidence_label}.", f"learning:{run.id}", ntype=NotificationType.INFO)


def notify_scan_incomplete(db: Session, society_id: UUID, failed_checks: List[str], parked: bool = False) -> int:
    """The compliance scan could not run every check. Existing findings were left unchanged; administrators are told once
    (while the previous alert is unread), and again if the retries have been parked."""
    n = len(failed_checks)
    if parked:
        return _send(db, society_id, "Accounts Agent: compliance scan keeps failing",
                     f"{n} compliance check(s) failed in repeated scans, so the scan is paused until tomorrow. Your existing "
                     "findings are unchanged. An administrator should check the monitoring status.",
                     f"scan-parked:{society_id}")
    return _send(db, society_id, "Accounts Agent: compliance scan incomplete",
                 f"{n} compliance check(s) could not run. Your existing findings were left unchanged and the scan will be "
                 "retried automatically.", f"scan-incomplete:{society_id}")
