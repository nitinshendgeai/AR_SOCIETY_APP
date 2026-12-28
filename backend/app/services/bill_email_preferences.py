"""A resident's two bill email settings: the opt-out and the "authorised billing recipient" flag.

Who may change them is checked here by role name, not by the editable permissions. Every change writes one audit row in
the same transaction, or does not happen. Neither field is accepted by the ordinary resident create, update, import or
edit-request paths.
"""
from typing import Optional
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models.audit_log import AuditAction
from app.models.flat import Flat
from app.models.resident import Resident, ResidentType
from app.models.user import User, UserStatus
from app.models.wing import Wing
from app.services.audit_service import AuditService

OWNER_TYPES = (ResidentType.OWNER, ResidentType.CO_OWNER)
COMMITTEE_ROLES = {"Society Admin", "Committee Chairman", "Committee Secretary", "Committee Treasurer",
                   "Committee Member"}
OFFICE_ROLES = COMMITTEE_ROLES | {"Manager"}


def address_key(email: Optional[str]) -> str:
    """An address as compared for opt-outs: without surrounding space or case."""
    return (email or "").strip().lower()


def _roles(user: User) -> set:
    return {ur.role.name for ur in user.user_roles if ur.role}


def _has_login(db: Session, resident: Resident) -> bool:
    login = db.get(User, resident.user_id) if resident.user_id else None
    return login is not None and login.status == UserStatus.ACTIVE and bool(login.is_active)


def _society_of(db: Session, resident: Resident) -> Optional[UUID]:
    return db.query(Wing.society_id).join(Flat, Flat.wing_id == Wing.id).filter(Flat.id == resident.flat_id).scalar()


def _find(db: Session, user: User, resident_id: UUID) -> tuple:
    """(resident, society id), locked. 404 for another society's resident. A platform admin belongs to no society and
    changes neither setting."""
    if user.society_id is None or user.is_superadmin:
        raise HTTPException(403, "Only the resident or the society's office can change this")
    resident = db.query(Resident).filter(Resident.id == resident_id).with_for_update().first()
    if resident is None or _society_of(db, resident) != user.society_id:
        raise HTTPException(404, "Resident not found")
    return resident, user.society_id


def _audit(db, resident, society_id, *, old: dict, new: dict, how: str, user, request=None, reason=None):
    AuditService.log(db, AuditAction.UPDATE, "resident", entity_id=str(resident.id), entity_type="Resident",
                     old_values={"society_id": society_id, **old},
                     new_values={"society_id": society_id, **new, "how": how, "reason": reason},
                     notes="Bill email preference", user=user, request=request, commit=False, strict=True)


def _opt_out_values(resident: Resident) -> dict:
    return {"bill_email_opt_out": bool(resident.bill_email_opt_out),
            "bill_email_opt_out_by": resident.bill_email_opt_out_by}


def _set_opt_out(db, resident, society_id, value: bool, how: str, user, request, reason):
    old = _opt_out_values(resident)
    resident.bill_email_opt_out, resident.bill_email_opt_out_by = value, how if value else None
    _audit(db, resident, society_id, old=old, new=_opt_out_values(resident), how=how, user=user, request=request,
           reason=reason)


def _same_address(db: Session, resident: Resident) -> list:
    """Other records of the same flat, active or not, that opted this resident's address out."""
    key = address_key(resident.email)
    if not key:
        return []
    return (db.query(Resident).filter(Resident.flat_id == resident.flat_id, Resident.id != resident.id,
                                      Resident.bill_email_opt_out == True,                     # noqa: E712
                                      func.lower(func.trim(Resident.email)) == key)
            .with_for_update().all())


def set_opt_out(db: Session, user: User, request, resident_id: UUID, opt_out: bool,
                reason: Optional[str]) -> dict:
    """The resident changes their own. The office may only for a resident with no login, gives a reason, and cannot
    withdraw an opt-out the resident recorded."""
    resident, society_id = _find(db, user, resident_id)
    own = resident.user_id == user.id and bool(resident.is_active)
    how = "resident" if own else "office"
    if not own:
        if not _roles(user) & OFFICE_ROLES:
            raise HTTPException(403, "Only the resident or the society's office can change this")
        if _has_login(db, resident):
            raise HTTPException(403, "This resident has an app login, so only they can change this")
        if not reason:
            raise HTTPException(422, "Say why you are recording this for the resident")

    if opt_out:
        # A resident's own opt-out stays theirs: the office cannot take it over and then withdraw it.
        if not (resident.bill_email_opt_out and (how == "office" or resident.bill_email_opt_out_by == how)):
            _set_opt_out(db, resident, society_id, True, how, user, request, reason)
    else:
        twins = _same_address(db, resident)
        if not own:
            if (resident.bill_email_opt_out and resident.bill_email_opt_out_by != "office") or \
                    any(t.bill_email_opt_out_by != "office" for t in twins):
                raise HTTPException(403, "The resident opted out themselves, so only they can opt back in")
        if resident.bill_email_opt_out:
            _set_opt_out(db, resident, society_id, False, how, user, request, reason)
        for twin in twins:
            # Another person sharing the address, with their own login, keeps their own choice.
            if twin.user_id and twin.user_id != resident.user_id and _has_login(db, twin):
                continue
            _set_opt_out(db, twin, society_id, False, how, user, request, reason)
    db.flush()
    blocked = not resident.bill_email_opt_out and bool(_same_address(db, resident))
    out = {"resident_id": resident.id, **_opt_out_values(resident), "address_still_blocked": blocked}
    db.commit()
    return out


def set_billing_recipient(db: Session, user: User, request, resident_id: UUID, value: bool) -> dict:
    resident, society_id = _find(db, user, resident_id)
    if not _roles(user) & COMMITTEE_ROLES:
        raise HTTPException(403, "Only the Society Admin or the committee can authorise a billing recipient")
    if resident.user_id == user.id:
        raise HTTPException(403, "Another committee member must change this on your own record")
    if value:
        if not resident.is_active:
            raise HTTPException(422, "This resident has moved out or was removed")
        if resident.resident_type not in OWNER_TYPES:
            raise HTTPException(422, "Only an owner or co-owner can be a billing recipient")
    if bool(resident.is_billing_recipient) != value:
        resident.is_billing_recipient = value
        _audit(db, resident, society_id, old={"is_billing_recipient": not value},
               new={"is_billing_recipient": value}, how="office", user=user, request=request)
    out = {"resident_id": resident.id, "is_billing_recipient": bool(resident.is_billing_recipient)}
    db.commit()
    return out


def clear_billing_recipient(db: Session, resident: Resident, user: User, cause: str) -> None:
    """For a resident who is leaving, or stopping being an owner or co-owner. The caller commits."""
    if not resident.is_billing_recipient:
        return
    resident.is_billing_recipient = False
    _audit(db, resident, _society_of(db, resident), old={"is_billing_recipient": True},
           new={"is_billing_recipient": False}, how="system", user=user, reason=cause)
