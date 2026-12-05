"""AGM / meeting operations: the society's meeting rules, the notice as issued, who it was served on, proxies, and
flat-by-flat attendance for the quorum."""
from sqlalchemy import Boolean, Column, Date, ForeignKey, Index, Integer, Numeric, String, Text, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship

from app.db.base import Base, TimestampMixin

DISPATCH_MODES = ("hand", "post", "email", "whatsapp", "notice_board")
DISPATCH_LABELS = {"hand": "By hand", "post": "By post", "email": "By email", "whatsapp": "By WhatsApp",
                   "notice_board": "On the notice board"}
ATTENDANCE_MODES = ("self", "proxy")


class MeetingRules(Base, TimestampMixin):
    """Per-society rules, set from the bye-laws. A society that has set none gets the app's defaults, flagged as such."""
    __tablename__ = "meeting_rules"
    __table_args__ = (Index("uq_meeting_rules_society", "society_id", unique=True),)

    society_id            = Column(UUID(as_uuid=True), ForeignKey("societies.id", ondelete="CASCADE"), nullable=False)
    notice_days_general   = Column(Integer, nullable=False)            # clear days' notice for an AGM / SGM
    notice_days_committee = Column(Integer, nullable=False)            # ... for a committee or other meeting
    quorum_percent        = Column(Numeric(5, 2), nullable=False)      # of members (one flat = one member)
    quorum_minimum        = Column(Integer, nullable=False)            # never fewer than this many members
    adjourned_waives_quorum = Column(Boolean, nullable=False, default=True)
    max_proxies_per_holder  = Column(Integer, nullable=False)
    updated_by            = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)


class MeetingNotice(Base, TimestampMixin):
    """A notice as issued: the text is kept exactly as it went out."""
    __tablename__ = "meeting_notices"

    society_id    = Column(UUID(as_uuid=True), ForeignKey("societies.id", ondelete="CASCADE"), nullable=False, index=True)
    meeting_id    = Column(UUID(as_uuid=True), ForeignKey("meetings.id", ondelete="CASCADE"), nullable=False, index=True)
    notice_date   = Column(Date, nullable=False)
    revision      = Column(Integer, nullable=False, default=1)          # 1 = the notice, 2 = a revised notice, ...
    body          = Column(Text, nullable=False)
    signed_by     = Column(String(200), nullable=True)
    designation   = Column(String(100), nullable=True)
    issued_by     = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)

    dispatches = relationship("NoticeDispatch", cascade="all, delete-orphan", lazy="selectin")


class NoticeDispatch(Base, TimestampMixin):
    """One flat served with one notice."""
    __tablename__ = "notice_dispatches"
    __table_args__ = (Index("uq_notice_dispatch_flat", "notice_id", "flat_id", unique=True),)

    notice_id     = Column(UUID(as_uuid=True), ForeignKey("meeting_notices.id", ondelete="CASCADE"), nullable=False, index=True)
    flat_id       = Column(UUID(as_uuid=True), ForeignKey("flats.id", ondelete="CASCADE"), nullable=False, index=True)
    mode          = Column(String(15), nullable=False)
    dispatched_on = Column(Date, nullable=False)
    acknowledged_on = Column(Date, nullable=True)
    remarks       = Column(String(300), nullable=True)


class MeetingProxy(Base, TimestampMixin):
    """A flat's proxy for one meeting: who may attend and vote for it."""
    __tablename__ = "meeting_proxies"
    __table_args__ = (
        Index("uq_meeting_proxy_flat", "meeting_id", "flat_id", unique=True,
              postgresql_where=text("revoked = false"), sqlite_where=text("revoked = 0")),
    )

    society_id    = Column(UUID(as_uuid=True), ForeignKey("societies.id", ondelete="CASCADE"), nullable=False, index=True)
    meeting_id    = Column(UUID(as_uuid=True), ForeignKey("meetings.id", ondelete="CASCADE"), nullable=False, index=True)
    flat_id       = Column(UUID(as_uuid=True), ForeignKey("flats.id", ondelete="CASCADE"), nullable=False)
    given_by      = Column(String(200), nullable=False)                 # the member who appointed the proxy
    holder_name   = Column(String(200), nullable=False)                 # who attends for them
    holder_flat_id = Column(UUID(as_uuid=True), ForeignKey("flats.id", ondelete="SET NULL"), nullable=True)
    received_on   = Column(Date, nullable=False)
    revoked       = Column(Boolean, nullable=False, default=False)
    revoked_on    = Column(Date, nullable=True)
    remarks       = Column(String(300), nullable=True)


class FlatAttendance(Base, TimestampMixin):
    """A flat counted present at a meeting, in person or through a proxy."""
    __tablename__ = "meeting_flat_attendance"
    __table_args__ = (Index("uq_flat_attendance", "meeting_id", "flat_id", unique=True),)

    meeting_id    = Column(UUID(as_uuid=True), ForeignKey("meetings.id", ondelete="CASCADE"), nullable=False, index=True)
    flat_id       = Column(UUID(as_uuid=True), ForeignKey("flats.id", ondelete="CASCADE"), nullable=False)
    mode          = Column(String(6), nullable=False)
    proxy_id      = Column(UUID(as_uuid=True), ForeignKey("meeting_proxies.id", ondelete="SET NULL"), nullable=True)
