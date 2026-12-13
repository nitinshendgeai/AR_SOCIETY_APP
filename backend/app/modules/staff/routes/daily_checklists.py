from datetime import date
from typing import List, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.dependencies import get_current_user, require_manager_above
from app.core.tenant_scope import assert_society_access
from app.db.session import get_db
from app.models.user import User
from app.modules.staff.services.daily_checklists import DailyChecklistService
from app.modules.staff.services.staff_service import StaffService

router = APIRouter(prefix="/staff/daily-checklists", tags=["Daily checklists"])


class RolesIn(BaseModel):
    role_ids: List[UUID] = Field(default_factory=list, max_length=60)


class AssigneesIn(BaseModel):
    role_ids: List[UUID] = Field(default_factory=list, max_length=60)
    user_ids: List[UUID] = Field(default_factory=list, max_length=200)


class TickIn(BaseModel):
    done: bool = True


@router.get("/mine")
def mine(for_date: Optional[date] = Query(None), db: Session = Depends(get_db),
         user: User = Depends(get_current_user)):
    """The daily checklists of the signed-in person's roles, with the ticks of a day (default today; any other day is
    read-only). Open to every role."""
    return DailyChecklistService(db).mine(user, for_date)


@router.post("/items/{item_id}/tick")
def tick(item_id: UUID, data: TickIn, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return DailyChecklistService(db).tick(item_id, data.done, user)


@router.get("/roles/{society_id}", dependencies=[Depends(require_manager_above)])
def assignable_roles(society_id: UUID, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    assert_society_access(user, society_id)
    return DailyChecklistService(db).assignable_roles(society_id)


@router.get("/templates/{template_id}/roles", dependencies=[Depends(require_manager_above)])
def template_roles(template_id: UUID, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    t = StaffService(db).get_checklist_template(template_id, user)
    return DailyChecklistService(db).roles_of(t)


@router.put("/templates/{template_id}/roles", dependencies=[Depends(require_manager_above)])
def set_template_roles(template_id: UUID, data: RolesIn, db: Session = Depends(get_db),
                       user: User = Depends(get_current_user)):
    t = StaffService(db).get_checklist_template(template_id, user)
    return DailyChecklistService(db).set_roles(t, data.role_ids)


@router.get("/templates/{template_id}/report", dependencies=[Depends(require_manager_above)])
def report(template_id: UUID, for_date: Optional[date] = Query(None), db: Session = Depends(get_db),
           user: User = Depends(get_current_user)):
    """Who has ticked which lines of the checklist on a day (default today)."""
    t = StaffService(db).get_checklist_template(template_id, user)
    return DailyChecklistService(db).report(t, for_date)


@router.get("/people/{society_id}", dependencies=[Depends(require_manager_above)])
def people(society_id: UUID, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """The society's people, to give a checklist to by name."""
    assert_society_access(user, society_id)
    return DailyChecklistService(db).people(society_id)


@router.get("/templates/{template_id}/assignees", dependencies=[Depends(require_manager_above)])
def assignees(template_id: UUID, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    t = StaffService(db).get_checklist_template(template_id, user)
    return DailyChecklistService(db).assignees(t)


@router.put("/templates/{template_id}/assignees", dependencies=[Depends(require_manager_above)])
def set_assignees(template_id: UUID, data: AssigneesIn, db: Session = Depends(get_db),
                  user: User = Depends(get_current_user)):
    """Who the checklist is for: roles and/or named people. Works for any kind of checklist."""
    t = StaffService(db).get_checklist_template(template_id, user)
    return DailyChecklistService(db).set_assignees(t, data.role_ids, data.user_ids)
