from typing import List
from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy.orm import Session

from app.core.dependencies import get_current_user, require_admin_committee
from app.db.session import get_db
from app.models.user import User
from app.modules.agm.schemas.agm import (
    AckIn, AttendanceIn, DispatchIn, NoticeDraft, NoticeDraftIn, NoticeOut, ProxyIn, ProxyOut, QuorumOut, RulesIn, RulesOut,
)
from app.modules.agm.services.agm_service import AgmService

router = APIRouter(prefix="/agm", tags=["AGM"])
_deps = [Depends(require_admin_committee)]


@router.get("/rules/{society_id}", response_model=RulesOut, dependencies=_deps)
def get_rules(society_id: UUID, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return AgmService(db).rules(society_id, user)


@router.put("/rules", response_model=RulesOut, dependencies=_deps)
def put_rules(data: RulesIn, request: Request, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return AgmService(db).put_rules(data, user, request)


@router.post("/meetings/{meeting_id}/notice/draft", response_model=NoticeDraft, dependencies=_deps)
def draft_notice(meeting_id: UUID, data: NoticeDraftIn, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """The notice for a meeting, worded from its date, venue and agenda, with a check of the notice period. Saves nothing."""
    return AgmService(db).draft_notice(meeting_id, data, user)


@router.post("/meetings/{meeting_id}/notice", response_model=NoticeOut, status_code=201, dependencies=_deps)
def issue_notice(meeting_id: UUID, data: NoticeDraftIn, request: Request, db: Session = Depends(get_db),
                 user: User = Depends(get_current_user)):
    return AgmService(db).issue_notice(meeting_id, data, user, request)


@router.get("/meetings/{meeting_id}/notices", response_model=List[NoticeOut], dependencies=_deps)
def list_notices(meeting_id: UUID, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return AgmService(db).list_notices(meeting_id, user)


@router.get("/notices/{notice_id}", response_model=NoticeOut, dependencies=_deps)
def get_notice(notice_id: UUID, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return AgmService(db).get_notice(notice_id, user)


@router.get("/notices/{notice_id}/pdf", dependencies=_deps)
def notice_pdf(notice_id: UUID, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """The notice as issued, on the society's letterhead, ready to print and serve."""
    pdf, name = AgmService(db).notice_pdf(notice_id, user)
    return Response(content=pdf, media_type="application/pdf",
                    headers={"Content-Disposition": f"inline; filename={name}.pdf"})


@router.post("/notices/{notice_id}/dispatch", response_model=NoticeOut, dependencies=_deps)
def dispatch_notice(notice_id: UUID, data: DispatchIn, request: Request, db: Session = Depends(get_db),
                    user: User = Depends(get_current_user)):
    """Record the notice as served on some flats, or on every flat not yet served."""
    return AgmService(db).dispatch(notice_id, data, user, request)


@router.post("/notices/{notice_id}/flats/{flat_id}/acknowledge", response_model=NoticeOut, dependencies=_deps)
def acknowledge_notice(notice_id: UUID, flat_id: UUID, data: AckIn, request: Request, db: Session = Depends(get_db),
                       user: User = Depends(get_current_user)):
    return AgmService(db).acknowledge(notice_id, flat_id, data, user, request)


@router.post("/meetings/{meeting_id}/proxies", response_model=ProxyOut, status_code=201, dependencies=_deps)
def add_proxy(meeting_id: UUID, data: ProxyIn, request: Request, db: Session = Depends(get_db),
              user: User = Depends(get_current_user)):
    return AgmService(db).add_proxy(meeting_id, data, user, request)


@router.get("/meetings/{meeting_id}/proxies", response_model=List[ProxyOut], dependencies=_deps)
def list_proxies(meeting_id: UUID, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return AgmService(db).list_proxies(meeting_id, user)


@router.post("/proxies/{proxy_id}/revoke", response_model=ProxyOut, dependencies=_deps)
def revoke_proxy(proxy_id: UUID, request: Request, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return AgmService(db).revoke_proxy(proxy_id, user, request)


@router.put("/meetings/{meeting_id}/attendance", response_model=QuorumOut, dependencies=_deps)
def set_attendance(meeting_id: UUID, data: AttendanceIn, request: Request, db: Session = Depends(get_db),
                   user: User = Depends(get_current_user)):
    """Replace the flats counted present (in person or by proxy); answers with the quorum."""
    return AgmService(db).set_attendance(meeting_id, data, user, request)


@router.get("/meetings/{meeting_id}/quorum", response_model=QuorumOut, dependencies=_deps)
def get_quorum(meeting_id: UUID, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return AgmService(db).quorum(meeting_id, user)
