"""The society's fixed deposits: what is held where, at what rate, until when, and the interest received on it."""
from sqlalchemy import Boolean, Column, Date, ForeignKey, Index, Numeric, String, Text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship

from app.db.base import Base, TimestampMixin

STATUSES = ("active", "matured", "renewed", "closed", "cancelled")
STATUS_LABELS = {"active": "Active", "matured": "Matured", "renewed": "Renewed", "closed": "Closed early", "cancelled": "Cancelled"}
PAYOUT_LABELS = {"cumulative": "Cumulative (paid at maturity)", "monthly": "Interest paid monthly", "quarterly": "Interest paid quarterly",
                 "half_yearly": "Interest paid half-yearly", "yearly": "Interest paid yearly"}


class FixedDeposit(Base, TimestampMixin):
    __tablename__ = "fixed_deposits"
    __table_args__ = (Index("ix_fixed_deposits_society_status", "society_id", "status"),)

    society_id     = Column(UUID(as_uuid=True), ForeignKey("societies.id", ondelete="CASCADE"), nullable=False, index=True)
    account_id     = Column(UUID(as_uuid=True), ForeignKey("accounts.id", ondelete="SET NULL"), nullable=True)   # the ledger it sits in
    created_by     = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    renewed_from_id = Column(UUID(as_uuid=True), ForeignKey("fixed_deposits.id", ondelete="SET NULL"), nullable=True)
    renewed_to_id   = Column(UUID(as_uuid=True), ForeignKey("fixed_deposits.id", ondelete="SET NULL"), nullable=True)

    bank_name      = Column(String(100), nullable=False)
    branch         = Column(String(100), nullable=True)
    fd_number      = Column(String(60), nullable=False)
    purpose        = Column(String(100), nullable=True)               # the fund it belongs to: sinking, repair, corpus ...
    principal      = Column(Numeric(14, 2), nullable=False)
    rate_pct       = Column(Numeric(5, 2), nullable=False)
    interest_payout = Column(String(12), nullable=False, default="cumulative")
    compounding    = Column(String(12), nullable=False, default="quarterly")
    start_date     = Column(Date, nullable=False)
    maturity_date  = Column(Date, nullable=False)
    maturity_value = Column(Numeric(14, 2), nullable=False)           # worked out, or as the bank's certificate states
    maturity_from_bank = Column(Boolean, nullable=False, default=False)
    auto_renew     = Column(Boolean, nullable=False, default=False)
    lien_note      = Column(String(200), nullable=True)               # e.g. pledged for an overdraft
    notes          = Column(Text, nullable=True)

    status         = Column(String(10), nullable=False, default="active")
    closed_on      = Column(Date, nullable=True)
    amount_received = Column(Numeric(14, 2), nullable=True)           # paid out by the bank on maturity or early closure
    close_reason   = Column(String(300), nullable=True)

    interest = relationship("FdInterest", cascade="all, delete-orphan", order_by="FdInterest.received_on")


class FdInterest(Base, TimestampMixin):
    """Interest the bank has actually paid on a deposit, with the tax it deducted at source."""
    __tablename__ = "fd_interest"

    fd_id        = Column(UUID(as_uuid=True), ForeignKey("fixed_deposits.id", ondelete="CASCADE"), nullable=False, index=True)
    received_on  = Column(Date, nullable=False)
    amount       = Column(Numeric(14, 2), nullable=False)             # interest before tax
    tds          = Column(Numeric(14, 2), nullable=False, default=0)
    note         = Column(String(200), nullable=True)
