"""The rented parking register: which flat has let its parking to which other flat, for how much and for how long.

A register only. Nothing here bills, posts to the accounts or changes a slot allocation or the gate check."""
from datetime import date
from typing import List, Optional
from uuid import UUID

from fastapi import HTTPException, Request
from sqlalchemy.orm import Session, joinedload

from app.core.tenant_scope import assert_society_access, resolve_create_society_id
from app.models.audit_log import AuditAction
from app.models.flat import Flat
from app.models.resident import Resident
from app.models.user import User
from app.models.wing import Wing
from app.modules.parking.models.parking import ParkingRent
from app.modules.parking.schemas.parking import ParkingRentCreate, ParkingRentIn
from app.services.audit_service import AuditService
from app.utils.local_time import society_today


def rent_status(row: ParkingRent, today: date) -> str:
    if row.start_date > today:
        return "upcoming"
    if row.end_date is not None and row.end_date < today:
        return "ended"
    return "active"


def _clean(value: Optional[str]) -> Optional[str]:
    return (value or "").strip() or None


class ParkingRentService:
    def __init__(self, db: Session):
        self.db = db

    def _flat(self, flat_id: UUID, society_id: UUID) -> Flat:
        flat = (self.db.query(Flat).join(Wing, Flat.wing_id == Wing.id)
                .filter(Flat.id == flat_id, Wing.society_id == society_id, Flat.is_active == True).first())  # noqa: E712
        if not flat:
            raise HTTPException(404, "Flat not found")
        return flat

    def _member_name(self, flat_id: UUID) -> Optional[str]:
        resident = (self.db.query(Resident).filter(Resident.flat_id == flat_id, Resident.is_active == True)  # noqa: E712
                    .order_by(Resident.is_primary.desc(), Resident.created_at).first())
        return resident.full_name if resident else None

    def _get(self, rent_id: UUID, user: User) -> ParkingRent:
        row = self.db.query(ParkingRent).filter(ParkingRent.id == rent_id, ParkingRent.is_active == True).first()  # noqa: E712
        # Another society's entry is reported as not found, so ids can't be probed.
        if not row or (user.society_id is not None and row.society_id != user.society_id):
            raise HTTPException(404, "Record not found")
        return row

    def _values(self, data: ParkingRentIn, society_id: UUID, rent_id: Optional[UUID] = None) -> dict:
        if data.owner_flat_id == data.renter_flat_id:
            raise HTTPException(422, "The owner's flat and the renter's flat cannot be the same")
        if data.end_date is not None and data.end_date < data.start_date:
            raise HTTPException(422, "The end date cannot be before the start date")
        self._flat(data.owner_flat_id, society_id)
        self._flat(data.renter_flat_id, society_id)
        number = _clean(data.parking_number)
        # The same parking cannot be let twice for the same days.
        others = self.db.query(ParkingRent).filter(
            ParkingRent.society_id == society_id, ParkingRent.owner_flat_id == data.owner_flat_id,
            ParkingRent.is_active == True)  # noqa: E712
        for other in others:
            if other.id == rent_id or (other.parking_number or "").lower() != (number or "").lower():
                continue
            # Without a parking number a flat may have several spaces: only an identical renter is a repeat.
            if number is None and other.renter_flat_id != data.renter_flat_id:
                continue
            if other.start_date <= (data.end_date or date.max) and data.start_date <= (other.end_date or date.max):
                raise HTTPException(409, "This parking is already recorded as rented for part of that period")
        return {
            "owner_flat_id": data.owner_flat_id, "renter_flat_id": data.renter_flat_id,
            "owner_name": _clean(data.owner_name) or self._member_name(data.owner_flat_id),
            "renter_name": _clean(data.renter_name) or self._member_name(data.renter_flat_id),
            "parking_number": number, "monthly_rent": data.monthly_rent,
            "start_date": data.start_date, "end_date": data.end_date, "notes": _clean(data.notes),
        }

    def _audit(self, action, row: ParkingRent, user: User, request: Optional[Request], note: str):
        AuditService.log(db=self.db, action=action, module="parking", entity_type="ParkingRent", entity_id=row.id,
                         user=user, request=request, notes=note,
                         new_values={"monthly_rent": str(row.monthly_rent), "start_date": str(row.start_date),
                                     "end_date": str(row.end_date) if row.end_date else None})

    def create(self, data: ParkingRentCreate, user: User, request: Optional[Request] = None) -> dict:
        society_id = resolve_create_society_id(user, data.society_id)
        row = ParkingRent(society_id=society_id, created_by=user.id, **self._values(data, society_id))
        self.db.add(row)
        self.db.flush()
        self._audit(AuditAction.CREATE, row, user, request, "Rented parking recorded")
        self.db.commit()
        return self._out(row, society_today(self.db, row.society_id))

    def update(self, rent_id: UUID, data: ParkingRentIn, user: User, request: Optional[Request] = None) -> dict:
        row = self._get(rent_id, user)
        for key, value in self._values(data, row.society_id, rent_id=row.id).items():
            setattr(row, key, value)
        self._audit(AuditAction.UPDATE, row, user, request, "Rented parking changed")
        self.db.commit()
        return self._out(row, society_today(self.db, row.society_id))

    def remove(self, rent_id: UUID, user: User, request: Optional[Request] = None) -> None:
        row = self._get(rent_id, user)
        row.is_active = False
        self._audit(AuditAction.DELETE, row, user, request, "Rented parking entry removed")
        self.db.commit()

    def _out(self, row: ParkingRent, today: date) -> dict:
        owner, renter = row.owner_flat, row.renter_flat
        return {
            "id": row.id,
            "owner_flat_id": row.owner_flat_id, "owner_wing": owner.wing.name, "owner_flat": owner.flat_number,
            "owner_name": row.owner_name,
            "renter_flat_id": row.renter_flat_id, "renter_wing": renter.wing.name, "renter_flat": renter.flat_number,
            "renter_name": row.renter_name,
            "parking_number": row.parking_number, "monthly_rent": float(row.monthly_rent),
            "start_date": row.start_date, "end_date": row.end_date, "status": rent_status(row, today),
            "notes": row.notes,
        }

    def register(self, society_id: UUID, user: User, status: Optional[str] = None) -> List[dict]:
        assert_society_access(user, society_id)
        rows = (self.db.query(ParkingRent)
                .options(joinedload(ParkingRent.owner_flat).joinedload(Flat.wing),
                         joinedload(ParkingRent.renter_flat).joinedload(Flat.wing))
                .filter(ParkingRent.society_id == society_id, ParkingRent.is_active == True)  # noqa: E712
                .all())
        today = society_today(self.db, society_id)
        out = [self._out(r, today) for r in rows]
        out.sort(key=lambda r: (r["owner_wing"], r["owner_flat"], r["start_date"]))
        return [r for r in out if status is None or r["status"] == status]
