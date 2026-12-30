from sqlalchemy import Column, Integer, ForeignKey, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID
from app.db.base import Base, TimestampMixin


class RoleTemplatePermissionSlot(Base, TimestampMixin):
    """The serialization point for one (role_template, permission) pair's presence AND absence, locked FOR UPDATE by
    every procedure that might change it. A permanent row — created once, never deleted — so a lock always has a row
    to hold. See Revision 18 §11 and the verified `INSERT ... ON CONFLICT DO NOTHING ... ; IF NULL THEN SELECT ...
    FOR UPDATE` initialization pattern: never lock a row that does not yet exist."""
    __tablename__ = "role_template_permission_slots"
    __table_args__ = (UniqueConstraint("role_template_id", "permission_id", name="uq_template_slot"),)

    role_template_id = Column(UUID(as_uuid=True), ForeignKey("role_templates.id", ondelete="CASCADE"),
                              nullable=False, index=True)
    permission_id     = Column(UUID(as_uuid=True), ForeignKey("permissions.id", ondelete="CASCADE"),
                              nullable=False, index=True)
    version           = Column(Integer, nullable=False, default=0)


class RolePermissionObligationSlot(Base, TimestampMixin):
    """The serialization point for one (role, permission) pair's presence AND absence in a society's own role copy —
    the same pattern as RoleTemplatePermissionSlot, one level down. Every grant, revoke, emergency activation, purge
    and restoration that touches this (role, permission) pair locks this row first, in the global six-level order:
    permissions -> mandatory_applicability_rules -> societies -> roles -> role_template_permission_slots ->
    role_permission_obligation_slots. See Revision 18 §9-11 and the CONC-* concurrency tests."""
    __tablename__ = "role_permission_obligation_slots"
    __table_args__ = (UniqueConstraint("role_id", "permission_id", name="uq_obligation_slot"),)

    role_id       = Column(UUID(as_uuid=True), ForeignKey("roles.id", ondelete="CASCADE"), nullable=False, index=True)
    permission_id = Column(UUID(as_uuid=True), ForeignKey("permissions.id", ondelete="CASCADE"),
                           nullable=False, index=True)
    version       = Column(Integer, nullable=False, default=0)
