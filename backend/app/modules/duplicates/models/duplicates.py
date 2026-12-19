"""What an administrator has said about a possible duplicate entry.

The app finds likely duplicates by itself (see services/duplicates_service.py); this table holds only the person's
own word: an entry they marked as a duplicate, or one they said is NOT a duplicate (so it stops being flagged).
Nothing here changes any money record; reversing an entry is done by the module that owns it."""
from sqlalchemy import Column, ForeignKey, Index, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID

from app.db.base import Base, TimestampMixin

ENTITY_TYPES = ("payment", "voucher", "vendor_invoice", "vendor_payment")
KIND_DUPLICATE, KIND_NOT_DUPLICATE = "duplicate", "not_duplicate"


class DuplicateMark(Base, TimestampMixin):
    __tablename__ = "duplicate_marks"
    __table_args__ = (
        UniqueConstraint("society_id", "entity_type", "entity_id", name="uq_duplicate_mark_entity"),
        Index("ix_duplicate_marks_society", "society_id", "entity_type"),
    )

    society_id   = Column(UUID(as_uuid=True), ForeignKey("societies.id", ondelete="CASCADE"), nullable=False, index=True)
    entity_type  = Column(String(20), nullable=False)          # payment | voucher | vendor_invoice | vendor_payment
    entity_id    = Column(UUID(as_uuid=True), nullable=False)
    kind         = Column(String(16), nullable=False)          # duplicate | not_duplicate
    duplicate_of_id = Column(UUID(as_uuid=True), nullable=True)  # the entry it repeats, when the person said which
    reason       = Column(Text, nullable=True)
    marked_by    = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
