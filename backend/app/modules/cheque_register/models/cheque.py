"""Cheques issued by the society (with the cheque books they come from) and cheques received from members and others."""
from sqlalchemy import Column, Date, ForeignKey, Index, Integer, Numeric, String, Text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship

from app.db.base import Base, TimestampMixin

DIRECTIONS = ("issued", "received")
ISSUED_STATUSES = ("issued", "cleared", "cancelled", "stopped")
RECEIVED_STATUSES = ("held", "deposited", "cleared", "bounced", "returned")
STATUS_LABELS = {"issued": "Issued", "cleared": "Cleared", "cancelled": "Cancelled", "stopped": "Payment stopped",
                 "held": "In hand", "deposited": "Deposited", "bounced": "Bounced", "returned": "Returned to payer"}
STALE_DAYS = 90        # a cheque is valid for three months from its date


class ChequeBook(Base, TimestampMixin):
    __tablename__ = "cheque_books"

    society_id = Column(UUID(as_uuid=True), ForeignKey("societies.id", ondelete="CASCADE"), nullable=False, index=True)
    account_id = Column(UUID(as_uuid=True), ForeignKey("accounts.id", ondelete="SET NULL"), nullable=True)   # the bank ledger
    created_by = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    bank_name  = Column(String(100), nullable=False)
    account_label = Column(String(60), nullable=True)              # e.g. the last digits of the account number
    first_number = Column(Integer, nullable=False)
    last_number  = Column(Integer, nullable=False)
    received_on  = Column(Date, nullable=True)
    status     = Column(String(10), nullable=False, default="active")      # active, closed
    notes      = Column(String(300), nullable=True)


class Cheque(Base, TimestampMixin):
    __tablename__ = "cheques"
    __table_args__ = (Index("ix_cheques_society_dir_status", "society_id", "direction", "status"),)

    society_id = Column(UUID(as_uuid=True), ForeignKey("societies.id", ondelete="CASCADE"), nullable=False, index=True)
    direction  = Column(String(10), nullable=False)
    cheque_book_id = Column(UUID(as_uuid=True), ForeignKey("cheque_books.id", ondelete="SET NULL"), nullable=True, index=True)
    flat_id    = Column(UUID(as_uuid=True), ForeignKey("flats.id", ondelete="SET NULL"), nullable=True)
    voucher_id = Column(UUID(as_uuid=True), ForeignKey("vouchers.id", ondelete="SET NULL"), nullable=True)
    receipt_id = Column(UUID(as_uuid=True), ForeignKey("payment_receipts.id", ondelete="SET NULL"), nullable=True)
    created_by = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)

    cheque_number = Column(String(20), nullable=False)
    cheque_date   = Column(Date, nullable=False)                   # the date written on it (may be post-dated)
    bank_name     = Column(String(100), nullable=False)            # issued: our bank. received: the drawer's bank
    party_name    = Column(String(150), nullable=False)            # issued: payee. received: who gave it
    amount        = Column(Numeric(14, 2), nullable=False)
    purpose       = Column(String(200), nullable=True)

    status        = Column(String(10), nullable=False, default="issued")
    status_date   = Column(Date, nullable=True)                    # when it was deposited, cleared, bounced ...
    deposited_on  = Column(Date, nullable=True)
    cleared_on    = Column(Date, nullable=True)
    status_note   = Column(String(300), nullable=True)             # bounce reason, why cancelled or stopped
    bounce_charge = Column(Numeric(14, 2), nullable=True)

    book = relationship("ChequeBook")
