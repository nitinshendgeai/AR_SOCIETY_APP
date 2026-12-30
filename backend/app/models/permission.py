from sqlalchemy import Column, String, Text, ForeignKey, UniqueConstraint, Enum
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship
from app.db.base import Base, TimestampMixin
from app.models.rbac.classification import PermissionTier


class Permission(Base, TimestampMixin):
    """
    A named access tier (e.g. "admin_committee", "any_staff") that mirrors
    one of the guard functions in app.core.dependencies. Roles are granted
    permissions via RolePermission; a guard passes if the current user holds
    any role carrying that permission's code.

    `tier` is the R11 remediation's three-tier classification (Revision 18 §3): society_configurable by default,
    matching every permission's behavior before this column existed. Raising a permission to platform_controlled or
    platform_mandatory, and scoping it with MandatoryApplicabilityRule, is a separate, deliberate action — adding
    this column changes no access-control behavior by itself.
    """
    __tablename__ = "permissions"

    code        = Column(String(50), nullable=False, unique=True, index=True)
    name        = Column(String(150), nullable=False)
    description = Column(Text, nullable=True)
    tier        = Column(Enum(PermissionTier, name="permission_tier", values_callable=lambda e: [x.value for x in e]),
                         nullable=False, default=PermissionTier.SOCIETY_CONFIGURABLE,
                         server_default=PermissionTier.SOCIETY_CONFIGURABLE.value)

    role_permissions = relationship(
        "RolePermission", back_populates="permission", cascade="all, delete-orphan"
    )

    def __repr__(self):
        return f"<Permission id={self.id} code={self.code!r}>"


class RolePermission(Base, TimestampMixin):
    """Join table granting a Permission to a Role (many-to-many).

    `originating_grant_event_id` is NOT NULL: every row has an event to point to, back to the rows that predate the
    provenance ledger (Revision 18 §8) — those were given a MIGRATION_PRESERVED event by the Increment 5 backfill
    migration (d1f6a8b3e725), which also tightened this column from its original nullable state.
    """
    __tablename__ = "role_permissions"
    __table_args__ = (
        UniqueConstraint("role_id", "permission_id", name="uq_role_permission"),
    )

    role_id       = Column(UUID(as_uuid=True), ForeignKey("roles.id", ondelete="CASCADE"), nullable=False, index=True)
    permission_id = Column(UUID(as_uuid=True), ForeignKey("permissions.id", ondelete="CASCADE"), nullable=False, index=True)
    originating_grant_event_id = Column(UUID(as_uuid=True), ForeignKey("grant_events.id"), nullable=False, index=True)

    role       = relationship("Role", back_populates="role_permissions")
    permission = relationship("Permission", back_populates="role_permissions")

    def __repr__(self):
        return f"<RolePermission role={self.role_id} permission={self.permission_id}>"
