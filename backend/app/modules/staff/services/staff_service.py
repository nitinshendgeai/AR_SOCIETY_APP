import uuid
from datetime import datetime, date, time, timedelta
from typing import List, Optional
from uuid import UUID
from fastapi import HTTPException, Request
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.modules.staff.services.attendance_geo import AttendanceGeoService
from app.modules.staff.models.staff import (
    Staff, StaffDesignation, StaffShift, DutyAssignment,
    StaffAttendance, StaffTask, StaffLeave, StaffWorkLog,
    AttendanceStatus, TaskStatus, LeaveStatus, TASK_TRANSITIONS, StaffDepartment, StaffStatus,
    ChecklistTemplate, ChecklistTemplateItem, DutyChecklistItem,
)
from app.modules.staff.schemas.staff import (
    StaffCreate, StaffUpdate, DesignationCreate, ShiftCreate,
    DutyCreate, DutyPlanCreate, DutyPlanOut, DutyPlanSkip, DutyCancelOut, PaperSheetEntry,
    DutyVerifyRequest, AttendanceCheckIn, AttendanceCheckOut,
    AttendanceManualEntry, AttendanceApprovalRequest, AttendanceCheckoutApprovalRequest,
    TaskCreate, TaskStatusUpdate, WorkLogCreate,
    LeaveCreate, LeaveApproveRequest, LeaveRejectRequest,
    ChecklistTemplateCreate, ChecklistTemplateUpdate,
    DutyChecklistItemCompleteRequest,
)
from app.modules.staff.repositories.staff_repo import (
    StaffRepository, StaffDesignationRepo, StaffShiftRepo,
    DutyRepository, AttendanceRepository, TaskRepository, LeaveRepository,
    ChecklistTemplateRepo,
)
from app.models.user import User
from app.repositories.user_repo import UserRepository, UserRole, UserStatus
from app.models.society import Society
from app.utils.local_time import zone, local_today, local_to_utc_naive, to_local, utc_naive
from app.models.role import Role
from app.services.user_provisioning import provision_login_by_phone
from app.models.audit_log import AuditAction
from app.core.passwords import generate_temp_password
from app.core.security import hash_password
from app.core.tenant_scope import resolve_create_society_id
from app.services.audit_service import AuditService
from app.services.notification_service import NotificationService
from app.models.notification import NotificationType, NotificationChannel


# A punch-in this recent can still be checked out: a night shift runs past midnight.
OPEN_PUNCH_WINDOW = timedelta(hours=18)
# A sheet whose in/out times make a shift longer than this has a typo.
LONGEST_SHIFT_HOURS = 20
STANDARD_SHIFT_HOURS = 8.0
MAX_PLAN_DUTIES = 600

# Roles that bypass department restrictions
_MANAGER_ROLES_SVC = {
    "Manager", "Society Admin", "Platform Admin",
    "Committee Chairman", "Committee Secretary", "Committee Treasurer",
}

# Supervisor role → set of departments they can approve
_SUPERVISOR_DEPT_ACCESS: dict = {
    "Security Supervisor":     {"security"},
    "Housekeeping Supervisor": {"housekeeping", "gym", "gardening", "amenities"},
    "Technical Supervisor":    {"technical", "maintenance", "electrical", "plumbing"},
}

_DESIGNATION_TO_ROLE = {
    "Manager":                 "Manager",
    "Security Supervisor":     "Security Supervisor",
    "Security Guard":          "Security Staff",
    "Housekeeping Supervisor": "Housekeeping Supervisor",
    "Housekeeping Staff":      "Housekeeping Staff",
    "Technical Supervisor":    "Technical Supervisor",
    "Technical Staff":         "Technical Staff",
    "Maintenance Staff":       "Technical Staff",
    "Gym Trainer":             "Gym Trainer",
}

_DEPT_TO_ROLE = {
    "security":     "Security Staff",
    "housekeeping": "Housekeeping Staff",
    "technical":    "Technical Staff",
    "maintenance":  "Technical Staff",
    "electrical":   "Technical Staff",
    "plumbing":     "Technical Staff",
    "gardening":    "Housekeeping Staff",
    "amenities":    "Housekeeping Staff",
    "gym":          "Gym Trainer",
    "admin":        "Manager",
}


# Required on a staff record: sending null for these leaves them as they are.
_NOT_CLEARABLE = {"full_name", "mobile", "department", "status"}


