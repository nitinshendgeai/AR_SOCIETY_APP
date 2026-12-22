"""Accounts Agent tables. Every row belongs to a society (`society_id`, indexed); nothing here duplicates an accounting
or notification table — findings and proposals only *point at* vouchers.

- AgentSettings        one row per society (created lazily).
- AgentLearningRun     one row per learning run over the rolling three-month window.
- AgentPattern         the society's current learning profile (replaced by each run).
- AgentEvent           transactional outbox: written in the same transaction as the voucher change.
- AgentNotificationJob / AgentNotificationDelivery   durable notification outbox and its per-recipient state.
- AgentFinding         one structured finding (a validation failure, an anomaly or an observation).
- AgentProposal        a correction proposal; executed only after an authorised person approves it.
- AgentAuditLog        append-only trail of agent and reviewer actions.
- AgentAiUsage         AI tokens spent (and saved) per society, month and feature.
- AgentAiAnswer        an AI-worded answer kept for reuse: the same question on the same clauses costs no tokens.
- AgentEntryDraft      what the agent read, recommended and warned about for a voucher it drafted (read-only for approvers).
"""
from sqlalchemy import (
    JSON, Boolean, Column, Date, DateTime, Float, ForeignKey, Index, Integer, Numeric, String, Text, UniqueConstraint,
)
from sqlalchemy import false as sa_false, true as sa_true
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship

from app.db.base import Base, TimestampMixin

SEVERITIES = ("CRITICAL", "HIGH", "MEDIUM", "LOW", "INFORMATIONAL")
SEVERITY_RANK = {s: i for i, s in enumerate(SEVERITIES)}            # 0 = most severe
FINDING_STATUSES = ("NEW", "UNDER_REVIEW", "APPROVED", "REJECTED", "RESOLVED", "IGNORED")
OPEN_FINDING_STATUSES = ("NEW", "UNDER_REVIEW", "APPROVED")
# What the agent is actually claiming (never present a statistic as a confirmed error).
FINDING_CLASSES = ("confirmed_validation_failure", "strongly_suspected_anomaly", "statistical_deviation", "informational")
# The unified classification (Part 14). Engine A's original classes map onto it (see UNIFIED_CLASS); Engine B stores
# these values directly in `finding_class`. A potential issue is never presented as a confirmed violation.
UNIFIED_CLASSES = ("CONFIRMED_ACCOUNTING_ERROR", "CONFIRMED_STATUTORY_VALIDATION_FAILURE", "POTENTIAL_NON_COMPLIANCE",
                   "SUSPECTED_ACCOUNTING_ANOMALY", "MISSING_DOCUMENTATION", "INTERNAL_POLICY_DEVIATION",
                   "LEGAL_SOURCE_CONFLICT", "ADVISORY_OBSERVATION")
UNIFIED_CLASS = {"confirmed_validation_failure": "CONFIRMED_ACCOUNTING_ERROR",
                 "strongly_suspected_anomaly": "SUSPECTED_ACCOUNTING_ANOMALY",
                 "statistical_deviation": "SUSPECTED_ACCOUNTING_ANOMALY",
                 "informational": "ADVISORY_OBSERVATION", **{c: c for c in UNIFIED_CLASSES}}
EVENT_STATUSES = ("pending", "processing", "done", "failed", "dead", "skipped")
# VERIFYING: an automatic correction was applied and the agent is waiting for the result to be confirmed.
PROPOSAL_STATUSES = ("PENDING", "VERIFYING", "EXECUTED", "ACKNOWLEDGED", "REJECTED", "STALE", "FAILED")
PROPOSAL_ACTIONS = ("edit_voucher", "cancel_voucher", "reverse_voucher", "source_review", "remediation", "requeue_event")


