from sqlalchemy import Column, String, Text, ForeignKey, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship
from app.db.base import Base, TimestampMixin


class RoleTemplate(Base, TimestampMixin):
    """A platform-owned blueprint for one of the standard roles (e.g. 'Manager'). A society's own copy of that role
    (`Role.society_id` set, `Role.source_template_id` pointing here) starts from this template's grants and is then
    independent: changing the template does not reach into a society's copy, and a society editing its copy never
    reaches another society. See R11 remediation (Revision 18)."""
    __tablename__ = "role_templates"

    name        = Column(String(100), nullable=False, unique=True, index=True)
    description = Column(Text, nullable=True)

    permission_slots = relationship("RoleTemplatePermission", back_populates="role_template",
                                     cascade="all, delete-orphan")
    form_grants       = relationship("RoleTemplateForm", back_populates="role_template", cascade="all, delete-orphan")

    def __repr__(self):
        return f"<RoleTemplate id={self.id} name={self.name!r}>"


class RoleTemplatePermission(Base, TimestampMixin):
    """A permission a role template grants. Copied into a society's role copy at creation; never auto-resynced."""
    __tablename__ = "role_template_permissions"
    __table_args__ = (UniqueConstraint("role_template_id", "permission_id", name="uq_role_template_permission"),)

    role_template_id = Column(UUID(as_uuid=True), ForeignKey("role_templates.id", ondelete="CASCADE"),
                              nullable=False, index=True)
    permission_id     = Column(UUID(as_uuid=True), ForeignKey("permissions.id", ondelete="CASCADE"),
                              nullable=False, index=True)

    role_template = relationship("RoleTemplate", back_populates="permission_slots")
    permission    = relationship("Permission")


class RoleTemplateForm(Base, TimestampMixin):
    """A form (screen) a role template grants visibility into. Copied into a society's role copy at creation."""
    __tablename__ = "role_template_forms"
    __table_args__ = (UniqueConstraint("role_template_id", "form_id", name="uq_role_template_form"),)

    role_template_id = Column(UUID(as_uuid=True), ForeignKey("role_templates.id", ondelete="CASCADE"),
                              nullable=False, index=True)
    form_id           = Column(UUID(as_uuid=True), ForeignKey("forms.id", ondelete="CASCADE"),
                              nullable=False, index=True)

    role_template = relationship("RoleTemplate", back_populates="form_grants")
    form          = relationship("Form")
