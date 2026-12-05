"""Transfer of a flat and its shares: the application, its document checklist, the fees, the committee's approval, the
NOC and the move of the share certificate, with a timeline of each step. One application per transfer; a society's
fee rates live in TransferSettings."""
from sqlalchemy import Boolean, Column, Date, DateTime, ForeignKey, Index, Integer, Numeric, String, Text, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship

from app.db.base import Base, TimestampMixin

TRANSFER_TYPES = ("sale", "gift", "inheritance", "other")
TRANSFER_TYPE_LABELS = {"sale": "Sale", "gift": "Gift", "inheritance": "Legal heir / inheritance", "other": "Other"}
STATUSES = ("applied", "approved", "completed", "rejected", "withdrawn")
STATUS_LABELS = {"applied": "Under review", "approved": "Approved", "completed": "Completed", "rejected": "Rejected",
                 "withdrawn": "Withdrawn"}
OPEN_STATUSES = ("applied", "approved")


class TransferSettings(Base, TimestampMixin):
    """A society's transfer charges. A blank rate means that charge does not apply."""
    __tablename__ = "transfer_settings"
    __table_args__ = (Index("uq_transfer_settings_society", "society_id", unique=True),)

    society_id      = Column(UUID(as_uuid=True), ForeignKey("societies.id", ondelete="CASCADE"), nullable=False)
    transfer_fee    = Column(Numeric(12, 2), nullable=True)      # fixed, Rs.
    entrance_fee    = Column(Numeric(12, 2), nullable=True)      # fixed, Rs. (admission of the new member)
    share_fee       = Column(Numeric(12, 2), nullable=True)      # fixed, Rs. (issue of the new share certificate)
    premium_percent = Column(Numeric(6, 3), nullable=True)       # % of the sale consideration
    premium_cap     = Column(Numeric(12, 2), nullable=True)      # the premium never exceeds this
    premium_minimum = Column(Numeric(12, 2), nullable=True)      # ... and is at least this, when a premium applies
    updated_by      = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)


class TransferApplication(Base, TimestampMixin):
    __tablename__ = "transfer_applications"
    # One open application per flat.
    __table_args__ = (
        Index("uq_transfer_open_per_flat", "flat_id", unique=True,
              postgresql_where=text("status IN ('applied','approved')"),
              sqlite_where=text("status IN ('applied','approved')")),
    )

    society_id         = Column(UUID(as_uuid=True), ForeignKey("societies.id", ondelete="CASCADE"), nullable=False, index=True)
    flat_id            = Column(UUID(as_uuid=True), ForeignKey("flats.id", ondelete="RESTRICT"), nullable=False, index=True)
    application_number = Column(String(30), nullable=False)
    transfer_type      = Column(String(15), nullable=False)
    status             = Column(String(12), default="applied", nullable=False, index=True)

    transferor_name    = Column(String(255), nullable=False)       # the member giving up the flat
    transferee_name    = Column(String(255), nullable=False)       # who takes it
    transferee_phone   = Column(String(20), nullable=True)
    transferee_email   = Column(String(255), nullable=True)
    heir_relationship  = Column(String(60), nullable=True)         # inheritance: relation to the deceased member
    consideration      = Column(Numeric(14, 2), nullable=True)     # sale price, Rs.
    agreement_date     = Column(Date, nullable=True)
    applied_on         = Column(Date, nullable=False)

    transfer_fee_amount = Column(Numeric(12, 2), default=0, nullable=False)
    premium_amount      = Column(Numeric(12, 2), default=0, nullable=False)
    entrance_fee_amount = Column(Numeric(12, 2), default=0, nullable=False)
    share_fee_amount    = Column(Numeric(12, 2), default=0, nullable=False)
    fees_paid_on        = Column(Date, nullable=True)
    fees_reference      = Column(String(120), nullable=True)       # receipt / voucher number

    dues_at_application = Column(Numeric(14, 2), default=0, nullable=False)
    dues_override_reason = Column(Text, nullable=True)             # the committee approved with dues outstanding

    approved_on        = Column(Date, nullable=True)
    approval_reference = Column(String(200), nullable=True)        # the committee resolution / meeting
    decision_note      = Column(Text, nullable=True)
    decided_by         = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)

    noc_request_id     = Column(UUID(as_uuid=True), ForeignKey("certificate_requests.id", ondelete="SET NULL"), nullable=True)
    noc_number         = Column(String(40), nullable=True)
    no_dues_number     = Column(String(40), nullable=True)

    completed_on       = Column(Date, nullable=True)
    share_certificate_id = Column(UUID(as_uuid=True), ForeignKey("share_certificates.id", ondelete="SET NULL"), nullable=True)
    remarks            = Column(Text, nullable=True)
    created_by         = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)

    flat      = relationship("Flat")
    checklist = relationship("TransferChecklistItem", back_populates="application", order_by="TransferChecklistItem.position",
                             cascade="all, delete-orphan")
    events    = relationship("TransferEvent", back_populates="application", order_by="TransferEvent.created_at",
                             cascade="all, delete-orphan")

    def __repr__(self):
        return f"<TransferApplication {self.application_number}>"


class TransferChecklistItem(Base, TimestampMixin):
    __tablename__ = "transfer_checklist_items"

    application_id = Column(UUID(as_uuid=True), ForeignKey("transfer_applications.id", ondelete="CASCADE"), nullable=False, index=True)
    position       = Column(Integer, nullable=False)
    code           = Column(String(40), nullable=False)
    label          = Column(String(200), nullable=False)
    required       = Column(Boolean, default=True, nullable=False)
    done           = Column(Boolean, default=False, nullable=False)
    done_on        = Column(Date, nullable=True)
    note           = Column(String(300), nullable=True)

    application = relationship("TransferApplication", back_populates="checklist")


class TransferEvent(Base, TimestampMixin):
    """One step on the application's timeline."""
    __tablename__ = "transfer_events"

    application_id = Column(UUID(as_uuid=True), ForeignKey("transfer_applications.id", ondelete="CASCADE"), nullable=False, index=True)
    event          = Column(String(30), nullable=False)
    happened_on    = Column(Date, nullable=False)
    note           = Column(String(500), nullable=True)
    by_user_id     = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)

    application = relationship("TransferApplication", back_populates="events")
