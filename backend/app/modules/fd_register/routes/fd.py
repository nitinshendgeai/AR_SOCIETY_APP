from datetime import date
from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response
from sqlalchemy.orm import Session

from app.core.dependencies import get_current_user, require_admin_committee_or_accounts_entry
from app.db.session import get_db
from app.models.user import User
from app.modules.fd_register.schemas.fd import (
    CancelIn, CloseIn, FdIn, FdOut, FyOut, InterestIn, LadderOut, RegisterOut, RenewIn,
)
from app.modules.fd_register.services.fd_service import FdService

router = APIRouter(prefix="/fixed-deposits", tags=["Fixed deposit register"])
# The committee, and the accounts-entry person: these two registers are plain records and post nothing to the books
_deps = [Depends(require_admin_committee_or_accounts_entry)]


@router.post("", response_model=FdOut, status_code=201, dependencies=_deps)
def create_fd(data: FdIn, request: Request, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return FdService(db).create(data, user, request)


@router.get("/society/{society_id}", response_model=RegisterOut, dependencies=_deps)
def register(society_id: UUID, status: Optional[str] = Query("open", pattern="^(open|active|matured|renewed|closed)?$"),
             bank: Optional[str] = None, as_of: Optional[date] = None, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """`status` open: the deposits still held. Empty: every deposit, including those closed."""
    return FdService(db).register(society_id, user, status or None, bank, as_of)


@router.get("/society/{society_id}/pdf", dependencies=_deps)
def register_pdf(society_id: UUID, status: Optional[str] = Query("open", pattern="^(open|active|matured|renewed|closed)?$"),
                 as_of: Optional[date] = None, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    pdf = FdService(db).pdf(society_id, user, status or None, as_of)
    return Response(content=pdf, media_type="application/pdf", headers={"Content-Disposition": "inline; filename=fd-register.pdf"})


@router.get("/society/{society_id}/maturities", response_model=LadderOut, dependencies=_deps)
def maturities(society_id: UUID, as_of: Optional[date] = None, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return FdService(db).ladder(society_id, user, as_of)


@router.get("/society/{society_id}/interest", response_model=FyOut, dependencies=_deps)
def interest_statement(society_id: UUID, fy: Optional[str] = None, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return FdService(db).fy_statement(society_id, user, fy)


@router.get("/{fd_id}", response_model=FdOut, dependencies=_deps)
def get_fd(fd_id: UUID, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return FdService(db).get(fd_id, user)


@router.put("/{fd_id}", response_model=FdOut, dependencies=_deps)
def update_fd(fd_id: UUID, data: FdIn, request: Request, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return FdService(db).update(fd_id, data, user, request)


@router.post("/{fd_id}/interest", response_model=FdOut, dependencies=_deps)
def add_interest(fd_id: UUID, data: InterestIn, request: Request, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return FdService(db).add_interest(fd_id, data, user, request)


@router.delete("/{fd_id}/interest/{interest_id}", response_model=FdOut, dependencies=_deps)
def remove_interest(fd_id: UUID, interest_id: UUID, request: Request, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return FdService(db).remove_interest(fd_id, interest_id, user, request)


@router.post("/{fd_id}/close", response_model=FdOut, dependencies=_deps)
def close_fd(fd_id: UUID, data: CloseIn, request: Request, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return FdService(db).close(fd_id, data, user, request)


@router.post("/{fd_id}/renew", response_model=FdOut, dependencies=_deps)
def renew_fd(fd_id: UUID, data: RenewIn, request: Request, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Close this deposit into a new one; the response is the new deposit."""
    return FdService(db).renew(fd_id, data, user, request)


@router.post("/{fd_id}/cancel", response_model=FdOut, dependencies=_deps)
def cancel_fd(fd_id: UUID, data: CancelIn, request: Request, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return FdService(db).cancel(fd_id, data.reason, user, request)
