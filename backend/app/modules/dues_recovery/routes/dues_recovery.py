from typing import List, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response
from sqlalchemy.orm import Session

from app.core.dependencies import get_current_user, require_admin_committee
from app.db.session import get_db
from app.models.user import User
from app.modules.dues_recovery.schemas.dues_recovery import (
    NoticeIn, NoticeOut, OverviewOut, PlanIn, PlanOut, PlanPreview, ReasonIn,
)
from app.modules.dues_recovery.services.notice_service import NoticeService
from app.modules.dues_recovery.services.overview import overview
from app.modules.dues_recovery.services.plan_service import PlanService

router = APIRouter(prefix="/dues-recovery", tags=["Dues recovery"])
_deps = [Depends(require_admin_committee)]


@router.get("/society/{society_id}/overview", response_model=OverviewOut, dependencies=_deps)
def get_overview(society_id: UUID, min_months: int = Query(3, ge=1, le=24), db: Session = Depends(get_db),
                 user: User = Depends(get_current_user)):
    return overview(db, society_id, user, min_months)


@router.post("/notices", response_model=NoticeOut, status_code=201, dependencies=_deps)
def issue_notice(data: NoticeIn, request: Request, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return NoticeService(db).issue(data, user, request)


@router.get("/notices/society/{society_id}", response_model=List[NoticeOut], dependencies=_deps)
def list_notices(society_id: UUID, flat_id: Optional[UUID] = None, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return NoticeService(db).list(society_id, user, flat_id)


@router.get("/notices/{notice_id}/pdf", dependencies=_deps)
def notice_pdf(notice_id: UUID, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    pdf, name = NoticeService(db).pdf(notice_id, user)
    return Response(content=pdf, media_type="application/pdf", headers={"Content-Disposition": f"inline; filename={name}.pdf"})


@router.post("/notices/{notice_id}/withdraw", response_model=NoticeOut, dependencies=_deps)
def withdraw_notice(notice_id: UUID, data: ReasonIn, request: Request, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return NoticeService(db).withdraw(notice_id, data.reason, user, request)


@router.post("/plans/preview", response_model=PlanPreview, dependencies=_deps)
def preview_plan(data: PlanIn, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return PlanService(db).preview(data, user)


@router.post("/plans", response_model=PlanOut, status_code=201, dependencies=_deps)
def create_plan(data: PlanIn, request: Request, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return PlanService(db).create(data, user, request)


@router.get("/plans/society/{society_id}", response_model=List[PlanOut], dependencies=_deps)
def list_plans(society_id: UUID, status: Optional[str] = None, flat_id: Optional[UUID] = None, db: Session = Depends(get_db),
               user: User = Depends(get_current_user)):
    return PlanService(db).list(society_id, user, status, flat_id)


@router.get("/plans/{plan_id}", response_model=PlanOut, dependencies=_deps)
def get_plan(plan_id: UUID, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return PlanService(db).get(plan_id, user)


@router.post("/plans/{plan_id}/broken", response_model=PlanOut, dependencies=_deps)
def mark_broken(plan_id: UUID, data: ReasonIn, request: Request, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return PlanService(db).mark_broken(plan_id, data.reason, user, request)


@router.post("/plans/{plan_id}/cancel", response_model=PlanOut, dependencies=_deps)
def cancel_plan(plan_id: UUID, data: ReasonIn, request: Request, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return PlanService(db).cancel(plan_id, data.reason, user, request)
