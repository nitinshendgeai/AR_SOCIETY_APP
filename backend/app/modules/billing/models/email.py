"""Emailing maintenance bills from a society's own Gmail account: its settings, and one row per send or skip of a bill.

Mirrored in alembic/versions/a9d2f4c6e8b1_bill_email.py; the rules are declared here too so the SQLite test schema
(built by create_all) enforces them.
"""
from sqlalchemy import (
    Boolean, CheckConstraint, Column, DateTime, ForeignKey, Index, Integer, String, Text, UniqueConstraint, text,
)
from sqlalchemy.dialects.postgresql import UUID

from app.db.base import Base, TimestampMixin

# A send is in flight while queued or sending; only one may be for a bill.
_IN_FLIGHT = text("status IN ('queued', 'sending')")


class SocietyEmailSettings(Base, TimestampMixin):
    __tablename__ = "society_email_settings"
    __table_args__ = (
        UniqueConstraint("society_id", name="uq_society_email_settings_society"),
        CheckConstraint("daily_limit > 0", name="ck_society_email_settings_daily_limit"),
    )

    society_id             = Column(UUID(as_uuid=True), ForeignKey("societies.id", ondelete="CASCADE"), nullable=False)
    gmail_address          = Column(String(255), nullable=False)
    app_password_encrypted = Column(Text, nullable=False)       # app.core.secret_box ciphertext, never the password
    sender_name            = Column(String(120), nullable=False)
    reply_to               = Column(String(255), nullable=True)
    is_enabled             = Column(Boolean, default=False, nullable=False)
    daily_limit            = Column(Integer, default=400, nullable=False)
    last_test_at           = Column(DateTime, nullable=True)
    last_test_ok           = Column(Boolean, nullable=True)
    last_test_error        = Column(String(300), nullable=True)
    updated_by             = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)


class BillEmailLog(Base, TimestampMixin):
    """One intent to send a bill, identified by (bill_id, send_no); send_no is null for a skip before queueing."""
    __tablename__ = "bill_email_logs"
    __table_args__ = (
        UniqueConstraint("bill_id", "send_no", name="uq_bill_email_logs_bill_send"),
        CheckConstraint("status IN ('queued', 'sending', 'sent', 'failed', 'unconfirmed', 'skipped')",
                        name="ck_bill_email_logs_status"),
        CheckConstraint("send_no IS NOT NULL OR status = 'skipped'", name="ck_bill_email_logs_send_no"),
        CheckConstraint("send_no IS NULL OR send_no = 1 OR (send_no > 1 AND resend_reason IS NOT NULL)",
                        name="ck_bill_email_logs_resend_reason"),
        Index("uq_bill_email_logs_in_flight", "bill_id", unique=True,
              postgresql_where=_IN_FLIGHT, sqlite_where=_IN_FLIGHT),
        Index("ix_bill_email_logs_queue", "society_id", "status", "next_attempt_at"),
        Index("ix_bill_email_logs_batch", "batch_id"),
    )

    society_id      = Column(UUID(as_uuid=True), ForeignKey("societies.id", ondelete="CASCADE"), nullable=False)
    bill_id         = Column(UUID(as_uuid=True), ForeignKey("maintenance_bills.id", ondelete="SET NULL"), nullable=True)
    invoice_number  = Column(String(30), nullable=False)        # still readable if the bill is deleted
    resident_id     = Column(UUID(as_uuid=True), ForeignKey("residents.id", ondelete="SET NULL"), nullable=True)
    recipient_email = Column(String(255), nullable=True)
    recipient_basis = Column(String(20), nullable=True)         # primary_owner | authorised_alternate
    fallback_reason = Column(String(30), nullable=True)         # primary_opted_out | primary_no_email
    skip_reason     = Column(String(40), nullable=True)
    subject         = Column(String(255), nullable=True)
    status          = Column(String(12), nullable=False)
    attempts        = Column(Integer, default=0, nullable=False)
    send_no         = Column(Integer, nullable=True)
    resend_of_id    = Column(UUID(as_uuid=True), ForeignKey("bill_email_logs.id", ondelete="SET NULL"), nullable=True)
    resend_reason   = Column(String(300), nullable=True)
    next_attempt_at = Column(DateTime, nullable=True)
    locked_until    = Column(DateTime, nullable=True)
    locked_by       = Column(String(60), nullable=True)
    sent_at         = Column(DateTime, nullable=True)
    error_code      = Column(String(40), nullable=True)
    error_message   = Column(String(300), nullable=True)
    batch_id        = Column(UUID(as_uuid=True), nullable=True)
    requested_by    = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
