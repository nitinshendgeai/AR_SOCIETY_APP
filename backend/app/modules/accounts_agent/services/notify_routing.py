"""Who gets an Accounts Agent notification: the society's Treasurer first, then a documented fallback.

How the Treasurer is represented (verified in the code, nothing new was invented): the standard role **"Committee Treasurer"**
(`roles.name`, held through `user_roles`; `core/rbac_seed.py`), which carries the `admin_committee` permission that every agent
review and approval screen already requires. There is no separate "acting Treasurer" designation in the app, so the one recognised
here is a role NAMED "Acting Treasurer" that a society creates itself in its own role list; it counts only if it also carries
`admin_committee`, like any other approver. A role never grants access by this module: a recipient must be an ACTIVE user of the
SAME society who already holds `admin_committee`.

Order (the first tier with an eligible person wins; nobody is told twice):
  1 Committee Treasurer   2 Acting Treasurer   3 Society Admin   4 Committee Chairman   5 Committee Secretary
  6 last resort: every other `admin_committee` holder (what the agent did before), only when none of the above exists.
`exclude` removes people who cannot act on THIS item (maker-checker: a person who made/approved the voucher cannot approve its
correction); the next tier then takes over and the reason is `treasurer_cannot_act`.
"""
from dataclasses import dataclass, field
from typing import Iterable, List, Optional, Set
from uuid import UUID

from sqlalchemy.orm import Session

from app.models.role import Role
from app.models.user import User, UserRole, UserStatus

TREASURER = ("Committee Treasurer",)
ACTING = ("Acting Treasurer",)
FALLBACK_TIERS = (("society_admin", ("Society Admin",)), ("chairman", ("Committee Chairman",)),
                  ("secretary", ("Committee Secretary",)))

REASONS = {
    "no_treasurer": "the society has no Committee Treasurer",
    "treasurer_inactive": "the Committee Treasurer is not an active user",
    "treasurer_not_authorised": "the Committee Treasurer does not hold the admin/committee permission",
    "treasurer_cannot_act": "the Committee Treasurer cannot act on this item (maker-checker)",
    "delivery_failed": "the Treasurer's notification could not be delivered after retries",
}


@dataclass
class Resolution:
    user_ids: List[UUID] = field(default_factory=list)
    route: str = "none"                    # treasurer | acting_treasurer | society_admin | chairman | secretary | committee | none
    reason: Optional[str] = None           # why the Treasurer was not the route (key of REASONS), else None

    @property
    def is_primary(self) -> bool:
        return self.route == "treasurer"


def _authorised(db: Session, society_id: UUID) -> Set[UUID]:
    """Active users of THIS society who hold admin_committee (the permission the agent's screens require)."""
    from app.modules.accounts_agent.services import notify
    ids = set(notify.recipients(db, society_id))
    if not ids:
        return ids
    ok = {r[0] for r in db.query(User.id).filter(User.id.in_(ids), User.society_id == society_id,
                                                  User.status == UserStatus.ACTIVE, User.is_active == True).all()}  # noqa: E712
    return ok


def _holders(db: Session, society_id: UUID, names: Iterable[str]) -> Set[UUID]:
    """Users of this society (any status) holding a role with one of these names (a standard role or this society's own)."""
    rows = (db.query(User.id).join(UserRole, UserRole.user_id == User.id).join(Role, Role.id == UserRole.role_id)
            .filter(User.society_id == society_id, Role.name.in_(tuple(names)),
                    (Role.society_id.is_(None)) | (Role.society_id == society_id)).distinct().all())
    return {r[0] for r in rows}


def resolve(db: Session, society_id: UUID, exclude: Iterable[UUID] = (), skip_treasurer: bool = False) -> Resolution:
    """The recipients for one notification. Society-scoped on every query. Never returns the same user twice."""
    exclude = set(exclude)
    auth = _authorised(db, society_id) - exclude
    reason = None
    if not skip_treasurer:
        held = _holders(db, society_id, TREASURER)
        eligible = held & auth
        if eligible:
            return Resolution(sorted(eligible, key=str), "treasurer")
        authorised_all = _authorised(db, society_id)
        if not held:
            reason = "no_treasurer"
        elif not (held & authorised_all) and not any(_active(db, society_id, held)):
            reason = "treasurer_inactive"
        elif not (held & authorised_all):
            reason = "treasurer_not_authorised"
        else:
            reason = "treasurer_cannot_act"
        acting = _holders(db, society_id, ACTING) & auth
        if acting:
            return Resolution(sorted(acting, key=str), "acting_treasurer", reason)
    else:
        reason = "delivery_failed"
    for route, names in FALLBACK_TIERS:
        found = _holders(db, society_id, names) & auth
        if found:
            return Resolution(sorted(found, key=str), route, reason)
    if auth:
        return Resolution(sorted(auth, key=str), "committee", reason or "no_treasurer")
    return Resolution([], "none", reason)


def _active(db: Session, society_id: UUID, ids: Set[UUID]) -> List[UUID]:
    return [r[0] for r in db.query(User.id).filter(User.id.in_(ids), User.society_id == society_id,
                                                    User.status == UserStatus.ACTIVE, User.is_active == True).all()]  # noqa: E712