class StaffService:

    def __init__(self, db: Session):
        self.db          = db
        self.repo        = StaffRepository(db)
        self.desg_repo   = StaffDesignationRepo(db)
        self.shift_repo  = StaffShiftRepo(db)
        self.duty_repo   = DutyRepository(db)
        self.att_repo    = AttendanceRepository(db)
        self.task_repo   = TaskRepository(db)
        self.leave_repo  = LeaveRepository(db)
        self.checklist_repo = ChecklistTemplateRepo(db)

    # ── Helpers ───────────────────────────────────────────────────────────────

    @staticmethod
    def _scoped(user: Optional[User], obj, what: str):
        """A record of the caller's own society; another society's reads as
        not found. Platform admins (no society) see everything."""
        if user is not None and user.society_id is not None and obj.society_id != user.society_id:
            raise HTTPException(status_code=404, detail=f"{what} not found")
        return obj

    def _staff_or_404(self, staff_id: UUID, user: Optional[User] = None) -> Staff:
        s = self.repo.get(staff_id)
        if not s: raise HTTPException(status_code=404, detail="Staff not found")
        return self._scoped(user, s, "Staff")

    def _task_or_404(self, task_id: UUID, user: Optional[User] = None) -> StaffTask:
        t = self.task_repo.get(task_id)
        if not t: raise HTTPException(status_code=404, detail="Task not found")
        return self._scoped(user, t, "Task")

    def _duty_or_404(self, duty_id: UUID, user: Optional[User] = None) -> DutyAssignment:
        d = self.duty_repo.get(duty_id)
        if not d: raise HTTPException(status_code=404, detail="Duty not found")
        return self._scoped(user, d, "Duty")

    def _leave_or_404(self, leave_id: UUID, user: Optional[User] = None) -> StaffLeave:
        l = self.leave_repo.get(leave_id)
        if not l: raise HTTPException(status_code=404, detail="Leave not found")
        return self._scoped(user, l, "Leave")

    def _in_society(self, model, obj_id: Optional[UUID], society_id: UUID, what: str) -> None:
        """A referenced designation/shift/template/user must belong to the same society."""
        if obj_id is None:
            return
        obj = self.db.get(model, obj_id)
        if obj is None or getattr(obj, "society_id", None) != society_id:
            raise HTTPException(status_code=422, detail=f"{what} not found in this society")

    def _assert_staff_links(self, society_id: UUID, designation_id=None, shift_id=None,
                            reporting_manager_id=None, user_id=None) -> None:
        self._in_society(StaffDesignation, designation_id, society_id, "Designation")
        self._in_society(StaffShift, shift_id, society_id, "Shift")
        self._in_society(User, reporting_manager_id, society_id, "Reporting manager")
        self._in_society(User, user_id, society_id, "Linked user")

    def _assert_no_reporting_loop(self, manager_user_id: Optional[UUID], staff_user_id: Optional[UUID]) -> None:
        """Nobody may report to themselves, directly or through the people under them.

        The reporting person is a login (user id). Walk up from the proposed manager through
        their own staff record's manager; reaching the staff member's own login is a loop.
        A staff member with no login has nobody reporting to them, so no loop is possible."""
        if manager_user_id is None or staff_user_id is None:
            return
        seen = set()
        current = manager_user_id
        while current is not None and current not in seen:
            if current == staff_user_id:
                raise HTTPException(status_code=422,
                    detail="That would make a reporting loop: this person already sits above the chosen manager")
            seen.add(current)
            above = self.db.query(Staff.reporting_manager_id).filter(Staff.user_id == current).first()
            current = above[0] if above else None

    def _assert_mobile_free(self, society_id: UUID, mobile: str, exclude_id: Optional[UUID] = None) -> None:
        q = self.db.query(Staff).filter(Staff.society_id == society_id, Staff.mobile == mobile,
                                        Staff.is_active == True)  # noqa: E712
        if exclude_id is not None:
            q = q.filter(Staff.id != exclude_id)
        other = q.first()
        if other is not None:
            raise HTTPException(status_code=409,
                detail=f"{other.full_name} ({other.employee_code}) already has the mobile number {mobile}")

    def _audit(self, action, entity, entity_type, user, request=None, **kw):
        AuditService.log(db=self.db, action=action, module="staff",
                         entity_id=str(entity.id), entity_type=entity_type,
                         user=user, request=request, **kw)

    def _assert_self_or_supervisor(self, user: User, staff: Staff) -> None:
        """Attendance punch/read: a supervisor-or-above may act on any staff
        member (kiosk / on-behalf punching — the existing, tested behavior),
        but a plain staff member may only punch or view their own record.
        Without this, any authenticated staff-or-above user could check
        in/out or read the attendance history of an arbitrary staff_id."""
        role_names = {ur.role.name for ur in user.user_roles if ur.role}
        if role_names & _MANAGER_ROLES_SVC or role_names & set(_SUPERVISOR_DEPT_ACCESS.keys()):
            return
        if staff.user_id != user.id:
            raise HTTPException(status_code=403, detail="You can only manage your own attendance")

    def _check_dept_access(self, user: User, staff_department: str) -> None:
        """Raise 403 if a supervisor is not authorised to act on the given department.
        Managers/admins bypass this check entirely."""
        role_names = {ur.role.name for ur in user.user_roles if ur.role}
        if role_names & _MANAGER_ROLES_SVC:
            return
        for sup_role, allowed_depts in _SUPERVISOR_DEPT_ACCESS.items():
            if sup_role in role_names:
                if staff_department not in allowed_depts:
                    raise HTTPException(
                        status_code=403,
                        detail=f"{sup_role} cannot approve {staff_department} department attendance",
                    )
                return
        raise HTTPException(status_code=403, detail="Insufficient permissions to approve attendance")

    def _tz(self, society_id):
        society = self.db.query(Society).filter(Society.id == society_id).first()
        return zone(society.timezone if society else None)

    def _assert_manages(self, user: User, department: str, what: str) -> None:
        """A department supervisor works only with their own department's staff;
        managers, the committee and admins (anyone above a supervisor) work with all."""
        role_names = {ur.role.name for ur in user.user_roles if ur.role}
        if role_names & _MANAGER_ROLES_SVC or "Committee Member" in role_names:
            return
        supervisor_roles = [r for r in _SUPERVISOR_DEPT_ACCESS if r in role_names]
        if not supervisor_roles:
            return
        if any(department in _SUPERVISOR_DEPT_ACCESS[r] for r in supervisor_roles):
            return
        raise HTTPException(status_code=403,
                            detail=f"You can only {what} staff in your own department ({department} is not yours)")

    def _notify(self, user_id, title, body, type=NotificationType.INFO, module="staff", entity_id=None):
        if user_id:
            NotificationService.send(
                db=self.db, user_id=user_id, title=title, body=body,
                type=type, channel=NotificationChannel.IN_APP,
                module=module, entity_id=str(entity_id) if entity_id else None,
            )

    # ── Designations & Shifts ─────────────────────────────────────────────────

    def create_designation(self, data: DesignationCreate, user: User) -> StaffDesignation:
        society_id = resolve_create_society_id(user, data.society_id)
        taken = self.db.query(StaffDesignation).filter(
            StaffDesignation.society_id == society_id, StaffDesignation.is_active == True,  # noqa: E712
            StaffDesignation.department == data.department,
            func.lower(StaffDesignation.name) == data.name.lower()).first()
        if taken:
            raise HTTPException(status_code=409, detail=f"'{taken.name}' already exists in this department")
        payload = data.model_dump()
        payload["society_id"] = society_id
        return self.desg_repo.create(StaffDesignation(**payload))

    def list_designations(self, society_id: UUID) -> List[StaffDesignation]:
        return self.desg_repo.get_by_society(society_id)

    def create_shift(self, data: ShiftCreate, user: User) -> StaffShift:
        society_id = resolve_create_society_id(user, data.society_id)
        taken = self.db.query(StaffShift).filter(
            StaffShift.society_id == society_id, StaffShift.is_active == True,  # noqa: E712
            func.lower(StaffShift.name) == data.name.lower()).first()
        if taken:
            raise HTTPException(status_code=409, detail=f"A shift named '{taken.name}' already exists")
        payload = data.model_dump()
        payload["society_id"] = society_id
        return self.shift_repo.create(StaffShift(**payload))

    def list_shifts(self, society_id: UUID) -> List[StaffShift]:
        return self.shift_repo.get_by_society(society_id)

    # ── Staff CRUD ────────────────────────────────────────────────────────────

    def create_staff(self, data: StaffCreate, user: User, request=None) -> Staff:
        society_id = resolve_create_society_id(user, data.society_id)
        data.society_id = society_id
        self._assert_staff_links(society_id, data.designation_id, data.shift_id,
                                 data.reporting_manager_id, data.user_id)
        self._assert_no_reporting_loop(data.reporting_manager_id, data.user_id)
        self._assert_mobile_free(society_id, data.mobile)
        if data.email and not data.user_id and UserRepository(self.db).get_by_email(data.email, society_id=society_id):
            raise HTTPException(status_code=409,
                detail=f"A login with the email {data.email} already exists — use another email or link that user")
        code  = self.repo.next_employee_code(society_id)
        staff = Staff(**data.model_dump(), employee_code=code)
        self.repo.create(staff)  # commits + refreshes

        temp_pwd = login_message = None
        if not data.user_id:
            temp_pwd, login_message = self._provision_login(staff)

        self._audit(AuditAction.CREATE, staff, "Staff", user, request,
                    new_values={"employee_code": code, "name": data.full_name,
                                "dept": data.department.value,
                                "user_created": bool(temp_pwd or login_message)})

        if temp_pwd:
            staff.__dict__['temp_password'] = temp_pwd
        if login_message:
            staff.__dict__['login_message'] = login_message
        return staff

    def _provision_login(self, staff: Staff):
        """Give a staff member a login and return (temp_password, login_message).

        With an email, the email is the login and the temporary password is returned. Without
        one (most guards and housekeepers), the mobile number is the login, the same as a
        resident's; the message says what was created and carries the temporary password.
        The role comes from the designation, else the department."""
        role_name = self._resolve_staff_role(staff)
        if staff.email:
            temp_pwd = generate_temp_password()
            new_user = User(
                society_id           = staff.society_id,
                email                = staff.email,
                full_name            = staff.full_name,
                hashed_password      = hash_password(temp_pwd),
                status               = UserStatus.ACTIVE,
                must_change_password = True,
                terms_accepted       = False,
                setup_completed      = False,
            )
            self.db.add(new_user)
            self.db.flush()
            if role_name:
                UserRepository(self.db).assign_role(new_user, role_name)
            staff.user_id = new_user.id
            self.db.commit()
            self.db.refresh(staff)
            return temp_pwd, None
        if not role_name:
            return None, None
        login, message = provision_login_by_phone(
            self.db, society_id=staff.society_id, phone=staff.mobile,
            full_name=staff.full_name, role_name=role_name)
        staff.user_id = login.id
        self.db.commit()
        self.db.refresh(staff)
        return None, message

    def create_staff_login(self, staff_id: UUID, user: User, request=None) -> Staff:
        """Add a login to a staff member who has none (see _provision_login)."""
        staff = self._staff_or_404(staff_id, user)
        if staff.user_id:
            raise HTTPException(status_code=409, detail=f"{staff.full_name} already has a login")
        if staff.email and UserRepository(self.db).get_by_email(staff.email, society_id=staff.society_id):
            raise HTTPException(status_code=409,
                detail=f"A login with the email {staff.email} already exists — link that user instead")
        temp_pwd, login_message = self._provision_login(staff)
        if not (temp_pwd or login_message):
            raise HTTPException(status_code=422,
                detail="This person's department has no login role; set a designation first")
        self._audit(AuditAction.UPDATE, staff, "Staff", user, request, new_values={"login_created": True})
        if temp_pwd:
            staff.__dict__['temp_password'] = temp_pwd
        if login_message:
            staff.__dict__['login_message'] = login_message
        return staff

    def _resolve_staff_role(self, staff: Staff) -> Optional[str]:
        if staff.designation_id:
            desg = self.db.query(StaffDesignation).filter(
                StaffDesignation.id == staff.designation_id
            ).first()
            if desg and desg.name in _DESIGNATION_TO_ROLE:
                return _DESIGNATION_TO_ROLE[desg.name]
        return _DEPT_TO_ROLE.get(staff.department.value)

    def update_staff(self, staff_id: UUID, data: StaffUpdate, user: User, request=None) -> Staff:
        staff = self._staff_or_404(staff_id, user)
        # A field sent as null is cleared; the required ones can't be.
        patch = {k: getattr(data, k) for k in data.model_fields_set
                 if getattr(data, k) is not None or k not in _NOT_CLEARABLE}
        self._assert_staff_links(staff.society_id, patch.get("designation_id"), patch.get("shift_id"),
                                 patch.get("reporting_manager_id"))
        self._assert_no_reporting_loop(patch.get("reporting_manager_id"), staff.user_id)
        if patch.get("mobile"):
            self._assert_mobile_free(staff.society_id, patch["mobile"], exclude_id=staff.id)
        updated = self.repo.update(staff, patch)
        self._audit(AuditAction.UPDATE, updated, "Staff", user, request)
        return updated

    def get_staff(self, staff_id: UUID, user: Optional[User] = None) -> Staff:
        return self._staff_or_404(staff_id, user)

    def get_staff_by_user(self, user_id: UUID, user: Optional[User] = None) -> Staff:
        staff = self.repo.get_by_user(user_id)
        if not staff:
            raise HTTPException(status_code=404, detail="No staff profile linked to this user")
        # Another society's staff record reads as not found, like every other staff lookup.
        return self._scoped(user, staff, "Staff")

    def list_staff(self, society_id: UUID, skip=0, limit=50,
                   department: Optional[str] = None) -> List[Staff]:
        if department:
            from app.modules.staff.models.staff import StaffDepartment
            try:
                dept_enum = StaffDepartment(department)
                return self.repo.get_by_department(society_id, dept_enum)
            except ValueError:
                pass
        return self.repo.get_by_society(society_id, skip, limit)

    def list_by_department(self, society_id: UUID, dept) -> List[Staff]:
        return self.repo.get_by_department(society_id, dept)

    # ── Duty Assignment ───────────────────────────────────────────────────────

    def assign_duty(self, data: DutyCreate, assigner: User, request=None) -> DutyAssignment:
        society_id = resolve_create_society_id(assigner, data.society_id)
        staff = self._staff_or_404(data.staff_id, assigner)
        if staff.society_id != society_id:
            raise HTTPException(status_code=422, detail="That staff member is not in this society")
        self._assert_manages(assigner, staff.department.value, "assign duties to")
        self._in_society(StaffShift, data.shift_id, society_id, "Shift")
        data.society_id = society_id
        if data.checklist_template_id:
            template = self.checklist_repo.get(data.checklist_template_id)
            if not template or template.society_id != society_id:
                raise HTTPException(status_code=404, detail="Checklist template not found")
            if (template.scope or "duty") != "duty":
                raise HTTPException(status_code=422, detail=(
                    f"'{template.name}' is filled in as a {'floor-wise' if template.scope == 'floor' else 'common-area'} "
                    "form by the staff (My Duties > Checklist forms), not assigned as a duty. "
                    "Change how it is filled in on the template to assign it as a duty."))

        duty = DutyAssignment(**data.model_dump(), assigned_by=assigner.id)
        self.db.add(duty)
        self.db.flush()

        # Snapshot the template's items onto this duty so later template
        # edits never retroactively change an already-assigned checklist.
        if data.checklist_template_id:
            for item in template.items:
                self.db.add(DutyChecklistItem(
                    duty_id=duty.id, template_item_id=item.id, sequence=item.sequence,
                    title=item.title, description=item.description, is_required=item.is_required,
                ))
            self.db.flush()

        self._audit(AuditAction.CREATE, duty, "DutyAssignment", assigner, request,
                    new_values={"staff": str(data.staff_id), "duty": data.duty_name, "date": str(data.duty_date)})
        # Notify staff if linked to user
        if staff.user_id:
            self._notify(staff.user_id, "Duty Assigned",
                f"You have been assigned: {data.duty_name} on {data.duty_date}",
                type=NotificationType.ALERT, entity_id=duty.id)
        self.db.commit()
        self.db.refresh(duty)
        return duty

    def assign_duty_plan(self, data: DutyPlanCreate, assigner: User, request=None) -> DutyPlanOut:
        """One duty for several staff over a range of days (every day, or the chosen
        weekdays): one duty per staff per day, each with its own checklist copy.
        Days a staff member is on approved leave, or already has the same duty, are
        skipped and reported. Done when planned, not by a scheduler, so a week's or a
        month's rounds can be printed and handed out ahead."""
        society_id = resolve_create_society_id(assigner, data.society_id)
        self._in_society(StaffShift, data.shift_id, society_id, "Shift")
        template = None
        if data.checklist_template_id:
            template = self.checklist_repo.get(data.checklist_template_id)
            if not template or template.society_id != society_id:
                raise HTTPException(status_code=404, detail="Checklist template not found")
            if (template.scope or "duty") != "duty":
                raise HTTPException(status_code=422, detail=(
                    f"'{template.name}' is filled in as a {'floor-wise' if template.scope == 'floor' else 'common-area'} "
                    "form by the staff (My Duties > Checklist forms), not assigned as a duty. "
                    "Change how it is filled in on the template to assign it as a duty."))

        staff_rows = []
        for staff_id in data.staff_ids:
            staff = self._staff_or_404(staff_id, assigner)
            if staff.society_id != society_id:
                raise HTTPException(status_code=422, detail=f"{staff.full_name} is not in this society")
            self._assert_manages(assigner, staff.department.value, "assign duties to")
            staff_rows.append(staff)

        last = data.to_date or data.from_date
        days = [data.from_date + timedelta(days=n) for n in range((last - data.from_date).days + 1)]
        if data.weekdays:
            days = [d for d in days if d.weekday() in data.weekdays]
        if not days:
            raise HTTPException(status_code=422, detail="None of the days in that range fall on the chosen weekdays")
        if len(days) * len(staff_rows) > MAX_PLAN_DUTIES:
            raise HTTPException(
                status_code=422,
                detail=f"That makes {len(days) * len(staff_rows)} duties; at most {MAX_PLAN_DUTIES} at a time. "
                       "Choose fewer staff or days.")

        series_id = uuid.uuid4()
        skipped: List[DutyPlanSkip] = []
        created: List[DutyAssignment] = []
        per_staff: dict = {}
        for staff in staff_rows:
            on_leave = self.leave_repo.approved_on(staff.id, days[0], days[-1])
            for day in days:
                reason = None
                if staff.status in (StaffStatus.TERMINATED, StaffStatus.INACTIVE):
                    reason = f"Staff member is {staff.status.value}"
                elif any(lv.from_date <= day <= lv.to_date for lv in on_leave):
                    reason = "On approved leave"
                elif self.duty_repo.exists(staff.id, day, data.duty_name):
                    reason = "Already has this duty on that day"
                if reason:
                    skipped.append(DutyPlanSkip(staff_id=staff.id, staff_name=staff.full_name,
                                                duty_date=day, reason=reason))
                    continue
                duty = DutyAssignment(
                    society_id=society_id, staff_id=staff.id, shift_id=data.shift_id, assigned_by=assigner.id,
                    duty_name=data.duty_name, description=data.description, location=data.location,
                    duty_date=day, start_time=data.start_time, end_time=data.end_time,
                    is_recurring=len(days) > 1, notes=data.notes,
                    checklist_template_id=data.checklist_template_id, series_id=series_id)
                self.db.add(duty)
                self.db.flush()
                if template:
                    for item in template.items:
                        self.db.add(DutyChecklistItem(
                            duty_id=duty.id, template_item_id=item.id, sequence=item.sequence,
                            title=item.title, description=item.description, is_required=item.is_required))
                created.append(duty)
                per_staff.setdefault(staff.id, []).append(day)

        if created:
            self._audit(AuditAction.CREATE, created[0], "DutyAssignment", assigner, request,
                        new_values={"plan": data.duty_name, "series": str(series_id), "duties": len(created),
                                    "staff": len(per_staff), "from": str(created[0].duty_date),
                                    "to": str(created[-1].duty_date)})
            for staff in staff_rows:
                got = per_staff.get(staff.id)
                if got and staff.user_id:
                    when = f"on {got[0]:%d %b}" if len(got) == 1 else \
                        f"on {len(got)} days from {min(got):%d %b} to {max(got):%d %b}"
                    self._notify(staff.user_id, "Duty Assigned", f"You have been assigned: {data.duty_name} {when}",
                                 type=NotificationType.ALERT, entity_id=series_id)
        self.db.commit()
        return DutyPlanOut(
            series_id=series_id if created else None, created=len(created), skipped=skipped,
            first_date=min(d.duty_date for d in created) if created else None,
            last_date=max(d.duty_date for d in created) if created else None)

    @staticmethod
    def _has_work_recorded(duty: DutyAssignment) -> bool:
        return duty.is_completed or any(i.is_completed for i in duty.checklist_items)

    def _cancel(self, duty: DutyAssignment, user: User, request, notify: bool = True) -> None:
        duty.is_active = False
        self._audit(AuditAction.DELETE, duty, "DutyAssignment", user, request,
                    old_values={"duty": duty.duty_name, "date": str(duty.duty_date), "staff": str(duty.staff_id)})
        staff = duty.staff
        if notify and staff and staff.user_id:
            self._notify(staff.user_id, "Duty Cancelled",
                         f"Your duty '{duty.duty_name}' on {duty.duty_date:%d %b} has been cancelled",
                         type=NotificationType.INFO, entity_id=duty.id)

    def cancel_duty(self, duty_id: UUID, user: User, request=None) -> DutyCancelOut:
        """Remove a duty that nobody has started. One with work already recorded stays: it is the record."""
        duty = self._duty_or_404(duty_id, user)
        self._assert_manages(user, self._staff_or_404(duty.staff_id).department.value, "cancel duties of")
        if self._has_work_recorded(duty):
            raise HTTPException(status_code=409,
                                detail=f"'{duty.duty_name}' already has work recorded on it, so it can't be cancelled")
        self._cancel(duty, user, request)
        self.db.commit()
        return DutyCancelOut(cancelled=1)

    def cancel_duty_series(self, series_id: UUID, from_date: Optional[date], user: User, request=None,
                           staff_id: Optional[UUID] = None) -> DutyCancelOut:
        """Cancel the rest of a plan: its duties from [from_date] (today by default) that nobody has
        started, for everyone in the plan or just [staff_id]. Earlier days, started ones and, for a
        supervisor, other departments' stay."""
        query = self.db.query(DutyAssignment).filter(
            DutyAssignment.series_id == series_id, DutyAssignment.is_active == True)  # noqa: E712
        if staff_id:
            query = query.filter(DutyAssignment.staff_id == staff_id)
        rows = query.all()
        if not rows:
            raise HTTPException(status_code=404, detail="Duty plan not found")
        for r in rows:
            self._scoped(user, r, "Duty plan")
        start = from_date or local_today(self._tz(rows[0].society_id))
        cancelled = kept = 0
        notified = set()
        for duty in sorted(rows, key=lambda d: d.duty_date):
            if duty.duty_date < start:
                continue
            try:
                self._assert_manages(user, duty.staff.department.value, "cancel duties of")
            except HTTPException:
                kept += 1
                continue
            if self._has_work_recorded(duty):
                kept += 1
                continue
            self._cancel(duty, user, request, notify=duty.staff_id not in notified)
            notified.add(duty.staff_id)
            cancelled += 1
        self.db.commit()
        return DutyCancelOut(cancelled=cancelled, kept=kept)

    def record_paper_sheet(self, data: PaperSheetEntry, user: User, request=None) -> dict:
        """A supervisor enters what the staff member ticked and wrote on the printed sheet:
        the checklist items, whether the duty was completed, and the in/out times. Every item
        keeps who entered it and that it came from paper."""
        staff = self._staff_or_404(data.staff_id, user)
        self._assert_manages(user, staff.department.value, "enter sheets for")
        tz = self._tz(staff.society_id)

        # Check everything before writing anything.
        plan = []
        for entry in data.duties:
            duty = self._duty_or_404(entry.duty_id, user)
            if duty.staff_id != staff.id:
                raise HTTPException(status_code=422, detail="That duty belongs to another staff member")
            if duty.duty_date != data.sheet_date:
                raise HTTPException(
                    status_code=422,
                    detail=f"'{duty.duty_name}' is for {duty.duty_date:%d %b %Y}, not {data.sheet_date:%d %b %Y}")
            if duty.verified_at:
                raise HTTPException(status_code=409, detail=f"'{duty.duty_name}' is already verified and can't be changed")
            items = {i.id: i for i in duty.checklist_items}
            states = {i.id: i.is_completed for i in duty.checklist_items}
            for it in entry.items:
                if it.item_id not in items:
                    raise HTTPException(status_code=404, detail=f"A checklist item isn't on '{duty.duty_name}'")
                states[it.item_id] = it.is_completed
            if entry.mark_complete and not duty.is_completed:
                open_required = [i.title for i in duty.checklist_items if i.is_required and not states[i.id]]
                if open_required:
                    raise HTTPException(
                        status_code=409,
                        detail=f"Tick all required items before completing '{duty.duty_name}': {', '.join(open_required)}")
            plan.append((duty, entry, items))

        attendance = None
        if data.check_in or data.check_out or data.attendance_status is not None:
            attendance = self._record_paper_attendance(staff, data, tz, user, request)

        now = datetime.utcnow()
        duties = []
        for duty, entry, items in plan:
            for it in entry.items:
                row = items[it.item_id]
                row.is_completed = it.is_completed
                row.completed_at = now if it.is_completed else None
                row.completed_by = user.id if it.is_completed else None
                row.entered_from_paper = True
                if it.notes is not None:
                    row.notes = it.notes
            if entry.mark_complete and not duty.is_completed:
                duty.is_completed = True
                duty.completed_at = now
                duty.completed_by = user.id
                duty.completion_source = "paper"
            if entry.items or entry.mark_complete:
                self._audit(AuditAction.UPDATE, duty, "DutyAssignment", user, request,
                            new_values={"from_paper": True, "items": len(entry.items),
                                        "completed": bool(entry.mark_complete)})
            duties.append(duty)
        self.db.commit()
        for d in duties:
            self.db.refresh(d)
        if attendance is not None:
            self.db.refresh(attendance)
        return {"attendance": attendance, "duties": duties}

    def _record_paper_attendance(self, staff: Staff, data: PaperSheetEntry, tz, user: User, request) -> StaffAttendance:
        status = data.attendance_status or AttendanceStatus.PRESENT
        has_times = status in (AttendanceStatus.PRESENT, AttendanceStatus.HALF_DAY, AttendanceStatus.OVERTIME)
        in_utc = out_utc = None
        if has_times and data.check_in:
            in_utc = local_to_utc_naive(data.sheet_date, data.check_in, tz)
            if data.check_out:
                # An out time at or before the in time is the next morning (a night shift).
                out_day = data.sheet_date + timedelta(days=1 if data.check_out <= data.check_in else 0)
                out_utc = local_to_utc_naive(out_day, data.check_out, tz)
                hours = (out_utc - in_utc).total_seconds() / 3600
                if hours > LONGEST_SHIFT_HOURS:
                    raise HTTPException(status_code=422, detail=(
                        f"Those times make a shift of {hours:.0f} hours. "
                        "Check the in and out times (an out time before the in time means the next morning)."))

        now = datetime.utcnow()
        rec = self.att_repo.get_today(staff.id, data.sheet_date)
        creating = rec is None
        if creating:
            rec = StaffAttendance(society_id=staff.society_id, staff_id=staff.id, attendance_date=data.sheet_date)
            self.db.add(rec)
        rec.status = status
        rec.check_in_time = in_utc
        rec.check_out_time = out_utc
        if in_utc and out_utc:
            rec.working_hours = round((out_utc - in_utc).total_seconds() / 3600, 2)
            rec.overtime_hours = round(rec.working_hours - STANDARD_SHIFT_HOURS, 2) \
                if rec.working_hours > STANDARD_SHIFT_HOURS else None
        else:
            rec.working_hours = None
            rec.overtime_hours = None
        rec.is_manual_entry = True
        rec.marked_by = user.id
        rec.is_approved = True
        rec.approved_by = user.id
        rec.approved_at = now
        rec.approval_notes = "Entered from the printed sheet"
        rec.is_checkout_approved = bool(out_utc)
        rec.checkout_approved_by = user.id if out_utc else None
        rec.checkout_approved_at = now if out_utc else None
        if data.notes:
            rec.notes = data.notes
        self.db.flush()
        self._audit(AuditAction.CREATE if creating else AuditAction.UPDATE, rec, "StaffAttendance", user, request,
                    new_values={"from_paper": True, "staff_id": str(staff.id), "date": str(data.sheet_date),
                                "status": status.value})
        return rec

    def complete_duty(self, duty_id: UUID, user: User) -> DutyAssignment:
        duty = self._duty_or_404(duty_id, user)
        self._assert_self_or_supervisor(user, self._staff_or_404(duty.staff_id))
        if duty.is_completed: raise HTTPException(status_code=409, detail="Duty already completed")
        incomplete_required = [
            i.title for i in duty.checklist_items if i.is_required and not i.is_completed
        ]
        if incomplete_required:
            raise HTTPException(
                status_code=409,
                detail=f"Complete all required checklist items first: {', '.join(incomplete_required)}",
            )
        duty.is_completed = True
        duty.completed_at = datetime.utcnow()
        duty.completed_by = user.id
        duty.completion_source = "app"
        self.db.commit()
        self.db.refresh(duty)
        return duty

    # ── Printable duty sheets ─────────────────────────────────────────────────

    def duty_sheet_pages(self, society_id: UUID, from_date: date, to_date: date,
                         staff_id: Optional[UUID] = None, department: Optional[str] = None) -> List[dict]:
        """One sheet per staff member per day that has duties, in date then name order."""
        if to_date < from_date:
            raise HTTPException(status_code=422, detail="The last day can't be before the first day")
        if (to_date - from_date).days > 6:
            raise HTTPException(status_code=422, detail="Print at most 7 days of sheets at a time")
        dept = None
        if department:
            try:
                dept = StaffDepartment(department)
            except ValueError:
                raise HTTPException(status_code=400, detail=f"Unknown department: {department}")
        duties = self.duty_repo.for_sheet(society_id, from_date, to_date, staff_id, dept)
        pages: dict = {}
        for duty in duties:
            page = pages.setdefault((duty.duty_date, duty.staff_id),
                                    {"staff": duty.staff, "date": duty.duty_date, "duties": []})
            page["duties"].append(duty)
        if not pages:
            raise HTTPException(status_code=404, detail="No duties are assigned for that day, so there is nothing to print")
        return list(pages.values())

    def duty_sheet_pages_for_staff(self, staff_id: UUID, from_date: date, to_date: date, user: User) -> List[dict]:
        staff = self._staff_or_404(staff_id, user)
        self._assert_self_or_supervisor(user, staff)
        if staff.user_id != user.id:
            self._assert_manages(user, staff.department.value, "print sheets for")
        return self.duty_sheet_pages(staff.society_id, from_date, to_date, staff_id=staff.id)

    def floor_wings(self, society_id: UUID, wing_id: Optional[UUID] = None) -> List[dict]:
        """The floors of each wing, ready for a floor-wise sheet: [{"label": "Wing A", "floors": [...]}].
        Uses the floors entered under Structure; a wing with none falls back to 1..total floors."""
        from app.models.floor import Floor
        from app.models.wing import Wing
        q = self.db.query(Wing).filter(Wing.society_id == society_id, Wing.is_active == True, Wing.deleted_at.is_(None))
        if wing_id:
            q = q.filter(Wing.id == wing_id)
        wings = q.order_by(Wing.name).all()
        if wing_id and not wings:
            raise HTTPException(status_code=404, detail="Wing not found")

        def label(floor) -> str:
            if floor.floor_name:
                return floor.floor_name
            return "Ground" if floor.floor_number == 0 else f"Floor {floor.floor_number}"

        out = []
        for wing in wings:
            floors = self.db.query(Floor).filter(Floor.wing_id == wing.id, Floor.is_active == True) \
                .order_by(Floor.floor_number).all()
            names = [label(f) for f in floors] or [f"Floor {n}" for n in range(1, (wing.total_floors or 0) + 1)]
            if names:
                out.append({"label": wing.name, "floors": names})
        if not out:
            raise HTTPException(status_code=422, detail="This society has no floors yet. Add the wings and floors "
                                                        "under Structure first, then print the floor-wise sheet.")
        return out

    def society_for_print(self, society_id: UUID):
        return self.db.query(Society).filter(Society.id == society_id).first()

    def zone_for(self, society_id: UUID):
        return self._tz(society_id)

    # ── Duty Checklist ────────────────────────────────────────────────────────

    def get_duty_checklist(self, duty_id: UUID, user: Optional[User] = None) -> List[DutyChecklistItem]:
        duty = self._duty_or_404(duty_id, user)
        if user is not None:
            self._assert_self_or_supervisor(user, self._staff_or_404(duty.staff_id))
        return duty.checklist_items

    def complete_checklist_item(
        self, duty_id: UUID, item_id: UUID, data: DutyChecklistItemCompleteRequest, user: User,
    ) -> DutyChecklistItem:
        duty = self._duty_or_404(duty_id, user)
        self._assert_self_or_supervisor(user, self._staff_or_404(duty.staff_id))

        item = next((i for i in duty.checklist_items if i.id == item_id), None)
        if not item:
            raise HTTPException(status_code=404, detail="Checklist item not found on this duty")

        item.is_completed = data.is_completed
        item.completed_at = datetime.utcnow() if data.is_completed else None
        item.completed_by = user.id if data.is_completed else None
        item.entered_from_paper = False
        if data.notes is not None:
            item.notes = data.notes
        self.db.commit()
        self.db.refresh(item)
        return item

    # ── Checklist Templates ───────────────────────────────────────────────────

    def create_checklist_template(self, data: ChecklistTemplateCreate, user: User) -> ChecklistTemplate:
        society_id = resolve_create_society_id(user, data.society_id)
        taken = self.db.query(ChecklistTemplate).filter(
            ChecklistTemplate.society_id == society_id, ChecklistTemplate.is_active == True,  # noqa: E712
            ChecklistTemplate.department == data.department,
            func.lower(ChecklistTemplate.name) == data.name.lower()).first()
        if taken:
            raise HTTPException(status_code=409, detail=f"A template named '{taken.name}' already exists for this department")
        template = ChecklistTemplate(
            society_id=society_id, department=data.department,
            name=data.name, description=data.description, scope=data.scope, created_by=user.id,
        )
        self.db.add(template)
        self.db.flush()
        for idx, item in enumerate(data.items):
            self.db.add(ChecklistTemplateItem(
                template_id=template.id, sequence=item.sequence or idx,
                title=item.title, description=item.description, is_required=item.is_required,
            ))
        self.db.commit()
        self.db.refresh(template)
        return template

    def list_checklist_templates(self, society_id: UUID, department=None) -> List[ChecklistTemplate]:
        dept_enum = None
        if department:
            try:
                dept_enum = StaffDepartment(department)
            except ValueError:
                raise HTTPException(status_code=400, detail=f"Unknown department: {department}")
        return self.checklist_repo.get_by_society(society_id, dept_enum)

    def standard_checklists(self, society_id: UUID) -> List[dict]:
        """The ready-made checklists, each marked with whether the society already has one by that name."""
        from app.modules.staff.services.standard_checklists import STANDARD_CHECKLISTS
        have = {(t.department.value, t.name.lower()) for t in self.checklist_repo.get_by_society(society_id)}
        return [{
            "code": c["code"], "department": c["department"], "name": c["name"], "description": c["description"],
            "item_count": len(c["items"]), "required_count": sum(1 for i in c["items"] if i[2]),
            "items": [{"title": t, "description": d, "is_required": r} for t, d, r in c["items"]],
            "already_added": (c["department"], c["name"].lower()) in have,
        } for c in STANDARD_CHECKLISTS]

    def load_standard_checklists(self, society_id: UUID, codes: List[str], user: User) -> List[ChecklistTemplate]:
        """Copy the chosen standard checklists into the society's templates, skipping any it already has."""
        from app.modules.staff.services.standard_checklists import BY_CODE
        society_id = resolve_create_society_id(user, society_id)
        unknown = [c for c in codes if c not in BY_CODE]
        if unknown:
            raise HTTPException(status_code=422, detail=f"Unknown standard checklist: {', '.join(unknown)}")
        have = {(t.department.value, t.name.lower()) for t in self.checklist_repo.get_by_society(society_id)}
        added: List[ChecklistTemplate] = []
        for code in dict.fromkeys(codes):
            c = BY_CODE[code]
            if (c["department"], c["name"].lower()) in have:
                continue
            template = ChecklistTemplate(
                society_id=society_id, department=StaffDepartment(c["department"]),
                name=c["name"], description=c["description"], created_by=user.id)
            self.db.add(template)
            self.db.flush()
            for idx, (title, description, required) in enumerate(c["items"]):
                self.db.add(ChecklistTemplateItem(
                    template_id=template.id, sequence=idx, title=title,
                    description=description, is_required=required))
            added.append(template)
        self.db.commit()
        for t in added:
            self.db.refresh(t)
        return added

    def get_checklist_template(self, template_id: UUID, user: Optional[User] = None) -> ChecklistTemplate:
        template = self.checklist_repo.get(template_id)
        if not template:
            raise HTTPException(status_code=404, detail="Checklist template not found")
        return self._scoped(user, template, "Checklist template")

    def update_checklist_template(
        self, template_id: UUID, data: ChecklistTemplateUpdate, user: User,
    ) -> ChecklistTemplate:
        template = self.get_checklist_template(template_id, user)
        if data.name is not None:
            taken = self.db.query(ChecklistTemplate).filter(
                ChecklistTemplate.society_id == template.society_id, ChecklistTemplate.is_active == True,  # noqa: E712
                ChecklistTemplate.department == (data.department or template.department),
                func.lower(ChecklistTemplate.name) == data.name.lower(),
                ChecklistTemplate.id != template.id).first()
            if taken:
                raise HTTPException(status_code=409, detail=f"A template named '{taken.name}' already exists for this department")
            template.name = data.name
        if data.description is not None:
            template.description = data.description
        if data.department is not None:
            template.department = data.department
        if data.scope is not None:
            template.scope = data.scope
        if data.items is not None:
            for item in list(template.items):
                self.db.delete(item)
            self.db.flush()
            for idx, item in enumerate(data.items):
                self.db.add(ChecklistTemplateItem(
                    template_id=template.id, sequence=item.sequence or idx,
                    title=item.title, description=item.description, is_required=item.is_required,
                ))
        self.db.commit()
        self.db.refresh(template)
        return template

    def delete_checklist_template(self, template_id: UUID, user: Optional[User] = None) -> None:
        template = self.get_checklist_template(template_id, user)
        self.checklist_repo.soft_delete(template)

    def verify_duty(self, duty_id: UUID, data: DutyVerifyRequest, verifier: User) -> DutyAssignment:
        duty = self._duty_or_404(duty_id, verifier)
        self._assert_manages(verifier, self._staff_or_404(duty.staff_id).department.value, "verify duties of")
        if not duty.is_completed: raise HTTPException(status_code=409, detail="Duty not yet completed")
        duty.verified_by = verifier.id
        duty.verified_at = datetime.utcnow()
        if data.notes: duty.notes = data.notes
        self._audit(AuditAction.APPROVE, duty, "DutyAssignment", verifier)
        self.db.commit()
        self.db.refresh(duty)
        return duty

    def get_duties_by_date(self, society_id: UUID, duty_date: date) -> List[DutyAssignment]:
        return self.duty_repo.get_by_society_date(society_id, duty_date)

    def get_my_duties(self, staff_id: UUID, user: Optional[User] = None,
                      from_date: Optional[date] = None, to_date: Optional[date] = None) -> List[DutyAssignment]:
        staff = self._staff_or_404(staff_id, user)
        if user is not None:
            self._assert_self_or_supervisor(user, staff)
        return self.duty_repo.get_by_staff(staff_id, from_date=from_date, to_date=to_date)

    # ── Attendance ────────────────────────────────────────────────────────────

    def check_in(self, staff_id: UUID, data: AttendanceCheckIn,
                 user: User, request=None) -> StaffAttendance:
        staff = self._staff_or_404(staff_id, user)
        self._assert_self_or_supervisor(user, staff)
        tz = self._tz(staff.society_id)
        today = local_today(tz)
        existing = self.att_repo.get_today(staff_id, today)
        if existing:
            raise HTTPException(status_code=409,
                detail=f"Attendance already marked for today (status: {existing.status.value})")
        still_in = self.att_repo.get_open(staff_id, datetime.utcnow() - OPEN_PUNCH_WINDOW)
        if still_in:
            raise HTTPException(status_code=409, detail=(
                f"Still checked in since {to_local(still_in.check_in_time, tz):%d %b, %H:%M}. "
                "Check out first."))
        # Where the phone is (when the society checks location): refused here if the society blocks, else recorded below.
        geo = AttendanceGeoService(self.db)
        verdict = geo.enforce(staff.society_id, data.location.model_dump() if data.location else None)
        att = StaffAttendance(
            society_id=staff.society_id,
            staff_id=staff_id,
            attendance_date=today,
            status=AttendanceStatus.PRESENT,
            check_in_time=datetime.utcnow(),
            marked_by=user.id,
            notes=data.notes,
        )
        self.att_repo.create(att)
        geo.record(staff.society_id, att.id, "in", verdict)
        self.db.commit()
        self.db.refresh(att)
        self._audit(AuditAction.CREATE, att, "StaffAttendance", user, request,
                    new_values={"staff_id": str(staff_id), "date": str(today), "status": "present"})
        return att

    def check_out(self, staff_id: UUID, data: AttendanceCheckOut,
                  user: User, request=None) -> StaffAttendance:
        staff = self._staff_or_404(staff_id, user)
        self._assert_self_or_supervisor(user, staff)
        # The punch-in still open, which for a night shift began yesterday.
        att = self.att_repo.get_open(staff_id, datetime.utcnow() - OPEN_PUNCH_WINDOW)
        if not att:
            today_rec = self.att_repo.get_today(staff_id, local_today(self._tz(staff.society_id)))
            if today_rec and today_rec.check_out_time:
                raise HTTPException(status_code=409, detail="Already checked out today")
            raise HTTPException(status_code=404, detail="No check-in found for today")

        geo = AttendanceGeoService(self.db)
        verdict = geo.enforce(staff.society_id, data.location.model_dump() if data.location else None)
        att.check_out_time = datetime.utcnow()
        # Compute working hours
        delta = att.check_out_time - att.check_in_time
        att.working_hours = round(delta.total_seconds() / 3600, 2)
        # Overtime: anything beyond 8h standard shift (payroll-ready)
        if att.working_hours > STANDARD_SHIFT_HOURS:
            att.overtime_hours = round(att.working_hours - STANDARD_SHIFT_HOURS, 2)
        if data.notes: att.notes = (att.notes or "") + f" | Checkout: {data.notes}"
        geo.record(staff.society_id, att.id, "out", verdict)

        self.db.commit()
        self.db.refresh(att)
        self._audit(AuditAction.UPDATE, att, "StaffAttendance", user, request,
                    new_values={"working_hours": att.working_hours, "overtime_hours": att.overtime_hours})
        return att

    def manual_attendance(self, data: AttendanceManualEntry, user: User) -> StaffAttendance:
        staff = self._staff_or_404(data.staff_id, user)
        if data.society_id != staff.society_id:
            raise HTTPException(status_code=422, detail="That staff member is not in this society")
        # A time typed without a zone is the society's own clock; the database holds UTC.
        tz = self._tz(staff.society_id)

        def stored(dt):
            if dt is None:
                return None
            return utc_naive(dt if dt.tzinfo else dt.replace(tzinfo=tz))

        check_in, check_out = stored(data.check_in_time), stored(data.check_out_time)
        existing = self.att_repo.get_today(data.staff_id, data.attendance_date)
        if existing:
            # Update existing
            existing.status = data.status
            if check_in:  existing.check_in_time  = check_in
            if check_out: existing.check_out_time = check_out
            existing.is_manual_entry = True
            existing.marked_by = user.id
            existing.notes = data.notes
            self.db.commit()
            self.db.refresh(existing)
            return existing
        fields = data.model_dump()
        fields["check_in_time"], fields["check_out_time"] = check_in, check_out
        att = StaffAttendance(**fields, marked_by=user.id, is_manual_entry=True)
        return self.att_repo.create(att)

    def get_attendance(self, staff_id: UUID, user: User, skip=0, limit=50) -> List[StaffAttendance]:
        staff = self._staff_or_404(staff_id, user)
        self._assert_self_or_supervisor(user, staff)
        return self.att_repo.get_by_staff(staff_id, skip, limit)

    def get_daily_attendance(self, society_id: UUID, att_date: date) -> List[StaffAttendance]:
        return self.att_repo.get_by_society_date(society_id, att_date)

    def get_pending_attendance(self, society_id: UUID) -> List[StaffAttendance]:
        return self.att_repo.get_pending(society_id)

    def get_pending_attendance_for_supervisor(
        self, society_id: UUID, department: Optional[str] = None
    ) -> List[StaffAttendance]:
        return self.att_repo.get_pending_by_dept(society_id, department)

    def get_pending_checkout_approvals(
        self, society_id: UUID, department: Optional[str] = None
    ) -> List[StaffAttendance]:
        return self.att_repo.get_pending_checkout(society_id, department)

    @staticmethod
    def supervised_departments(user: User) -> Optional[set]:
        """The departments a user is limited to, or None for no limit: a department supervisor
        sees their role's departments (a Housekeeping Supervisor also covers gym, gardening and
        amenities); managers, the committee and admins see all."""
        role_names = {ur.role.name for ur in user.user_roles if ur.role}
        if role_names & _MANAGER_ROLES_SVC or "Committee Member" in role_names:
            return None
        mine = [d for r, d in _SUPERVISOR_DEPT_ACCESS.items() if r in role_names]
        return set().union(*mine) if mine else None

    def get_attendance_summary(self, society_id: UUID, att_date: date, departments: Optional[set] = None) -> dict:
        records    = self.att_repo.get_by_society_date(society_id, att_date)
        staff_list = self.repo.get_by_society(society_id, skip=0, limit=500)
        if departments is not None:
            staff_list = [s for s in staff_list if s.department.value in departments]
        staff_map  = {s.id: s for s in staff_list}
        if departments is not None:
            records = [r for r in records if r.staff_id in staff_map]
        total_staff = len(staff_list)

        present  = 0
        late     = 0
        pending_checkin  = 0
        pending_checkout = 0
        dept_map: dict = {}

        LATE_THRESHOLD_MINUTES = 30
        tz = self._tz(society_id)

        for r in records:
            if r.check_in_time is not None:
                present += 1
                # Late detection: the punch-in on the society's clock against the shift's start
                st = staff_map.get(r.staff_id)
                if st and st.shift_id and st.shift:
                    shift_dt = datetime.combine(att_date, st.shift.start_time, tzinfo=tz)
                    # For overnight shifts the start on att_date is correct
                    if to_local(r.check_in_time, tz) > shift_dt + timedelta(minutes=LATE_THRESHOLD_MINUTES):
                        late += 1

            if not r.is_approved:
                pending_checkin += 1
            if r.check_out_time and not r.is_checkout_approved:
                pending_checkout += 1

            # dept breakdown
            st = staff_map.get(r.staff_id)
            dept = st.department.value if st else "unknown"
            if dept not in dept_map:
                dept_map[dept] = {"present": 0, "absent": 0, "late": 0}
            dept_map[dept]["present"] += 1
            if st and st.shift and r.check_in_time:
                pass  # late per dept could be added later

        absent = total_staff - present

        return {
            "date": str(att_date),
            "total_staff": total_staff,
            "present": present,
            "absent": absent,
            "late": late,
            "pending_checkin_approval": pending_checkin,
            "pending_checkout_approval": pending_checkout,
            "department_breakdown": dept_map,
        }

    def approve_attendance(self, attendance_id: UUID, data: AttendanceApprovalRequest,
                           user: User, request=None) -> StaffAttendance:
        attendance = self.att_repo.get(attendance_id)
        if not attendance:
            raise HTTPException(status_code=404, detail="Attendance record not found")
        if user.society_id and str(attendance.society_id) != str(user.society_id):
            raise HTTPException(status_code=403, detail="Cannot approve attendance from another society")
        staff = self.repo.get(attendance.staff_id)
        if staff:
            self._check_dept_access(user, staff.department.value)
        if attendance.is_approved:
            raise HTTPException(status_code=409, detail="Attendance record already approved")

        attendance.is_approved = True
        attendance.approved_by = user.id
        attendance.approved_at = datetime.utcnow()
        if data.notes:
            attendance.approval_notes = data.notes

        self._audit(AuditAction.APPROVE, attendance, "StaffAttendance", user, request,
                    new_values={"approval_status": "approved"})
        self.db.commit()
        self.db.refresh(attendance)
        return attendance

    def approve_checkout(self, attendance_id: UUID, data: AttendanceCheckoutApprovalRequest,
                         user: User, request=None) -> StaffAttendance:
        attendance = self.att_repo.get(attendance_id)
        if not attendance:
            raise HTTPException(status_code=404, detail="Attendance record not found")
        if user.society_id and str(attendance.society_id) != str(user.society_id):
            raise HTTPException(status_code=403, detail="Cannot approve attendance from another society")
        staff = self.repo.get(attendance.staff_id)
        if staff:
            self._check_dept_access(user, staff.department.value)
        if not attendance.check_out_time:
            raise HTTPException(status_code=409, detail="Staff has not checked out yet")
        if attendance.is_checkout_approved:
            raise HTTPException(status_code=409, detail="Checkout already approved")

        attendance.is_checkout_approved    = True
        attendance.checkout_approved_by    = user.id
        attendance.checkout_approved_at    = datetime.utcnow()
        if data.notes:
            attendance.checkout_approval_notes = data.notes

        self._audit(AuditAction.APPROVE, attendance, "StaffAttendance", user, request,
                    new_values={"checkout_approval_status": "approved"})
        self.db.commit()
        self.db.refresh(attendance)
        return attendance

    def reject_attendance(self, attendance_id: UUID, reason: Optional[str],
                          user: User, request=None) -> StaffAttendance:
        """Reject a pending punch-in. Deactivates the attendance record so staff
        can check in again. Stores rejection reason in approval_notes."""
        attendance = self.att_repo.get(attendance_id)
        if not attendance:
            raise HTTPException(status_code=404, detail="Attendance record not found")
        if user.society_id and str(attendance.society_id) != str(user.society_id):
            raise HTTPException(status_code=403, detail="Cannot reject attendance from another society")
        staff = self.repo.get(attendance.staff_id)
        if staff:
            self._check_dept_access(user, staff.department.value)
        if attendance.is_approved:
            raise HTTPException(status_code=409, detail="Attendance already approved — cannot reject")

        attendance.approval_notes = f"REJECTED by {user.email}: {reason or 'No reason given'}"
        attendance.is_active      = False
        self._audit(AuditAction.UPDATE, attendance, "StaffAttendance", user, request,
                    new_values={"approval_status": "rejected", "reason": reason})
        self.db.commit()
        self.db.refresh(attendance)
        return attendance

    def reject_checkout(self, attendance_id: UUID, reason: Optional[str],
                        user: User, request=None) -> StaffAttendance:
        """Reject a pending punch-out. Clears checkout fields so staff can
        re-check-out with a corrected timestamp."""
        attendance = self.att_repo.get(attendance_id)
        if not attendance:
            raise HTTPException(status_code=404, detail="Attendance record not found")
        if user.society_id and str(attendance.society_id) != str(user.society_id):
            raise HTTPException(status_code=403, detail="Cannot reject attendance from another society")
        staff = self.repo.get(attendance.staff_id)
        if staff:
            self._check_dept_access(user, staff.department.value)
        if not attendance.check_out_time:
            raise HTTPException(status_code=409, detail="No checkout recorded — nothing to reject")
        if attendance.is_checkout_approved:
            raise HTTPException(status_code=409, detail="Checkout already approved — cannot reject")

        attendance.checkout_approval_notes = f"REJECTED by {user.email}: {reason or 'No reason given'}"
        attendance.check_out_time          = None
        attendance.working_hours           = None
        attendance.overtime_hours          = None
        self._audit(AuditAction.UPDATE, attendance, "StaffAttendance", user, request,
                    new_values={"checkout_status": "rejected", "reason": reason})
        self.db.commit()
        self.db.refresh(attendance)
        return attendance

    # ── Tasks ─────────────────────────────────────────────────────────────────

    def create_task(self, data: TaskCreate, assigner: User, request=None) -> StaffTask:
        society_id = resolve_create_society_id(assigner, data.society_id)
        staff = self._staff_or_404(data.staff_id, assigner)
        if staff.society_id != society_id:
            raise HTTPException(status_code=422, detail="That staff member is not in this society")
        data.society_id = society_id
        task = StaffTask(**data.model_dump(), assigned_by=assigner.id)
        self.db.add(task)
        self.db.flush()
        self._audit(AuditAction.CREATE, task, "StaffTask", assigner, request,
                    new_values={"title": data.title, "staff": str(data.staff_id)})
        if staff.user_id:
            self._notify(staff.user_id, "New Task Assigned",
                f"Task: {data.title}. Due: {data.due_date or 'ASAP'}",
                type=NotificationType.ALERT, entity_id=task.id)
        self.db.commit()
        self.db.refresh(task)
        return task

    def update_task_status(self, task_id: UUID, data: TaskStatusUpdate,
                           user: User, request=None) -> StaffTask:
        task = self._task_or_404(task_id, user)
        self._assert_self_or_supervisor(user, self._staff_or_404(task.staff_id))
        allowed = TASK_TRANSITIONS.get(task.status, set())
        if data.status not in allowed:
            raise HTTPException(status_code=409,
                detail=f"Cannot transition task from '{task.status.value}' to '{data.status.value}'")

        prev = task.status
        task.status = data.status
        now = datetime.utcnow()

        if data.status == TaskStatus.ACKNOWLEDGED: task.acknowledged_at = now
        elif data.status == TaskStatus.IN_PROGRESS: task.started_at = now
        elif data.status == TaskStatus.COMPLETED:
            task.completed_at = now
            if data.completion_notes: task.completion_notes = data.completion_notes
        elif data.status == TaskStatus.VERIFIED:
            task.verified_at = now
            task.verified_by = user.id

        self._audit(AuditAction.UPDATE, task, "StaffTask", user, request,
                    old_values={"status": prev.value}, new_values={"status": data.status.value})
        self.db.commit()
        self.db.refresh(task)
        return task

    def add_work_log(self, task_id: UUID, data: WorkLogCreate,
                     user: User, staff_id: UUID) -> StaffWorkLog:
        task  = self._task_or_404(task_id, user)
        staff = self._staff_or_404(staff_id, user)
        log = StaffWorkLog(
            society_id=staff.society_id, staff_id=staff_id, task_id=task_id,
            notes=data.notes, photos_url=data.photos_url, logged_at=datetime.utcnow(),
        )
        self.db.add(log)
        self.db.commit()
        self.db.refresh(log)
        return log

    def get_my_tasks(self, staff_id: UUID, skip=0, limit=50, user: Optional[User] = None) -> List[StaffTask]:
        self._staff_or_404(staff_id, user)
        return self.task_repo.get_by_staff(staff_id, skip, limit)

    def get_active_tasks(self, staff_id: UUID, user: Optional[User] = None) -> List[StaffTask]:
        self._staff_or_404(staff_id, user)
        return self.task_repo.get_active_by_staff(staff_id)

    def get_society_tasks(self, society_id: UUID, skip=0, limit=50) -> List[StaffTask]:
        return self.task_repo.get_by_society(society_id, skip, limit)

    # ── Leave ─────────────────────────────────────────────────────────────────

    def apply_leave(self, data: LeaveCreate, staff_id: UUID, user: User) -> StaffLeave:
        staff = self._staff_or_404(staff_id, user)
        role_names = {ur.role.name for ur in user.user_roles if ur.role}
        is_privileged = bool(role_names & _MANAGER_ROLES_SVC) or \
                        bool(role_names & set(_SUPERVISOR_DEPT_ACCESS.keys()))
        if not is_privileged:
            own_staff = self.repo.get_by_user(user.id)
            if not own_staff or str(own_staff.id) != str(staff_id):
                raise HTTPException(status_code=403,
                    detail="Staff can only apply leave for their own record")
        if self.leave_repo.has_conflict(staff_id, data.from_date, data.to_date):
            raise HTTPException(status_code=409,
                detail="A leave request already exists for this date range")
        total = (data.to_date - data.from_date).days + 1
        payload = data.model_dump()
        payload["society_id"] = staff.society_id
        leave = StaffLeave(**payload, staff_id=staff_id, total_days=total)
        return self.leave_repo.create(leave)

    def approve_leave(self, leave_id: UUID, data: LeaveApproveRequest,
                      approver: User, request=None) -> StaffLeave:
        leave = self._leave_or_404(leave_id, approver)
        if leave.status != LeaveStatus.PENDING:
            raise HTTPException(status_code=409, detail=f"Leave is already {leave.status.value}")
        leave.status      = LeaveStatus.APPROVED
        leave.approved_by = approver.id
        leave.approved_at = datetime.utcnow()
        self.db.commit()
        self.db.refresh(leave)
        self._audit(AuditAction.APPROVE, leave, "StaffLeave", approver, request)
        staff = self._staff_or_404(leave.staff_id)
        if staff.user_id:
            self._notify(staff.user_id, "Leave Approved",
                f"Your {leave.leave_type.value} leave from {leave.from_date} to {leave.to_date} has been approved.",
                entity_id=leave.id)
        return leave

    def reject_leave(self, leave_id: UUID, data: LeaveRejectRequest,
                     rejector: User, request=None) -> StaffLeave:
        leave = self._leave_or_404(leave_id, rejector)
        if leave.status != LeaveStatus.PENDING:
            raise HTTPException(status_code=409, detail=f"Leave is already {leave.status.value}")
        leave.status           = LeaveStatus.REJECTED
        leave.rejection_reason = data.reason
        leave.approved_by      = rejector.id
        leave.approved_at      = datetime.utcnow()
        self.db.commit()
        self.db.refresh(leave)
        return leave

    def get_pending_leaves(self, society_id: UUID) -> List[StaffLeave]:
        return self.leave_repo.get_pending(society_id)

    def get_staff_leaves(self, staff_id: UUID, skip=0, limit=50) -> List[StaffLeave]:
        return self.leave_repo.get_by_staff(staff_id, skip, limit)

    def get_staff_leaves_checked(self, staff_id: UUID, skip: int, limit: int,
                                  user: User) -> List[StaffLeave]:
        self._staff_or_404(staff_id, user)
        role_names = {ur.role.name for ur in user.user_roles if ur.role}
        is_privileged = bool(role_names & _MANAGER_ROLES_SVC) or \
                        bool(role_names & set(_SUPERVISOR_DEPT_ACCESS.keys()))
        if not is_privileged:
            own_staff = self.repo.get_by_user(user.id)
            if not own_staff or str(own_staff.id) != str(staff_id):
                raise HTTPException(status_code=403,
                    detail="Staff can only view their own leave records")
        return self.leave_repo.get_by_staff(staff_id, skip, limit)

    # ── Complaint Assignment ───────────────────────────────────────────────────

    def _find_on_duty_staff_user(self, society_id: UUID, department: StaffDepartment) -> Optional[User]:
        """First staff member in the department who is currently checked in
        and not yet checked out today, with a linked login account."""
        from app.utils.local_time import on_duty_clause
        return (
            self.db.query(User)
            .join(Staff, Staff.user_id == User.id)
            .join(StaffAttendance, StaffAttendance.staff_id == Staff.id)
            .filter(
                Staff.society_id == society_id,
                Staff.department == department,
                Staff.is_active == True,
                User.is_active == True,
                on_duty_clause(self._tz(society_id)),
            )
            .order_by(StaffAttendance.check_in_time.asc())
            .first()
        )

    def assign_complaint_to_department(
        self, complaint_id: UUID, department: str, notes: Optional[str], user: User
    ) -> dict:
        from app.modules.complaint.models.complaint import Complaint, ComplaintStatus
        complaint = self.db.query(Complaint).filter(Complaint.id == complaint_id).first()
        if not complaint or (user.society_id is not None and complaint.society_id != user.society_id):
            raise HTTPException(status_code=404, detail="Complaint not found")
        try:
            dept_enum = StaffDepartment(department)
        except ValueError:
            valid_depts = {d.value for d in StaffDepartment}
            raise HTTPException(status_code=400, detail=f"department must be one of: {sorted(valid_depts)}")

        on_duty = self._find_on_duty_staff_user(complaint.society_id, dept_enum)

        complaint.assigned_department = department
        complaint.assigned_by = user.id
        complaint.assigned_at = datetime.utcnow()
        if on_duty:
            complaint.assigned_to = on_duty.id
            # Only move OPEN/REOPENED complaints into ASSIGNED — a complaint
            # already IN_PROGRESS/RESOLVED/etc. keeps its status; department
            # tagging + reassignment shouldn't regress a further-along complaint.
            if complaint.status in (ComplaintStatus.OPEN, ComplaintStatus.REOPENED, ComplaintStatus.ASSIGNED):
                complaint.status = ComplaintStatus.ASSIGNED
        if notes:
            complaint.resolution_notes = (complaint.resolution_notes or "") + f"\n[Dept Assignment] {notes}"
        self.db.commit()

        message = (
            f"Complaint assigned to on-duty {department} staff"
            if on_duty else
            f"Complaint tagged to {department} department — no one is currently on duty"
        )
        return {
            "complaint_id": str(complaint_id),
            "department": department,
            "assigned_by": str(user.id),
            "assigned_to": str(on_duty.id) if on_duty else None,
            "message": message,
        }

    def get_complaints_for_department(self, society_id: UUID, department: str) -> list:
        from app.modules.complaint.models.complaint import Complaint
        return self.db.query(Complaint).filter(
            Complaint.society_id == society_id,
            Complaint.assigned_department == department,
            Complaint.is_active == True,
        ).order_by(Complaint.created_at.desc()).all()
