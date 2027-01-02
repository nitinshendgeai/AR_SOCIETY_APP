"""
VisitorService — full workflow engine for Gate & Visitor Management.

Workflow:
  Guard: create visitor (PENDING)
  Resident: approve → APPROVED | reject → REJECTED
  Guard: check_in → CHECKED_IN
  Guard: check_out → CHECKED_OUT
"""
import secrets
from datetime import datetime, timedelta
from typing import List, Optional
from uuid import UUID
from fastapi import HTTPException, Request
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.modules.visitor.models.visitor import (
    Visitor, VisitorVehicle, VisitorLog, Gate,
    VisitorStatus, VisitorType,
)
from app.modules.visitor.schemas.visitor import (
    VisitorCreate, VisitorApproveRequest, VisitorRejectRequest, VisitorInvite,
)
from app.modules.visitor.repositories.visitor_repo import VisitorRepository, VisitorLogRepository, GateRepository
from app.models.user import User
from app.models.flat import Flat, OccupancyStatus
from app.models.resident import Resident
from app.models.tenant import Tenant
from app.models.audit_log import AuditAction
from app.core.dependencies import _user_has_permission
from app.core.tenant_scope import resolve_create_society_id
from app.services.audit_service import AuditService
from app.services.notification_service import NotificationService
from app.models.notification import NotificationType, NotificationChannel


