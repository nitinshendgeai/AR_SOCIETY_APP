import enum
from sqlalchemy import Column, Enum, ForeignKey, JSON
from sqlalchemy.dialects.postgresql import UUID
from app.db.base import Base, TimestampMixin


class GrantEventType(str, enum.Enum):
    """Why a role_permissions/role_forms row exists or stopped existing. A grant-type value (every value except
    ORDINARY_REVOKE) is what such a row's `originating_grant_event_id` points to, so 'why does this grant exist' is
    always answerable without guessing. ORDINARY_REVOKE has no row to be pointed at by — the row it undid is gone —
    and exists only as an audit record of the action. Revision 18 §8."""
    ORDINARY_GRANT       = "ordinary_grant"        # an Admin granted it through the Permission/Forms matrix
    ORDINARY_REVOKE      = "ordinary_revoke"        # an Admin revoked it through the Permission/Forms matrix. The
                                                     # row it revoked no longer exists, so unlike the other types this
                                                     # one is never pointed to by a role_permissions/role_forms
                                                     # row's originating_grant_event_id — it exists purely for the
                                                     # audit trail.
    TEMPLATE_COPY        = "template_copy"          # copied from a role template when a society's role was created
    MIGRATION_PRESERVED  = "migration_preserved"    # carried over by the R11 legacy->hybrid cutover migration
    EMERGENCY_OVERRIDE   = "emergency_override"     # granted by an emergency activation, pending restoration
    EMERGENCY_OVERRIDE_PURGED = "emergency_override_purged"  # the restoration-obligation sweep purged an
                                                     # emergency-only grant once its activation cleared — like
                                                     # ORDINARY_REVOKE, the row it undid is gone, so nothing points to
                                                     # this one; kept distinct from ORDINARY_REVOKE so the audit trail
                                                     # never implies a human admin acted here
    MANDATORY_ENFORCED   = "mandatory_enforced"      # added because a platform_mandatory rule requires it
    ROLE_DEFAULT         = "role_default"            # app.core.rbac_seed's after_insert listener granted it
                                                     # automatically because of the role's name (a canonical role
                                                     # name like "Manager" has always implicitly had these) — no
                                                     # admin, copy, migration or emergency action involved


class GrantEvent(Base, TimestampMixin):
    """Append-only provenance ledger: one row per reason a grant was ever made. Never updated or deleted once
    written. `role_permissions.originating_grant_event_id` and the forms equivalent are typed FKs into this table.
    D18 (where this ledger physically lives, and how its backups are decoupled from the rest of the database) was
    an explicitly open owner decision throughout Revision 18's design and the Increment 1-6 implementation; the
    owner closed it on 2026-12-30, choosing the conservative default this table was already built with: it stays
    in the application's primary database, with no separate backup-lifecycle decoupling. See Revision 18 §8."""
    __tablename__ = "grant_events"

    event_type       = Column(Enum(GrantEventType, name="grant_event_type", values_callable=lambda e: [x.value for x in e]),
                              nullable=False, index=True)
    role_id          = Column(UUID(as_uuid=True), ForeignKey("roles.id"), nullable=False, index=True)
    permission_id    = Column(UUID(as_uuid=True), ForeignKey("permissions.id"), nullable=True, index=True)
    form_id          = Column(UUID(as_uuid=True), ForeignKey("forms.id"), nullable=True, index=True)
    actor_user_id    = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=True)
    # Free-form context for events with no human actor (a migration batch id, a template name, an override activation id)
    context          = Column(JSON, nullable=True)
