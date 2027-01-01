"""Shifting charges: a tenant moving out of (outward) or into (inward) a flat. Each movement is its own request, with
its own approval and, once collected, its own receipt. The flat's owner pays. Per-society amounts and the two income
ledgers live in ShiftingSettings."""
from sqlalchemy import (
    Boolean, Column, Date, DateTime, ForeignKey, Index, Integer, LargeBinary, Numeric, String, Text, UniqueConstraint,
    false, text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import deferred, relationship

from app.db.base import Base, TimestampMixin

INWARD, OUTWARD = "inward", "outward"
SHIFTING_TYPES = (INWARD, OUTWARD)
TYPE_LABELS = {INWARD: "Inward Shifting", OUTWARD: "Outward Shifting"}

SUBMITTED, APPROVED, REJECTED, WITHDRAWN, PAID = "submitted", "approved", "rejected", "withdrawn", "paid"
COLLECTED_ON_BILL = "collected_on_bill"     # the charge was on a maintenance bill that has been paid: no receipt here
STATUSES = (SUBMITTED, APPROVED, REJECTED, WITHDRAWN, PAID, COLLECTED_ON_BILL)
LINKED, DISMISSED = "linked", "dismissed"
OPEN_STATUSES = (SUBMITTED, APPROVED)
# A request whose receipt was cancelled (a bounced cheque) waits to be collected again without blocking the next one.
_OPEN_SQL = "status IN ('submitted','approved') AND NOT reopened"


class ShiftingSettings(Base, TimestampMixin):
    __tablename__ = "shifting_settings"
    __table_args__ = (Index("uq_shifting_settings_society", "society_id", unique=True),)

    society_id        = Column(UUID(as_uuid=True), ForeignKey("societies.id", ondelete="CASCADE"), nullable=False)
    inward_amount     = Column(Numeric(12, 2), nullable=False, default=5000)
    outward_amount    = Column(Numeric(12, 2), nullable=False, default=5000)
    inward_ledger_id  = Column(UUID(as_uuid=True), ForeignKey("accounts.id", ondelete="RESTRICT"), nullable=False)
    outward_ledger_id = Column(UUID(as_uuid=True), ForeignKey("accounts.id", ondelete="RESTRICT"), nullable=False)
    # Stays off until the tax configuration and the GST reports have been verified for shifting receipts.
    gst_enabled       = Column(Boolean, nullable=False, default=False)
    updated_by        = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)


class ShiftingRequest(Base, TimestampMixin):
    __tablename__ = "shifting_requests"
    __table_args__ = (
        UniqueConstraint("society_id", "request_number", name="uq_shifting_request_number"),
        # One open request per flat and direction; once it is closed the next tenant change gets its own.
        Index("uq_shifting_open_per_flat_type", "flat_id", "shifting_type", unique=True,
              postgresql_where=text(_OPEN_SQL), sqlite_where=text(_OPEN_SQL)),
    )

    society_id        = Column(UUID(as_uuid=True), ForeignKey("societies.id", ondelete="CASCADE"), nullable=False, index=True)
    flat_id           = Column(UUID(as_uuid=True), ForeignKey("flats.id", ondelete="RESTRICT"), nullable=False, index=True)
    request_number    = Column(String(30), nullable=False)
    shifting_type     = Column(String(10), nullable=False)
    status            = Column(String(20), nullable=False, default=SUBMITTED, index=True)
    reopened          = Column(Boolean, nullable=False, default=False, server_default=false())
    expected_date     = Column(Date, nullable=False)
    # Who owned the flat and who was shifting, as they stood when the request was made.
    owner_resident_id = Column(UUID(as_uuid=True), ForeignKey("residents.id", ondelete="SET NULL"), nullable=True)
    owner_name        = Column(String(255), nullable=False)
    tenant_id         = Column(UUID(as_uuid=True), ForeignKey("tenants.id", ondelete="SET NULL"), nullable=True)
    tenant_name       = Column(String(255), nullable=False)
    contact_number    = Column(String(20), nullable=False)
    remarks           = Column(Text, nullable=True)
    amount            = Column(Numeric(12, 2), nullable=False)       # the charge in force when it was asked
    created_by        = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    modified_by       = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    decided_by        = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    decided_at        = Column(DateTime, nullable=True)
    decision_note     = Column(Text, nullable=True)

    flat      = relationship("Flat")
    creator   = relationship("User", foreign_keys=[created_by])
    decider   = relationship("User", foreign_keys=[decided_by])
    documents = relationship("ShiftingDocument", back_populates="request", order_by="ShiftingDocument.created_at",
                             cascade="all, delete-orphan")
    payments  = relationship("ShiftingPayment", back_populates="request", order_by="ShiftingPayment.created_at")

    @property
    def live_payment(self):
        return next((p for p in self.payments if p.cancelled_at is None), None)


