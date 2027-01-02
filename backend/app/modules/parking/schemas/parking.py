from pydantic import BaseModel, Field, field_validator
from typing import Optional, List
from uuid import UUID
from datetime import date, datetime
from decimal import Decimal
from app.schemas.common import OrmBase, TimestampSchema
from app.modules.parking.models.parking import (
    SlotType, SlotStatus, AllocationStatus, VisitorParkingStatus,
    ViolationType, AccessType, AccessMethod,
)
from app.utils.vehicle_number import normalize_vehicle_number


class ZoneCreate(OrmBase):
    society_id: UUID; name: str; code: Optional[str] = None
    description: Optional[str] = None
    monthly_rate: Optional[Decimal] = Field(default=None, ge=0, le=Decimal("99999999.99"))

class ZoneUpdate(OrmBase):
    """Only the rate can change today. `monthly_rate: null` clears it (the charge head's rate applies again)."""
    monthly_rate: Optional[Decimal] = Field(default=None, ge=0, le=Decimal("99999999.99"))

class ZoneOut(TimestampSchema):
    society_id: UUID; name: str; code: Optional[str]
    description: Optional[str]; total_slots: int
    monthly_rate: Optional[Decimal] = None


class FloorCreate(OrmBase):
    zone_id: UUID; society_id: UUID; name: str; level: Optional[int] = None

class FloorOut(TimestampSchema):
    zone_id: UUID; society_id: UUID; name: str; level: Optional[int]; total_slots: int


class SlotCreate(OrmBase):
    society_id: UUID; zone_id: UUID; floor_id: Optional[UUID] = None
    slot_number: str; slot_type: SlotType = SlotType.RESIDENT
    is_covered: bool = False; is_ev_charging: bool = False
    length_ft: Optional[int] = None; width_ft: Optional[int] = None
    notes: Optional[str] = None

class SlotUpdate(OrmBase):
    slot_type: Optional[SlotType]   = None
    status:    Optional[SlotStatus] = None
    is_covered: Optional[bool]      = None
    is_ev_charging: Optional[bool]  = None
    rfid_reader_id: Optional[str]   = None
    camera_id:      Optional[str]   = None
    barrier_id:     Optional[str]   = None
    notes:          Optional[str]   = None

class SlotOut(TimestampSchema):
    society_id: UUID; zone_id: UUID; floor_id: Optional[UUID]
    slot_number: str; slot_type: SlotType; status: SlotStatus
    is_covered: bool; is_ev_charging: bool
    rfid_reader_id: Optional[str]; camera_id: Optional[str]


class AllocationCreate(OrmBase):
    society_id: UUID; slot_id: UUID
    flat_id:    Optional[UUID]  = None
    vehicle_id: Optional[UUID]  = None
    allocated_to_user: Optional[UUID] = None
    allocation_type: SlotType   = SlotType.RESIDENT
    start_date: date
    end_date:   Optional[date]  = None
    monthly_charge: Optional[int] = None
    notes: Optional[str]        = None

class AllocationUpdate(OrmBase):
    """Correct an active allocation. Only the fields sent are changed; a null clears the vehicle or the charge."""
    flat_id:        Optional[UUID] = None
    vehicle_id:     Optional[UUID] = None
    slot_id:        Optional[UUID] = None
    monthly_charge: Optional[int]  = Field(None, ge=0)

class AllocationOut(TimestampSchema):
    society_id: UUID; slot_id: UUID; flat_id: Optional[UUID]
    vehicle_id: Optional[UUID]; allocation_type: SlotType
    status: AllocationStatus; start_date: date; end_date: Optional[date]
    monthly_charge: Optional[int]; released_at: Optional[datetime]
    slot_number: Optional[str] = None
    vehicle_number: Optional[str] = None
    vehicle_type: Optional[str] = None
    flat_number: Optional[str] = None
    wing_name: Optional[str] = None


class VisitorParkingCreate(OrmBase):
    society_id:     UUID
    slot_id:        Optional[UUID] = None
    visitor_id:     Optional[UUID] = None
    vehicle_number: str
    vehicle_type:   Optional[str] = None
    host_flat_id:   Optional[UUID] = None
    expected_duration_hours: int = 4
    purpose: Optional[str] = None

    @field_validator("vehicle_number")
    @classmethod
    def normalize(cls, v): return normalize_vehicle_number(v)

class VisitorParkingOut(TimestampSchema):
    society_id: UUID; slot_id: Optional[UUID]; vehicle_number: str
    vehicle_type: Optional[str]; status: VisitorParkingStatus
    check_in_time: Optional[datetime]; check_out_time: Optional[datetime]
    expected_duration_hours: int; temp_access_code: Optional[str]
    host_flat_id: Optional[UUID]


