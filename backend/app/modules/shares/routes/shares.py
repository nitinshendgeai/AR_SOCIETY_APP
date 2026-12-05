from typing import List, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.orm import Session

from app.core.dependencies import get_current_user, require_admin_committee
from app.db.session import get_db
from app.models.user import User
from app.modules.shares.schemas.shares import (
    CertificateCreate, CertificateEnd, CertificateOut, CertificateTransfer, LedgerOut,
    NomineeCreate, NomineeOut, NomineeRegisterOut, NomineeUpdate,
)
from app.modules.shares.services.share_service import ShareService

router = APIRouter(prefix="/shares", tags=["Share register"])

# The share register is the committee's statutory record.
committee_or_admin = require_admin_committee


@router.post("/certificates", response_model=CertificateOut, status_code=201, dependencies=[Depends(committee_or_admin)])
def issue_certificate(data: CertificateCreate, request: Request, db: Session = Depends(get_db),
                      user: User = Depends(get_current_user)):
    return ShareService(db).issue(data, user, request)


@router.get("/certificates/society/{society_id}", response_model=List[CertificateOut],
            dependencies=[Depends(committee_or_admin)])
def list_certificates(society_id: UUID, status: Optional[str] = Query(None, pattern="^(issued|cancelled|transferred)$"),
                      flat_id: Optional[UUID] = None, q: Optional[str] = None, db: Session = Depends(get_db),
                      user: User = Depends(get_current_user)):
    return ShareService(db).list(society_id, user, status, flat_id, q)


@router.get("/certificates/{cert_id}", response_model=CertificateOut, dependencies=[Depends(committee_or_admin)])
def get_certificate(cert_id: UUID, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return ShareService(db).get(cert_id, user)


@router.post("/certificates/{cert_id}/cancel", response_model=CertificateOut, dependencies=[Depends(committee_or_admin)])
def cancel_certificate(cert_id: UUID, data: CertificateEnd, request: Request, db: Session = Depends(get_db),
                       user: User = Depends(get_current_user)):
    return ShareService(db).cancel(cert_id, data, user, request)


@router.post("/certificates/{cert_id}/transfer", response_model=CertificateOut, status_code=201,
             dependencies=[Depends(committee_or_admin)])
def transfer_certificate(cert_id: UUID, data: CertificateTransfer, request: Request, db: Session = Depends(get_db),
                         user: User = Depends(get_current_user)):
    """Close this certificate as transferred and issue the new holder's one in its place."""
    return ShareService(db).transfer(cert_id, data, user, request)


@router.get("/ledger/society/{society_id}", response_model=LedgerOut, dependencies=[Depends(committee_or_admin)])
def share_ledger(society_id: UUID, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return ShareService(db).ledger(society_id, user)


@router.post("/nominees", response_model=NomineeOut, status_code=201, dependencies=[Depends(committee_or_admin)])
def add_nominee(data: NomineeCreate, request: Request, db: Session = Depends(get_db),
                user: User = Depends(get_current_user)):
    return ShareService(db).add_nominee(data, user, request)


@router.get("/nominees/society/{society_id}", response_model=NomineeRegisterOut,
            dependencies=[Depends(committee_or_admin)])
def nominee_register(society_id: UUID, flat_id: Optional[UUID] = None, db: Session = Depends(get_db),
                     user: User = Depends(get_current_user)):
    return ShareService(db).nominee_register(society_id, user, flat_id)


@router.patch("/nominees/{nominee_id}", response_model=NomineeOut, dependencies=[Depends(committee_or_admin)])
def update_nominee(nominee_id: UUID, data: NomineeUpdate, request: Request, db: Session = Depends(get_db),
                   user: User = Depends(get_current_user)):
    return ShareService(db).update_nominee(nominee_id, data, user, request)


@router.delete("/nominees/{nominee_id}", status_code=204, dependencies=[Depends(committee_or_admin)])
def remove_nominee(nominee_id: UUID, request: Request, db: Session = Depends(get_db),
                   user: User = Depends(get_current_user)):
    ShareService(db).remove_nominee(nominee_id, user, request)
