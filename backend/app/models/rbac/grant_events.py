import enum
from sqlalchemy import Column, Enum, ForeignKey, JSON
from sqlalchemy.dialects.postgresql import UUID
from app.db.base import Base, TimestampMixin


class GrantEventType(str, enum.Enum):
    """Why a role_permissions/role_forms row exists. Every such row's `originating_grant_event_id` points to exactly
    one of these, so 'why does this grant exist' is always answerable without guessing. Revision 18 §8."""
    ORDINARY_GRANT       = "ordinary_grant"        # an Admin granted it through the Permission/Forms matrix
    TEMPLATE_COPY        = "template_copy"          # copied from a role template when a society's role was created
    MIGRATION_PRESERVED  = "migration_preserved"    # carried over by the R11 legacy->hybrid cutover migration
    EMERGENCY_OVERRIDE   = "emergency_override"     # granted by an emergency activation, pending restoration
    MANDATORY_ENFORCED   = "mandatory_enforced"      # added because a platform_mandatory rule requires it


class GrantEvent(Base, TimestampMixin):
    """Append-only provenance ledger: one row per reason a grant was ever made. Never updated or deleted once
    written. `role_permissions.originating_grant_event_id` and the forms equivalent are typed FKs into this table.
    D18 (where this ledger physically lives, and how its backups are decoupled from the rest of the database) is an
    explicitly OPEN owner decision — this table exists in the application's primary database for now, as the
    conservative default, and that placement is not final. See Revision 18 §8 and D18."""
    __tablename__ = "grant_events"

    event_type       = Column(Enum(GrantEventType, name="grant_event_type", values_callable=lambda e: [x.value for x in e]),
                              nullable=False, index=True)
    role_id          = Column(UUID(as_uuid=True), ForeignKey("roles.id"), nullable=False, index=True)
    permission_id    = Column(UUID(as_uuid=True), ForeignKey("permissions.id"), nullable=True, index=True)
    form_id          = Column(UUID(as_uuid=True), ForeignKey("forms.id"), nullable=True, index=True)
    actor_user_id    = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=True)
    # Free-form context for events with no human actor (a migration batch id, a template name, an override activation id)
    context          = Column(JSON, nullable=True)