class ViolationCreate(OrmBase):
    society_id: UUID; slot_id: Optional[UUID] = None
    vehicle_number: str; vehicle_id: Optional[UUID] = None
    violation_type: ViolationType
    description: Optional[str] = None
    photo_url: Optional[str]   = None
    fine_amount: Optional[int] = None

    @field_validator("vehicle_number")
    @classmethod
    def normalize(cls, v): return normalize_vehicle_number(v)

class ViolationOut(TimestampSchema):
    society_id: UUID; slot_id: Optional[UUID]; vehicle_number: str
    violation_type: ViolationType; description: Optional[str]
    is_resolved: bool; resolved_at: Optional[datetime]; fine_amount: Optional[int]
    # Where the fine stands on the flat's maintenance bills: None (not charged), waiting, billed or cancelled
    fine_status: Optional[str] = None


class ViolationFine(OrmBase):
    """Charge a violation's fine to a flat. The flat defaults to the registered vehicle's; the amount to the fine
    recorded with the violation."""
    flat_id: Optional[UUID] = None
    amount: Optional[int] = Field(default=None, gt=0, le=1_000_000)


class ViolationWaive(OrmBase):
    reason: str = Field(min_length=3, max_length=500)


class AccessLogCreate(OrmBase):
    """vehicle_id and is_authorized are NOT accepted here — a client claiming
    a scan is authorized would otherwise be trusted at face value. The
    service always re-resolves both server-side from the vehicle_number,
    the same lookup GateVehicleLookupOut exposes for the pre-entry check."""
    society_id:    UUID
    vehicle_number: str
    access_type:   AccessType
    access_method: AccessMethod = AccessMethod.MANUAL
    slot_id:       Optional[UUID] = None
    gate_id:       Optional[UUID] = None
    rfid_tag:      Optional[str]  = None
    notes:         Optional[str]  = None

    @field_validator("vehicle_number")
    @classmethod
    def normalize(cls, v): return normalize_vehicle_number(v)

class AccessLogOut(TimestampSchema):
    society_id: UUID; vehicle_number: str; access_type: AccessType
    access_method: AccessMethod; access_time: datetime
    slot_id: Optional[UUID]; is_authorized: bool; rfid_tag: Optional[str]


class GateVehicleLookupOut(OrmBase):
    """Read-only pre-entry check for a security gate: does this vehicle
    number belong to a registered resident/tenant vehicle or an active
    visitor parking record? Not itself an access log entry — see
    POST /parking/access-log for that."""
    vehicle_number: str
    authorized:     bool
    # allowed: let it in · no_parking: registered here but has no parking · not_primary: not the flat's primary
    # vehicle · unregistered: not known
    status:         str = "unregistered"
    category:       str   # "resident" | "tenant" | "visitor" | "unregistered"
    vehicle_type:   Optional[str] = None
    flat_number:    Optional[str] = None
    wing_name:      Optional[str] = None
    owner_name:     Optional[str] = None
    parking_slot:   Optional[str] = None
    visitor_purpose: Optional[str] = None
    visitor_check_in_time: Optional[datetime] = None
    message:        str


class VehicleParkingOut(OrmBase):
    """A registered vehicle and whether it has parking — what the committee works
    from to allot parking to the vehicles residents and tenants have added."""
    id: UUID; vehicle_number: str; vehicle_type: str
    make: Optional[str] = None; model: Optional[str] = None; color: Optional[str] = None
    flat_id: Optional[UUID] = None; flat_number: Optional[str] = None; wing_name: Optional[str] = None
    owner_name: Optional[str] = None
    category: str                       # "resident" | "tenant"
    has_parking: bool
    parking_slot: Optional[str] = None
    allocation_id: Optional[UUID] = None
    allocation_type: Optional[str] = None
    end_date: Optional[date] = None
    monthly_charge: Optional[int] = None


# ── Rented parking register ───────────────────────────────────────────────────
class ParkingRentIn(BaseModel):
    owner_flat_id:  UUID
    renter_flat_id: UUID
    monthly_rent:   Decimal = Field(ge=0, le=10_000_000, decimal_places=2)
    start_date:     date
    end_date:       Optional[date] = None
    parking_number: Optional[str] = Field(None, max_length=30)
    owner_name:     Optional[str] = Field(None, max_length=200)
    renter_name:    Optional[str] = Field(None, max_length=200)
    notes:          Optional[str] = Field(None, max_length=1000)


class ParkingRentCreate(ParkingRentIn):
    society_id: Optional[UUID] = None


class ParkingRentOut(BaseModel):
    id: UUID
    owner_flat_id: UUID
    owner_wing: str
    owner_flat: str
    owner_name: Optional[str] = None
    renter_flat_id: UUID
    renter_wing: str
    renter_flat: str
    renter_name: Optional[str] = None
    parking_number: Optional[str] = None
    monthly_rent: float
    start_date: date
    end_date: Optional[date] = None
    status: str                      # upcoming | active | ended
    notes: Optional[str] = None