class VisitorService:

    def __init__(self, db: Session):
        self.db       = db
        self.repo     = VisitorRepository(db)
        self.log_repo = VisitorLogRepository(db)
        self.gate_repo= GateRepository(db)

    # ── Helpers ───────────────────────────────────────────────────────────────

    def _own_flat_ids(self, user: User) -> set:
        """The flats a resident or tenant lives in."""
        flats = {r.flat_id for r in self.db.query(Resident).filter(
            Resident.user_id == user.id, Resident.is_active == True)}  # noqa: E712
        flats |= {t.flat_id for t in self.db.query(Tenant).filter(
            Tenant.user_id == user.id, Tenant.is_active == True)}  # noqa: E712
        return flats

    def _is_own(self, visitor: Visitor, user: User) -> bool:
        """Expected at the user's flat, or addressed to the user."""
        return visitor.resident_id == user.id or (
            visitor.flat_id is not None and visitor.flat_id in self._own_flat_ids(user))

    def _get_or_404(self, visitor_id: UUID, user: Optional[User] = None) -> Visitor:
        """The visitor, if the caller may see it: its own society's, and for a
        plain resident or tenant only visitors for their own flat."""
        v = self.repo.get(visitor_id)
        if not v:
            raise HTTPException(status_code=404, detail="Visitor not found")
        if user is not None:
            if user.society_id is not None and v.society_id != user.society_id:
                raise HTTPException(status_code=404, detail="Visitor not found")
            if not _user_has_permission(user, "security") and not self._is_own(v, user):
                raise HTTPException(status_code=404, detail="Visitor not found")
        return v

    def _assert_can_decide(self, visitor: Visitor, user: User) -> None:
        """Approving or rejecting entry is for the people of the flat visited —
        or the committee/manager answering for them. Not the guard, not another
        flat."""
        if self._is_own(visitor, user) or _user_has_permission(user, "manager_above"):
            return
        raise HTTPException(status_code=403, detail="Only the resident of the flat visited can decide this")

    def _gate_in_society(self, gate_id: Optional[UUID], society_id: UUID) -> None:
        if gate_id is None:
            return
        gate = self.gate_repo.get(gate_id)
        if not gate or gate.society_id != society_id:
            raise HTTPException(status_code=422, detail="Gate not found in this society")

    def _assert_status(self, visitor: Visitor, expected: VisitorStatus, action: str):
        if visitor.status != expected:
            raise HTTPException(
                status_code=409,
                detail=f"Cannot {action}: visitor is currently '{visitor.status.value}'"
            )

    def _log(self, visitor_id: UUID, action: str, user: User,
             gate_id: Optional[UUID] = None, notes: Optional[str] = None):
        self.log_repo.append(visitor_id, action,
                             performed_by=user.id if user else None,
                             gate_id=gate_id, notes=notes)

    def _audit(self, action: AuditAction, visitor: Visitor,
               user: User, request: Optional[Request] = None, **kwargs):
        AuditService.log(
            db=self.db, action=action, module="visitor",
            entity_id=str(visitor.id), entity_type="Visitor",
            user=user, request=request, **kwargs,
        )

    def _flat_in_society_or_422(self, flat_id: UUID, society_id: UUID) -> Flat:
        flat = self.db.get(Flat, flat_id)
        if not flat or not flat.is_active or not flat.wing or flat.wing.society_id != society_id:
            raise HTTPException(status_code=422, detail="Flat not found in this society")
        return flat

    def _flat_contacts(self, flat: Flat) -> List[UUID]:
        """The app logins who answer for a flat's visitors, the main one first: every current tenant of a rented
        flat, otherwise every resident of the flat (primary owner first), otherwise the tenants."""
        tenants = [t.user_id for t in flat.tenants if t.is_active and t.user_id and not t.move_out_date]
        residents = [r.user_id for r in sorted((r for r in flat.residents if r.is_active and r.user_id),
                                               key=lambda r: not r.is_primary)]
        if flat.occupancy_status == OccupancyStatus.TENANT_OCCUPIED and tenants:
            household = tenants
        else:
            household = residents or tenants
        return list(dict.fromkeys(household))

    # ── Gate CRUD ─────────────────────────────────────────────────────────────

    def create_gate(self, data, user: User) -> Gate:
        society_id = resolve_create_society_id(user, data.society_id)
        taken = self.db.query(Gate).filter(
            Gate.society_id == society_id, Gate.is_active == True,  # noqa: E712
            func.lower(Gate.name) == data.name.lower()).first()
        if taken:
            raise HTTPException(status_code=409, detail=f"A gate named '{taken.name}' already exists")
        payload = data.model_dump()
        payload["society_id"] = society_id
        return self.gate_repo.create(Gate(**payload))

    def list_gates(self, society_id: UUID) -> List[Gate]:
        return self.gate_repo.get_by_society(society_id)

    def get_gate_or_404(self, gate_id: UUID) -> Gate:
        g = self.gate_repo.get(gate_id)
        if not g:
            raise HTTPException(status_code=404, detail="Gate not found")
        return g

    # ── Visitor Workflow ──────────────────────────────────────────────────────

    def create_visitor(self, data: VisitorCreate, logged_by: User,
                       request: Optional[Request] = None) -> Visitor:
        society_id = resolve_create_society_id(logged_by, data.society_id)
        data.society_id = society_id
        self._gate_in_society(data.gate_id, society_id)
        if data.resident_id is not None:
            named = self.db.get(User, data.resident_id)
            if not named or named.society_id != society_id:
                raise HTTPException(status_code=422, detail="Resident not found in this society")

        # Duplicate check
        existing = self.repo.get_active_by_mobile(data.mobile, data.society_id)
        if existing:
            raise HTTPException(
                status_code=409,
                detail=f"Visitor with mobile {data.mobile} already has an active entry (status: {existing.status.value})"
            )

        vehicle_data = data.vehicle
        visitor_data = data.model_dump(exclude={"vehicle"})

        # A visitor comes to a flat: check it's in this society and, unless
        # the guard named someone, send the approval to that flat's resident.
        household: List[UUID] = []
        if data.flat_id:
            flat = self._flat_in_society_or_422(data.flat_id, data.society_id)
            household = self._flat_contacts(flat)
            if not data.resident_id and household:
                visitor_data["resident_id"] = household[0]

        visitor = Visitor(**visitor_data, logged_by=logged_by.id, status=VisitorStatus.PENDING)
        self.db.add(visitor)
        self.db.flush()

        # Vehicle
        if vehicle_data:
            veh = VisitorVehicle(visitor_id=visitor.id, **vehicle_data.model_dump())
            self.db.add(veh)

        # Log
        self._log(visitor.id, "CREATED", logged_by, notes=f"Type: {data.visitor_type.value}")

        # Audit
        self._audit(AuditAction.CREATE, visitor, logged_by, request,
                    new_values={"name": visitor.name, "mobile": visitor.mobile,
                                "type": visitor.visitor_type.value})

        # Notify everyone who can answer: the flat's household, and whoever the guard named. The first to answer
        # decides; the others then no longer see it as waiting.
        for user_id in dict.fromkeys([visitor.resident_id, *household]):
            if not user_id:
                continue
            NotificationService.send(
                db=self.db, user_id=user_id,
                title="Visitor at Gate",
                body=f"{visitor.name} ({visitor.visitor_type.value}) is at the gate"
                     + (f" for {visitor.wing_name}-{visitor.flat_number}" if visitor.flat_number else "")
                     + f". Purpose: {visitor.purpose or 'Not specified'}",
                type=NotificationType.APPROVAL,
                channel=NotificationChannel.IN_APP,
                module="visitor", entity_id=str(visitor.id),
                action_url="/visitors/pending",   # the resident's approvals screen
                push=True,
                urgent=True,   # somebody is standing at the gate: ring, don't just chime
            )

        self.db.commit()
        self.db.refresh(visitor)
        return visitor

    # ── Guest passes ──────────────────────────────────────────────────────────

    PASS_VALID_HOURS = 12     # a pass works until this long after the guest was expected

    def _new_pass_code(self, society_id: UUID) -> str:
        """A 6-digit code no other live pass in this society is using right now."""
        now = datetime.utcnow()
        live = {c for (c,) in self.db.query(Visitor.pass_code).filter(
            Visitor.society_id == society_id, Visitor.pass_code.isnot(None),
            Visitor.qr_expires_at > now)}
        for _ in range(50):
            code = f"{secrets.randbelow(1_000_000):06d}"
            if code not in live:
                return code
        raise HTTPException(status_code=503, detail="Could not make a gate code; try again")

    def invite_visitor(self, data: VisitorInvite, resident: User, request: Optional[Request] = None) -> Visitor:
        """A resident or tenant invites a guest to their own flat. The guest is approved straight away (the person who
        would approve is the one inviting) and gets a gate pass the guard can verify."""
        own = self._own_flat_ids(resident)
        if not own:
            raise HTTPException(status_code=403, detail="Only a resident or tenant of a flat can invite guests")
        flat_id = data.flat_id or (next(iter(own)) if len(own) == 1 else None)
        if flat_id is None:
            raise HTTPException(status_code=422, detail="Say which flat the guest is visiting")
        if flat_id not in own:
            raise HTTPException(status_code=403, detail="You can invite guests only to your own flat")
        flat = self._flat_in_society_or_422(flat_id, resident.society_id)

        existing = self.repo.get_active_by_mobile(data.mobile, resident.society_id)
        if existing:
            raise HTTPException(
                status_code=409,
                detail=f"Visitor with mobile {data.mobile} already has an active entry (status: {existing.status.value})")

        now = datetime.utcnow()
        arrival = data.expected_arrival.replace(tzinfo=None) if data.expected_arrival and data.expected_arrival.tzinfo \
            else data.expected_arrival
        visitor = Visitor(
            name=data.name, mobile=data.mobile, visitor_type=data.visitor_type, purpose=data.purpose,
            society_id=resident.society_id, flat_id=flat.id, resident_id=resident.id, logged_by=resident.id,
            status=VisitorStatus.APPROVED, expected_arrival=arrival,
            approved_by=resident.id, approved_at=now,
            qr_token=secrets.token_urlsafe(32),
            qr_expires_at=max(now, arrival or now) + timedelta(hours=self.PASS_VALID_HOURS),
        )
        visitor.pass_code = self._new_pass_code(resident.society_id)
        self.db.add(visitor)
        self.db.flush()
        self._log(visitor.id, "INVITED", resident, notes="Invited by the resident; gate pass issued")
        self._audit(AuditAction.CREATE, visitor, resident, request,
                    new_values={"name": visitor.name, "mobile": visitor.mobile, "status": "approved", "invited": True})
        self.db.commit()
        self.db.refresh(visitor)
        return visitor

    def verify_pass(self, code: str, guard: User) -> Visitor:
        """The guard keys in the code a guest reads out. Returns the approved visitor it belongs to, or 404 for a code
        that is wrong, already used, or past its time (one answer for all three, so codes cannot be probed)."""
        if guard.society_id is None:
            raise HTTPException(status_code=403, detail="Not part of a society")
        visitor = self.db.query(Visitor).filter(
            Visitor.society_id == guard.society_id, Visitor.pass_code == code.strip(),
            Visitor.status == VisitorStatus.APPROVED, Visitor.qr_expires_at > datetime.utcnow(),
        ).first()
        if visitor is None:
            raise HTTPException(status_code=404, detail="That code is not valid. It may be wrong, used, or expired")
        return visitor

    def approve_visitor(self, visitor_id: UUID, data: VisitorApproveRequest,
                        approver: User, request: Optional[Request] = None) -> Visitor:
        visitor = self._get_or_404(visitor_id, approver)
        self._assert_can_decide(visitor, approver)
        self._assert_status(visitor, VisitorStatus.PENDING, "approve")

        visitor.status      = VisitorStatus.APPROVED
        visitor.approved_by = approver.id
        visitor.approved_at = datetime.utcnow()

        # QR token for future gate-pass scanning
        visitor.qr_token      = secrets.token_urlsafe(32)
        visitor.qr_expires_at = datetime.utcnow() + timedelta(hours=12)

        self._log(visitor.id, "APPROVED", approver, notes=data.notes)
        self._audit(AuditAction.APPROVE, visitor, approver, request,
                    new_values={"status": "approved", "approved_by": str(approver.id)})

        # Notify guard/logged_by
        if visitor.logged_by:
            NotificationService.send(
                db=self.db, user_id=visitor.logged_by,
                title="Visitor Approved",
                body=f"{visitor.name} has been approved by resident. Allow entry.",
                type=NotificationType.ALERT,
                channel=NotificationChannel.IN_APP,
                module="visitor", entity_id=str(visitor.id),
                action_url=f"/visitors/society/{visitor.society_id}",   # the guard's visitor log
                push=True,
            )

        self.db.commit()
        self.db.refresh(visitor)
        return visitor

    def reject_visitor(self, visitor_id: UUID, data: VisitorRejectRequest,
                       rejector: User, request: Optional[Request] = None) -> Visitor:
        visitor = self._get_or_404(visitor_id, rejector)
        self._assert_can_decide(visitor, rejector)
        self._assert_status(visitor, VisitorStatus.PENDING, "reject")

        visitor.status           = VisitorStatus.REJECTED
        visitor.rejection_reason = data.reason
        visitor.approved_by      = rejector.id
        visitor.approved_at      = datetime.utcnow()

        self._log(visitor.id, "REJECTED", rejector, notes=data.reason)
        self._audit(AuditAction.REJECT, visitor, rejector, request,
                    new_values={"status": "rejected", "reason": data.reason})

        # Notify guard
        if visitor.logged_by:
            NotificationService.send(
                db=self.db, user_id=visitor.logged_by,
                title="Visitor Rejected",
                body=f"{visitor.name} has been rejected. Reason: {data.reason}",
                type=NotificationType.WARNING,
                channel=NotificationChannel.IN_APP,
                module="visitor", entity_id=str(visitor.id),
                action_url=f"/visitors/society/{visitor.society_id}",   # the guard's visitor log
                push=True,
            )

        self.db.commit()
        self.db.refresh(visitor)
        return visitor

    def check_in(self, visitor_id: UUID, gate_id: Optional[UUID],
                 guard: User, notes: Optional[str] = None,
                 request: Optional[Request] = None) -> Visitor:
        visitor = self._get_or_404(visitor_id, guard)
        self._gate_in_society(gate_id, visitor.society_id)

        if visitor.status not in (VisitorStatus.APPROVED, VisitorStatus.PENDING):
            raise HTTPException(
                status_code=409,
                detail=f"Cannot check-in: visitor status is '{visitor.status.value}'"
            )

        visitor.status        = VisitorStatus.CHECKED_IN
        visitor.checked_in_at = datetime.utcnow()
        visitor.pass_code     = None   # a pass works once
        if gate_id:
            visitor.gate_id = gate_id

        self._log(visitor.id, "CHECKED_IN", guard, gate_id=gate_id, notes=notes)
        self._audit(AuditAction.UPDATE, visitor, guard, request,
                    new_values={"status": "checked_in", "checked_in_at": str(visitor.checked_in_at)})

        self.db.commit()
        self.db.refresh(visitor)
        return visitor

    def check_out(self, visitor_id: UUID, gate_id: Optional[UUID],
                  guard: User, notes: Optional[str] = None,
                  request: Optional[Request] = None) -> Visitor:
        visitor = self._get_or_404(visitor_id, guard)
        self._gate_in_society(gate_id, visitor.society_id)
        self._assert_status(visitor, VisitorStatus.CHECKED_IN, "check-out")

        visitor.status         = VisitorStatus.CHECKED_OUT
        visitor.checked_out_at = datetime.utcnow()
        visitor.qr_token       = None  # invalidate QR on exit
        visitor.pass_code      = None

        self._log(visitor.id, "CHECKED_OUT", guard, gate_id=gate_id, notes=notes)
        self._audit(AuditAction.UPDATE, visitor, guard, request,
                    new_values={"status": "checked_out",
                                "checked_out_at": str(visitor.checked_out_at),
                                "duration_minutes": str(
                                    int((visitor.checked_out_at - visitor.checked_in_at).total_seconds() / 60)
                                    if visitor.checked_in_at else "N/A"
                                )})

        self.db.commit()
        self.db.refresh(visitor)
        return visitor

    # ── Query methods ─────────────────────────────────────────────────────────

    def list_by_society(self, society_id: UUID, skip: int = 0, limit: int = 50,
                        q: Optional[str] = None) -> List[Visitor]:
        return self.repo.get_by_society(society_id, skip, limit, q)

    def get_pending_approvals(self, resident_id: UUID) -> List[Visitor]:
        flats = {r.flat_id: r.flat for r in self.db.query(Resident).filter(
            Resident.user_id == resident_id, Resident.is_active == True)}  # noqa: E712
        flats.update({t.flat_id: t.flat for t in self.db.query(Tenant).filter(
            Tenant.user_id == resident_id, Tenant.is_active == True)})  # noqa: E712
        answering_for = [i for i, f in flats.items() if f is not None and resident_id in self._flat_contacts(f)]
        return self.repo.get_pending_for_resident(resident_id, answering_for)

    def get_my_visitors(self, resident_id: UUID, skip: int = 0, limit: int = 50) -> List[Visitor]:
        return self.repo.get_by_resident(resident_id, skip, limit)

    def get_currently_inside(self, society_id: UUID) -> List[Visitor]:
        return self.repo.get_checked_in(society_id)

    def get_visitor(self, visitor_id: UUID, user: Optional[User] = None) -> Visitor:
        return self._get_or_404(visitor_id, user)
