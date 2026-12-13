"""Who a checklist is for, and daily checklists by role: a checklist a manager has made for a role (scope "daily") shows on the home screen of
everyone who holds that role, every day, and each person ticks the lines off for themselves. Ticks are kept per person
and per day, so tomorrow starts clean and yesterday stays on record."""
from sqlalchemy import Column, Date, DateTime, ForeignKey, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID

from app.db.base import Base, TimestampMixin

SCOPE_DAILY = "daily"


class ChecklistTemplateRole(Base, TimestampMixin):
    """A role a daily checklist is for (standard roles are shared by every society, custom roles belong to one)."""
    __tablename__ = "checklist_template_roles"
    __table_args__ = (UniqueConstraint("template_id", "role_id", name="uq_checklist_template_role"),)

    template_id = Column(UUID(as_uuid=True), ForeignKey("checklist_templates.id", ondelete="CASCADE"),
                         nullable=False, index=True)
    role_id = Column(UUID(as_uuid=True), ForeignKey("roles.id", ondelete="CASCADE"), nullable=False, index=True)


class ChecklistTemplateUser(Base, TimestampMixin):
    """A named person a checklist is for, whatever their role."""
    __tablename__ = "checklist_template_users"
    __table_args__ = (UniqueConstraint("template_id", "user_id", name="uq_checklist_template_user"),)

    template_id = Column(UUID(as_uuid=True), ForeignKey("checklist_templates.id", ondelete="CASCADE"),
                         nullable=False, index=True)
    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)


class DailyChecklistTick(Base, TimestampMixin):
    """One line of a daily checklist ticked off by one person on one day."""
    __tablename__ = "daily_checklist_ticks"
    __table_args__ = (UniqueConstraint("item_id", "user_id", "for_date", name="uq_daily_tick_item_user_date"),)

    item_id = Column(UUID(as_uuid=True), ForeignKey("checklist_template_items.id", ondelete="CASCADE"),
                     nullable=False, index=True)
    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    for_date = Column(Date, nullable=False, index=True)
    ticked_at = Column(DateTime, nullable=False)
    note = Column(Text, nullable=True)