class AgentSettings(Base, TimestampMixin):
    __tablename__ = "accounts_agent_settings"
    __table_args__ = (UniqueConstraint("society_id", name="uq_agent_settings_society"),)

    society_id              = Column(UUID(as_uuid=True), ForeignKey("societies.id", ondelete="CASCADE"), nullable=False, index=True)
    monitoring_enabled      = Column(Boolean, default=True, nullable=False)
    # When the agent is certain an entry is wrong it prepares the correction itself, for one person to approve.
    auto_prepare_corrections = Column(Boolean, default=True, server_default=sa_true(), nullable=False)
    notify_min_severity     = Column(String(16), default="HIGH", nullable=False)
    z_threshold             = Column(Float, default=3.5, nullable=False)
    recurring_tolerance_pct = Column(Float, default=10.0, nullable=False)
    duplicate_window_days   = Column(Integer, default=7, nullable=False)
    llm_provider            = Column(String(30), default="disabled", nullable=False)
    # Most AI tokens this society may spend in a calendar month; past it the agent answers from the app's own data.
    ai_monthly_token_budget = Column(Integer, default=300000, nullable=False)
    # Set by the PLATFORM administrator only (never by the society): "on" / "off" overrides what the society's plan
    # includes; NULL follows the plan. ai_override_tokens replaces the plan's allowance when set.
    ai_plan_override        = Column(String(8), nullable=True)
    ai_override_tokens      = Column(Integer, nullable=True)
    # Automatic correction of allowlisted, non-financial, internal issues (services/auto_correction.py). Set by the PLATFORM
    # administrator only, never by the society; also needs the deployment switch ACCOUNTS_AGENT_AUTO_CORRECTION. Off by default.
    auto_correction_enabled = Column(Boolean, default=False, server_default=sa_false(), nullable=False)
    last_monitored_at       = Column(DateTime, nullable=True)
    last_error              = Column(Text, nullable=True)
    updated_by              = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)


class AgentLearningRun(Base, TimestampMixin):
    __tablename__ = "accounts_agent_learning_runs"

    society_id       = Column(UUID(as_uuid=True), ForeignKey("societies.id", ondelete="CASCADE"), nullable=False, index=True)
    window_start     = Column(Date, nullable=False)
    window_end       = Column(Date, nullable=False)
    status           = Column(String(16), default="running", nullable=False)       # running | completed | failed
    started_at       = Column(DateTime, nullable=False)
    finished_at      = Column(DateTime, nullable=True)
    voucher_count    = Column(Integer, default=0, nullable=False)
    line_count       = Column(Integer, default=0, nullable=False)
    months_covered   = Column(Integer, default=0, nullable=False)
    days_covered     = Column(Integer, default=0, nullable=False)
    pattern_count    = Column(Integer, default=0, nullable=False)
    confidence_score = Column(Float, default=0.0, nullable=False)
    confidence_label = Column(String(16), default="none", nullable=False)           # none | limited | moderate | good
    summary          = Column(JSON, nullable=True)
    error            = Column(Text, nullable=True)
    triggered_by     = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)

    __table_args__ = (Index("ix_agent_runs_society_started", "society_id", "started_at"),)


class AgentPattern(Base, TimestampMixin):
    __tablename__ = "accounts_agent_patterns"
    __table_args__ = (
        UniqueConstraint("society_id", "pattern_type", "pattern_key", name="uq_agent_pattern_key"),
    )

    society_id   = Column(UUID(as_uuid=True), ForeignKey("societies.id", ondelete="CASCADE"), nullable=False, index=True)
    run_id       = Column(UUID(as_uuid=True), ForeignKey("accounts_agent_learning_runs.id", ondelete="SET NULL"), nullable=True)
    pattern_type = Column(String(30), nullable=False)      # account_amount | vendor | ledger_pair | voucher_type | recurring
    pattern_key  = Column(String(200), nullable=False)
    sample_count = Column(Integer, default=0, nullable=False)
    stats        = Column(JSON, nullable=False)


class AgentEvent(Base, TimestampMixin):
    __tablename__ = "accounts_agent_events"
    __table_args__ = (
        UniqueConstraint("idempotency_key", name="uq_agent_event_idem"),
        Index("ix_agent_events_claim", "status", "next_attempt_at"),
    )

    society_id      = Column(UUID(as_uuid=True), ForeignKey("societies.id", ondelete="CASCADE"), nullable=False, index=True)
    # Not a foreign key on purpose: an event must be insertable in the same flush as the voucher it names.
    voucher_id      = Column(UUID(as_uuid=True), nullable=False, index=True)
    event_type      = Column(String(30), nullable=False)    # voucher.created | .edited | .cancelled | .approval_changed
    idempotency_key = Column(String(160), nullable=False)
    status          = Column(String(12), default="pending", nullable=False)
    attempts        = Column(Integer, default=0, nullable=False)
    next_attempt_at = Column(DateTime, nullable=False)
    locked_until    = Column(DateTime, nullable=True)
    locked_by       = Column(String(60), nullable=True)
    last_error      = Column(Text, nullable=True)
    processed_at    = Column(DateTime, nullable=True)
    # Administrative recovery of a dead event (functional audit D-10)
    dead_at         = Column(DateTime, nullable=True)
    requeue_count   = Column(Integer, default=0, nullable=False, server_default="0")
    acknowledged_at = Column(DateTime, nullable=True)
    acknowledged_by = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    acknowledge_note = Column(Text, nullable=True)


