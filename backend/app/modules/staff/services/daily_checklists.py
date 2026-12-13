"""Daily checklists by role (see models/daily_checklist.py): who they are for, what a person sees today, ticking."""
from datetime import date, datetime
from typing import List
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.models.role import Role
from app.models.society import Society
from app.models.user import User, UserRole
from app.modules.staff.models.daily_checklist import (
    SCOPE_DAILY, ChecklistTemplateRole, ChecklistTemplateUser, DailyChecklistTick,
)
from app.modules.staff.models.staff import ChecklistTemplate, ChecklistTemplateItem
from app.utils.local_time import iso_utc, local_today, zone

# Roles a daily checklist is never for: the platform's own operators.
_NOT_ASSIGNABLE = ("Platform Admin",)


def mappings(db: Session, template_ids) -> dict:
    """{template_id: (role ids, user ids)} for the checklists that have been given to someone."""
    ids = list(template_ids)
    out: dict = {}
    if not ids:
        return out
    for r in db.query(ChecklistTemplateRole).filter(ChecklistTemplateRole.template_id.in_(ids),
                                                    ChecklistTemplateRole.is_active == True):  # noqa: E712
        out.setdefault(r.template_id, (set(), set()))[0].add(r.role_id)
    for u in db.query(ChecklistTemplateUser).filter(ChecklistTemplateUser.template_id.in_(ids),
                                                    ChecklistTemplateUser.is_active == True):  # noqa: E712
        out.setdefault(u.template_id, (set(), set()))[1].add(u.user_id)
    return out


def is_assigned_to(user: User, mapping) -> bool:
    """Is this person one of the roles or people a checklist was given to?"""
    role_ids, user_ids = mapping
    return user.id in user_ids or any(ur.role_id in role_ids for ur in user.user_roles)


