"""Structural audits and the repairs they call for.

An audit is scheduled, then completed when the auditor's report is in (category, summary, next due date). The report's
findings become actions, tracked to done. The category names follow the classification commonly used for structural
audit reports in Maharashtra (C1, C2A, C2B, C3); the society's own report is what counts."""
from sqlalchemy import Column, Date, ForeignKey, Index, Integer, Numeric, String, Text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship

from app.db.base import Base, TimestampMixin

CATEGORIES = ("C1", "C2A", "C2B", "C3")
CATEGORY_LABELS = {
    "C1": "C1: dangerous, to be vacated and pulled down",
    "C2A": "C2A: structurally unsafe, major repairs with the building vacated",
    "C2B": "C2B: structurally unsafe, major repairs without vacating",
    "C3": "C3: only minor repairs needed",
}
AUDIT_STATUSES = ("scheduled", "completed")
PRIORITIES = ("immediate", "high", "medium", "low")
PRIORITY_LABELS = {"immediate": "Immediate", "high": "High", "medium": "Medium", "low": "Low"}
ACTION_STATUSES = ("open", "in_progress", "done", "cancelled")
ACTION_LABELS = {"open": "Open", "in_progress": "In progress", "done": "Done", "cancelled": "Cancelled"}


class StructuralAudit(Base, TimestampMixin):
    __tablename__ = "structural_audits"
    __table_args__ = (Index("ix_structural_audits_society_status", "society_id", "status"),)

    society_id          = Column(UUID(as_uuid=True), ForeignKey("societies.id", ondelete="CASCADE"), nullable=False, index=True)
    scope               = Column(String(120), nullable=False)             # "Whole society", "Wing B", ...
    status              = Column(String(12), nullable=False, default="scheduled")
    scheduled_for       = Column(Date, nullable=True)
    auditor_name        = Column(String(200), nullable=True)
    auditor_registration = Column(String(80), nullable=True)
    audited_on          = Column(Date, nullable=True)
    report_reference    = Column(String(120), nullable=True)
    category            = Column(String(4), nullable=True)
    cycle_years         = Column(Integer, nullable=False, default=3)
    next_due_on         = Column(Date, nullable=True)
    summary             = Column(Text, nullable=True)
    fee                 = Column(Numeric(14, 2), nullable=True)
    presented_on        = Column(Date, nullable=True)                     # tabled before the general body
    created_by          = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)

    actions = relationship("StructuralAuditAction", back_populates="audit", cascade="all, delete-orphan",
                           order_by="StructuralAuditAction.created_at")


class StructuralAuditAction(Base, TimestampMixin):
    """One repair or follow-up the report calls for."""
    __tablename__ = "structural_audit_actions"

    audit_id       = Column(UUID(as_uuid=True), ForeignKey("structural_audits.id", ondelete="CASCADE"), nullable=False, index=True)
    society_id     = Column(UUID(as_uuid=True), ForeignKey("societies.id", ondelete="CASCADE"), nullable=False, index=True)
    description    = Column(String(300), nullable=False)
    location       = Column(String(120), nullable=True)
    priority       = Column(String(10), nullable=False, default="medium")
    estimated_cost = Column(Numeric(14, 2), nullable=True)
    actual_cost    = Column(Numeric(14, 2), nullable=True)
    due_on         = Column(Date, nullable=True)
    status         = Column(String(12), nullable=False, default="open")
    done_on        = Column(Date, nullable=True)
    note           = Column(String(300), nullable=True)

    audit = relationship("StructuralAudit", back_populates="actions")
