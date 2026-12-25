"""A society's own maintenance categories.

The built-in categories are the ChargeType values; these are extra names beside them. Each behaves like one built-in
type and cannot change that once made, so nothing already billed or posted is ever reclassified by editing a category.
"""
from typing import List, Optional
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.tenant_scope import assert_society_access
from app.models.audit_log import AuditAction
from app.models.user import User
from app.modules.billing.models.billing import ChargeType, MaintenanceCategory

#: Penalty is applied by the system (interest, fines) and is not offered for elements.
BEHAVES_LIKE = tuple(t for t in ChargeType if t != ChargeType.PENALTY)


def list_categories(db: Session, society_id: UUID, include_inactive: bool = False) -> List[MaintenanceCategory]:
    q = db.query(MaintenanceCategory).filter(MaintenanceCategory.society_id == society_id)
    if not include_inactive:
        q = q.filter(MaintenanceCategory.is_active == True)                                  # noqa: E712
    return q.order_by(func.lower(MaintenanceCategory.name)).all()


def _clean_name(db: Session, society_id: UUID, name: str, own_id: Optional[UUID] = None) -> str:
    name = " ".join((name or "").split())
    if not name:
        raise HTTPException(422, "Give the category a name")
    taken = {t.value.replace("_", " ") for t in ChargeType}
    taken |= {c.name.lower() for c in list_categories(db, society_id, include_inactive=True) if c.id != own_id}
    if name.lower() in taken:
        raise HTTPException(409, f"There is already a category called '{name}'")
    return name


def create_category(db: Session, society_id: UUID, name: str, behaves_like: ChargeType, user: User):
    from app.modules.billing.services.billing_service import BillingService
    assert_society_access(user, society_id)
    if behaves_like not in BEHAVES_LIKE:
        raise HTTPException(422, "Choose what the category behaves like")
    row = MaintenanceCategory(society_id=society_id, name=_clean_name(db, society_id, name),
                              behaves_like=behaves_like.value)
    db.add(row)
    db.flush()
    BillingService(db)._audit(AuditAction.CREATE, row, "MaintenanceCategory", user,
                              new_values={"name": row.name, "behaves_like": row.behaves_like})
    db.commit()
    db.refresh(row)
    return row


def update_category(db: Session, category_id: UUID, changes: dict, user: User):
    from app.modules.billing.services.billing_service import BillingService
    row = db.get(MaintenanceCategory, category_id)
    if row is None:
        raise HTTPException(404, "Category not found")
    assert_society_access(user, row.society_id)
    if changes.get("name") is not None:
        row.name = _clean_name(db, row.society_id, changes["name"], own_id=row.id)
    if changes.get("is_active") is not None:
        row.is_active = changes["is_active"]
    BillingService(db)._audit(AuditAction.UPDATE, row, "MaintenanceCategory", user,
                              new_values={k: str(v) for k, v in changes.items()})
    db.commit()
    db.refresh(row)
    return row


def apply_category(db: Session, society_id: UUID, values: dict, current=None, field: str = "category") -> None:
    """Keep the built-in type (`field`: an element's `category`, a charge head's `charge_type`) and `category_id`
    agreeing before the row is saved (changes `values` in place)."""
    category_id = values.get("category_id")
    if category_id is not None:
        row = db.get(MaintenanceCategory, category_id)
        if row is None or row.society_id != society_id:
            raise HTTPException(422, "That category is not one of this society's")
        if not row.is_active and (current is None or current.category_id != row.id):
            raise HTTPException(422, f"The category '{row.name}' is switched off")
        values[field] = ChargeType(row.behaves_like)
    elif "category_id" not in values and values.get(field) is not None and current is not None:
        # A built-in category chosen by a caller that knows nothing of custom ones replaces the custom one.
        if current.category_id is not None and values[field] != getattr(current, field):
            values["category_id"] = None
