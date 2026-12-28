"""
OnboardingService — self-service society registration with trial creation.

Extends the existing SocietySetupService to support:
- Public self-registration (no admin required)
- Trial account creation
- Extended default roles (13 roles)
- Extended default users (admin, chairman, secretary, treasurer)
"""
import re
from datetime import date, timedelta
from typing import Tuple
from sqlalchemy import func, or_
from sqlalchemy.orm import Session
from fastapi import HTTPException

from datetime import time as dt_time
from app.models.society import Society, AccountStatus
from app.models.role import Role
from app.models.user import User, UserRole, UserStatus
from app.repositories.user_repo import UserRepository, login_mobile
from app.models.audit_log import AuditAction
from app.core.config import settings
from app.core.passwords import generate_temp_password
from app.core.security import hash_password
from app.services.audit_service import AuditService
from app.modules.accounts.services.chart_of_accounts import seed_society_defaults
from app.services.email_service import EmailService
from app.modules.onboarding.schemas.onboarding import SelfRegistrationRequest
from app.modules.staff.models.staff import (
    StaffDesignation, StaffShift, StaffDepartment, ShiftType,
)

TRIAL_DAYS = 30

# The standard roles every society gets (shared; created once, with their permissions and screens)
EXTENDED_DEFAULT_ROLES = [
    ("Platform Admin",          "AR Society internal cross-society management"),
    ("Society Admin",           "Full society-level administration"),
    ("Committee Chairman",      "Head of resident welfare committee"),
    ("Committee Secretary",     "Society secretary and record keeper"),
    ("Committee Treasurer",     "Society treasurer and finance"),
    ("Committee Member",        "General committee member"),
    ("Manager",                 "Operations manager; approves supervisors and assigns duties"),
    ("Security Supervisor",     "Supervises security staff and gate operations"),
    ("Housekeeping Supervisor", "Supervises housekeeping and cleaning staff"),
    ("Technical Supervisor",    "Supervises maintenance and technical staff"),
    ("Security Staff",          "Gate security and patrol operations"),
    ("Housekeeping Staff",      "Cleaning and housekeeping operations"),
    ("Technical Staff",         "Electrical, plumbing, and maintenance work"),
    ("Gym Trainer",             "Gym and fitness operations"),
    ("Resident",                "Flat owner or permanent occupant"),
    ("Tenant",                  "Rented flat occupant"),
    ("Accounts Entry",          "Enters vouchers and the cheque and FD registers; the Committee Treasurer approves what they enter"),
]

# RBAC group mapping for require_roles() dependency
ROLE_RBAC_GROUP = {
    "Society Admin":           "Admin",
    "Committee Chairman":      "Committee",
    "Committee Secretary":     "Committee",
    "Committee Treasurer":     "Committee",
    "Committee Member":        "Committee",
    "Security Supervisor":     "Security",
    "Security Staff":          "Security",
    "Housekeeping Supervisor": "Staff",
    "Housekeeping Staff":      "Staff",
    "Technical Supervisor":    "Staff",
    "Technical Staff":         "Staff",
    "Resident":                "Resident",
    "Tenant":                  "Resident",
}

# Four primary onboarding credentials returned to the new society admin.
# Email pattern: {prefix}@{society_code_lowercase}.com
# Each gets its own random password, shown once to the person registering (or to the platform admin restoring them),
# with must_change_password=True: nobody can know one in advance, and none is the same as another or as the next
# society's.
DEFAULT_USER_CONFIGS = [
    {"prefix": "admin",     "name_suffix": "Admin",                 "role": "Society Admin"},
    {"prefix": "chairman",  "name_suffix": "Chairman",              "role": "Committee Chairman"},
    {"prefix": "secretary", "name_suffix": "Secretary",             "role": "Committee Secretary"},
    {"prefix": "treasurer", "name_suffix": "Treasurer",             "role": "Committee Treasurer"},
]


DEFAULT_DESIGNATIONS = [
    ("Manager",                 StaffDepartment.ADMIN),
    ("Security Supervisor",     StaffDepartment.SECURITY),
    ("Security Guard",          StaffDepartment.SECURITY),
    ("Housekeeping Supervisor", StaffDepartment.HOUSEKEEPING),
    ("Housekeeping Staff",      StaffDepartment.HOUSEKEEPING),
    ("Technical Staff",         StaffDepartment.TECHNICAL),
    ("Gym Trainer",             StaffDepartment.GYM),
]

DEFAULT_SHIFTS = [
    ("Morning Shift",   ShiftType.MORNING,   dt_time(6,  0), dt_time(14, 0), False),
    ("Afternoon Shift", ShiftType.AFTERNOON,  dt_time(14, 0), dt_time(22, 0), False),
    ("Night Shift",     ShiftType.NIGHT,      dt_time(22, 0), dt_time(6,  0), True),
]


