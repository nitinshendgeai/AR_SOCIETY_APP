"""Checklist forms: a checklist the manager set up as floor-wise or common-area is a data-entry form for the staff.

The staff of the checklist's trade see it under My Duties > Checklist forms. For a floor-wise one they pick a wing and a
floor; for a common-area one, the area (the same areas the lights check uses). They mark each line OK, Issue (with a
remark) or Not applicable, and the submission is kept with the date, the time and the person. Reading and writing are
confined to the caller's society."""
from datetime import date, datetime, time, timedelta
from typing import Dict, List, Optional
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.core.dependencies import _user_has_permission
from app.core.tenant_scope import assert_society_access
from app.models.floor import Floor
from app.models.society import Society
from app.models.user import User
from app.models.wing import Wing
from app.modules.lights.models.lights import CommonArea
from app.modules.staff.models.checklist_forms import (
    ISSUE, NA, OK, RESULTS, SCOPE_COMMON, SCOPE_FLOOR, ChecklistSubmission, ChecklistSubmissionItem,
)
from app.modules.staff.models.staff import ChecklistTemplate, Staff, StaffDepartment
from app.modules.staff.services.daily_checklists import is_assigned_to, mappings
from app.utils.local_time import iso_utc, local_to_utc_naive, local_today, zone

# A maintenance person does both trades; an electrician or plumber also does the shared "maintenance" rounds.
_SHARED = {
    "maintenance": {"maintenance", "electrical", "plumbing"},
    "technical": {"technical", "maintenance", "electrical", "plumbing"},
    "electrical": {"electrical", "maintenance"},
    "plumbing": {"plumbing", "maintenance"},
}