class AgentNotificationJob(Base, TimestampMixin):
    """Durable notification outbox: one row per alert the agent owes. Written in the SAME transaction as the event that
    caused it (a finding, a proposal, a correction step), so the alert exists if and only if that event does. A worker
    delivers it (see services/notify_outbox.py). Separate from `AgentEvent`, which carries monitoring work, not messages.

    The payload is only what the in-app notification itself will say (a voucher number, a title, a next step): no amounts,
    bank details or other societies' data. `kind='findings'` stores finding ids only and is worded at delivery time."""
    __tablename__ = "accounts_agent_notification_jobs"
    __table_args__ = (
        UniqueConstraint("society_id", "idempotency_key", name="uq_agent_notify_job_idem"),
        Index("ix_agent_notify_jobs_claim", "status", "next_attempt_at"),
        Index("ix_agent_notify_jobs_society", "society_id", "status"),
    )

    society_id      = Column(UUID(as_uuid=True), ForeignKey("societies.id", ondelete="CASCADE"), nullable=False, index=True)
    idempotency_key = Column(String(200), nullable=False)
    dedupe          = Column(String(200), nullable=False)          # becomes Notification.entity_id (existing de-duplication)
    kind            = Column(String(12), default="message", nullable=False)       # message | findings
    category        = Column(String(20), nullable=False)
    priority        = Column(String(10), nullable=False)
    ntype           = Column(String(12), default="alert", nullable=False)
    title           = Column(String(255), nullable=True)
    body            = Column(Text, nullable=True)
    action_url      = Column(String(500), nullable=True)
    payload         = Column(JSON, nullable=True)                  # ids only (finding / proposal), never amounts
    exclude         = Column(JSON, nullable=True)                  # user ids who cannot act (maker-checker): the next tier is told
    skip            = Column(JSON, nullable=True)                  # user ids who must not be told (the actor)
    status          = Column(String(12), default="pending", nullable=False)       # pending | processing | failed | sent | dead
    attempts        = Column(Integer, default=0, nullable=False)
    next_attempt_at = Column(DateTime, nullable=False)
    locked_until    = Column(DateTime, nullable=True)
    locked_by       = Column(String(60), nullable=True)
    last_error      = Column(Text, nullable=True)
    sent_at         = Column(DateTime, nullable=True)
    dead_at         = Column(DateTime, nullable=True)
    escalated_at    = Column(DateTime, nullable=True)
    requeue_count   = Column(Integer, default=0, nullable=False, server_default="0")


