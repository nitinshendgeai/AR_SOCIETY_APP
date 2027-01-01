"""Shifting requests: made by the flat's owner or co-owner, or by the office; approved by a second person."""
from datetime import datetime
from typing import List, Optional
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.dependencies import _user_has_permission
from app.core.tenant_scope import assert_society_access, resolve_create_society_id
from app.models.audit_log import AuditAction
from app.models.flat import Flat
from app.models.notification import NotificationType
from app.models.permission import Permission, RolePermission
from app.models.resident import Resident, ResidentType
from app.models.tenant import Tenant
from app.models.user import User, UserRole
from app.models.wing import Wing
from app.modules.accounts.services.voucher_documents import ALLOWED, MAX_BYTES
from app.modules.shifting.models.shifting import (
    APPROVED, COLLECTED_ON_BILL, INWARD, OPEN_STATUSES, REJECTED, SUBMITTED, TYPE_LABELS, WITHDRAWN, ShiftingDocument, ShiftingRequest,
)
from app.modules.shifting.repositories.shifting_repo import ShiftingRequestRepo, ShiftingSettingsRepo
from app.services.audit_service import AuditService
from app.services.notification_service import NotificationService
from app.utils.local_time import society_today

MAX_DOCUMENTS = 5
OWNER_TYPES = (ResidentType.OWNER, ResidentType.CO_OWNER)

CREATE, APPROVE, COLLECT, CANCEL, VIEW = (
    "shifting_create", "shifting_approve", "shifting_collect", "shifting_cancel", "shifting_view")
# Holding any of these lets a person see the society's shifting requests; everyone else sees their own flats'.
OFFICE_CODES = (VIEW, CREATE, APPROVE, COLLECT, CANCEL)


def can(user: User, code: str) -> bool:
    return _user_has_permission(user, code)


def is_office(user: User) -> bool:
    return any(can(user, code) for code in OFFICE_CODES)


def flat_label(flat: Flat) -> str:
    return f"{flat.wing.name} {flat.flat_number}" if flat and flat.wing else (flat.flat_number if flat else "")