class OnboardingService:

    def __init__(self, db: Session):
        self.db = db

    # ── Public self-registration ───────────────────────────────────────────────

    def self_register(self, data: SelfRegistrationRequest) -> dict:
        """
        Full self-service registration in one transaction.
        Returns society + credentials.
        """
        self._validate_uniqueness(data)

        society = self._create_society(data)
        roles   = self._create_extended_roles()
        users, creds = self._create_default_users(society, roles)
        self._create_contact_login(society, data, roles, users, creds)
        self._create_default_designations_and_shifts(society)
        seed_society_defaults(self.db, society.id)       # chart of accounts, maintenance elements and their links

        # Commit society, roles, users, and defaults FIRST so they are persisted regardless
        # of whether the audit log write succeeds.  AuditService.log() internally
        # calls db.commit() and, on failure, db.rollback() — if the audit were
        # called while these objects were still unflushed, a rollback would wipe
        # the society and users while the route still returned credentials (→ 401).
        self.db.commit()

        days_remaining = (society.trial_end_date - date.today()).days

        AuditService.log(
            db=self.db, action=AuditAction.CREATE,
            module="onboarding", entity_id=str(society.id),
            entity_type="Society", user=None,
            new_values={
                "event":         "society_self_registered",
                "society":       society.name,
                "society_code":  society.society_code,
                "contact_email": data.contact_email,
                "trial_end":     str(society.trial_end_date),
                "roles_created": len(roles),
                "users_created": len(users),
            },
        )

        self._notify_admin_of_registration(society, data, creds)

        return {
            "society_id":     str(society.id),
            "society_name":   society.name,
            "society_code":   society.society_code,
            "trial_end_date": str(society.trial_end_date),
            "trial_days":     days_remaining,
            "credentials":    creds,
            "message":        "Society registered successfully. Your 30-day free trial starts now.",
        }

    # ── Trial status ──────────────────────────────────────────────────────────

    def get_trial_status(self, society: Society) -> dict:
        today = date.today()

        # Lazy expiry: update status if trial has ended
        if (society.account_status == AccountStatus.TRIAL
                and society.trial_end_date
                and today > society.trial_end_date):
            society.account_status = AccountStatus.EXPIRED
            self.db.commit()

        days_remaining = 0
        trial_expired  = False
        if society.trial_end_date:
            remaining = (society.trial_end_date - today).days
            days_remaining = max(0, remaining)
            trial_expired  = remaining < 0

        return {
            "account_status":              society.account_status.value,
            "is_trial":                    society.is_trial,
            "trial_start_date":            str(society.trial_start_date) if society.trial_start_date else None,
            "trial_end_date":              str(society.trial_end_date) if society.trial_end_date else None,
            "trial_days_remaining":        days_remaining,
            "trial_expired":               trial_expired,
            "expiry_warning":              0 < days_remaining <= 7,
            "expiry_critical":             0 < days_remaining <= 3,
            "subscription_plan":           society.subscription_plan,
            "subscription_status":         society.subscription_status,
            "setup_completed":             society.setup_completed,
            "setup_completion_percentage": society.setup_completion_percentage,
        }

    # ── Setup wizard progress ─────────────────────────────────────────────────

    def update_setup_progress(self, society: Society, pct: int, completed: bool) -> dict:
        society.setup_completion_percentage = pct
        if completed:
            society.setup_completed = True
            society.setup_completion_percentage = 100
        self.db.commit()
        return {"setup_completed": society.setup_completed,
                "setup_completion_percentage": society.setup_completion_percentage}

    # ── Accept terms ──────────────────────────────────────────────────────────

    def accept_terms(self, user: User) -> dict:
        user.terms_accepted = True
        self.db.commit()
        return {"terms_accepted": True, "message": "Terms accepted successfully"}

    # ── Internal helpers ──────────────────────────────────────────────────────

    def _notify_admin_of_registration(self, society: Society, data: SelfRegistrationRequest,
                                       creds: list) -> None:
        """Tell the platform admin a new society registered and which default
        logins were created for it. Never the temporary passwords: those are
        returned once, in the register response, and are not emailed."""
        lines = [
            "A new society has self-registered on AR Society ERP.",
            "",
            f"Society:       {society.name} ({society.society_code})",
            f"Contact:       {data.contact_person_name} <{data.contact_email}>, {data.contact_mobile}",
            f"Location:      {data.city}, {data.state}, {data.country}",
            f"Wings / Flats: {data.total_wings} / {data.total_flats}",
            f"Trial ends:    {society.trial_end_date}",
            "",
            "Default logins created (each must change its password at first sign-in; passwords are not emailed):",
        ]
        for c in creds:
            lines.append(f"  - {c['role']:<20} {c['email']}")

        EmailService.send(
            to=settings.ADMIN_NOTIFICATION_EMAIL,
            subject=f"New society registered: {society.name} ({society.society_code})",
            body_text="\n".join(lines),
        )

    def _validate_uniqueness(self, data: SelfRegistrationRequest):
        """The society's name and code must be new. The contact email and mobile number may already belong to a login in
        another society (one person can run several societies, each with its own login), but not to a platform
        administrator's login, which belongs to no society and would make sign-in ambiguous."""
        errors = []
        if self.db.query(Society).filter(Society.name == data.society_name).first():
            errors.append("Society name is already registered")
        if self.db.query(Society).filter(Society.society_code == data.society_code).first():
            errors.append("Society code is already taken")
        if self._platform_login_holds(data.contact_email, data.contact_mobile):
            errors.append("This email or mobile number belongs to a platform administrator account. "
                          "Use another contact email or mobile number")
        if errors:
            raise HTTPException(status_code=409, detail="; ".join(errors))

    def _platform_login_holds(self, email: str, mobile: str) -> bool:
        """An active platform administrator (a login with no society) already has this email or mobile number."""
        digits = login_mobile(mobile)
        return self.db.query(User).filter(
            User.society_id.is_(None), User.is_active == True, User.status == UserStatus.ACTIVE,  # noqa: E712
            or_(func.lower(User.email) == email.strip().lower(), User.phone == mobile, User.phone == digits),
        ).first() is not None

    def _create_contact_login(self, society: Society, data: SelfRegistrationRequest, roles: list,
                              users: list, creds: list) -> None:
        """The contact person gets a Society Admin login in the new society, so they can sign in with the address they
        registered with (the same address may register another society: each society has its own login). Skipped when
        the address is already one of the society's generated logins, which would otherwise be a second login with it."""
        generated = {c["email"].lower() for c in creds}
        if data.contact_email.strip().lower() in generated:
            return
        role_map = {r.name: r for r in roles}
        temp_password = generate_temp_password()
        user = User(
            society_id           = society.id,
            email                = data.contact_email,
            phone                = data.contact_mobile,
            full_name            = data.contact_person_name,
            hashed_password      = hash_password(temp_password),
            status               = UserStatus.ACTIVE,
            must_change_password = True,
            terms_accepted       = False,
            setup_completed      = False,
        )
        self.db.add(user)
        self.db.flush()
        role = role_map.get("Society Admin")
        if role:
            self.db.add(UserRole(user_id=user.id, role_id=role.id))
        users.append(user)
        creds.append({"role": "Society Admin", "email": data.contact_email, "password": temp_password})

    def _create_society(self, data: SelfRegistrationRequest) -> Society:
        today = date.today()
        society = Society(
            name                = data.society_name,
            society_code        = data.society_code,
            city                = data.city,
            state               = data.state,
            country             = data.country,
            contact_email       = data.contact_email,
            contact_phone       = data.contact_mobile,
            contact_person_name = data.contact_person_name,
            total_wings         = data.total_wings,
            total_flats         = data.total_flats,
            account_status      = AccountStatus.TRIAL,
            is_trial            = True,
            trial_start_date    = today,
            trial_end_date      = today + timedelta(days=TRIAL_DAYS),
            allowed_users       = 50,
            allowed_flats       = max(data.total_flats, 100),
            allowed_storage_mb  = 1024,
            setup_completed     = False,
            setup_completion_percentage = 0,
        )
        self.db.add(society)
        self.db.flush()
        return society

    def _create_extended_roles(self) -> list:
        created = []
        for name, description in EXTENDED_DEFAULT_ROLES:
            r = self.db.query(Role).filter(Role.name == name).first()
            if not r:
                r = Role(name=name, description=description)
                self.db.add(r)
                self.db.flush()
            created.append(r)
        return created

    def _create_default_users(self, society: Society,
                               roles: list) -> Tuple[list, list]:
        code     = society.society_code.lower()
        role_map = {r.name: r for r in roles}
        created_users, credentials = [], []

        for cfg in DEFAULT_USER_CONFIGS:
            email     = f"{cfg['prefix']}@{code}.com"
            full_name = f"{society.name} {cfg['name_suffix']}"

            if self.db.query(User).filter(User.email == email).first():
                continue  # idempotent: skip if already exists

            temp_password = generate_temp_password()
            user = User(
                society_id           = society.id,
                email                = email,
                full_name            = full_name,
                hashed_password      = hash_password(temp_password),
                status               = UserStatus.ACTIVE,
                must_change_password = True,
                terms_accepted       = False,
                setup_completed      = False,
            )
            self.db.add(user)
            self.db.flush()

            role = role_map.get(cfg["role"])
            if role:
                self.db.add(UserRole(user_id=user.id, role_id=role.id))

            created_users.append(user)
            credentials.append({
                "role":     cfg["role"],
                "email":    email,
                "password": temp_password,
            })

        return created_users, credentials

    def _create_default_designations_and_shifts(self, society: Society) -> None:
        for name, dept in DEFAULT_DESIGNATIONS:
            existing = self.db.query(StaffDesignation).filter(
                StaffDesignation.society_id == society.id,
                StaffDesignation.name == name,
            ).first()
            if not existing:
                self.db.add(StaffDesignation(
                    society_id=society.id, name=name, department=dept,
                ))

        for name, shift_type, start, end, overnight in DEFAULT_SHIFTS:
            existing = self.db.query(StaffShift).filter(
                StaffShift.society_id == society.id,
                StaffShift.name == name,
            ).first()
            if not existing:
                self.db.add(StaffShift(
                    society_id=society.id, name=name,
                    shift_type=shift_type,
                    start_time=start, end_time=end,
                    is_overnight=overnight,
                ))
        self.db.flush()