class AgentNotificationDelivery(Base, TimestampMixin):
    """One recipient of one job: its own state, so a retry only goes to people who have not been told yet."""
    __tablename__ = "accounts_agent_notification_deliveries"
    __table_args__ = (UniqueConstraint("job_id", "user_id", name="uq_agent_notify_delivery"),)

    job_id          = Column(UUID(as_uuid=True), ForeignKey("accounts_agent_notification_jobs.id", ondelete="CASCADE"), nullable=False, index=True)
    society_id      = Column(UUID(as_uuid=True), ForeignKey("societies.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id         = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    stage           = Column(String(12), default="primary", nullable=False)       # primary | escalation
    route           = Column(String(20), nullable=False)                          # treasurer | acting_treasurer | society_admin | ...
    fallback_reason = Column(String(30), nullable=True)
    status          = Column(String(10), default="pending", nullable=False)       # pending | sent | failed | dead
    attempts        = Column(Integer, default=0, nullable=False)
    last_error      = Column(Text, nullable=True)
    notification_id = Column(UUID(as_uuid=True), nullable=True)                   # the in-app notification that was written
    duplicate       = Column(Boolean, default=False, nullable=False, server_default=sa_false())   # an unread identical one already existed
    delivered_at    = Column(DateTime, nullable=True)


class AgentFinding(Base, TimestampMixin):
    __tablename__ = "accounts_agent_findings"
    __table_args__ = (
        UniqueConstraint("society_id", "dedupe_key", name="uq_agent_finding_dedupe"),
        Index("ix_agent_findings_list", "society_id", "status", "severity", "created_at"),
    )

    society_id         = Column(UUID(as_uuid=True), ForeignKey("societies.id", ondelete="CASCADE"), nullable=False, index=True)
    voucher_id         = Column(UUID(as_uuid=True), ForeignKey("vouchers.id", ondelete="SET NULL"), nullable=True, index=True)
    transaction_ref    = Column(String(60), nullable=True)                      # voucher number, kept readable if the voucher is gone
    category           = Column(String(40), nullable=False, index=True)
    finding_class      = Column(String(40), nullable=False)
    severity           = Column(String(16), nullable=False, index=True)
    confidence         = Column(Float, nullable=False)
    rule_code          = Column(String(40), nullable=False, index=True)
    dedupe_key         = Column(String(200), nullable=False)
    title              = Column(String(200), nullable=False)
    explanation        = Column(Text, nullable=False)
    expected_behaviour = Column(Text, nullable=True)
    actual_behaviour   = Column(Text, nullable=True)
    evidence           = Column(JSON, nullable=True)
    recommended_action = Column(Text, nullable=True)
    status             = Column(String(16), default="NEW", nullable=False)
    reviewed_by        = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    reviewed_at        = Column(DateTime, nullable=True)
    resolution_note    = Column(Text, nullable=True)
    resolved_at        = Column(DateTime, nullable=True)
    learning_confidence = Column(String(16), nullable=True)                      # the profile's label when this was raised
    source_event_id    = Column(UUID(as_uuid=True), nullable=True)
    voucher_date       = Column(Date, nullable=True, index=True)
    # Engine B (legal & bye-law compliance) and the residential-accounting checks use the same table.
    engine             = Column(String(12), nullable=False, default="accounting", server_default="accounting")
    compliance_category = Column(String(40), nullable=True)
    legal_rule_code    = Column(String(60), nullable=True, index=True)
    legal_source       = Column(JSON, nullable=True)       # the rule version, its source, clause, status and verification
    flat_id            = Column(UUID(as_uuid=True), ForeignKey("flats.id", ondelete="SET NULL"), nullable=True)
    vendor_id          = Column(UUID(as_uuid=True), ForeignKey("vendors.id", ondelete="SET NULL"), nullable=True)

    proposals = relationship("AgentProposal", back_populates="finding", order_by="AgentProposal.created_at")


class AgentProposal(Base, TimestampMixin):
    __tablename__ = "accounts_agent_proposals"
    __table_args__ = (Index("ix_agent_proposals_list", "society_id", "status", "created_at"),)

    society_id          = Column(UUID(as_uuid=True), ForeignKey("societies.id", ondelete="CASCADE"), nullable=False, index=True)
    finding_id          = Column(UUID(as_uuid=True), ForeignKey("accounts_agent_findings.id", ondelete="CASCADE"), nullable=False, index=True)
    voucher_id          = Column(UUID(as_uuid=True), ForeignKey("vouchers.id", ondelete="SET NULL"), nullable=True, index=True)
    action_type         = Column(String(20), nullable=False)
    status              = Column(String(12), default="PENDING", nullable=False)
    voucher_fingerprint = Column(String(64), nullable=False)
    title               = Column(String(200), nullable=False)
    explanation         = Column(Text, nullable=False)
    before_values       = Column(JSON, nullable=False)
    after_values        = Column(JSON, nullable=True)
    impact              = Column(JSON, nullable=True)           # per-ledger debit/credit effect of the correction
    executable          = Column(Boolean, default=True, nullable=False)
    created_by          = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    decided_by          = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    decided_at          = Column(DateTime, nullable=True)
    decision_note       = Column(Text, nullable=True)
    result              = Column(JSON, nullable=True)           # what executing it did, and the agent's verification

    finding = relationship("AgentFinding", back_populates="proposals")


class AgentAuditLog(Base, TimestampMixin):
    __tablename__ = "accounts_agent_audit_logs"
    __table_args__ = (Index("ix_agent_audit_society_created", "society_id", "created_at"),)

    society_id  = Column(UUID(as_uuid=True), ForeignKey("societies.id", ondelete="CASCADE"), nullable=False, index=True)
    actor_id    = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)   # None: the agent itself
    action      = Column(String(40), nullable=False, index=True)
    entity_type = Column(String(30), nullable=False)
    entity_id   = Column(String(64), nullable=True)
    details     = Column(JSON, nullable=True)


class AgentAiUsage(Base, TimestampMixin):
    """One row per society, month ('2026-11') and feature ('bylaw_answer', 'entry_reading')."""
    __tablename__ = "accounts_agent_ai_usage"
    __table_args__ = (UniqueConstraint("society_id", "month", "feature", name="uq_agent_ai_usage"),)

    society_id        = Column(UUID(as_uuid=True), ForeignKey("societies.id", ondelete="CASCADE"), nullable=False, index=True)
    month             = Column(String(7), nullable=False)
    feature           = Column(String(30), nullable=False)
    ai_calls          = Column(Integer, default=0, nullable=False)       # requests actually sent
    input_tokens      = Column(Integer, default=0, nullable=False)
    output_tokens     = Column(Integer, default=0, nullable=False)
    reused_answers    = Column(Integer, default=0, nullable=False)       # served from a kept answer: no tokens
    answered_locally  = Column(Integer, default=0, nullable=False)       # the app's own data was enough: no tokens
    over_budget       = Column(Integer, default=0, nullable=False)       # AI wanted but the month's budget was used up
    not_included      = Column(Integer, default=0, nullable=False)       # AI wanted but the subscription has no AI
    failed_calls      = Column(Integer, default=0, nullable=False)
    unknown_usage_calls = Column(Integer, default=0, nullable=False)    # sent, but the provider reported no usage: cost unknown
    unsent_calls      = Column(Integer, default=0, nullable=False)       # allowed and held, but never submitted to the provider


class AgentAiReservation(Base, TimestampMixin):
    """One hold on the society's AI allowance for ONE request (bye-law answer, entry reading, contract review). The id is the
    request's ownership: it is settled or released by that id only, once. status: held -> settled | released, or held ->
    expired (its time ran out; the tokens are free for others, but a late settlement of THIS request still records its usage)."""
    __tablename__ = "accounts_agent_ai_reservations"
    __table_args__ = (Index("ix_agent_ai_reservation_live", "society_id", "status", "expires_at"),)

    society_id    = Column(UUID(as_uuid=True), ForeignKey("societies.id", ondelete="CASCADE"), nullable=False, index=True)
    feature       = Column(String(30), nullable=False)
    tokens        = Column(Integer, nullable=False)
    status        = Column(String(10), default="held", nullable=False)
    expires_at    = Column(DateTime, nullable=False)
    settled_at    = Column(DateTime, nullable=True)
    input_tokens  = Column(Integer, nullable=True)
    output_tokens = Column(Integer, nullable=True)


class AgentAiAnswer(Base, TimestampMixin):
    """An AI answer kept for reuse. [key] covers the question's words and the exact clauses it was given, so a change
    to the library (another clause matching) asks afresh."""
    __tablename__ = "accounts_agent_ai_answers"
    __table_args__ = (UniqueConstraint("society_id", "feature", "key", name="uq_agent_ai_answer"),)

    society_id   = Column(UUID(as_uuid=True), ForeignKey("societies.id", ondelete="CASCADE"), nullable=False, index=True)
    feature      = Column(String(30), nullable=False)
    key          = Column(String(64), nullable=False)
    payload      = Column(JSON, nullable=False)
    hits         = Column(Integer, default=0, nullable=False)
    last_used_at = Column(DateTime, nullable=True)


class AgentEntryDraft(Base, TimestampMixin):
    """The agent's working for ONE voucher it drafted, kept so the approver sees what the person typed, how the agent
    read it, which ledger it recommended and why, the warnings (duplicates, GST) and what the preparer changed. It is
    information only: approving or rejecting the voucher never reads it, and it never changes the books."""
    __tablename__ = "accounts_agent_entry_drafts"

    society_id    = Column(UUID(as_uuid=True), ForeignKey("societies.id", ondelete="CASCADE"), nullable=False, index=True)
    voucher_id    = Column(UUID(as_uuid=True), ForeignKey("vouchers.id", ondelete="CASCADE"), nullable=False, unique=True)
    created_by    = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    original_text = Column(Text, nullable=True)
    reading       = Column(JSON, nullable=True)        # what the agent read from the description: field → value
    read_by       = Column(String(20), nullable=True)  # "the app" | "Claude"
    suggestion    = Column(JSON, nullable=True)        # the ledger recommendation: ledger, source, reason, confidence, alternatives
    skill         = Column(JSON, nullable=True)        # the entry type the agent sorted it to, and why
    warnings      = Column(JSON, nullable=True)        # {"duplicates": [...], "gst": {...} | None}
    edits         = Column(JSON, nullable=True)        # what the preparer changed from the agent's reading: [{field, agent, you}]
    lines         = Column(JSON, nullable=True)        # the proposed debit / credit lines as previewed
    balance       = Column(JSON, nullable=True)        # {debit, credit, balanced}


class PlatformAiPlan(Base, TimestampMixin):
    """What each subscription plan includes in AI, set by the platform administrator. plan_key is a plan
    ('starter', 'growth', 'enterprise') or 'trial'; for 'trial' the tokens cover the whole trial, not a month."""
    __tablename__ = "platform_ai_plans"

    plan_key       = Column(String(30), nullable=False, unique=True)
    ai_included    = Column(Boolean, default=False, nullable=False)
    monthly_tokens = Column(Integer, default=0, nullable=False)
    updated_by     = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)


