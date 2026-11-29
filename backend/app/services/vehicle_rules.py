"""One bike per flat.

A flat may have only one motorcycle or scooter registered at a time (cars and other vehicles are not limited here).
Parking billing charges the bike rate once per flat, so a second bike would be parked for free; registration, editing
and the import therefore refuse it.
"""
from typing import Optional
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.models.vehicle import Vehicle, VehicleType

BIKE_TYPES = (VehicleType.MOTORCYCLE, VehicleType.SCOOTER)


def assert_one_bike(db: Session, flat_id: Optional[UUID], vehicle_type, exclude_id: Optional[UUID] = None,
                    extra: int = 0) -> None:
    """Raise 409 when adding / keeping this vehicle would give the flat a second bike. `extra` counts bikes a dry-run
    import has already accepted for this flat (they are not in the database yet)."""
    if flat_id is None:
        return
    vtype = vehicle_type if isinstance(vehicle_type, VehicleType) else VehicleType(vehicle_type)
    if vtype not in BIKE_TYPES:
        return
    q = db.query(Vehicle).filter(Vehicle.flat_id == flat_id, Vehicle.is_active == True,  # noqa: E712
                                 Vehicle.vehicle_type.in_(BIKE_TYPES))
    if exclude_id is not None:
        q = q.filter(Vehicle.id != exclude_id)
    have = q.first()
    if have is not None:
        raise HTTPException(409, f"This flat already has a bike ({have.vehicle_number}). Only one bike per flat is allowed.")
    if extra:
        raise HTTPException(409, "This flat already has a bike in this sheet. Only one bike per flat is allowed.")
