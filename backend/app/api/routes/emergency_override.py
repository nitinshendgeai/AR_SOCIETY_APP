"""Emergency override activation/clearance API (R11 remediation, Revision 18 §9, Increment 6).

An emergency override grants a permission to a role outside the normal Permission Matrix, for an urgent documented
reason, without waiting for the matrix edit's usual flow. It is platform-admin-only: unlike an ordinary grant,
which a society admin may make on their own custom role, this bypasses the matrix entirely and creates a durable
restoration obligation that a separate worker process (app/modules/rbac/worker.py) must eventually resolve — a much
heavier mechanism than an ordinary grant warrants, and one that should only be reached for in a genuine emergency.

Activating does not by itself end the emergency: clearing it (marking the activation CLEARED) is what tells the
restoration-obligation sweep the grant may now be purged, if nothing else still depends on it. Clearing only takes
effect on the next sweep — this endpoint does not purge synchronously, for the same reason the sweep itself makes
the purge decision inside one locked SECURITY DEFINER transaction rather than here: Revision 18 §9.B's CONC-07 race.

This is application-layer only, same as the Increment 3 grant/revoke endpoints: it writes through the ORM, is
testable against SQLite, and is the live code path. The matching SECURITY DEFINER procedures added alongside it
(alembic/versions/f2a4c6e8b0d1_rbac_emergency_activation_procedures.py) are DB-layer defense-in-depth, not yet
wired to this endpoint — the same deferred SQLite/Postgres coexistence decision noted in Increment 3's migration.
"""
from typing import List, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.dependencies import require_platform_admin
from app.db.session import get_db
from app.models.permission import Permission, RolePermission
from app.models.rbac.classification import PermissionTier
from app.models.rbac.emergency_override import (
    ClearanceState, EmergencyOverrideActivation, RestorationObligation, RestorationObligationActivation,
)
from app.models.rbac.grant_events import GrantEvent, GrantEventType
from app.models.role import Role
from app.models.user import User

router = APIRouter(prefix="/emergency-overrides", tags=["Emergency Override"])

# The restoration-obligation sweep (app/modules/rbac/restoration.py) only resolves milestones it itself records
# (purge_in_progress, purge_converged, purge_blocked); these three are the obligation's starting state and are this
# increment's responsibility to record, mirroring the names Revision 17 §4 gives the obligation's early lifecycle.
_MILESTONE_LEDGER_RECORDED = "ledger_recorded"
_MILESTONE_PRIMARY_DB_INGESTED = "primary_db_ingested"
_MILESTONE_GRANT_BLOCKING_EFFECTIVE = "grant_blocking_effective"


class ActivateEmergencyOverrideRequest(BaseModel):
    role_id:       UUID
    permission_id: UUID
    reason:        str


class EmergencyOverrideActivationView(BaseModel):
    id:                   str
    role_id:              str
    role_name:            str
    permission_id:        str
    permission_code:      str
    reason:               str
    activated_by_user_id: str
    clearance_state:      str
    created_at:           str
    cleared_at:            Optional[str] = None
    cleared_by_user_id:    Optional[str] = None
    # Whether this activation actually granted the permission (false if it was already granted some other way, in
    # which case there is nothing for the restoration-obligation sweep to purge later).
    granted_by_this_activation: bool

    model_config = {"from_attributes": True}


def _view(db: Session, activation: EmergencyOverrideActivation) -> EmergencyOverrideActivationView:
    role = db.query(Role).filter(Role.id == activation.role_id).one()
    permission = db.query(Permission).filter(Permission.id == activation.permission_id).one()
    has_obligation = (
        db.query(RestorationObligation).filter(RestorationObligation.activation_id == activation.id).first()
        is not None
    )
    return EmergencyOverrideActivationView(
        id=str(activation.id), role_id=str(activation.role_id), role_name=role.name,
        permission_id=str(activation.permission_id), permission_code=permission.code,
        reason=activation.reason, activated_by_user_id=str(activation.activated_by_user_id),
        clearance_state=activation.clearance_state.value,
        created_at=activation.created_at.isoformat(),
        cleared_at=activation.cleared_at.isoformat() if activation.cleared_at else None,
        cleared_by_user_id=str(activation.cleared_by_user_id) if activation.cleared_by_user_id else None,
        granted_by_this_activation=has_obligation,
    )