class ShiftingDocument(Base, TimestampMixin):
    __tablename__ = "shifting_documents"

    society_id  = Column(UUID(as_uuid=True), ForeignKey("societies.id", ondelete="CASCADE"), nullable=False, index=True)
    request_id  = Column(UUID(as_uuid=True), ForeignKey("shifting_requests.id", ondelete="CASCADE"), nullable=False, index=True)
    file_name   = Column(String(255), nullable=False)
    mime_type   = Column(String(100), nullable=False)
    size_bytes  = Column(Integer, nullable=False)
    data        = deferred(Column(LargeBinary, nullable=False))
    uploaded_by = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)

    request = relationship("ShiftingRequest", back_populates="documents")


class ShiftingPayment(Base, TimestampMixin):
    """The money received against an approved request. Its receipt number comes from the society's one receipt series;
    its voucher is found by source_type "shifting_payment". Never edited: a wrong one is cancelled and made again."""
    __tablename__ = "shifting_payments"
    __table_args__ = (
        UniqueConstraint("society_id", "receipt_number", name="uq_shifting_receipt_number"),
        Index("uq_shifting_live_payment", "request_id", unique=True,
              postgresql_where=text("cancelled_at IS NULL"), sqlite_where=text("cancelled_at IS NULL")),
    )

    society_id      = Column(UUID(as_uuid=True), ForeignKey("societies.id", ondelete="CASCADE"), nullable=False, index=True)
    request_id      = Column(UUID(as_uuid=True), ForeignKey("shifting_requests.id", ondelete="RESTRICT"), nullable=False, index=True)
    flat_id         = Column(UUID(as_uuid=True), ForeignKey("flats.id", ondelete="RESTRICT"), nullable=False, index=True)
    receipt_number  = Column(String(50), nullable=False)
    payment_date    = Column(Date, nullable=False, index=True)
    amount          = Column(Numeric(12, 2), nullable=False)
    tax_amount      = Column(Numeric(12, 2), nullable=False, default=0)
    mode            = Column(String(20), nullable=False)
    transaction_ref = Column(String(100), nullable=True)
    bank_name       = Column(String(100), nullable=True)
    cash_bank_account_id = Column(UUID(as_uuid=True), ForeignKey("accounts.id", ondelete="RESTRICT"), nullable=False)
    remarks         = Column(Text, nullable=True)
    received_by     = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    cancelled_at    = Column(DateTime, nullable=True)
    cancelled_by    = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    cancel_reason   = Column(Text, nullable=True)

    request   = relationship("ShiftingRequest", back_populates="payments")
    cash_bank = relationship("Account", foreign_keys=[cash_bank_account_id])
    receiver  = relationship("User", foreign_keys=[received_by])
    flat      = relationship("Flat")
    society   = relationship("Society")


class ShiftingBillReview(Base, TimestampMixin):
    """What the office has said about a charge on the flat's maintenance bills that reads like a shifting charge, for
    one request: it is that request's charge ("linked") or it is not ("dismissed"). The bill itself is never changed."""
    __tablename__ = "shifting_bill_reviews"
    __table_args__ = (
        # one bill line settles at most one request, and a request has at most one line
        Index("uq_shifting_linked_line", "line_item_id", unique=True,
              postgresql_where=text("decision = 'linked'"), sqlite_where=text("decision = 'linked'")),
        Index("uq_shifting_linked_request", "request_id", unique=True,
              postgresql_where=text("decision = 'linked'"), sqlite_where=text("decision = 'linked'")),
    )

    society_id     = Column(UUID(as_uuid=True), ForeignKey("societies.id", ondelete="CASCADE"), nullable=False, index=True)
    request_id     = Column(UUID(as_uuid=True), ForeignKey("shifting_requests.id", ondelete="CASCADE"), nullable=False, index=True)
    line_item_id   = Column(UUID(as_uuid=True), ForeignKey("invoice_line_items.id", ondelete="CASCADE"), nullable=True, index=True)
    flat_charge_id = Column(UUID(as_uuid=True), ForeignKey("flat_charges.id", ondelete="CASCADE"), nullable=True, index=True)
    decision       = Column(String(10), nullable=False)
    # For a part-paid bill, what Accounts found: did the part paid cover this charge? NULL until someone says.
    charge_paid    = Column(Boolean, nullable=True)
    note           = Column(Text, nullable=True)
    decided_by     = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)

    line = relationship("InvoiceLineItem")
