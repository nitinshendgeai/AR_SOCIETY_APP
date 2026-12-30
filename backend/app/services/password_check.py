"""The admin's "Check passwords": which logins of the society still use the password they were given.

Passwords are stored only as salted hashes, so they can't be read or compared with each other. What can be told:

  - whether the person has ever signed in, and whether they still have to change their password (stored flags);
  - whether a login's password is one the admin types in (the default that was handed out), by checking the hash.

The typed password is never stored or logged; the check itself is written to the audit log. Checking a hash is slow
on purpose, so a password is tested on at most BATCH_SIZE logins a call.
"""
from typing import Optional
from uuid import UUID

from sqlalchemy.orm import Session

from app.core.security import verify_password
from app.models.audit_log import AuditAction
from app.models.user import User, UserStatus
from app.services.audit_service import AuditService

BATCH_SIZE = 30


def _state(user: User) -> str:
    if user.last_login is None and user.must_change_password:
        return "never_signed_in"
    return "must_change" if user.must_change_password else "own_password"


def check_passwords(db: Session, society_id: UUID, password: Optional[str], offset: int, by: User,
                    request=None) -> dict:
    """Returns {total, next_offset, people:[{name, mobile, email, roles, state, matches}]}. `matches` is None when no
    password was typed, and then every login is returned at once."""
    q = (db.query(User)
         .filter(User.society_id == society_id, User.is_active == True, User.status == UserStatus.ACTIVE,   # noqa: E712
                 User.is_superadmin == False)                                                              # noqa: E712
         .order_by(User.full_name, User.id))
    total = q.count()
    users = q.offset(offset).limit(BATCH_SIZE).all() if password else q.all()

    seen: dict = {}            # hash -> result: logins given a shared starting password share one hash
    people = []
    for u in users:
        matches = None
        if password:
            if u.hashed_password not in seen:
                seen[u.hashed_password] = verify_password(password, u.hashed_password)
            matches = seen[u.hashed_password]
        people.append({
            "name": u.full_name, "mobile": u.phone,
            "email": None if u.email.endswith("@duxos.local") else u.email,
            "roles": sorted(ur.role.name for ur in u.user_roles if ur.role is not None),
            "state": _state(u), "matches": matches,
        })

    if password and offset == 0:
        AuditService.log(db=db, action=AuditAction.UPDATE, module="users", entity_type="User", user=by,
                         request=request, notes="Checked which logins use a given password",
                         new_values={"logins": total})
        db.commit()
    end = offset + len(users)
    return {"total": total, "next_offset": end if password and end < total else None, "people": people}
