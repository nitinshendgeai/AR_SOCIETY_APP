"""Primary vehicles: a flat may register several two- and four-wheelers, and one of each is its primary.

The primary is the one allowed into the premises (the gate also lets in a further car that has its own allotted slot).
It is the vehicle someone chose, else one holding a parking slot, else the flat's first registered one of that kind, so
a flat's only two-wheeler or only car is primary without anyone doing anything, and removing the primary passes it on.
"""
from datetime import date
from typing import Iterable, Optional, Set
from uuid import UUID

from sqlalchemy.orm import Session

from app.models.vehicle import Vehicle, VehicleType
from app.modules.parking.models.parking import AllocationStatus, ParkingAllocation

BIKE_TYPES = (VehicleType.MOTORCYCLE, VehicleType.SCOOTER)
CAR_TYPES = (VehicleType.CAR, VehicleType.VAN)


def vehicle_group(vehicle_type) -> Optional[tuple]:
    """The kinds that share one primary with this one; None for a kind that has no primary (bicycle, truck...)."""
    vtype = vehicle_type if isinstance(vehicle_type, VehicleType) else VehicleType(vehicle_type)
    return next((g for g in (BIKE_TYPES, CAR_TYPES) if vtype in g), None)


def slot_holders(db: Session, vehicles: list) -> Set[UUID]:
    """Which of these vehicles have a parking slot of their own (set on the vehicle, or an active allotment)."""
    held = {v.id for v in vehicles if v.parking_slot}
    if vehicles:
        rows = db.query(ParkingAllocation.vehicle_id).filter(
            ParkingAllocation.vehicle_id.in_([v.id for v in vehicles]), ParkingAllocation.is_active == True,  # noqa: E712
            ParkingAllocation.status == AllocationStatus.ACTIVE, ParkingAllocation.start_date <= date.today())
        held |= {r[0] for r in rows}
    return held


def primary_ids(db: Session, flat_ids: Iterable[UUID]) -> Set[UUID]:
    """The primary two-wheeler and four-wheeler of each of these flats."""
    wanted = {f for f in flat_ids if f is not None}
    if not wanted:
        return set()
    rows = (db.query(Vehicle).filter(Vehicle.flat_id.in_(wanted), Vehicle.is_active == True)  # noqa: E712
            .order_by(Vehicle.created_at, Vehicle.vehicle_number).all())
    held = slot_holders(db, rows)
    rows.sort(key=lambda v: (not v.chosen_primary, v.id not in held))      # stable: then first registered
    first = {}
    for v in rows:
        group = vehicle_group(v.vehicle_type)
        if group is not None:
            first.setdefault((v.flat_id, group), v.id)
    return set(first.values())


def mark_primary(db: Session, vehicles: list) -> list:
    """Set `is_primary` on each vehicle, for the API's answer."""
    ids = primary_ids(db, (v.flat_id for v in vehicles))
    for v in vehicles:
        v.is_primary = v.id in ids
    return vehicles


def choose_primary(db: Session, vehicle: Vehicle) -> None:
    """Make this vehicle its flat's primary of its kind. The caller commits."""
    db.query(Vehicle).filter(Vehicle.flat_id == vehicle.flat_id,
                             Vehicle.vehicle_type.in_(vehicle_group(vehicle.vehicle_type))
                             ).update({Vehicle.chosen_primary: False}, synchronize_session="fetch")
    vehicle.chosen_primary = True