class WorkerHeartbeat(Base, TimestampMixin):
    """One row per running worker process: the worker touches `last_seen_at` on every pass, so the dashboard can tell
    'worker not running' apart from 'nothing to do' (audit AA-02). Global, not per society."""
    __tablename__ = "accounts_agent_worker_heartbeats"

    worker_id    = Column(String(120), nullable=False, unique=True)
    last_seen_at = Column(DateTime, nullable=False)


REMARK_SOURCES = ("agent", "user", "correction")           # who the remark speaks for: the agent, a person's decision, the execution


class AgentRemark(Base, TimestampMixin):
    """One plain-language remark about a finding or a correction, written by the application's own deterministic logic
    (never by an LLM: `generated_by` says so). APPEND-ONLY: a remark is a historical event and is never edited or
    deleted (enforced below); a later event gets a new remark. `dedupe_key` names the event the remark describes, so
    a retried step cannot write it twice (unique per society)."""
    __tablename__ = "accounts_agent_remarks"
    __table_args__ = (UniqueConstraint("society_id", "dedupe_key", name="uq_agent_remark_event"),
                      Index("ix_agent_remarks_finding", "society_id", "finding_id", "created_at"),
                      Index("ix_agent_remarks_proposal", "society_id", "proposal_id", "created_at"))

    society_id   = Column(UUID(as_uuid=True), ForeignKey("societies.id", ondelete="CASCADE"), nullable=False, index=True)
    finding_id   = Column(UUID(as_uuid=True), ForeignKey("accounts_agent_findings.id", ondelete="CASCADE"), nullable=True)
    proposal_id  = Column(UUID(as_uuid=True), ForeignKey("accounts_agent_proposals.id", ondelete="CASCADE"), nullable=True)
    event_type   = Column(String(40), nullable=False)       # e.g. finding_detected, proposal_created, correction_executed
    source       = Column(String(12), nullable=False)       # one of REMARK_SOURCES
    actor_id     = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)   # None: not a person
    text         = Column(Text, nullable=False)
    details      = Column(JSON, nullable=True)              # evidence, recommended/actual action, outcome, verification, before/after
    generated_by = Column(String(20), nullable=False, default="deterministic", server_default="deterministic")
    dedupe_key   = Column(String(160), nullable=False)


def _remarks_are_append_only(mapper, connection, target):          # noqa: ARG001
    raise ValueError("Accounts Agent remarks are append-only: a remark is never edited or deleted")


from sqlalchemy import event as _sa_event  # noqa: E402
_sa_event.listen(AgentRemark, "before_update", _remarks_are_append_only)
_sa_event.listen(AgentRemark, "before_delete", _remarks_are_append_only)
