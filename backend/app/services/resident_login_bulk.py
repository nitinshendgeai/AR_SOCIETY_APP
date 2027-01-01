"""Make and link the logins that active residents are missing, many at once ("Create missing logins").

It works on the residents the login report calls `no_login` and `login_unlinked`, and is deliberately cautious,
because a login opens a flat's bills. A resident is left for the admin to check, with the reason, when:

  - the mobile number is not a valid 10-digit number;
  - a switched-off or suspended login already holds the number;
  - residents of different flats AND different names share the number;
  - a login holds the number but has another name and no resident of the same flat linked to it.

Each new login gets its own random temporary password, returned once in the response and never stored in the clear.
New logins are made at most `limit` at a time (hashing passwords is slow); the caller repeats while `remaining` > 0.
"""
from typing import Dict, List, Optional
from uuid import UUID

from sqlalchemy.orm import Session

from app.models.audit_log import AuditAction
from app.models.flat import Flat
from app.models.resident import Resident
from app.models.user import User, UserStatus
from app.models.wing import Wing
from app.repositories.user_repo import UserRepository, login_mobile
from app.services.audit_service import AuditService
from app.services.user_provisioning import create_login_by_phone
from app.utils.phone import validate_mobile_number

BATCH_SIZE = 20


def _name(value: str) -> str:
    return " ".join((value or "").lower().split())


def _flat_label(flat: Flat) -> str:
    return f"{flat.wing.name} / {flat.flat_number}" if flat.wing else flat.flat_number


def _entry(residents: List[Resident], mobile: str, **extra) -> dict:
    return {"name": residents[0].full_name,
            "flat": ", ".join(dict.fromkeys(_flat_label(r.flat) for r in residents)),
            "mobile": mobile, **extra}


def create_missing_logins(db: Session, society_id: UUID, dry_run: bool, by: User, request=None,
                          limit: int = BATCH_SIZE, only: Optional[UUID] = None) -> dict:
    """Returns {dry_run, create, link, skipped, remaining}; `create` entries carry `password` when not a dry run.
    `only` limits the work to the number of that one resident."""
    residents = (db.query(Resident).join(Flat, Resident.flat_id == Flat.id).join(Wing, Flat.wing_id == Wing.id)
                 .filter(Wing.society_id == society_id, Resident.is_active == True)          # noqa: E712
                 .order_by(Resident.is_primary.desc(), Wing.name, Flat.flat_number, Resident.full_name).all())
    users = db.query(User).filter(User.society_id == society_id, User.is_active == True).all()   # noqa: E712

    logins: Dict[str, User] = {}          # mobile -> the active login holding it
    blocked = set()                       # numbers held only by a switched-off or suspended login
    for u in users:
        if not u.phone:
            continue
        if u.status == UserStatus.ACTIVE:
            logins.setdefault(login_mobile(u.phone), u)
        else:
            blocked.add(login_mobile(u.phone))
    linked_flats: Dict[UUID, set] = {}
    for r in residents:
        if r.user_id is not None:
            linked_flats.setdefault(r.user_id, set()).add(r.flat_id)

    groups: Dict[str, List[Resident]] = {}
    for r in residents:
        phone = (r.phone or "").strip()
        if r.user_id is None and phone:
            groups.setdefault(login_mobile(phone), []).append(r)

    if only is not None:
        groups = {m: g for m, g in groups.items() if any(r.id == only for r in g)}

    create, link, skipped = [], [], []

    def skip(group, mobile, reason):
        skipped.extend(_entry([r], mobile, reason=reason) for r in group)

    for mobile, group in groups.items():
        try:
            validate_mobile_number(mobile)
        except ValueError:
            skip(group, mobile, "Not a valid 10-digit mobile number")
            continue
        login = logins.get(mobile)
        if login is not None:
            for r in group:
                if _name(r.full_name) == _name(login.full_name) or r.flat_id in linked_flats.get(login.id, set()):
                    link.append((r, login))
                else:
                    skip([r], mobile, f'The login with this number is "{login.full_name}"')
        elif mobile in blocked:
            skip(group, mobile, "A switched-off login has this number: enable it under Users")
        elif len({_name(r.full_name) for r in group}) > 1 and len({r.flat_id for r in group}) > 1:
            skip(group, mobile, "Different people in different flats have this number")
        else:
            create.append((mobile, group))

    link_out = [_entry([r], login_mobile(r.phone)) for r, login in link]
    if dry_run:
        return {"dry_run": True, "create": [_entry(g, m) for m, g in create], "link": link_out,
                "skipped": skipped, "remaining": len(create)}

    repo = UserRepository(db)
    for resident, login in link:
        repo.assign_role(login, "Resident")
        resident.user_id = login.id
    db.commit()

    made = []
    for mobile, group in create[:limit]:
        user, password = create_login_by_phone(db, society_id=society_id, phone=mobile,
                                               full_name=group[0].full_name, role_name="Resident")
        for r in group:
            r.user_id = user.id
        db.commit()
        made.append(_entry(group, mobile, password=password))

    if made or link:
        AuditService.log(db=db, action=AuditAction.UPDATE, module="users", entity_type="User", user=by,
                         request=request, notes="Missing resident logins created and linked",
                         new_values={"logins_created": len(made), "residents_linked": len(link)})
        db.commit()
    return {"dry_run": False, "create": made, "link": link_out, "skipped": skipped,
            "remaining": len(create) - len(made)}


def login_for_new_member(db: Session, society_id: UUID, member: Resident, by: User, request=None) -> str:
    """Give one just-added resident an app login under the same rules, and say what happened (the only place a new
    temporary password is shown)."""
    if not (member.phone or "").strip():
        return "No mobile number, so no app login was made."
    done = create_missing_logins(db, society_id, dry_run=False, by=by, request=request, only=member.id)
    if done["create"]:
        made = done["create"][0]
        return (f"Login created — Mobile Number: {made['mobile']}, Password: {made['password']} "
                "(must be changed on first login).")
    db.refresh(member)
    if member.user_id is not None:
        return f"Linked to the login that already uses mobile number {login_mobile(member.phone)}."
    reason = next((e["reason"] for e in done["skipped"] if e["name"] == member.full_name), None)
    return f"No app login was made: {reason or 'check the mobile number'}."
