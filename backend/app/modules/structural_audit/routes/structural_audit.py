from typing import List
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from app.core.dependencies import get_current_user, require_admin_committee
from app.db.session import get_db
from app.models.user import User
from app.modules.structural_audit.schemas.structural_audit import (
    ActionIn, ActionUpdate, AuditIn, AuditOut, AuditRow, Summary,
)
from app.modules.structural_audit.services.structural_audit_service import StructuralAuditService

router = APIRouter(prefix="/structural-audits", tags=["Structural audit"])
_deps = [Depends(require_admin_committee)]


@router.post("", response_model=AuditOut, status_code=201, dependencies=_deps)
def create_audit(data: AuditIn, request: Request, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Plan an audit, or record one already done with its category."""
    return StructuralAuditService(db).create(data, user, request)


@router.get("/society/{society_id}", response_model=List[AuditRow], dependencies=_deps)
def list_audits(society_id: UUID, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return StructuralAuditService(db).list(society_id, user)


@router.get("/summary/{society_id}", response_model=Summary, dependencies=_deps)
def summary(society_id: UUID, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return StructuralAuditService(db).summary(society_id, user)


@router.patch("/actions/{action_id}", response_model=AuditOut, dependencies=_deps)
def update_action(action_id: UUID, data: ActionUpdate, request: Request, db: Session = Depends(get_db),
                  user: User = Depends(get_current_user)):
    return StructuralAuditService(db).update_action(action_id, data, user, request)


@router.get("/{audit_id}", response_model=AuditOut, dependencies=_deps)
def get_audit(audit_id: UUID, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return StructuralAuditService(db).get(audit_id, user)


@router.put("/{audit_id}", response_model=AuditOut, dependencies=_deps)
def update_audit(audit_id: UUID, data: AuditIn, request: Request, db: Session = Depends(get_db),
                 user: User = Depends(get_current_user)):
    return StructuralAuditService(db).update(audit_id, data, user, request)


@router.post("/{audit_id}/actions", response_model=AuditOut, status_code=201, dependencies=_deps)
def add_action(audit_id: UUID, data: ActionIn, request: Request, db: Session = Depends(get_db),
               user: User = Depends(get_current_user)):
    return StructuralAuditService(db).add_action(audit_id, data, user, request)