class DailyChecklistService:
    def __init__(self, db: Session):
        self.db = db

    # ── Setting up (manager and above) ───────────────────────────────────────

    def assignable_roles(self, society_id: UUID) -> List[dict]:
        rows = (self.db.query(Role)
                .filter(Role.is_active == True,  # noqa: E712
                        or_(Role.society_id.is_(None), Role.society_id == society_id),
                        Role.name.notin_(_NOT_ASSIGNABLE))
                .order_by(Role.name).all())
        return [{"id": str(r.id), "name": r.name, "custom": r.society_id is not None} for r in rows]

    def roles_of(self, template: ChecklistTemplate) -> List[dict]:
        rows = (self.db.query(Role).join(ChecklistTemplateRole, ChecklistTemplateRole.role_id == Role.id)
                .filter(ChecklistTemplateRole.template_id == template.id,
                        ChecklistTemplateRole.is_active == True)  # noqa: E712
                .order_by(Role.name).all())
        return [{"id": str(r.id), "name": r.name} for r in rows]

    def set_roles(self, template: ChecklistTemplate, role_ids: List[UUID]) -> List[dict]:
        wanted = set(role_ids)
        if wanted:
            ok = {r.id for r in self.db.query(Role).filter(
                Role.id.in_(wanted), Role.is_active == True,  # noqa: E712
                or_(Role.society_id.is_(None), Role.society_id == template.society_id),
                Role.name.notin_(_NOT_ASSIGNABLE)).all()}
            if ok != wanted:
                raise HTTPException(status_code=422, detail="One of the roles is not available to this society")
        self.db.query(ChecklistTemplateRole).filter(ChecklistTemplateRole.template_id == template.id).delete()
        for rid in wanted:
            self.db.add(ChecklistTemplateRole(template_id=template.id, role_id=rid))
        self.db.commit()
        return self.roles_of(template)

    def people(self, society_id: UUID) -> List[dict]:
        users = (self.db.query(User).filter(User.society_id == society_id, User.is_active == True)  # noqa: E712
                 .order_by(User.full_name).limit(500).all())
        return [{"id": str(u.id), "name": u.full_name,
                 "roles": sorted({ur.role.name for ur in u.user_roles if ur.role})} for u in users]

    def assignees(self, template: ChecklistTemplate) -> dict:
        users = (self.db.query(User).join(ChecklistTemplateUser, ChecklistTemplateUser.user_id == User.id)
                 .filter(ChecklistTemplateUser.template_id == template.id,
                         ChecklistTemplateUser.is_active == True)  # noqa: E712
                 .order_by(User.full_name).all())
        return {"roles": self.roles_of(template), "users": [{"id": str(u.id), "name": u.full_name} for u in users]}

    def set_assignees(self, template: ChecklistTemplate, role_ids: List[UUID], user_ids: List[UUID]) -> dict:
        wanted = set(user_ids)
        if wanted:
            ok = {u.id for u in self.db.query(User).filter(
                User.id.in_(wanted), User.society_id == template.society_id, User.is_active == True).all()}  # noqa: E712
            if ok != wanted:
                raise HTTPException(status_code=422, detail="One of the people is not in this society")
        self.set_roles(template, role_ids)
        self.db.query(ChecklistTemplateUser).filter(ChecklistTemplateUser.template_id == template.id).delete()
        for uid in wanted:
            self.db.add(ChecklistTemplateUser(template_id=template.id, user_id=uid))
        self.db.commit()
        return self.assignees(template)

    # ── What a person sees and ticks ─────────────────────────────────────────

    def _today(self, society_id: UUID):
        society = self.db.query(Society).filter(Society.id == society_id).first()
        return local_today(zone(society.timezone if society else None))

    def _my_role_ids(self, user: User) -> List[UUID]:
        return [ur.role_id for ur in user.user_roles if ur.role_id]

    def mine(self, user: User, for_date: date = None) -> dict:
        """The daily checklists of the user's roles, with what they ticked on `for_date` (default today). Only today can
        be changed: every other day is read-only (`editable` false)."""
        if user.society_id is None:
            return {"date": None, "editable": False, "checklists": []}
        real_today = self._today(user.society_id)
        today = for_date or real_today
        role_ids = self._my_role_ids(user)
        templates = (self.db.query(ChecklistTemplate).filter(
            ChecklistTemplate.society_id == user.society_id, ChecklistTemplate.scope == SCOPE_DAILY,
            ChecklistTemplate.is_active == True).order_by(ChecklistTemplate.name).all())  # noqa: E712
        maps = mappings(self.db, [t.id for t in templates])
        templates = [t for t in templates if t.id in maps and is_assigned_to(user, maps[t.id])]
        item_ids = [i.id for t in templates for i in t.items if i.is_active]
        ticked = {}
        if item_ids:
            ticked = {t.item_id: t for t in self.db.query(DailyChecklistTick).filter(
                DailyChecklistTick.user_id == user.id, DailyChecklistTick.for_date == today,
                DailyChecklistTick.item_id.in_(item_ids), DailyChecklistTick.is_active == True).all()}  # noqa: E712
        out = []
        for t in templates:
            items = [i for i in t.items if i.is_active]
            out.append({
                "id": str(t.id), "name": t.name, "description": t.description,
                "items": [{"id": str(i.id), "title": i.title, "description": i.description,
                           "is_required": i.is_required, "done": i.id in ticked,
                           "ticked_at": ticked[i.id].ticked_at.isoformat() if i.id in ticked else None}
                          for i in items],
                "done_count": sum(1 for i in items if i.id in ticked), "total": len(items),
            })
        return {"date": today.isoformat(), "editable": today == real_today, "checklists": out}

    def tick(self, item_id: UUID, done: bool, user: User) -> dict:
        item = self.db.query(ChecklistTemplateItem).filter(ChecklistTemplateItem.id == item_id,
                                                           ChecklistTemplateItem.is_active == True).first()  # noqa: E712
        template = item.template if item else None
        allowed = bool(template and template.is_active and template.scope == SCOPE_DAILY
                       and template.society_id == user.society_id
                       and template.id in (m := mappings(self.db, [template.id]))
                       and is_assigned_to(user, m[template.id]))
        if not allowed:
            raise HTTPException(status_code=404, detail="Checklist item not found")
        today = self._today(user.society_id)
        row = self.db.query(DailyChecklistTick).filter(
            DailyChecklistTick.item_id == item_id, DailyChecklistTick.user_id == user.id,
            DailyChecklistTick.for_date == today).first()
        if done and row is None:
            self.db.add(DailyChecklistTick(item_id=item_id, user_id=user.id, for_date=today, ticked_at=datetime.utcnow()))
        elif not done and row is not None:
            self.db.delete(row)
        self.db.commit()
        return {"item_id": str(item_id), "done": done, "date": today.isoformat()}

    # ── Who ticked what (manager and above) ──────────────────────────────────

    def report(self, template: ChecklistTemplate, for_date: date = None) -> dict:
        """Every person holding one of the checklist's roles, with the lines they ticked on `for_date` (default today)."""
        day = for_date or self._today(template.society_id)
        items = [i for i in template.items if i.is_active]
        role_ids, user_ids = mappings(self.db, [template.id]).get(template.id, (set(), set()))
        users = []
        if role_ids or user_ids:
            cond = []
            if role_ids:
                cond.append(User.user_roles.any(UserRole.role_id.in_(role_ids)))
            if user_ids:
                cond.append(User.id.in_(user_ids))
            users = (self.db.query(User)
                     .filter(User.society_id == template.society_id, User.is_active == True, or_(*cond))  # noqa: E712
                     .order_by(User.full_name).all())
        ticks = {}
        if users and items:
            for t in self.db.query(DailyChecklistTick).filter(
                    DailyChecklistTick.for_date == day, DailyChecklistTick.is_active == True,  # noqa: E712
                    DailyChecklistTick.user_id.in_([u.id for u in users]),
                    DailyChecklistTick.item_id.in_([i.id for i in items])):
                ticks[(t.user_id, t.item_id)] = t
        people = []
        for u in users:
            rows = [{"id": str(i.id), "title": i.title, "is_required": i.is_required,
                     "done": (u.id, i.id) in ticks,
                     "ticked_at": iso_utc(ticks[(u.id, i.id)].ticked_at) if (u.id, i.id) in ticks else None}
                    for i in items]
            people.append({"user_id": str(u.id), "name": u.full_name,
                           "roles": sorted({ur.role.name for ur in u.user_roles if ur.role and ur.role_id in role_ids}) or ["Named person"],
                           "done_count": sum(1 for r in rows if r["done"]), "total": len(rows), "items": rows})
        return {"template_id": str(template.id), "name": template.name, "date": day.isoformat(), "people": people}
