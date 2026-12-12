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
    SCOPE_DAILY, ChecklistTemplateRole, DailyChecklistTick,
)
from app.modules.staff.models.staff import ChecklistTemplate, ChecklistTemplateItem
from app.utils.local_time import iso_utc, local_today, zone

# Roles a daily checklist is never for: the platform's own operators.
_NOT_ASSIGNABLE = ("Platform Admin",)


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
        if template.scope != SCOPE_DAILY:
            raise HTTPException(status_code=409, detail="Only a daily checklist is given to roles")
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

    # ── What a person sees and ticks ─────────────────────────────────────────

    def _today(self, society_id: UUID):
        society = self.db.query(Society).filter(Society.id == society_id).first()
        return local_today(zone(society.timezone if society else None))

    def _my_role_ids(self, user: User) -> List[UUID]:
        return [ur.role_id for ur in user.user_roles if ur.role_id]

    def mine(self, user: User) -> dict:
        """The daily checklists of the user's roles, with what they have ticked today."""
        if user.society_id is None:
            return {"date": None, "checklists": []}
        today = self._today(user.society_id)
        role_ids = self._my_role_ids(user)
        templates = []
        if role_ids:
            templates = (self.db.query(ChecklistTemplate)
                         .join(ChecklistTemplateRole, ChecklistTemplateRole.template_id == ChecklistTemplate.id)
                         .filter(ChecklistTemplate.society_id == user.society_id,
                                 ChecklistTemplate.scope == SCOPE_DAILY,
                                 ChecklistTemplate.is_active == True,  # noqa: E712
                                 ChecklistTemplateRole.role_id.in_(role_ids),
                                 ChecklistTemplateRole.is_active == True)  # noqa: E712
                         .distinct().order_by(ChecklistTemplate.name).all())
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
        return {"date": today.isoformat(), "checklists": out}

    def tick(self, item_id: UUID, done: bool, user: User) -> dict:
        item = self.db.query(ChecklistTemplateItem).filter(ChecklistTemplateItem.id == item_id,
                                                           ChecklistTemplateItem.is_active == True).first()  # noqa: E712
        template = item.template if item else None
        mine = {ur.role_id for ur in user.user_roles if ur.role_id}
        allowed = bool(template and template.is_active and template.scope == SCOPE_DAILY
                       and template.society_id == user.society_id
                       and self.db.query(ChecklistTemplateRole).filter(
                           ChecklistTemplateRole.template_id == template.id,
                           ChecklistTemplateRole.role_id.in_(mine or [None]),
                           ChecklistTemplateRole.is_active == True).first())  # noqa: E712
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
        role_ids = [r.role_id for r in self.db.query(ChecklistTemplateRole).filter(
            ChecklistTemplateRole.template_id == template.id, ChecklistTemplateRole.is_active == True)]  # noqa: E712
        users = []
        if role_ids:
            users = (self.db.query(User)
                     .filter(User.society_id == template.society_id, User.is_active == True,  # noqa: E712
                             User.user_roles.any(UserRole.role_id.in_(role_ids)))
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
                           "roles": sorted({ur.role.name for ur in u.user_roles if ur.role and ur.role_id in role_ids}),
                           "done_count": sum(1 for r in rows if r["done"]), "total": len(rows), "items": rows})
        return {"template_id": str(template.id), "name": template.name, "date": day.isoformat(), "people": people}
