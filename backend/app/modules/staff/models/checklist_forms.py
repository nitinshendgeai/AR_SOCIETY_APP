"""Checklist forms: a checklist a manager has set up as floor-wise or common-area is filled in by staff as a form, and
every submission is kept with the date, the time and the person - like the lights check.

A submission copies the checklist's lines as they were (title, required or not), so editing the checklist later never
changes what was recorded."""
from sqlalchemy import Column, DateTime, ForeignKey, Index, Integer, String, Text, Boolean
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship

from app.db.base import Base, TimestampMixin

SCOPE_DUTY, SCOPE_FLOOR, SCOPE_COMMON = "duty", "floor", "common"
SCOPES = (SCOPE_DUTY, SCOPE_FLOOR, SCOPE_COMMON)
OK, ISSUE, NA = "ok", "issue", "na"
RESULTS = (OK, ISSUE, NA)


class ChecklistSubmission(Base, TimestampMixin):
    __tablename__ = "checklist_submissions"
    __table_args__ = (Index("ix_checklist_submissions_target", "template_id", "wing_id", "floor_number", "area_id"),)

    society_id = Column(UUID(as_uuid=True), ForeignKey("societies.id", ondelete="CASCADE"), nullable=False, index=True)
    template_id = Column(UUID(as_uuid=True), ForeignKey("checklist_templates.id", ondelete="SET NULL"), nullable=True, index=True)
    template_name = Column(String(255), nullable=False)
    scope = Column(String(10), nullable=False)                      # floor | common
    # Floor-wise: the wing and floor. Common area: the area. The names are kept as they were when it was filled in.
    wing_id = Column(UUID(as_uuid=True), ForeignKey("wings.id", ondelete="SET NULL"), nullable=True)
    wing_name = Column(String(100), nullable=True)
    floor_number = Column(Integer, nullable=True)
    area_id = Column(UUID(as_uuid=True), ForeignKey("common_areas.id", ondelete="SET NULL"), nullable=True)
    area_name = Column(String(100), nullable=True)
    submitted_by = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    submitted_at = Column(DateTime, nullable=False, index=True)
    note = Column(Text, nullable=True)
    issue_count = Column(Integer, nullable=False, default=0, server_default="0")

    items = relationship("ChecklistSubmissionItem", back_populates="submission", cascade="all, delete-orphan",
                         order_by="ChecklistSubmissionItem.sequence")


class ChecklistSubmissionItem(Base, TimestampMixin):
    __tablename__ = "checklist_submission_items"

    submission_id = Column(UUID(as_uuid=True), ForeignKey("checklist_submissions.id", ondelete="CASCADE"), nullable=False, index=True)
    template_item_id = Column(UUID(as_uuid=True), ForeignKey("checklist_template_items.id", ondelete="SET NULL"), nullable=True)
    sequence = Column(Integer, nullable=False, default=0)
    title = Column(String(255), nullable=False)
    description = Column(Text, nullable=True)
    is_required = Column(Boolean, nullable=False, default=True)
    result = Column(String(6), nullable=False)                       # ok | issue | na
    note = Column(Text, nullable=True)

    submission = relationship("ChecklistSubmission", back_populates="items")
