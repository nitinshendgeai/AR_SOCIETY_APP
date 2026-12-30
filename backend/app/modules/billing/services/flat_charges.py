"""
Fines and additional charges on one flat (FlatCharge).

The committee or manager adds one with a reason; the maintenance calculator
puts it on the flat's next bill (see maintenance_calculator.py), and the member
is told when it is added. A one-off is marked billed against its bill and goes
back to waiting if that bill is cancelled; a recurring one goes on every bill
until it ends or is cancelled. Only a charge that is not on a bill yet can be
cancelled — one that is billed is reversed by cancelling the bill.
"""
from datetime import date, datetime
from decimal import Decimal
from typing import List, Optional
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.core.tenant_scope import resolve_create_society_id
from app.models.audit_log import AuditAction
from app.models.flat import Flat
from app.models.notification import NotificationChannel, NotificationType
from app.models.resident import Resident
from app.models.user import User
from app.modules.billing.models.billing import (
    ChargeType, FlatCharge, FlatChargeKind, FlatChargeStatus, InvoiceLineItem,
)
from app.modules.billing.services.credit_ledger import check_ledger, still_open_to_choice
from app.services.audit_service import AuditService
from app.services.notification_service import NotificationService


class FlatChargeService:

    def __init__(self, db: Session):
        self.db = db

    def _scoped(self, user: Optional[User], charge: FlatCharge) -> FlatCharge:
        if user is not None and user.society_id is not None and charge.society_id != user.society_id:
            raise HTTPException(404, "Charge not found")
        return charge

    def get(self, charge_id: UUID, user: Optional[User] = None) -> FlatCharge:
        charge = self.db.get(FlatCharge, charge_id)
        if charge is None or not charge.is_active:
            raise HTTPException(404, "Charge not found")
        return self._scoped(user, charge)

    def create(self, data: dict, user: User, request=None) -> FlatCharge:
        society_id = resolve_create_society_id(user, data["society_id"])
        flat = self.db.get(Flat, data["flat_id"])
        if flat is None or not flat.is_active or not flat.wing or flat.wing.society_id != society_id:
            raise HTTPException(422, "Flat not found in this society")
        data = self._classified(data, society_id)
        charge = self._add(data, flat, society_id, user, request)
        self.db.commit()
        self.db.refresh(charge)
        return charge

    def update(self, charge_id: UUID, data: dict, user: User, request=None) -> FlatCharge:
        """Correct a charge that is still waiting (a repeating one: for the bills still to come). The flat and the
        kind stay as they are. Bills already made keep what is on their lines."""
        charge = self.db.get(FlatCharge, charge_id, with_for_update=True, populate_existing=True)
        if charge is None or not charge.is_active:
            raise HTTPException(404, "Charge not found")
        self._scoped(user, charge)
        if charge.source_type is not None:
            raise HTTPException(409, "This charge was raised by another part of the app and can't be edited here")
        if charge.status == FlatChargeStatus.BILLED:
            raise HTTPException(409, "This charge is already on a bill — cancel that bill, then edit it")
        if charge.status == FlatChargeStatus.CANCELLED:
            raise HTTPException(409, "A cancelled charge can't be edited")
        if data.get("end_date") and not data.get("recurring"):
            raise HTTPException(422, "An end date is for a recurring charge")
        if charge.recurring and not data.get("recurring") and self.db.query(InvoiceLineItem.id).filter(
                InvoiceLineItem.flat_charge_id == charge.id).first():
            # as a one-off it would be billed once more
            raise HTTPException(409, "This repeating charge is already on a bill — set an end date to stop it")
        data = self._classified({**data, "kind": charge.kind}, charge.society_id)
        fields = ("title", "reason", "amount", "gst_applicable", "effective_date", "recurring", "end_date",
                  "credit_ledger_id")
        old = {f: str(getattr(charge, f)) for f in fields}
        for f in fields:
            setattr(charge, f, data.get(f))
        charge.gst_applicable = bool(data.get("gst_applicable")) and charge.kind == FlatChargeKind.EXTRA
        charge.recurring = bool(data.get("recurring"))
        AuditService.log(db=self.db, action=AuditAction.UPDATE, module="billing", entity_id=str(charge.id),
                         entity_type="FlatCharge", user=user, request=request,
                         old_values=old, new_values={f: str(getattr(charge, f)) for f in fields})
        self.db.commit()
        self.db.refresh(charge)
        return charge

    def set_ledger(self, charge_id: UUID, ledger_id: UUID, user: User, request=None) -> FlatCharge:
        """Classify an additional charge that is still to be billed (or sits, unclassified, on an unissued bill)."""
        charge = self.get(charge_id, user)
        if charge.kind != FlatChargeKind.EXTRA or charge.source_type is not None:
            raise HTTPException(409, "Only an additional charge entered by hand can have its ledger chosen here")
        if not still_open_to_choice(charge):
            raise HTTPException(409, "This charge is already on a bill or cancelled")
        check_ledger(self.db, charge.society_id, ledger_id)
        old = charge.credit_ledger_id
        charge.credit_ledger_id = ledger_id
        AuditService.log(db=self.db, action=AuditAction.UPDATE, module="billing", entity_id=str(charge.id),
                         entity_type="FlatCharge", user=user, request=request,
                         old_values={"credit_ledger": str(old)}, new_values={"credit_ledger": str(ledger_id)})
        self.db.commit()
        self.db.refresh(charge)
        return charge

    def _classified(self, data: dict, society_id: UUID) -> dict:
        """An additional charge says which fund or income ledger it is for; the wording of its title never decides.
        A fine always goes to Fines & Penalties."""
        if data["kind"] != FlatChargeKind.EXTRA:
            return {**data, "credit_ledger_id": None}
        if not data.get("credit_ledger_id"):
            raise HTTPException(422, "Choose what this charge is for: a fund or an income ledger")
        check_ledger(self.db, society_id, data["credit_ledger_id"])
        return data

    def _add(self, data: dict, flat: Flat, society_id: UUID, user: User, request=None) -> FlatCharge:
        """One charge on one flat, flushed and its members told; the caller commits."""
        if data.get("end_date") and not data.get("recurring"):
            raise HTTPException(422, "An end date is for a recurring charge")
        charge = FlatCharge(
            society_id=society_id, flat_id=flat.id, created_by=user.id,
            kind=data["kind"], title=data["title"], reason=data.get("reason"),
            amount=data["amount"], gst_applicable=bool(data.get("gst_applicable")) and data["kind"] == FlatChargeKind.EXTRA,
            effective_date=data["effective_date"], recurring=bool(data.get("recurring")),
            end_date=data.get("end_date"), credit_ledger_id=data.get("credit_ledger_id"),
        )
        self.db.add(charge)
        self.db.flush()
        AuditService.log(db=self.db, action=AuditAction.CREATE, module="billing", entity_id=str(charge.id),
                         entity_type="FlatCharge", user=user, request=request,
                         new_values={"flat": str(flat.id), "kind": charge.kind.value, "title": charge.title,
                                     "amount": str(charge.amount), "recurring": charge.recurring})
        self.notify_flat(charge)
        return charge

    # ── The same charge on many flats ─────────────────────────────────────────────────────────────────────────────────

    MAX_BULK_FLATS = 1000

    def bulk_flats(self, society_id: UUID, flat_ids: Optional[List[UUID]], rented: bool,
                   wing_id: Optional[UUID]) -> List[Flat]:
        """The flats a bulk charge is for: the ones named, or every let-out (tenant occupied) flat, in one wing when
        given. Each must be an active flat of this society."""
        from app.models.flat import OccupancyStatus
        from app.models.wing import Wing
        if bool(flat_ids) == bool(rented):
            raise HTTPException(422, "Choose the flats, or all rented flats, not both and not neither")
        q = (self.db.query(Flat).join(Wing, Flat.wing_id == Wing.id)
             .filter(Wing.society_id == society_id, Flat.is_active == True))        # noqa: E712
        if flat_ids:
            ids = set(flat_ids)
            flats = q.filter(Flat.id.in_(ids)).all()
            if len(flats) != len(ids):
                raise HTTPException(422, "Some of those flats are not in this society")
        else:
            if wing_id is not None:
                q = q.filter(Flat.wing_id == wing_id)
            flats = q.filter(Flat.occupancy_status == OccupancyStatus.TENANT_OCCUPIED).all()
        if len(flats) > self.MAX_BULK_FLATS:
            raise HTTPException(422, f"At most {self.MAX_BULK_FLATS} flats at a time")
        return sorted(flats, key=lambda f: ((f.wing.name if f.wing else ""), f.flat_number))

    @staticmethod
    def flat_label(flat: Flat) -> str:
        return f"{flat.wing.name} / {flat.flat_number}" if flat.wing else flat.flat_number

    def create_bulk(self, data: dict, flat_ids: Optional[List[UUID]], rented: bool, wing_id: Optional[UUID],
                    dry_run: bool, user: User, request=None) -> dict:
        """The same fine or additional charge on many flats at once. A flat that already has the same charge waiting
        for its next bill (same kind, title, amount and repeat) is skipped, so sending it twice does not double it.
        `dry_run` says what would happen and writes nothing. One commit for all."""
        society_id = resolve_create_society_id(user, data["society_id"])
        if data.get("end_date") and not data.get("recurring"):
            raise HTTPException(422, "An end date is for a recurring charge")
        data = self._classified(data, society_id)
        flats = self.bulk_flats(society_id, flat_ids, rented, wing_id)
        title = (data["title"] or "").strip().lower()
        waiting = [] if not flats else self.db.query(FlatCharge).filter(
            FlatCharge.society_id == society_id, FlatCharge.is_active == True,       # noqa: E712
            FlatCharge.status == FlatChargeStatus.ACTIVE, FlatCharge.kind == data["kind"],
            FlatCharge.flat_id.in_([f.id for f in flats])).all()
        already = {c.flat_id for c in waiting
                   if (c.title or "").strip().lower() == title and Decimal(c.amount) == Decimal(data["amount"])
                   and bool(c.recurring) == bool(data.get("recurring"))
                   and c.credit_ledger_id == data.get("credit_ledger_id")}
        created, skipped = [], []
        for flat in flats:
            label = self.flat_label(flat)
            if flat.id in already:
                skipped.append({"flat": label, "reason": "Already has this charge waiting for its next bill"})
                continue
            created.append(label)
            if not dry_run:
                self._add({**data, "society_id": society_id}, flat, society_id, user, request)
        if not dry_run:
            self.db.commit()
        return {"dry_run": dry_run, "flats": len(flats), "created": len(created), "skipped": len(skipped),
                "flat_labels": created, "skipped_flats": skipped}

    def notify_flat(self, charge: FlatCharge) -> None:
        """Everyone in the flat with a login is told."""
        what = "fine" if charge.kind == FlatChargeKind.FINE else "additional charge"
        residents = self.db.query(Resident).filter(Resident.flat_id == charge.flat_id, Resident.is_active == True,  # noqa: E712
                                                   Resident.user_id.isnot(None)).all()
        for uid in {r.user_id for r in residents}:
            NotificationService.send(
                db=self.db, user_id=uid, title=f"A {what} has been added to your flat",
                body=f"₹{charge.amount} — {charge.title}. It will appear on your next maintenance bill.",
                type=NotificationType.WARNING if charge.kind == FlatChargeKind.FINE else NotificationType.INFO,
                channel=NotificationChannel.IN_APP, module="billing", entity_id=str(charge.id))

    # ── Charges raised by other modules (amenity bookings, parking violations) ───────────────────────────────────────

    def raise_for_source(self, *, society_id: UUID, flat_id: UUID, kind: FlatChargeKind, title: str, amount,
                         source_type: str, source_id: UUID, user: Optional[User], reason: Optional[str] = None,
                         charge_type: Optional[ChargeType] = None, effective_date: Optional[date] = None,
                         notify: bool = False, credit_ledger_id: Optional[UUID] = None) -> Optional[FlatCharge]:
        """A fine or additional charge on a flat for something another module recorded, to go on the flat's next bill.
        One per source and type: asked again for the same source it returns the one already there. Nothing for a nil
        amount. Flushed, not committed — the caller's own action commits it."""
        amount = Decimal(str(amount or 0)).quantize(Decimal("0.01"))
        if amount <= 0:
            return None
        existing = self.for_source(source_type, source_id)
        if existing is not None and existing.status != FlatChargeStatus.CANCELLED:
            return existing
        flat = self.db.get(Flat, flat_id)
        if flat is None or not flat.is_active or not flat.wing or flat.wing.society_id != society_id:
            raise HTTPException(422, "Flat not found in this society")
        charge = FlatCharge(
            society_id=society_id, flat_id=flat.id, created_by=user.id if user else None, kind=kind, title=title[:150],
            reason=reason, amount=amount, gst_applicable=False, effective_date=effective_date or date.today(),
            recurring=False, charge_type=charge_type if kind == FlatChargeKind.EXTRA else None,
            source_type=source_type, source_id=source_id, credit_ledger_id=credit_ledger_id)
        self.db.add(charge)
        self.db.flush()
        if notify:
            self.notify_flat(charge)
        return charge

    def for_source(self, source_type: str, source_id: UUID) -> Optional[FlatCharge]:
        """The charge raised for a source — the latest, if one was withdrawn and raised again."""
        return (self.db.query(FlatCharge).filter(
            FlatCharge.source_type == source_type, FlatCharge.source_id == source_id,
            FlatCharge.is_active == True)  # noqa: E712
            .order_by(FlatCharge.created_at.desc()).first())

    def withdraw_for_source(self, source_type: str, source_id: UUID, reason: str, user: Optional[User]) -> Optional[str]:
        """Take back the charge raised for a source while it is not on a bill. Returns what became of it: 'cancelled',
        'billed' (already on a bill: that bill's cancellation reverses it), or None when there was none. Not committed."""
        charge = self.for_source(source_type, source_id)
        if charge is None or charge.status == FlatChargeStatus.CANCELLED:
            return None
        if charge.status == FlatChargeStatus.BILLED:
            return "billed"
        charge.status = FlatChargeStatus.CANCELLED
        charge.cancelled_at = datetime.utcnow()
        charge.cancelled_by = user.id if user else None
        charge.cancel_reason = reason
        return "cancelled"

    def list_for_society(self, society_id: UUID, status: Optional[FlatChargeStatus] = None,
                         flat_id: Optional[UUID] = None, skip: int = 0, limit: int = 100) -> List[FlatCharge]:
        q = self.db.query(FlatCharge).filter(FlatCharge.society_id == society_id, FlatCharge.is_active == True)  # noqa: E712
        if status is not None:
            q = q.filter(FlatCharge.status == status)
        if flat_id is not None:
            q = q.filter(FlatCharge.flat_id == flat_id)
        return q.order_by(FlatCharge.created_at.desc()).offset(skip).limit(limit).all()

    def list_for_flat(self, flat_id: UUID) -> List[FlatCharge]:
        return self.db.query(FlatCharge).filter(
            FlatCharge.flat_id == flat_id, FlatCharge.is_active == True,  # noqa: E712
            FlatCharge.status != FlatChargeStatus.CANCELLED,
        ).order_by(FlatCharge.created_at.desc()).all()

    def cancel(self, charge_id: UUID, reason: str, user: User, request=None) -> FlatCharge:
        charge = self.get(charge_id, user)
        if charge.status == FlatChargeStatus.CANCELLED:
            raise HTTPException(409, "This charge is already cancelled")
        if charge.status == FlatChargeStatus.BILLED:
            raise HTTPException(409, "This charge is already on a bill — cancel that bill to reverse it")
        charge.status = FlatChargeStatus.CANCELLED
        charge.cancelled_at = datetime.utcnow()
        charge.cancelled_by = user.id
        charge.cancel_reason = reason
        AuditService.log(db=self.db, action=AuditAction.UPDATE, module="billing", entity_id=str(charge.id),
                         entity_type="FlatCharge", user=user, request=request,
                         old_values={"status": "active"}, new_values={"status": "cancelled", "reason": reason})
        self.db.commit()
        self.db.refresh(charge)
        return charge
