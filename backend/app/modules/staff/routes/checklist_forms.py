from datetime import date
from typing import List, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.dependencies import _user_has_permission, get_current_user
from app.db.session import get_db
from app.models.user import User
from app.modules.staff.services.checklist_forms import ChecklistFormService

# The people a checklist is given to (or, if it was given to nobody, the staff of its trade) fill these in; the manager and committee see every form.


def forms_access(db: Session = Depends(get_db), user: User = Depends(get_current_user)) -> User:
    """Staff and above, and anyone a form was given to by role or by name (an accountant, a resident). Everyone else is
    kept out."""
    if _user_has_permission(user, "any_staff") or ChecklistFormService(db).has_forms_given_to(user):
        return user
    raise HTTPException(status_code=403, detail="Access requires permission: any_staff")


router = APIRouter(prefix="/staff/checklist-forms", tags=["Checklist forms"], dependencies=[Depends(forms_access)])


class ResultIn(BaseModel):
    item_id: UUID
    result: str = Field(pattern="^(ok|issue|na)$")
    note: Optional[str] = Field(default=None, max_length=500)


class SubmitIn(BaseModel):
    wing_id: Optional[UUID] = None
    floor_number: Optional[int] = Field(default=None, ge=-5, le=200)
    area_id: Optional[UUID] = None
    results: List[ResultIn] = Field(min_length=1, max_length=200)
    note: Optional[str] = Field(default=None, max_length=1000)


@router.get("/{society_id}")
def forms(society_id: UUID, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return ChecklistFormService(db).list_forms(society_id, user)


@router.get("/{society_id}/{template_id}/floors")
def floors(society_id: UUID, template_id: UUID, wing_id: UUID, db: Session = Depends(get_db),
           user: User = Depends(get_current_user)):
    return ChecklistFormService(db).floors(society_id, template_id, wing_id, user)


@router.get("/{society_id}/{template_id}/areas")
def areas(society_id: UUID, template_id: UUID, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return ChecklistFormService(db).areas(society_id, template_id, user)


@router.get("/{society_id}/{template_id}/sheet")
def sheet(society_id: UUID, template_id: UUID, wing_id: Optional[UUID] = None,
          floor_number: Optional[int] = Query(None, ge=-5, le=200), area_id: Optional[UUID] = None,
          db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return ChecklistFormService(db).sheet(society_id, template_id, wing_id, floor_number, area_id, user)


@router.post("/{society_id}/{template_id}/submit", status_code=201)
def submit(society_id: UUID, template_id: UUID, data: SubmitIn, db: Session = Depends(get_db),
           user: User = Depends(get_current_user)):
    return ChecklistFormService(db).submit(society_id, template_id, data.wing_id, data.floor_number, data.area_id,
                                           [r.model_dump() for r in data.results], data.note, user)


@router.get("/{society_id}/{template_id}/history")
def history(society_id: UUID, template_id: UUID, issues_only: bool = False, limit: int = Query(50, ge=1, le=200),
            for_date: Optional[date] = Query(None), db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return ChecklistFormService(db).history(society_id, template_id, user, issues_only, limit, for_date)
