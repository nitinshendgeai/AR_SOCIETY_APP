import re

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from sqlalchemy.orm import Session
from app.core.security import decode_token
from app.db.session import get_db
from app.models.user import User, UserStatus

bearer_scheme = HTTPBearer()


def _find_user_by_id(db: Session, user_id: str) -> "User | None":
    """Robust user lookup that handles both UUID objects and strings (SQLite compat)."""
    import uuid as _uuid
    # Try as proper UUID first
    try:
        uid = _uuid.UUID(str(user_id))
        try:
            user = db.query(User).filter(User.id == uid, User.is_active == True).first()
            if user:
                return user
        except Exception:
            pass
    except ValueError:
        pass

    # Fallback: string comparison
    try:
        return db.query(User).filter(
            User.id == str(user_id), User.is_active == True
        ).first()
    except Exception:
        return None


def get_current_user(
    request: Request,
    credentials: HTTPAuthorizationCredentials = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> User:
    token = credentials.credentials
    payload = decode_token(token)

    if not payload or payload.get("type") != "access":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired token",
            headers={"WWW-Authenticate": "Bearer"},
        )

    user_id = payload.get("sub")
    user    = _find_user_by_id(db, user_id)

    if not user or user.status != UserStatus.ACTIVE:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User not found or inactive",
        )

    # A token tied to a device stops working the moment that device is signed out.
    sid = payload.get("sid")
    if sid:
        from app.services.session_service import SessionService
        sessions = SessionService(db)
        session = sessions.get(sid)
        if not sessions.is_live(session, user.id):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="This device has been signed out",
                headers={"WWW-Authenticate": "Bearer"},
            )
        sessions.touch(session)
        user.current_session_id = session.id      # not a column: which device is making this request

    # The other logins (one per society) this person proved the password for when signing in; see AuthService.
    user.peer_ids = payload.get("peers") or []

    # A suspended society is shut: only the calls that tell the app why, and sign out, still work.
    from app.core.society_gate import (
        no_society_block_reason, path_is_allowed, service_block_reason, society_block_reason,
    )
    # No society and not a platform admin: nothing to see beyond one's own sign-in (see no_society_block_reason).
    reason = no_society_block_reason(user, request.url.path)
    if reason:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=reason)
    reason = society_block_reason(db, user)
    if reason and not path_is_allowed(request.url.path):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=reason)
    # A service the platform owner has switched off for this society is closed too.
    reason = service_block_reason(db, user, request.url.path)
    if reason:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=reason)
    return user


def get_current_active_user(current_user: User = Depends(get_current_user)) -> User:
    if not current_user.is_active:
        raise HTTPException(status_code=400, detail="Inactive user")
    return current_user


def require_roles(*role_names: str):
    def _checker(current_user: User = Depends(get_current_user)) -> User:
        user_roles = {ur.role.name for ur in current_user.user_roles if ur.role}
        if not user_roles.intersection(set(role_names)):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Access requires one of roles: {', '.join(role_names)}",
            )
        return current_user
    return _checker


# ── Dynamic, DB-driven permission tiers ──────────────────────────────────────
#
# Each guard below used to check the current user's roles against a
# hardcoded Python tuple of role names. That grant data now lives in the
# permissions / role_permissions tables (see app.models.permission and
# app.core.rbac_seed for the default seed, which reproduces the old
# hardcoded tuples exactly) so an Admin can edit it via the Permission
# Matrix screen without a code change. Function names/signatures are
# unchanged, so no route file needs to change.

def _user_has_permission(current_user: User, code: str) -> bool:
    for ur in current_user.user_roles:
        role = ur.role
        if not role:
            continue
        for rp in role.role_permissions:
            perm = rp.permission
            if perm and perm.code == code:
                return True
    return False


def require_permission(code: str):
    def _checker(current_user: User = Depends(get_current_user)) -> User:
        if not _user_has_permission(current_user, code):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Access requires permission: {code}",
            )
        return current_user
    return _checker


# Full society-level admin or platform admin
require_admin = require_permission("admin")

# Admin + all committee roles (for management actions)
require_admin_committee = require_permission("admin_committee")

# Manager and above (admin, committee, manager)
require_manager_above = require_permission("manager_above")

# Supervisor and above
require_supervisor_above = require_permission("supervisor_above")

# Any staff member or above (supervisor+, manager+, admin+)
require_any_staff = require_permission("any_staff")

# Security-related roles and above
require_security = require_permission("security")

# Any authenticated member (everyone)
require_any_member = require_permission("any_member")

# ── The accounts data-entry person ───────────────────────────────────────────
# A society gives its Accounts entry role the `accounts_entry` permission. It is deliberately narrow: it does NOT make
# the holder a Manager. It opens only what `require_accounts_access` and the two guards below name; everything else
# keeps the guard it has.

ACCOUNTS_ENTRY = "accounts_entry"

# What an accounts-entry person may WRITE under /accounts (reading is open): enter a voucher, correct one, and file or
# remove a document on one. Whose voucher, and in what state, the service decides.
_ACCOUNTS_ENTRY_WRITES = (
    ("POST", re.compile(r"^/vouchers$")),
    ("PUT", re.compile(r"^/vouchers/[0-9a-fA-F-]{36}$")),
    ("POST", re.compile(r"^/vouchers/[0-9a-fA-F-]{36}/documents$")),
    ("DELETE", re.compile(r"^/voucher-documents/[0-9a-fA-F-]{36}$")),
)


def user_can_enter_accounts(user: User) -> bool:
    return _user_has_permission(user, ACCOUNTS_ENTRY)


def require_accounts_access(request: Request, current_user: User = Depends(get_current_user)) -> User:
    """The Accounts router: Manager and above as always; an accounts-entry person may read everything in it and write only
    what `_ACCOUNTS_ENTRY_WRITES` lists."""
    if _user_has_permission(current_user, "manager_above"):
        return current_user
    if user_can_enter_accounts(current_user):
        path = request.url.path
        relative = path.split("/accounts", 1)[1] if "/accounts" in path else path
        if request.method in ("GET", "HEAD", "OPTIONS"):
            return current_user
        if any(request.method == method and pattern.match(relative) for method, pattern in _ACCOUNTS_ENTRY_WRITES):
            return current_user
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Accounts data entry covers entering vouchers and viewing the books; this is for the committee or a manager",
        )
    raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access requires permission: manager_above")


def require_admin_committee_or_accounts_entry(current_user: User = Depends(get_current_user)) -> User:
    """Registers that are plain records (the cheque and FD registers): the committee as before, and the accounts-entry
    person to enter and correct them."""
    if _user_has_permission(current_user, "admin_committee") or user_can_enter_accounts(current_user):
        return current_user
    raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access requires permission: admin_committee")


def require_manager_above_or_accounts_entry(current_user: User = Depends(get_current_user)) -> User:
    """For READ-ONLY routes the accounts-entry person must see (vendor bills): Manager and above, or accounts entry."""
    if _user_has_permission(current_user, "manager_above") or user_can_enter_accounts(current_user):
        return current_user
    raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access requires permission: manager_above")


# Backwards-compatible aliases (used by existing route imports)
require_committee = require_admin_committee
require_resident  = require_any_member
require_staff     = require_any_staff


def require_platform_admin(current_user: User = Depends(get_current_user)) -> User:
    if not current_user.is_superadmin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Platform Admin access required",
        )
    return current_user
