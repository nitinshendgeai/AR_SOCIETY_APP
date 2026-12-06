"""Developer maintenance advance — what residents paid the developer before handover, and what became of it.

Accounting (two consolidated control ledgers; the flats are sub-ledgers, never ledgers of their own):

  Opening recognition (approved + posted batch)   Dr Developer – Maintenance Advance Recoverable (flat)
                                                  Cr Resident – Maintenance Advance Liability   (flat)
  Bill settled from the advance                   Dr Resident – Maintenance Advance Liability   (flat)
                                                  Cr Members' Dues                              (flat)
  Developer pays the society                      Dr Bank
                                                  Cr Developer – Maintenance Advance Recoverable (flat)
                                                     (or Cr Developer Recovery – Unapplied until allocated to flats)

The developer's recoverable never falls because a resident's bill was settled: only real money (or an authorised,
documented settlement) reduces it.

`DeveloperAdvanceMovement` is the flat-wise sub-ledger: one row per accounting event with every dimension (flat, wing,
resident, developer, advance record, bill, voucher, financial year). Reports read it; the reconciliation compares it with
the General Ledger so a drift is shown, never silently corrected.
"""
from sqlalchemy import (
    Boolean, CheckConstraint, Column, Date, DateTime, ForeignKey, Index, Integer, LargeBinary, Numeric, String, Text, UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import deferred, relationship

from app.db.base import Base, TimestampMixin

# Record / batch statuses
DRAFT, IMPORTED, UNDER_REVIEW, PENDING_ACCEPTANCE = "DRAFT", "IMPORTED", "UNDER_REVIEW", "PENDING_ACCEPTANCE"
APPROVED, POSTED, PARTIALLY_ADJUSTED, FULLY_ADJUSTED = "APPROVED", "POSTED", "PARTIALLY_ADJUSTED", "FULLY_ADJUSTED"
REJECTED, REVERSED = "REJECTED", "REVERSED"
STATUSES = (DRAFT, IMPORTED, UNDER_REVIEW, PENDING_ACCEPTANCE, APPROVED, POSTED, PARTIALLY_ADJUSTED, FULLY_ADJUSTED,
            REJECTED, REVERSED)
# Statuses in which the advance has been recognised in the books and may settle bills
ACTIVE_STATUSES = (POSTED, PARTIALLY_ADJUSTED)
# Statuses in which the advance is recognised in the books at all (including used up)
BOOKED_STATUSES = (POSTED, PARTIALLY_ADJUSTED, FULLY_ADJUSTED)

# Movement types
MV_OPENING, MV_ADJUSTMENT, MV_ADJUSTMENT_REVERSAL = "OPENING", "ADJUSTMENT", "ADJUSTMENT_REVERSAL"
MV_RECOVERY, MV_RECOVERY_REVERSAL = "RECOVERY", "RECOVERY_REVERSAL"
MV_SETTLEMENT, MV_SETTLEMENT_REVERSAL = "SETTLEMENT", "SETTLEMENT_REVERSAL"
MV_OPENING_REVERSAL = "OPENING_REVERSAL"


class Developer(Base, TimestampMixin):
    __tablename__ = "developers"
    __table_args__ = (UniqueConstraint("society_id", "name", name="uq_developers_society_name"),)

    society_id     = Column(UUID(as_uuid=True), ForeignKey("societies.id", ondelete="CASCADE"), nullable=False, index=True)
    name           = Column(String(200), nullable=False)
    contact_person = Column(String(150), nullable=True)
    phone          = Column(String(30), nullable=True)
    email          = Column(String(255), nullable=True)
    notes          = Column(Text, nullable=True)


class DeveloperAdvanceBatch(Base, TimestampMixin):
    """One migration of developer-advance records: imported, reviewed, submitted, approved and posted as a unit."""
    __tablename__ = "developer_advance_batches"
    __table_args__ = (UniqueConstraint("society_id", "batch_number", name="uq_dev_adv_batch_number"),)

    society_id    = Column(UUID(as_uuid=True), ForeignKey("societies.id", ondelete="CASCADE"), nullable=False, index=True)
    developer_id  = Column(UUID(as_uuid=True), ForeignKey("developers.id", ondelete="RESTRICT"), nullable=False, index=True)
    batch_number  = Column(String(30), nullable=False)
    title         = Column(String(200), nullable=True)
    status        = Column(String(24), default=IMPORTED, nullable=False, index=True)
    # The society has not yet accepted the handover: the batch can be approved only once this is "accepted".
    handover_acceptance = Column(String(12), default="pending", nullable=False)
    handover_reference  = Column(String(200), nullable=True)
    source_file_name = Column(String(255), nullable=True)
    posting_date  = Column(Date, nullable=True)          # the date of the opening voucher
    total_amount  = Column(Numeric(14, 2), default=0, nullable=False)
    record_count  = Column(Integer, default=0, nullable=False)

    created_by    = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    submitted_by  = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    submitted_at  = Column(DateTime, nullable=True)
    approved_by   = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    approved_at   = Column(DateTime, nullable=True)
    approval_note = Column(Text, nullable=True)
    posted_by     = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    posted_at     = Column(DateTime, nullable=True)
    opening_voucher_id = Column(UUID(as_uuid=True), ForeignKey("vouchers.id", ondelete="SET NULL"), nullable=True)
    rejected_reason = Column(Text, nullable=True)

    developer = relationship("Developer")
    records   = relationship("DeveloperAdvanceRecord", back_populates="batch", order_by="DeveloperAdvanceRecord.line_no")


class DeveloperAdvanceRecord(Base, TimestampMixin):
    """One advance a resident paid the developer, for one flat and one period. Never merged with another."""
    __tablename__ = "developer_advance_records"
    __table_args__ = (
        UniqueConstraint("society_id", "import_key", name="uq_dev_adv_record_import_key"),
        Index("ix_dev_adv_rec_flat_status", "society_id", "flat_id", "status"),
        # An advance can never be spent beyond what it holds, whatever the application does.
        CheckConstraint("remaining_amount >= 0 AND remaining_amount <= recognised_amount", name="ck_dev_adv_remaining"),
    )

    society_id    = Column(UUID(as_uuid=True), ForeignKey("societies.id", ondelete="CASCADE"), nullable=False, index=True)
    batch_id      = Column(UUID(as_uuid=True), ForeignKey("developer_advance_batches.id", ondelete="RESTRICT"), nullable=False, index=True)
    developer_id  = Column(UUID(as_uuid=True), ForeignKey("developers.id", ondelete="RESTRICT"), nullable=False, index=True)
    wing_id       = Column(UUID(as_uuid=True), ForeignKey("wings.id", ondelete="SET NULL"), nullable=True, index=True)
    flat_id       = Column(UUID(as_uuid=True), ForeignKey("flats.id", ondelete="RESTRICT"), nullable=False, index=True)
    resident_id   = Column(UUID(as_uuid=True), ForeignKey("residents.id", ondelete="SET NULL"), nullable=True, index=True)
    line_no       = Column(Integer, default=0, nullable=False)
    source_record_id = Column(String(60), nullable=True)
    # Same flat + payment reference + date + amount + period is one advance: a re-import is refused by this key.
    import_key    = Column(String(200), nullable=False)

    original_amount     = Column(Numeric(14, 2), nullable=False)
    already_consumed    = Column(Numeric(14, 2), default=0, nullable=False)   # used up before handover; not recognised
    recognised_amount   = Column(Numeric(14, 2), nullable=False)               # original − already consumed: what is booked
    remaining_amount    = Column(Numeric(14, 2), nullable=False)               # eligible for adjustment, still unused
    original_payment_date = Column(Date, nullable=False)
    payment_reference   = Column(String(100), nullable=True)
    start_period        = Column(Date, nullable=False)       # first day of the first month covered
    end_period          = Column(Date, nullable=False)       # last day of the last month covered
    supporting_document = Column(String(300), nullable=True) # a reference; files are DeveloperAdvanceDocument rows
    notes               = Column(Text, nullable=True)

    verification_status = Column(String(12), default="pending", nullable=False)   # pending | verified | rejected
    verified_by   = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    verified_at   = Column(DateTime, nullable=True)
    status        = Column(String(24), default=IMPORTED, nullable=False, index=True)
    created_by    = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    approved_by   = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    approved_at   = Column(DateTime, nullable=True)
    posted_at     = Column(DateTime, nullable=True)
    opening_voucher_id = Column(UUID(as_uuid=True), ForeignKey("vouchers.id", ondelete="SET NULL"), nullable=True)
    reversed_at   = Column(DateTime, nullable=True)
    reversal_reason = Column(Text, nullable=True)
    reversal_voucher_id = Column(UUID(as_uuid=True), ForeignKey("vouchers.id", ondelete="SET NULL"), nullable=True)
    # The resident on record has left the flat: the advance stays with the flat but is held back from automatic
    # adjustment until a person confirms who it now belongs to.
    needs_owner_review = Column(Boolean, default=False, nullable=False)

    batch     = relationship("DeveloperAdvanceBatch", back_populates="records")
    developer = relationship("Developer")
    flat      = relationship("Flat")
    wing      = relationship("Wing")
    resident  = relationship("Resident", foreign_keys=[resident_id])


class DeveloperAdvanceAdjustment(Base, TimestampMixin):
    """A maintenance bill (or part of one) settled from an advance. Reversed, never deleted."""
    __tablename__ = "developer_advance_adjustments"
    __table_args__ = (
        UniqueConstraint("society_id", "idempotency_key", name="uq_dev_adv_adj_idempotency"),
        # one live adjustment per (bill, advance): a reversal frees the pair
        Index("uq_dev_adv_adj_live_pair", "bill_id", "advance_id", unique=True,
              postgresql_where=text("reversed_at IS NULL"), sqlite_where=text("reversed_at IS NULL")),
    )

    society_id  = Column(UUID(as_uuid=True), ForeignKey("societies.id", ondelete="CASCADE"), nullable=False, index=True)
    advance_id  = Column(UUID(as_uuid=True), ForeignKey("developer_advance_records.id", ondelete="RESTRICT"), nullable=False, index=True)
    bill_id     = Column(UUID(as_uuid=True), ForeignKey("maintenance_bills.id", ondelete="RESTRICT"), nullable=False, index=True)
    flat_id     = Column(UUID(as_uuid=True), ForeignKey("flats.id", ondelete="RESTRICT"), nullable=False, index=True)
    resident_id = Column(UUID(as_uuid=True), ForeignKey("residents.id", ondelete="SET NULL"), nullable=True)
    developer_id = Column(UUID(as_uuid=True), ForeignKey("developers.id", ondelete="RESTRICT"), nullable=False)
    amount      = Column(Numeric(14, 2), nullable=False)
    adjusted_on = Column(Date, nullable=False, index=True)
    outstanding_before = Column(Numeric(14, 2), nullable=False)
    outstanding_after  = Column(Numeric(14, 2), nullable=False)
    idempotency_key = Column(String(120), nullable=False)
    voucher_id  = Column(UUID(as_uuid=True), ForeignKey("vouchers.id", ondelete="SET NULL"), nullable=True)
    created_by  = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    reversed_at = Column(DateTime, nullable=True)
    reversed_by = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    reversal_reason = Column(Text, nullable=True)
    reversal_voucher_id = Column(UUID(as_uuid=True), ForeignKey("vouchers.id", ondelete="SET NULL"), nullable=True)

    advance = relationship("DeveloperAdvanceRecord")
    bill    = relationship("MaintenanceBill")
    flat    = relationship("Flat")

    @property
    def is_live(self) -> bool:
        return self.reversed_at is None


class DeveloperRecovery(Base, TimestampMixin):
    """Money the developer paid the society (kind "recovery", through the bank) or an authorised, documented settlement
    or write-off of what the developer owes (kind "settlement", no bank). A recovery received without flat details stays
    unapplied (in the clearing ledger) until it is allocated."""
    __tablename__ = "developer_recoveries"
    __table_args__ = (UniqueConstraint("society_id", "recovery_number", name="uq_dev_recovery_number"),)

    society_id   = Column(UUID(as_uuid=True), ForeignKey("societies.id", ondelete="CASCADE"), nullable=False, index=True)
    developer_id = Column(UUID(as_uuid=True), ForeignKey("developers.id", ondelete="RESTRICT"), nullable=False, index=True)
    batch_id     = Column(UUID(as_uuid=True), ForeignKey("developer_advance_batches.id", ondelete="SET NULL"), nullable=True)
    recovery_number = Column(String(30), nullable=False)
    kind         = Column(String(12), default="recovery", nullable=False)       # recovery | settlement
    received_on  = Column(Date, nullable=False, index=True)
    amount       = Column(Numeric(14, 2), nullable=False)
    bank_account_id = Column(UUID(as_uuid=True), ForeignKey("accounts.id", ondelete="SET NULL"), nullable=True)
    settlement_account_id = Column(UUID(as_uuid=True), ForeignKey("accounts.id", ondelete="SET NULL"), nullable=True)
    reference    = Column(String(100), nullable=True)        # UTR / cheque number / settlement agreement
    supporting_document = Column(String(300), nullable=True)
    notes        = Column(Text, nullable=True)
    voucher_id   = Column(UUID(as_uuid=True), ForeignKey("vouchers.id", ondelete="SET NULL"), nullable=True)
    idempotency_key = Column(String(120), nullable=True)
    created_by   = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    reversed_at  = Column(DateTime, nullable=True)
    reversed_by  = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    reversal_reason = Column(Text, nullable=True)
    reversal_voucher_id = Column(UUID(as_uuid=True), ForeignKey("vouchers.id", ondelete="SET NULL"), nullable=True)

    developer   = relationship("Developer")
    allocations = relationship("DeveloperRecoveryAllocation", back_populates="recovery",
                               order_by="DeveloperRecoveryAllocation.created_at")


Index("uq_dev_recovery_idem", DeveloperRecovery.society_id, DeveloperRecovery.idempotency_key, unique=True)


class DeveloperRecoveryAllocation(Base, TimestampMixin):
    """How much of a recovery reduced which flat's recoverable. `direct`: allocated when the money came in (the recovery
    voucher credits the recoverable itself). `reclass`: allocated later from the unapplied clearing (its own voucher)."""
    __tablename__ = "developer_recovery_allocations"

    society_id  = Column(UUID(as_uuid=True), ForeignKey("societies.id", ondelete="CASCADE"), nullable=False, index=True)
    recovery_id = Column(UUID(as_uuid=True), ForeignKey("developer_recoveries.id", ondelete="RESTRICT"), nullable=False, index=True)
    advance_id  = Column(UUID(as_uuid=True), ForeignKey("developer_advance_records.id", ondelete="RESTRICT"), nullable=False, index=True)
    flat_id     = Column(UUID(as_uuid=True), ForeignKey("flats.id", ondelete="RESTRICT"), nullable=False, index=True)
    amount      = Column(Numeric(14, 2), nullable=False)
    mode        = Column(String(10), default="direct", nullable=False)           # direct | reclass
    allocated_on = Column(Date, nullable=False)
    voucher_id  = Column(UUID(as_uuid=True), ForeignKey("vouchers.id", ondelete="SET NULL"), nullable=True)
    allocated_by = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    reversed_at = Column(DateTime, nullable=True)
    reversal_reason = Column(Text, nullable=True)
    reversal_voucher_id = Column(UUID(as_uuid=True), ForeignKey("vouchers.id", ondelete="SET NULL"), nullable=True)

    recovery = relationship("DeveloperRecovery", back_populates="allocations")
    advance  = relationship("DeveloperAdvanceRecord")
    flat     = relationship("Flat")

    @property
    def is_live(self) -> bool:
        return self.reversed_at is None


class DeveloperAdvanceMovement(Base, TimestampMixin):
    """The flat-wise sub-ledger. `resident_liability` is the movement of Resident – Maintenance Advance Liability (a credit
    is positive); `developer_recoverable` that of Developer – Maintenance Advance Recoverable (a debit is positive). Every
    row has the voucher that posted it; reversals are further rows of the opposite sign."""
    __tablename__ = "developer_advance_movements"
    __table_args__ = (
        Index("ix_dev_adv_mv_flat_date", "society_id", "flat_id", "txn_date"),
        Index("ix_dev_adv_mv_society_fy", "society_id", "fiscal_year"),
    )

    society_id   = Column(UUID(as_uuid=True), ForeignKey("societies.id", ondelete="CASCADE"), nullable=False, index=True)
    flat_id      = Column(UUID(as_uuid=True), ForeignKey("flats.id", ondelete="RESTRICT"), nullable=False, index=True)
    wing_id      = Column(UUID(as_uuid=True), ForeignKey("wings.id", ondelete="SET NULL"), nullable=True)
    resident_id  = Column(UUID(as_uuid=True), ForeignKey("residents.id", ondelete="SET NULL"), nullable=True)
    developer_id = Column(UUID(as_uuid=True), ForeignKey("developers.id", ondelete="RESTRICT"), nullable=False, index=True)
    advance_id   = Column(UUID(as_uuid=True), ForeignKey("developer_advance_records.id", ondelete="RESTRICT"), nullable=False, index=True)
    batch_id     = Column(UUID(as_uuid=True), ForeignKey("developer_advance_batches.id", ondelete="SET NULL"), nullable=True)
    bill_id      = Column(UUID(as_uuid=True), ForeignKey("maintenance_bills.id", ondelete="SET NULL"), nullable=True, index=True)
    voucher_id   = Column(UUID(as_uuid=True), ForeignKey("vouchers.id", ondelete="SET NULL"), nullable=True, index=True)
    txn_type     = Column(String(24), nullable=False, index=True)
    txn_date     = Column(Date, nullable=False)
    fiscal_year  = Column(String(7), nullable=False)
    resident_liability    = Column(Numeric(14, 2), default=0, nullable=False)
    developer_recoverable = Column(Numeric(14, 2), default=0, nullable=False)
    source_type  = Column(String(40), nullable=True)
    source_id    = Column(UUID(as_uuid=True), nullable=True)
    reference    = Column(String(100), nullable=True)
    created_by   = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)

    advance = relationship("DeveloperAdvanceRecord")
    flat    = relationship("Flat")


