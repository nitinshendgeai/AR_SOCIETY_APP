import enum
from sqlalchemy import Column, String, Enum, ForeignKey, UniqueConstraint, DateTime
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship
from app.db.base import Base, TimestampMixin


class PermissionTier(str, enum.Enum):
    """The three-tier classification from Revision 18 §3: platform_mandatory holds for every role everywhere and
    cannot be revoked by a society; platform_controlled is on by default but a society may turn it off for its own
    role copies; society_configurable is entirely up to the society. platform_mandatory implies platform_controlled
    implies society_configurable in scope (a mandatory permission is also, trivially, controlled and configurable)."""
    PLATFORM_MANDATORY   = "platform_mandatory"
    PLATFORM_CONTROLLED  = "platform_controlled"
    SOCIETY_CONFIGURABLE = "society_configurable"


class MandatoryApplicabilityRule(Base, TimestampMixin):
    """Which roles a platform_mandatory or platform_controlled permission actually applies to. A permission's tier
    says how strongly it is enforced where it applies; this table says where it applies (e.g. by role name, or 'every
    role'). Revision 18 §3.2."""
    __tablename__ = "mandatory_applicability_rules"
    __table_args__ = (UniqueConstraint("permission_id", "applies_to_role_name", name="uq_mandatory_rule_scope"),)

    permission_id        = Column(UUID(as_uuid=True), ForeignKey("permissions.id", ondelete="CASCADE"),
                                  nullable=False, index=True)
    # NULL means "every role"; set means "only the role(s) with this standard name, in every society that has it"
    applies_to_role_name = Column(String(100), nullable=True, index=True)

    permission = relationship("Permission")


class UserMandatoryException(Base, TimestampMixin):
    """A named, time-bounded, audited exception letting one user go without a mandatory permission their role would
    otherwise force on them (e.g. a Security Staff member who, for a documented reason, must not see resident phone
    numbers). Revision 18 §3.3 — exists so 'mandatory' does not mean 'no exceptions are ever possible', only that an
    exception is never silent or informal."""
    __tablename__ = "user_mandatory_exceptions"

    user_id       = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    permission_id = Column(UUID(as_uuid=True), ForeignKey("permissions.id", ondelete="CASCADE"),
                           nullable=False, index=True)
    reason        = Column(String(500), nullable=False)
    granted_by_user_id = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False)
    expires_at    = Column(DateTime, nullable=True)   # NULL = until explicitly revoked
    revoked_at    = Column(DateTime, nullable=True)

    permission = relationship("Permission")
