from typing import List, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.orm import Session

from app.core.dependencies import get_current_user, require_admin_committee
from app.db.session import get_db
from app.models.user import User
from app.modules.transfers.schemas.transfers import (
    ApplicationCreate, ApplicationOut, ApplicationRow, ApplicationUpdate, Approve, CalculateIn, ChecklistSet, Complete,
    FeeBreakdown, FeesPaid, NocIssue, Reason, SettingsIn, SettingsOut,
)
from app.modules.transfers.services.transfer_service import TransferService

router = APIRouter(prefix="/transfers", tags=["Transfers"])

# Transfers, NOCs and fees are the committee's decision.
committee_or_admin = require_admin_committee
_deps = [Depends(committee_or_admin)]


@router.get("/settings/{society_id}", response_model=SettingsOut, dependencies=_deps)
def get_settings(society_id: UUID, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return TransferService(db).get_settings(society_id, user)


@router.put("/settings", response_model=SettingsOut, dependencies=_deps)
def put_settings(data: SettingsIn, request: Request, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return TransferService(db).put_settings(data, user, request)


@router.post("/calculate", response_model=FeeBreakdown, dependencies=_deps)
def calculate_fees(data: CalculateIn, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """The fees a transfer of this kind would carry, from the society's own rates."""
    return TransferService(db).calculate(data, user)


@router.post("", response_model=ApplicationOut, status_code=201, dependencies=_deps)
def create_application(data: ApplicationCreate, request: Request, db: Session = Depends(get_db),
                       user: User = Depends(get_current_user)):
    return TransferService(db).create(data, user, request)


@router.get("/society/{society_id}", response_model=List[ApplicationRow], dependencies=_deps)
def list_applications(society_id: UUID, status: Optional[str] = Query(None, pattern="^(applied|approved|completed|rejected|withdrawn)$"),
                      q: Optional[str] = None, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return TransferService(db).list(society_id, user, status, q)


@router.get("/{app_id}", response_model=ApplicationOut, dependencies=_deps)
def get_application(app_id: UUID, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return TransferService(db).get(app_id, user)


@router.patch("/{app_id}", response_model=ApplicationOut, dependencies=_deps)
def update_application(app_id: UUID, data: ApplicationUpdate, request: Request, db: Session = Depends(get_db),
                       user: User = Depends(get_current_user)):
    return TransferService(db).update(app_id, data, user, request)


@router.post("/{app_id}/checklist/{item_id}", response_model=ApplicationOut, dependencies=_deps)
def set_checklist_item(app_id: UUID, item_id: UUID, data: ChecklistSet, request: Request, db: Session = Depends(get_db),
                       user: User = Depends(get_current_user)):
    return TransferService(db).set_checklist(app_id, item_id, data, user, request)


@router.post("/{app_id}/fees-paid", response_model=ApplicationOut, dependencies=_deps)
def record_fees(app_id: UUID, data: FeesPaid, request: Request, db: Session = Depends(get_db),
                user: User = Depends(get_current_user)):
    return TransferService(db).record_fees(app_id, data, user, request)


@router.post("/{app_id}/approve", response_model=ApplicationOut, dependencies=_deps)
def approve_application(app_id: UUID, data: Approve, request: Request, db: Session = Depends(get_db),
                        user: User = Depends(get_current_user)):
    return TransferService(db).approve(app_id, data, user, request)


@router.post("/{app_id}/reject", response_model=ApplicationOut, dependencies=_deps)
def reject_application(app_id: UUID, data: Reason, request: Request, db: Session = Depends(get_db),
                       user: User = Depends(get_current_user)):
    return TransferService(db).reject(app_id, data.reason, user, request)


@router.post("/{app_id}/withdraw", response_model=ApplicationOut, dependencies=_deps)
def withdraw_application(app_id: UUID, data: Reason, request: Request, db: Session = Depends(get_db),
                         user: User = Depends(get_current_user)):
    return TransferService(db).withdraw(app_id, data.reason, user, request)


@router.post("/{app_id}/noc", response_model=ApplicationOut, dependencies=_deps)
def issue_noc(app_id: UUID, data: NocIssue, request: Request, db: Session = Depends(get_db),
              user: User = Depends(get_current_user)):
    """Issue the NOC (and optionally the no-dues certificate) for an approved transfer."""
    return TransferService(db).issue_noc(app_id, data, user, request)


@router.post("/{app_id}/complete", response_model=ApplicationOut, dependencies=_deps)
def complete_application(app_id: UUID, data: Complete, request: Request, db: Session = Depends(get_db),
                         user: User = Depends(get_current_user)):
    return TransferService(db).complete(app_id, data, user, request)