class DeveloperAdvanceEvent(Base, TimestampMixin):
    """Approval / workflow history: every significant step with who and why."""
    __tablename__ = "developer_advance_events"

    society_id  = Column(UUID(as_uuid=True), ForeignKey("societies.id", ondelete="CASCADE"), nullable=False, index=True)
    entity_type = Column(String(30), nullable=False, index=True)       # batch | record | recovery | adjustment
    entity_id   = Column(UUID(as_uuid=True), nullable=False, index=True)
    action      = Column(String(40), nullable=False)
    from_status = Column(String(24), nullable=True)
    to_status   = Column(String(24), nullable=True)
    note        = Column(Text, nullable=True)
    user_id     = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)


class DeveloperAdvanceDocument(Base, TimestampMixin):
    """A supporting document (payment proof, handover letter, UTR advice) kept against a record, batch or recovery."""
    __tablename__ = "developer_advance_documents"

    society_id  = Column(UUID(as_uuid=True), ForeignKey("societies.id", ondelete="CASCADE"), nullable=False, index=True)
    owner_type  = Column(String(30), nullable=False)
    owner_id    = Column(UUID(as_uuid=True), nullable=False, index=True)
    file_name   = Column(String(255), nullable=False)
    mime_type   = Column(String(100), nullable=False)
    size_bytes  = Column(Integer, nullable=False)
    data        = deferred(Column(LargeBinary, nullable=False))
    uploaded_by = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
