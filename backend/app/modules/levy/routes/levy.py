from typing import List, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from app.core.dependencies import get_current_user, require_admin_committee
from app.db.session import get_db
from app.models.user import User
from app.modules.levy.schemas.levy import ApproveIn, CancelIn, ExemptIn, PlanIn, PlanOut, PlanRow, PostIn, PostOut, TrackOut
from app.modules.levy.services.levy_service import LevyService

router = APIRouter(prefix="/levy-plans", tags=["Special levy"])
_deps = [Depends(require_admin_committee)]


@router.post("/preview", response_model=PlanOut, dependencies=_deps)
def preview(data: PlanIn, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Work out the levy for figures that are not saved yet."""
    return LevyService(db).preview(data, user)


@router.post("", response_model=PlanOut, status_code=201, dependencies=_deps)
def create_plan(data: PlanIn, request: Request, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return LevyService(db).create(data, user, request)


@router.get("/society/{society_id}", response_model=List[PlanRow], dependencies=_deps)
def list_plans(society_id: UUID, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return LevyService(db).list(society_id, user)


@router.get("/{plan_id}", response_model=PlanOut, dependencies=_deps)
def get_plan(plan_id: UUID, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return LevyService(db).get(plan_id, user)


@router.put("/{plan_id}", response_model=PlanOut, dependencies=_deps)
def update_plan(plan_id: UUID, data: PlanIn, request: Request, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return LevyService(db).update(plan_id, data, user, request)


@router.post("/{plan_id}/exemptions", response_model=PlanOut, dependencies=_deps)
def exempt_flat(plan_id: UUID, data: ExemptIn, request: Request, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return LevyService(db).exempt(plan_id, data, user, request)


@router.delete("/{plan_id}/exemptions/{flat_id}", response_model=PlanOut, dependencies=_deps)
def remove_exemption(plan_id: UUID, flat_id: UUID, request: Request, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return LevyService(db).unexempt(plan_id, flat_id, user, request)


@router.post("/{plan_id}/approve", response_model=PlanOut, dependencies=_deps)
def approve_plan(plan_id: UUID, data: ApproveIn, request: Request, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return LevyService(db).approve(plan_id, data, user, request)


@router.post("/{plan_id}/cancel", response_model=PlanOut, dependencies=_deps)
def cancel_plan(plan_id: UUID, data: CancelIn, request: Request, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return LevyService(db).cancel(plan_id, data, user, request)


@router.post("/{plan_id}/post", response_model=PostOut, dependencies=_deps)
def post_to_bills(plan_id: UUID, request: Request, data: Optional[PostIn] = None, db: Session = Depends(get_db),
                  user: User = Depends(get_current_user)):
    """Raise the instalments as charges on each flat's maintenance bills. Safe to repeat."""
    return LevyService(db).post(plan_id, user, request, data.credit_ledger_id if data else None)


@router.get("/{plan_id}/tracking", response_model=TrackOut, dependencies=_deps)
def tracking(plan_id: UUID, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return LevyService(db).track(plan_id, user)