@router.get("/", response_model=List[EmergencyOverrideActivationView])
def list_emergency_overrides(
    active_only: bool = False,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_platform_admin),
):
    """Every emergency override activation, newest first — for the operator-facing visibility this mechanism's
    audit trail exists for. Platform-admin-only, same as activating or clearing one."""
    q = db.query(EmergencyOverrideActivation)
    if active_only:
        q = q.filter(EmergencyOverrideActivation.clearance_state == ClearanceState.ACTIVE)
    activations = q.order_by(EmergencyOverrideActivation.created_at.desc()).all()
    return [_view(db, a) for a in activations]


@router.post("/", response_model=EmergencyOverrideActivationView, status_code=201)
def activate_emergency_override(
    payload: ActivateEmergencyOverrideRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_platform_admin),
):
    reason = " ".join((payload.reason or "").split())
    if len(reason) < 10:
        raise HTTPException(status_code=422, detail="A documented reason of at least 10 characters is required")

    role = db.query(Role).filter(Role.id == payload.role_id).first()
    if role is None:
        raise HTTPException(status_code=404, detail="Role not found")

    permission = db.query(Permission).filter(Permission.id == payload.permission_id).first()
    if permission is None:
        raise HTTPException(status_code=404, detail="Permission not found")
    if permission.tier == PermissionTier.PLATFORM_MANDATORY:
        raise HTTPException(status_code=409, detail="A platform_mandatory permission is already granted to every "
                                                     "role; an emergency override would grant nothing")

    activation = EmergencyOverrideActivation(
        role_id=role.id, permission_id=permission.id, reason=reason,
        activated_by_user_id=current_user.id, clearance_state=ClearanceState.ACTIVE,
    )
    db.add(activation)
    db.flush()

    already_granted = (
        db.query(RolePermission)
        .filter(RolePermission.role_id == role.id, RolePermission.permission_id == permission.id)
        .first()
        is not None
    )
    if not already_granted:
        grant_event = GrantEvent(
            event_type=GrantEventType.EMERGENCY_OVERRIDE, role_id=role.id, permission_id=permission.id,
            actor_user_id=current_user.id, context={"activation_id": str(activation.id)},
        )
        db.add(grant_event)
        db.flush()
        db.add(RolePermission(role_id=role.id, permission_id=permission.id,
                              originating_grant_event_id=grant_event.id))

        # Only an activation that actually grants something gets a restoration obligation: one that found the
        # permission already granted some other way changed nothing, so there is nothing to purge later, and
        # creating an obligation anyway would risk the sweep tearing down that independent grant — the exact
        # failure rbac_purge_emergency_grant's own 'converged_independent_grant' check exists to catch, avoided
        # here by simply not creating the obligation in the first place.
        obligation = RestorationObligation(activation_id=activation.id)
        db.add(obligation)
        db.flush()
        for milestone in (_MILESTONE_LEDGER_RECORDED, _MILESTONE_PRIMARY_DB_INGESTED,
                          _MILESTONE_GRANT_BLOCKING_EFFECTIVE):
            db.add(RestorationObligationActivation(obligation_id=obligation.id, milestone=milestone))

    db.commit()
    db.refresh(activation)
    return _view(db, activation)


@router.post("/{activation_id}/clear", response_model=EmergencyOverrideActivationView)
def clear_emergency_override(
    activation_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_platform_admin),
):
    """Mark the emergency over: the restoration-obligation sweep picks this up on its next pass and purges the
    grant, if anything still needs purging and nothing else still depends on it. Idempotent — clearing an
    already-cleared activation changes nothing and is not an error."""
    activation = db.query(EmergencyOverrideActivation).filter(EmergencyOverrideActivation.id == activation_id).first()
    if activation is None:
        raise HTTPException(status_code=404, detail="Emergency override activation not found")

    if activation.clearance_state != ClearanceState.CLEARED:
        from datetime import datetime
        activation.clearance_state = ClearanceState.CLEARED
        activation.cleared_at = datetime.utcnow()
        activation.cleared_by_user_id = current_user.id
        db.commit()
        db.refresh(activation)

    return _view(db, activation)
