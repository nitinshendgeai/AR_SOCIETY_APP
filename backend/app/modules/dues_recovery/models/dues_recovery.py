"""Chasing members' dues: numbered notices (first, then final) and agreed instalment plans.

A notice keeps what it said — the amount and the bills — so a reprint never differs from what the member was sent.
A payment plan covers the bills that were outstanding when it was agreed and splits that sum into dated instalments;
how much has been paid is read from those bills, so the figures never drift from the ledger."""
from sqlalchemy import Boolean, Column, Date, DateTime, ForeignKey, Index, Integer, Numeric, String, Text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship

from app.db.base import Base, TimestampMixin

NOTICE_STAGES = ("first", "final")
STAGE_LABELS = {"first": "First notice", "final": "Final notice"}
DELIVERY_MODES = ("app", "hand", "post", "email")
PLAN_STATUSES = ("active", "completed", "broken", "cancelled")
PLAN_LABELS = {"active": "Active", "completed": "Completed", "broken": "Broken", "cancelled": "Cancelled"}


class DuesNotice(Base, TimestampMixin):
    __tablename__ = "dues_notices"
    __table_args__ = (Index("ix_dues_notices_flat_stage", "flat_id", "stage"),)

    society_id      = Column(UUID(as_uuid=True), ForeignKey("societies.id", ondelete="CASCADE"), nullable=False, index=True)
    flat_id         = Column(UUID(as_uuid=True), ForeignKey("flats.id", ondelete="CASCADE"), nullable=False, index=True)
    issued_by       = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    notice_number   = Column(String(30), nullable=False)
    stage           = Column(String(8), nullable=False)
    issued_on       = Column(Date, nullable=False)
    pay_by          = Column(Date, nullable=False)
    total_due       = Column(Numeric(14, 2), nullable=False)
    bills_json      = Column(Text, nullable=False)           # what the notice listed, frozen
    flat_label      = Column(String(80), nullable=False)
    member_name     = Column(String(200), nullable=True)
    delivery_mode   = Column(String(10), nullable=False, default="app")
    notified        = Column(Integer, nullable=False, default=0)    # app notifications sent
    status          = Column(String(10), nullable=False, default="issued")   # issued | withdrawn
    withdraw_reason = Column(String(300), nullable=True)


class PaymentPlan(Base, TimestampMixin):
    __tablename__ = "dues_payment_plans"
    __table_args__ = (Index("ix_dues_plans_flat_status", "flat_id", "status"),)

    society_id         = Column(UUID(as_uuid=True), ForeignKey("societies.id", ondelete="CASCADE"), nullable=False, index=True)
    flat_id            = Column(UUID(as_uuid=True), ForeignKey("flats.id", ondelete="CASCADE"), nullable=False, index=True)
    created_by         = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    waiver_id          = Column(UUID(as_uuid=True), ForeignKey("interest_waivers.id", ondelete="SET NULL"), nullable=True)
    plan_number        = Column(String(30), nullable=False)
    flat_label         = Column(String(80), nullable=False)
    member_name        = Column(String(200), nullable=True)
    agreed_on          = Column(Date, nullable=False)
    approval_reference = Column(String(200), nullable=False)
    total_covered      = Column(Numeric(14, 2), nullable=False)
    instalment_count   = Column(Integer, nullable=False)
    grace_days         = Column(Integer, nullable=False, default=7)
    waive_interest     = Column(Boolean, nullable=False, default=False)
    status             = Column(String(10), nullable=False, default="active")
    closed_on          = Column(Date, nullable=True)
    close_reason       = Column(String(300), nullable=True)
    notes              = Column(Text, nullable=True)

    bills       = relationship("PaymentPlanBill", cascade="all, delete-orphan", order_by="PaymentPlanBill.invoice_number")
    instalments = relationship("PaymentPlanInstalment", cascade="all, delete-orphan", order_by="PaymentPlanInstalment.no")


class PaymentPlanBill(Base, TimestampMixin):
    __tablename__ = "dues_payment_plan_bills"

    plan_id        = Column(UUID(as_uuid=True), ForeignKey("dues_payment_plans.id", ondelete="CASCADE"), nullable=False, index=True)
    bill_id        = Column(UUID(as_uuid=True), ForeignKey("maintenance_bills.id", ondelete="SET NULL"), nullable=True, index=True)
    invoice_number = Column(String(30), nullable=False)
    outstanding_at_agreement = Column(Numeric(14, 2), nullable=False)


class PaymentPlanInstalment(Base, TimestampMixin):
    __tablename__ = "dues_payment_plan_instalments"

    plan_id = Column(UUID(as_uuid=True), ForeignKey("dues_payment_plans.id", ondelete="CASCADE"), nullable=False, index=True)
    no      = Column(Integer, nullable=False)
    due_on  = Column(Date, nullable=False)
    amount  = Column(Numeric(14, 2), nullable=False)
