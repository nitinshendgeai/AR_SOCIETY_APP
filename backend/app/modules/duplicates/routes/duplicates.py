from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.dependencies import get_current_user, require_admin, require_manager_above
from app.core.tenant_scope import assert_society_access
from app.db.session import get_db
from app.models.user import User
from app.modules.duplicates.models.duplicates import KIND_DUPLICATE, KIND_NOT_DUPLICATE
from app.modules.duplicates.services.duplicates_service import DuplicatesService

router = APIRouter(prefix="/duplicates", tags=["Duplicate check"])


class EntryRef(BaseModel):
    entity_type: str = Field(pattern="^(payment|voucher|vendor_invoice|vendor_payment)$")
    entity_id: UUID


class MarkIn(EntryRef):
    reason: Optional[str] = Field(default=None, max_length=1000)
    duplicate_of_id: Optional[UUID] = None


class ReverseIn(EntryRef):
    reason: str = Field(min_length=3, max_length=1000)


@router.get("/{society_id}/flags", dependencies=[Depends(require_manager_above)])
def flags(society_id: UUID, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Which entries to highlight in the registers and reports: {type: {id: confirmed|possible|marked}}. Anyone who
    can open those registers sees the highlight; only an administrator can act on it."""
    assert_society_access(user, society_id)
    return DuplicatesService(db).flags(society_id)


@router.get("/{society_id}", dependencies=[Depends(require_admin)])
def groups(society_id: UUID, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """The groups of likely duplicates for the Duplicate Check screen. Society Admin and Platform Admin only."""
    assert_society_access(user, society_id)
    return {"groups": DuplicatesService(db).groups(society_id)}


@router.post("/{society_id}/mark", dependencies=[Depends(require_admin)])
def mark(society_id: UUID, data: MarkIn, request: Request, db: Session = Depends(get_db),
         user: User = Depends(get_current_user)):
    """Mark an entry as a duplicate (optionally of which entry). Changes no money record."""
    assert_society_access(user, society_id)
    DuplicatesService(db).set_mark(society_id, KIND_DUPLICATE, data.entity_type, data.entity_id, data.reason,
                                   data.duplicate_of_id, user, request)
    return {"ok": True}


@router.post("/{society_id}/dismiss", dependencies=[Depends(require_admin)])
def dismiss(society_id: UUID, data: MarkIn, request: Request, db: Session = Depends(get_db),
            user: User = Depends(get_current_user)):
    """Say an entry is not a duplicate: it stops being flagged."""
    assert_society_access(user, society_id)
    DuplicatesService(db).set_mark(society_id, KIND_NOT_DUPLICATE, data.entity_type, data.entity_id, data.reason,
                                   None, user, request)
    return {"ok": True}


@router.post("/{society_id}/unmark", dependencies=[Depends(require_admin)])
def unmark(society_id: UUID, data: EntryRef, request: Request, db: Session = Depends(get_db),
           user: User = Depends(get_current_user)):
    """Take back a mark or a dismissal."""
    assert_society_access(user, society_id)
    DuplicatesService(db).clear_mark(society_id, data.entity_type, data.entity_id, user, request)
    return {"ok": True}


@router.post("/{society_id}/reverse", dependencies=[Depends(require_admin)])
def reverse(society_id: UUID, data: ReverseIn, request: Request, db: Session = Depends(get_db),
            user: User = Depends(get_current_user)):
    """Reverse a duplicate entry with a reason; the original stays on the books. Society Admin and Platform Admin only."""
    assert_society_access(user, society_id)
    return DuplicatesService(db).reverse(society_id, data.entity_type, data.entity_id, data.reason, user, request)