class ShiftingRequestService:
    def __init__(self, db: Session):
        self.db = db
        self.repo = ShiftingRequestRepo(db)
        self.settings = ShiftingSettingsRepo(db)

    # ── Who may see and act ──────────────────────────────────────────────────

    def owned_flat_ids(self, user: User, society_id: UUID) -> set:
        """The flats of this society the person owns or co-owns and has not moved out of."""
        today = society_today(self.db, society_id)
        rows = (self.db.query(Resident.flat_id).join(Flat, Resident.flat_id == Flat.id)
                .join(Wing, Flat.wing_id == Wing.id)
                .filter(Resident.user_id == user.id, Resident.is_active == True,          # noqa: E712
                        Resident.resident_type.in_(OWNER_TYPES), Wing.society_id == society_id,
                        (Resident.move_out_date.is_(None)) | (Resident.move_out_date > today)).all())
        return {r.flat_id for r in rows}

    def get(self, request_id: UUID, user: User, lock: bool = False) -> ShiftingRequest:
        req = self.repo.find(request_id, lock=lock)
        if req is None:
            raise HTTPException(404, "Request not found")
        if user.society_id is not None and req.society_id != user.society_id:
            raise HTTPException(404, "Request not found")
        if not is_office(user) and req.flat_id not in self.owned_flat_ids(user, req.society_id):
            raise HTTPException(404, "Request not found")
        return req

    def list(self, society_id: UUID, user: User, status: Optional[str] = None, shifting_type: Optional[str] = None,
             flat_id: Optional[UUID] = None, skip: int = 0, limit: int = 100) -> List[ShiftingRequest]:
        assert_society_access(user, society_id)
        flat_ids = None if is_office(user) else self.owned_flat_ids(user, society_id)
        if flat_id is not None:
            flat_ids = {flat_id} if flat_ids is None else flat_ids & {flat_id}
        return self.repo.search(society_id, status=status, shifting_type=shifting_type, flat_ids=flat_ids,
                                skip=skip, limit=limit)

    def may_decide(self, req: ShiftingRequest, user: User) -> bool:
        """Maker and checker are two people: whoever made or last changed a request never decides it."""
        return can(user, APPROVE) and user.id not in (req.created_by, req.modified_by)

    def actions(self, req: ShiftingRequest, user: User) -> dict:
        """Which of the request's actions to offer this person. Each is checked again when done."""
        office = can(user, CREATE)
        mine = office or (not is_office(user) and req.flat_id in self.owned_flat_ids(user, req.society_id))
        return {
            "can_withdraw": req.status == SUBMITTED and mine or (req.status == APPROVED and office),
            "can_settle": (req.status == APPROVED and req.live_payment is None
                           and (can(user, COLLECT) or can(user, APPROVE))
                           and user.id not in (req.created_by, req.modified_by)),
            "can_reopen": req.status == COLLECTED_ON_BILL and can(user, COLLECT),
        }

    def capabilities(self, user: User) -> dict:
        society_id = user.society_id
        settings = self.settings.for_society(society_id)
        flats = (self.db.query(Flat).join(Wing, Flat.wing_id == Wing.id)
                 .filter(Wing.society_id == society_id, Flat.is_active == True))             # noqa: E712
        if not can(user, CREATE):
            flats = flats.filter(Flat.id.in_(self.owned_flat_ids(user, society_id)))
        return {
            "configured": settings is not None,
            "inward_amount": str(settings.inward_amount) if settings else None,
            "outward_amount": str(settings.outward_amount) if settings else None,
            "is_office": is_office(user),
            "can_create": can(user, CREATE), "can_approve": can(user, APPROVE), "can_collect": can(user, COLLECT),
            "can_cancel": can(user, CANCEL), "can_view": can(user, VIEW),
            "can_configure": can(user, "admin_committee"),
            "flats": [{"id": str(f.id), "label": flat_label(f), "wing_id": str(f.wing_id), "wing": f.wing.name}
                      for f in sorted(flats.all(), key=lambda f: (f.wing.name, f.flat_number))],
        }

    def people(self, flat_id: UUID, user: User) -> dict:
        society_id = user.society_id
        flat = (self.db.query(Flat).join(Wing, Flat.wing_id == Wing.id)
                .filter(Flat.id == flat_id, Wing.society_id == society_id).first()) if society_id else None
        if flat is None or not (can(user, CREATE) or flat.id in self.owned_flat_ids(user, society_id)):
            raise HTTPException(404, "Flat not found")
        try:
            owner = self._owner_of(flat).full_name
        except HTTPException:
            owner = None
        tenants = (self.db.query(Tenant).filter(Tenant.flat_id == flat.id, Tenant.is_active == True)   # noqa: E712
                   .order_by(Tenant.full_name).all())
        return {"owner_name": owner,
                "tenants": [{"id": str(t.id), "name": t.full_name, "phone": t.phone} for t in tenants]}

    # ── Making and changing a request ────────────────────────────────────────

    def create(self, data: dict, user: User, request=None) -> ShiftingRequest:
        society_id = resolve_create_society_id(user, data["society_id"])
        flat = (self.db.query(Flat).join(Wing, Flat.wing_id == Wing.id)
                .filter(Flat.id == data["flat_id"], Wing.society_id == society_id,
                        Flat.is_active == True).first())                                    # noqa: E712
        if not can(user, CREATE):
            if flat is None or flat.id not in self.owned_flat_ids(user, society_id):
                raise HTTPException(403, "A shifting request is made by the flat's owner or the society office")
        if flat is None:
            raise HTTPException(404, "Flat not found in this society")
        settings = self.settings.for_society(society_id, lock=True)      # the lock also serialises the numbering
        if settings is None:
            raise HTTPException(409, "Shifting charges are not set up for this society yet. An administrator saves the "
                                     "shifting settings first")
        owner = self._owner_of(flat)
        tenant = self._tenant_of(flat, data.get("tenant_id"))
        kind = data["shifting_type"]
        clash = self.repo.open_for(flat.id, kind, OPEN_STATUSES)
        if clash is not None:
            raise HTTPException(409, f"{clash.request_number} is already open for {TYPE_LABELS[kind].lower()} of this flat")
        req = ShiftingRequest(
            society_id=society_id, flat_id=flat.id, request_number=self._next_number(society_id),
            shifting_type=kind, status=SUBMITTED, expected_date=data["expected_date"],
            owner_resident_id=owner.id, owner_name=owner.full_name,
            tenant_id=tenant.id if tenant else None, tenant_name=tenant.full_name if tenant else data["tenant_name"],
            contact_number=data["contact_number"], remarks=data.get("remarks"),
            amount=settings.inward_amount if kind == INWARD else settings.outward_amount, created_by=user.id)
        self.db.add(req)
        try:
            self.db.flush()
        except IntegrityError:
            self.db.rollback()
            raise HTTPException(409, "Another request for this flat was made at the same moment; please try again")
        self._audit(AuditAction.CREATE, req, user, request,
                    new_values={"number": req.request_number, "type": kind, "flat": str(flat.id),
                                "amount": str(req.amount)})
        self.db.commit()
        req = self.repo.find(req.id)
        self._tell_approvers(req)
        return req

    def update(self, request_id: UUID, changes: dict, user: User, request=None) -> ShiftingRequest:
        req = self.get(request_id, user, lock=True)
        self._own_or_office(req, user)
        if req.status != SUBMITTED:
            raise HTTPException(409, "Only a request still waiting for approval can be changed")
        changes = {k: v for k, v in changes.items() if v is not None or k == "remarks"}
        if "tenant_name" in changes and req.tenant_id is not None:
            raise HTTPException(409, "The tenant's name comes from the tenant's record")
        if "tenant_name" in changes and not str(changes["tenant_name"]).strip():
            raise HTTPException(422, "Enter the tenant's name")
        old = {k: str(getattr(req, k)) for k in changes}
        for key, value in changes.items():
            setattr(req, key, value)
        req.modified_by = user.id
        self._audit(AuditAction.UPDATE, req, user, request, old_values=old,
                    new_values={k: str(v) for k, v in changes.items()})
        self.db.commit()
        return self.repo.find(req.id)

    def _own_or_office(self, req: ShiftingRequest, user: User) -> None:
        if not can(user, CREATE) and req.flat_id not in self.owned_flat_ids(user, req.society_id):
            raise HTTPException(403, "Only the flat's owner or the society office can change this request")

    # ── Decisions ────────────────────────────────────────────────────────────

    def decide(self, request_id: UUID, user: User, approve: bool, note: Optional[str],
               request=None) -> ShiftingRequest:
        req = self.get(request_id, user, lock=True)
        if not can(user, APPROVE):
            raise HTTPException(403, "You can't approve or reject shifting requests")
        if not self.may_decide(req, user):
            raise HTTPException(403, "You made or changed this request, so another authorised person must decide it")
        if req.status != SUBMITTED:
            raise HTTPException(409, f"This request is already {req.status}")
        if not approve and not (note or "").strip():
            raise HTTPException(422, "Give a reason for rejecting the request")
        self._move(req, APPROVED if approve else REJECTED, user, note, request,
                   AuditAction.APPROVE if approve else AuditAction.REJECT)
        self._tell_creator(req)
        return req

    def withdraw(self, request_id: UUID, reason: str, user: User, request=None) -> ShiftingRequest:
        req = self.get(request_id, user, lock=True)
        self._own_or_office(req, user)
        if req.status not in OPEN_STATUSES:
            raise HTTPException(409, f"This request is already {req.status}")
        if req.status == APPROVED and not can(user, CREATE):
            raise HTTPException(403, "An approved request is withdrawn by the society office")
        self._move(req, WITHDRAWN, user, reason, request, AuditAction.UPDATE)
        return req

    def _move(self, req, status, user, note, request, action) -> None:
        old = req.status
        req.status, req.decision_note = status, (note or "").strip() or None
        if status in (APPROVED, REJECTED):       # a later withdrawal keeps the record of who approved it
            req.decided_by, req.decided_at = user.id, datetime.utcnow()
        self._audit(action, req, user, request, old_values={"status": old},
                    new_values={"status": status, "note": req.decision_note or ""})
        self.db.commit()
        self.db.refresh(req)

    # ── Supporting documents ─────────────────────────────────────────────────

    def add_document(self, request_id: UUID, file_name: Optional[str], mime_type: Optional[str], data: bytes,
                     user: User, request=None) -> ShiftingDocument:
        req = self.get(request_id, user, lock=True)
        self._own_or_office(req, user)
        if req.status not in OPEN_STATUSES:
            raise HTTPException(409, "Documents can be added only while the request is open")
        mime = (mime_type or "").lower()
        if mime not in ALLOWED:
            raise HTTPException(422, "Attach a PDF or a picture (JPG, PNG, WEBP or HEIC).")
        if not data:
            raise HTTPException(422, "The file is empty.")
        if len(data) > MAX_BYTES:
            raise HTTPException(422, f"The file is over the {MAX_BYTES // (1024 * 1024)} MB limit.")
        if len(req.documents) >= MAX_DOCUMENTS:
            raise HTTPException(422, f"A request keeps at most {MAX_DOCUMENTS} documents.")
        name = (file_name or "").strip().replace("\\", "/").split("/")[-1] or f"document{ALLOWED[mime]}"
        doc = ShiftingDocument(society_id=req.society_id, request_id=req.id, file_name=name[:255], mime_type=mime,
                               size_bytes=len(data), data=data, uploaded_by=user.id)
        self.db.add(doc)
        self.db.flush()
        self._audit(AuditAction.UPDATE, req, user, request, new_values={"document_added": doc.file_name})
        self.db.commit()
        self.db.refresh(doc)
        return doc

    def document(self, document_id: UUID, user: User) -> ShiftingDocument:
        doc = self.db.get(ShiftingDocument, document_id)
        if doc is None:
            raise HTTPException(404, "Document not found")
        self.get(doc.request_id, user)
        return doc

    # ── Helpers ──────────────────────────────────────────────────────────────

    def _owner_of(self, flat: Flat) -> Resident:
        owners = [r for r in flat.residents if r.is_active and r.resident_type in OWNER_TYPES]
        owners.sort(key=lambda r: (r.move_out_date is not None, not r.is_primary, r.resident_type != ResidentType.OWNER))
        if not owners:
            raise HTTPException(422, "This flat has no owner recorded. Add the owner in Residents first")
        return owners[0]

    def _tenant_of(self, flat: Flat, tenant_id: Optional[UUID]) -> Optional[Tenant]:
        if tenant_id is None:
            return None
        tenant = self.db.query(Tenant).filter(Tenant.id == tenant_id, Tenant.flat_id == flat.id).first()
        if tenant is None:
            raise HTTPException(422, "That tenant is not recorded in this flat")
        return tenant

    def _next_number(self, society_id: UUID) -> str:
        today = society_today(self.db, society_id)
        start = today.year if today.month >= 4 else today.year - 1
        stem = f"SHF/{start}-{str(start + 1)[-2:]}/"
        used = [n for (n,) in self.db.query(ShiftingRequest.request_number).filter(
            ShiftingRequest.society_id == society_id, ShiftingRequest.request_number.like(f"{stem}%"))]
        highest = max((int(n.rsplit("/", 1)[-1]) for n in used), default=0)
        return f"{stem}{highest + 1:04d}"

    def _audit(self, action, req, user, request=None, **kw) -> None:
        AuditService.log(db=self.db, action=action, module="shifting", entity_id=str(req.id),
                         entity_type="ShiftingRequest", user=user, request=request, commit=False, **kw)

    def _holders(self, society_id: UUID, code: str) -> List[UUID]:
        return [i for (i,) in self.db.query(User.id).join(UserRole, UserRole.user_id == User.id)
                .join(RolePermission, RolePermission.role_id == UserRole.role_id)
                .join(Permission, Permission.id == RolePermission.permission_id)
                .filter(User.society_id == society_id, User.is_active == True,        # noqa: E712
                        Permission.code == code).distinct()]

    def _notify(self, user_id: UUID, title: str, body: str, req: ShiftingRequest, kind: NotificationType) -> None:
        NotificationService.send(db=self.db, user_id=user_id, title=title, body=body, type=kind, module="shifting",
                                 entity_id=str(req.id), push=True)

    def _summary(self, req: ShiftingRequest) -> str:
        return f"{req.request_number}: {TYPE_LABELS[req.shifting_type].lower()} of {flat_label(req.flat)}"

    def _tell_approvers(self, req: ShiftingRequest) -> None:
        for uid in self._holders(req.society_id, APPROVE):
            if uid != req.created_by:
                self._notify(uid, "Shifting request", f"{self._summary(req)} is waiting for approval", req,
                             NotificationType.APPROVAL)

    def _tell_creator(self, req: ShiftingRequest) -> None:
        if req.created_by and req.created_by != req.decided_by:
            self._notify(req.created_by, f"Shifting request {req.status}", f"{self._summary(req)} was {req.status}",
                         req, NotificationType.INFO)
