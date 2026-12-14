"""Special levy plans: what a society needs to raise for a major repair or project, and each flat's share.

A plan is a draft while it is worked out (the figures are recalculated from the flats each time it is read). Approving it,
on the strength of a general body resolution, freezes each flat's share. The levy is then posted to the flats as one-off
charges (billing FlatCharge, source 'levy'), which the maintenance bills pick up; nothing extra is stored here."""
from sqlalchemy import Column, Date, ForeignKey, Index, Integer, Numeric, String, Text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship

from app.db.base import Base, TimestampMixin

BASES = ("equal", "area")
BASIS_LABELS = {"equal": "Equal share per flat", "area": "In proportion to area"}
PLAN_STATUSES = ("draft", "approved", "cancelled")
PLAN_LABELS = {"draft": "Draft", "approved": "Approved", "cancelled": "Cancelled"}


class LevyPlan(Base, TimestampMixin):
    __tablename__ = "levy_plans"
    __table_args__ = (Index("ix_levy_plans_society_status", "society_id", "status"),)

    society_id         = Column(UUID(as_uuid=True), ForeignKey("societies.id", ondelete="CASCADE"), nullable=False, index=True)
    title              = Column(String(200), nullable=False)
    purpose            = Column(Text, nullable=True)
    audit_id           = Column(UUID(as_uuid=True), ForeignKey("structural_audits.id", ondelete="SET NULL"), nullable=True)
    works_cost         = Column(Numeric(14, 2), nullable=False)
    other_cost         = Column(Numeric(14, 2), nullable=False, default=0)
    contingency_pct    = Column(Numeric(5, 2), nullable=False, default=0)
    professional_pct   = Column(Numeric(5, 2), nullable=False, default=0)
    fund_available     = Column(Numeric(14, 2), nullable=False, default=0)
    basis              = Column(String(8), nullable=False, default="equal")
    instalment_count   = Column(Integer, nullable=False, default=1)
    first_due_on       = Column(Date, nullable=False)
    status             = Column(String(10), nullable=False, default="draft")
    approved_on        = Column(Date, nullable=True)
    approval_reference = Column(String(200), nullable=True)
    amount_to_collect  = Column(Numeric(14, 2), nullable=True)      # frozen at approval
    cancel_reason      = Column(String(300), nullable=True)
    # The fund or income ledger the levy is collected into; needed before it can be posted to bills.
    credit_ledger_id   = Column(UUID(as_uuid=True), ForeignKey("accounts.id", ondelete="SET NULL", use_alter=True,
                                name="fk_levy_plans_credit_ledger"), nullable=True)
    created_by         = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)

    exemptions = relationship("LevyExemption", back_populates="plan", cascade="all, delete-orphan", order_by="LevyExemption.created_at")
    shares     = relationship("LevyShare", back_populates="plan", cascade="all, delete-orphan", order_by="LevyShare.flat_label")


class LevyExemption(Base, TimestampMixin):
    """A flat the general body has excused from the levy."""
    __tablename__ = "levy_exemptions"
    __table_args__ = (Index("uq_levy_exemption_plan_flat", "plan_id", "flat_id", unique=True),)

    plan_id = Column(UUID(as_uuid=True), ForeignKey("levy_plans.id", ondelete="CASCADE"), nullable=False, index=True)
    flat_id = Column(UUID(as_uuid=True), ForeignKey("flats.id", ondelete="CASCADE"), nullable=False)
    reason  = Column(String(300), nullable=False)

    plan = relationship("LevyPlan", back_populates="exemptions")


class LevyShare(Base, TimestampMixin):
    """One flat's share, frozen when the plan is approved."""
    __tablename__ = "levy_shares"
    __table_args__ = (Index("uq_levy_share_plan_flat", "plan_id", "flat_id", unique=True),)

    plan_id       = Column(UUID(as_uuid=True), ForeignKey("levy_plans.id", ondelete="CASCADE"), nullable=False, index=True)
    flat_id       = Column(UUID(as_uuid=True), ForeignKey("flats.id", ondelete="CASCADE"), nullable=False)
    flat_label    = Column(String(80), nullable=False)
    area_sqft     = Column(Numeric(10, 2), nullable=True)
    amount        = Column(Numeric(14, 2), nullable=False)
    exempt_reason = Column(String(300), nullable=True)

    plan = relationship("LevyPlan", back_populates="shares")