class ChecklistFormService:

    def __init__(self, db: Session):
        self.db = db

    # ── Who sees what ────────────────────────────────────────────────────────

    def _visible_departments(self, user: User) -> Optional[set]:
        """The trades whose forms this person fills in; None for the manager, committee and admin, who see every form.
        Someone with no staff record and no management role gets no trade at all: only forms given to them by name or
        by role."""
        if _user_has_permission(user, "manager_above"):
            return None
        staff = self.db.query(Staff).filter(Staff.user_id == user.id, Staff.is_active == True).first()  # noqa: E712
        if staff is None:
            return set()
        dept = staff.department.value if isinstance(staff.department, StaffDepartment) else str(staff.department)
        return _SHARED.get(dept, {dept})

    def has_forms_given_to(self, user: User) -> bool:
        """Was any floor-wise or common-area form of the person's society given to them, by role or by name?"""
        if user.society_id is None:
            return False
        ids = [i for (i,) in self.db.query(ChecklistTemplate.id).filter(
            ChecklistTemplate.society_id == user.society_id, ChecklistTemplate.is_active == True,  # noqa: E712
            ChecklistTemplate.scope.in_([SCOPE_FLOOR, SCOPE_COMMON])).all()]
        return any(is_assigned_to(user, m) for m in mappings(self.db, ids).values())

    def _form(self, society_id: UUID, template_id: UUID, user: User) -> ChecklistTemplate:
        assert_society_access(user, society_id)
        t = self.db.query(ChecklistTemplate).filter(
            ChecklistTemplate.id == template_id, ChecklistTemplate.society_id == society_id,
            ChecklistTemplate.is_active == True).first()  # noqa: E712
        if t is None or t.scope not in (SCOPE_FLOOR, SCOPE_COMMON):
            raise HTTPException(status_code=404, detail="Checklist form not found")
        if not self._can_fill(user, t, self._visible_departments(user), mappings(self.db, [t.id])):
            raise HTTPException(status_code=403, detail="This checklist is for other staff")
        return t

    @staticmethod
    def _can_fill(user: User, t: ChecklistTemplate, allowed, maps) -> bool:
        """A checklist given to roles or named people is for them; one given to nobody falls back to the trade's staff.
        The manager, committee and admin (no staff record) see every form."""
        if allowed is None:
            return True
        if t.id in maps:
            return is_assigned_to(user, maps[t.id])
        return t.department.value in allowed

    def _wing(self, society_id: UUID, wing_id: UUID) -> Wing:
        wing = self.db.query(Wing).filter(Wing.id == wing_id, Wing.society_id == society_id,
                                          Wing.is_active == True).first()  # noqa: E712
        if wing is None:
            raise HTTPException(status_code=404, detail="Wing not found")
        return wing

    def _area(self, society_id: UUID, area_id: UUID) -> CommonArea:
        area = self.db.query(CommonArea).filter(CommonArea.id == area_id, CommonArea.society_id == society_id,
                                                CommonArea.is_active == True).first()  # noqa: E712
        if area is None:
            raise HTTPException(status_code=404, detail="Common area not found")
        return area

    def _today_start(self, society_id: UUID) -> datetime:
        society = self.db.get(Society, society_id)
        tz = zone(getattr(society, "timezone", None))
        return local_to_utc_naive(local_today(tz), time(0, 0), tz)

    @staticmethod
    def _names(db: Session, user_ids) -> Dict[UUID, str]:
        ids = {i for i in user_ids if i}
        return {u.id: u.full_name for u in db.query(User).filter(User.id.in_(ids)).all()} if ids else {}

    # ── Lists ────────────────────────────────────────────────────────────────

    def list_forms(self, society_id: UUID, user: User) -> List[dict]:
        """The forms this person fills in, each with what was last submitted."""
        assert_society_access(user, society_id)
        allowed = self._visible_departments(user)
        rows = (self.db.query(ChecklistTemplate).filter(
            ChecklistTemplate.society_id == society_id, ChecklistTemplate.is_active == True,  # noqa: E712
            ChecklistTemplate.scope.in_([SCOPE_FLOOR, SCOPE_COMMON])).order_by(ChecklistTemplate.name).all())
        today = self._today_start(society_id)
        maps = mappings(self.db, [t.id for t in rows])
        out = []
        for t in rows:
            if not self._can_fill(user, t, allowed, maps):
                continue
            if not t.items:
                continue                                  # a form with no lines cannot be filled in yet
            subs = (self.db.query(ChecklistSubmission).filter(ChecklistSubmission.template_id == t.id)
                    .order_by(ChecklistSubmission.submitted_at.desc()))
            last = subs.first()
            out.append({
                "template_id": str(t.id), "name": t.name, "description": t.description, "scope": t.scope,
                "department": t.department.value, "item_count": len(t.items),
                "required_count": sum(1 for i in t.items if i.is_required),
                "submitted_today": subs.filter(ChecklistSubmission.submitted_at >= today).count(),
                "last_submitted_at": iso_utc(last.submitted_at) if last else None,
            })
        return out

    def floors(self, society_id: UUID, template_id: UUID, wing_id: UUID, user: User) -> List[dict]:
        """The floors of a wing for a floor-wise form, each with whether it was done today and any issues found."""
        t = self._form(society_id, template_id, user)
        if t.scope != SCOPE_FLOOR:
            raise HTTPException(status_code=422, detail="This form is filled in per common area, not per floor")
        self._wing(society_id, wing_id)
        floors = (self.db.query(Floor).filter(Floor.wing_id == wing_id, Floor.is_active == True)  # noqa: E712
                  .order_by(Floor.floor_number).all())
        today = self._today_start(society_id)
        subs = (self.db.query(ChecklistSubmission).filter(
            ChecklistSubmission.template_id == t.id, ChecklistSubmission.wing_id == wing_id)
            .order_by(ChecklistSubmission.submitted_at.desc()).all())
        latest: Dict[int, ChecklistSubmission] = {}
        for s in subs:
            latest.setdefault(s.floor_number, s)
        out = []
        for f in floors:
            s = latest.get(f.floor_number)
            out.append({"floor_number": f.floor_number, "name": f.floor_name or f"Floor {f.floor_number}",
                        "done_today": bool(s and s.submitted_at >= today),
                        "last_submitted_at": iso_utc(s.submitted_at) if s else None,
                        "last_issue_count": s.issue_count if s else None})
        return out

    def areas(self, society_id: UUID, template_id: UUID, user: User) -> List[dict]:
        """The common areas for a common-area form, with whether each was done today."""
        t = self._form(society_id, template_id, user)
        if t.scope != SCOPE_COMMON:
            raise HTTPException(status_code=422, detail="This form is filled in per floor, not per common area")
        areas = (self.db.query(CommonArea).filter(CommonArea.society_id == society_id,
                                                  CommonArea.is_active == True)  # noqa: E712
                 .order_by(CommonArea.name).all())
        today = self._today_start(society_id)
        subs = (self.db.query(ChecklistSubmission).filter(ChecklistSubmission.template_id == t.id)
                .order_by(ChecklistSubmission.submitted_at.desc()).all())
        latest: Dict[UUID, ChecklistSubmission] = {}
        for s in subs:
            latest.setdefault(s.area_id, s)
        return [{"area_id": str(a.id), "name": a.name,
                 "done_today": bool(latest.get(a.id) and latest[a.id].submitted_at >= today),
                 "last_submitted_at": iso_utc(latest[a.id].submitted_at) if a.id in latest else None,
                 "last_issue_count": latest[a.id].issue_count if a.id in latest else None} for a in areas]

    # ── The form and its submissions ─────────────────────────────────────────

    def _target(self, society_id: UUID, t: ChecklistTemplate, wing_id, floor_number, area_id) -> dict:
        if t.scope == SCOPE_FLOOR:
            if wing_id is None or floor_number is None:
                raise HTTPException(status_code=422, detail="Choose the wing and the floor")
            wing = self._wing(society_id, wing_id)
            floor = self.db.query(Floor).filter(Floor.wing_id == wing_id, Floor.floor_number == floor_number,
                                                Floor.is_active == True).first()  # noqa: E712
            if floor is None:
                raise HTTPException(status_code=404, detail="That floor is not in this wing")
            return {"wing_id": wing.id, "wing_name": wing.name, "floor_number": floor_number,
                    "area_id": None, "area_name": None,
                    "label": f"{wing.name}, {floor.floor_name or f'Floor {floor_number}'}"}
        if area_id is None:
            raise HTTPException(status_code=422, detail="Choose the common area")
        area = self._area(society_id, area_id)
        return {"wing_id": None, "wing_name": None, "floor_number": None, "area_id": area.id,
                "area_name": area.name, "label": area.name}

    def _same_target(self, q, t: ChecklistTemplate, target: dict):
        q = q.filter(ChecklistSubmission.template_id == t.id)
        if t.scope == SCOPE_FLOOR:
            return q.filter(ChecklistSubmission.wing_id == target["wing_id"],
                            ChecklistSubmission.floor_number == target["floor_number"])
        return q.filter(ChecklistSubmission.area_id == target["area_id"])

    def sheet(self, society_id: UUID, template_id: UUID, wing_id: Optional[UUID], floor_number: Optional[int],
              area_id: Optional[UUID], user: User) -> dict:
        """The lines to fill in for one floor or area, each with how it was found the last time."""
        t = self._form(society_id, template_id, user)
        target = self._target(society_id, t, wing_id, floor_number, area_id)
        last = (self._same_target(self.db.query(ChecklistSubmission), t, target)
                .order_by(ChecklistSubmission.submitted_at.desc()).first())
        before = {i.template_item_id: i for i in last.items} if last else {}
        who = self._names(self.db, [last.submitted_by]) if last else {}
        today = self._today_start(society_id)
        return {
            "template_id": str(t.id), "name": t.name, "scope": t.scope, "target": target["label"],
            "done_today": bool(last and last.submitted_at >= today),
            "last_submitted_at": iso_utc(last.submitted_at) if last else None,
            "last_submitted_by": who.get(last.submitted_by) if last else None,
            "items": [{"item_id": str(i.id), "title": i.title, "description": i.description,
                       "is_required": i.is_required,
                       "last_result": before[i.id].result if i.id in before else None,
                       "last_note": before[i.id].note if i.id in before else None}
                      for i in sorted(t.items, key=lambda x: x.sequence)],
        }

    def submit(self, society_id: UUID, template_id: UUID, wing_id: Optional[UUID], floor_number: Optional[int],
               area_id: Optional[UUID], results: List[dict], note: Optional[str], user: User) -> dict:
        t = self._form(society_id, template_id, user)
        target = self._target(society_id, t, wing_id, floor_number, area_id)
        items = {i.id: i for i in t.items}
        given: Dict[UUID, dict] = {}
        for r in results:
            item_id = r["item_id"]
            if item_id not in items:
                raise HTTPException(status_code=422, detail="A line is not part of this checklist")
            if item_id in given:
                raise HTTPException(status_code=422, detail="A line is marked twice")
            if r["result"] not in RESULTS:
                raise HTTPException(status_code=422, detail="Mark each line OK, Issue or Not applicable")
            given[item_id] = r
        for item in items.values():
            r = given.get(item.id)
            if r is None:
                raise HTTPException(status_code=422, detail=f"Mark '{item.title}' (every line has to be answered)")
            if r["result"] == NA and item.is_required:
                raise HTTPException(status_code=422, detail=f"'{item.title}' is required: mark it OK or Issue")
            if r["result"] == ISSUE and not (r.get("note") or "").strip():
                raise HTTPException(status_code=422, detail=f"Say what the issue is for '{item.title}'")
        now = datetime.utcnow()
        sub = ChecklistSubmission(
            society_id=society_id, template_id=t.id, template_name=t.name, scope=t.scope,
            wing_id=target["wing_id"], wing_name=target["wing_name"], floor_number=target["floor_number"],
            area_id=target["area_id"], area_name=target["area_name"], submitted_by=user.id, submitted_at=now,
            note=(note or "").strip() or None, issue_count=sum(1 for r in given.values() if r["result"] == ISSUE))
        self.db.add(sub)
        self.db.flush()
        for item in sorted(items.values(), key=lambda x: x.sequence):
            r = given[item.id]
            self.db.add(ChecklistSubmissionItem(
                submission_id=sub.id, template_item_id=item.id, sequence=item.sequence, title=item.title,
                description=item.description, is_required=item.is_required, result=r["result"],
                note=(r.get("note") or "").strip() or None))
        self.db.commit()
        return {"submission_id": str(sub.id), "target": target["label"], "issues": sub.issue_count,
                "ok": sum(1 for r in given.values() if r["result"] == OK),
                "not_applicable": sum(1 for r in given.values() if r["result"] == NA),
                "submitted_at": iso_utc(now)}

    def history(self, society_id: UUID, template_id: UUID, user: User, issues_only: bool = False,
                limit: int = 50, for_date: Optional[date] = None) -> List[dict]:
        """The latest submissions of one form, newest first, with the lines that had an issue. With `for_date`, only
        what was filled in on that day (society time), each with every line as it was marked. Entries are never edited."""
        t = self._form(society_id, template_id, user)
        q = self.db.query(ChecklistSubmission).filter(ChecklistSubmission.template_id == t.id)
        if for_date is not None:
            society = self.db.get(Society, society_id)
            tz = zone(getattr(society, "timezone", None))
            q = q.filter(ChecklistSubmission.submitted_at >= local_to_utc_naive(for_date, time(0, 0), tz),
                         ChecklistSubmission.submitted_at < local_to_utc_naive(for_date + timedelta(days=1), time(0, 0), tz))
        if issues_only:
            q = q.filter(ChecklistSubmission.issue_count > 0)
        rows = q.order_by(ChecklistSubmission.submitted_at.desc()).limit(min(max(limit, 1), 200)).all()
        who = self._names(self.db, [r.submitted_by for r in rows])
        return [{
            "submission_id": str(r.id), "submitted_at": iso_utc(r.submitted_at),
            "submitted_by": who.get(r.submitted_by),
            "target": f"{r.wing_name}, Floor {r.floor_number}" if r.scope == SCOPE_FLOOR else r.area_name,
            "issue_count": r.issue_count, "note": r.note,
            "issues": [{"title": i.title, "note": i.note} for i in r.items if i.result == ISSUE],
            "lines": [{"title": i.title, "result": i.result, "note": i.note}
                      for i in sorted(r.items, key=lambda x: x.sequence)],
        } for r in rows]
