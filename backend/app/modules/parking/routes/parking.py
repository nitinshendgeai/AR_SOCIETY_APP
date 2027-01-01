from typing import List, Optional
from uuid import UUID
from fastapi import APIRouter, Depends, Request, Query, Response
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.core.dependencies import (
    get_current_user, require_roles,
    require_admin_committee, require_security, require_any_member, require_manager_above,
)
from app.core.tenant_scope import assert_society_access
from app.models.user import User
from app.modules.parking.schemas.parking import (
    ZoneCreate, ZoneUpdate, ZoneOut, FloorCreate, FloorOut,
    SlotCreate, SlotUpdate, SlotOut,
    AllocationCreate, AllocationUpdate, AllocationOut,
    VisitorParkingCreate, VisitorParkingOut,
    ViolationCreate, ViolationOut, ViolationFine, ViolationWaive,
    AccessLogCreate, AccessLogOut, GateVehicleLookupOut, VehicleParkingOut,
    ParkingRentCreate, ParkingRentIn, ParkingRentOut,
)
from app.modules.parking.models.parking import SlotType
from app.models.society import Society
from app.modules.parking.services.parking_service import ParkingService
from app.modules.parking.services.parking_rent import ParkingRentService
from app.modules.parking.services.parking_rent_files import render_parking_rent_pdf, render_parking_rent_xlsx
from app.modules.parking.services.vehicle_report import VehicleReportService
from app.modules.parking.services.vehicle_report_files import render_vehicle_report_pdf, render_vehicle_report_xlsx

router = APIRouter(prefix="/parking", tags=["Parking Management"])

admin_committee = require_admin_committee
security_above  = require_security
any_member      = require_any_member


# ── Zones ─────────────────────────────────────────────────────────────────────
@router.post("/zones", response_model=ZoneOut, status_code=201, dependencies=[Depends(admin_committee)])
def create_zone(data: ZoneCreate, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return ParkingService(db).create_zone(data, user)

@router.patch("/zones/{zone_id}", response_model=ZoneOut, dependencies=[Depends(admin_committee)])
def update_zone(zone_id: UUID, data: ZoneUpdate, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return ParkingService(db).update_zone(zone_id, data, user)

@router.delete("/zones/{zone_id}", status_code=204, dependencies=[Depends(admin_committee)])
def delete_zone(zone_id: UUID, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Remove a zone entered by mistake. Refused (409) while it still has slots."""
    ParkingService(db).delete_zone(zone_id, user)

@router.get("/zones/{society_id}", response_model=List[ZoneOut], dependencies=[Depends(any_member)])
def list_zones(society_id: UUID, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return ParkingService(db).list_zones(society_id, user)


# ── Floors ────────────────────────────────────────────────────────────────────
@router.post("/floors", response_model=FloorOut, status_code=201, dependencies=[Depends(admin_committee)])
def create_floor(data: FloorCreate, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return ParkingService(db).create_floor(data, user)


# ── Slots ─────────────────────────────────────────────────────────────────────
@router.post("/slots", response_model=SlotOut, status_code=201, dependencies=[Depends(admin_committee)])
def create_slot(data: SlotCreate, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return ParkingService(db).create_slot(data, user)

@router.patch("/slots/{slot_id}", response_model=SlotOut, dependencies=[Depends(admin_committee)])
def update_slot(slot_id: UUID, data: SlotUpdate, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return ParkingService(db).update_slot(slot_id, data, user)

@router.delete("/slots/{slot_id}", status_code=204, dependencies=[Depends(admin_committee)])
def delete_slot(slot_id: UUID, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Remove a slot entered by mistake. Refused (409) while it is allocated."""
    ParkingService(db).delete_slot(slot_id, user)

@router.get("/slots/{slot_id}", response_model=SlotOut, dependencies=[Depends(any_member)])
def get_slot(slot_id: UUID, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return ParkingService(db).get_slot(slot_id, user)

@router.get("/slots/zone/{zone_id}", response_model=List[SlotOut], dependencies=[Depends(any_member)])
def slots_by_zone(zone_id: UUID, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return ParkingService(db).list_slots_by_zone(zone_id, user)

@router.get("/slots/available/{society_id}", response_model=List[SlotOut], dependencies=[Depends(any_member)])
def available_slots(society_id: UUID, slot_type: Optional[SlotType] = None, db: Session = Depends(get_db),
                    user: User = Depends(get_current_user)):
    return ParkingService(db).get_available_slots(society_id, user, slot_type)

@router.get("/slots/society/{society_id}", response_model=List[SlotOut], dependencies=[Depends(admin_committee)])
def slots_by_society(society_id: UUID, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """All slots for the society regardless of status — for the parking
    management screen, where an admin needs to see occupied/blocked slots
    too, not just what's currently available for a new allocation."""
    return ParkingService(db).list_slots_by_society(society_id, user)


# ── Registered vehicles and their parking ─────────────────────────────────────
@router.get("/vehicles/society/{society_id}", response_model=List[VehicleParkingOut],
            dependencies=[Depends(admin_committee)])
def vehicles_with_parking(society_id: UUID, parking: Optional[str] = Query(None, pattern="^(none|allotted)$",
                              description="'none' = still without parking, 'allotted' = has parking"),
                          db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Every vehicle residents and tenants have registered, and whether it has parking."""
    return ParkingService(db).vehicles_overview(society_id, user, parking)


# ── Allocations ───────────────────────────────────────────────────────────────
@router.post("/allocations", response_model=AllocationOut, status_code=201)
def allocate_slot(data: AllocationCreate, request: Request, db: Session = Depends(get_db),
                  user: User = Depends(admin_committee)):
    return ParkingService(db).allocate_slot(data, user, request)

@router.patch("/allocations/{allocation_id}", response_model=AllocationOut)
def update_allocation(allocation_id: UUID, data: AllocationUpdate, request: Request, db: Session = Depends(get_db),
                      user: User = Depends(admin_committee)):
    return ParkingService(db).update_allocation(allocation_id, data, user, request)

@router.post("/allocations/{allocation_id}/release", response_model=AllocationOut)
def release_slot(allocation_id: UUID, request: Request, db: Session = Depends(get_db),
                 user: User = Depends(admin_committee)):
    return ParkingService(db).release_slot(allocation_id, user, request)

@router.get("/allocations/society/{society_id}", response_model=List[AllocationOut],
            dependencies=[Depends(admin_committee)])
def list_allocations(society_id: UUID, skip: int = 0, limit: int = 50, active_only: bool = False,
                     db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """`active_only=true` returns every active allocation (skip and limit do not apply)."""
    return ParkingService(db).get_allocations(society_id, user, skip, limit, active_only)

@router.get("/allocations/flat/{flat_id}", response_model=List[AllocationOut],
            dependencies=[Depends(any_member)])
def flat_allocations(flat_id: UUID, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return ParkingService(db).get_flat_allocations(flat_id, user)


# ── Visitor parking ───────────────────────────────────────────────────────────
@router.post("/visitor", response_model=VisitorParkingOut, status_code=201)
def assign_visitor_parking(data: VisitorParkingCreate, request: Request,
                            db: Session = Depends(get_db), user: User = Depends(security_above)):
    return ParkingService(db).assign_visitor_parking(data, user, request)

@router.post("/visitor/{vp_id}/checkout", response_model=VisitorParkingOut)
def checkout_visitor(vp_id: UUID, request: Request, db: Session = Depends(get_db),
                     user: User = Depends(security_above)):
    return ParkingService(db).checkout_visitor_parking(vp_id, user, request)

@router.get("/visitor/active/{society_id}", response_model=List[VisitorParkingOut],
            dependencies=[Depends(security_above)])
def active_visitor_parking(society_id: UUID, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return ParkingService(db).get_active_visitor_parking(society_id, user)


# ── Violations ────────────────────────────────────────────────────────────────
@router.post("/violations", response_model=ViolationOut, status_code=201)
def report_violation(data: ViolationCreate, request: Request, db: Session = Depends(get_db),
                     user: User = Depends(security_above)):
    return ParkingService(db).report_violation(data, user, request)

@router.post("/violations/{violation_id}/fine", response_model=ViolationOut, dependencies=[Depends(require_manager_above)])
def bill_violation_fine(violation_id: UUID, data: ViolationFine, request: Request, db: Session = Depends(get_db),
                        user: User = Depends(get_current_user)):
    """Charge the fine to a flat: it goes on the flat's next maintenance bill."""
    return ParkingService(db).bill_fine(violation_id, data, user, request)

@router.post("/violations/{violation_id}/waive-fine", response_model=ViolationOut,
             dependencies=[Depends(require_manager_above)])
def waive_violation_fine(violation_id: UUID, data: ViolationWaive, request: Request, db: Session = Depends(get_db),
                         user: User = Depends(get_current_user)):
    return ParkingService(db).waive_fine(violation_id, data, user, request)

@router.post("/violations/{violation_id}/resolve", response_model=ViolationOut)
def resolve_violation(violation_id: UUID, db: Session = Depends(get_db),
                      user: User = Depends(security_above)):
    return ParkingService(db).resolve_violation(violation_id, user)

@router.get("/violations/society/{society_id}", response_model=List[ViolationOut],
            dependencies=[Depends(security_above)])
def list_violations(society_id: UUID, unresolved_only: bool = False, db: Session = Depends(get_db),
                    user: User = Depends(get_current_user)):
    return ParkingService(db).get_violations(society_id, user, unresolved_only)


# ── Gate validation ───────────────────────────────────────────────────────────
@router.get("/gate/validate/{society_id}/{vehicle_number}", response_model=GateVehicleLookupOut)
def validate_vehicle_at_gate(society_id: UUID, vehicle_number: str,
                              db: Session = Depends(get_db),
                              user: User = Depends(security_above)):
    """Read-only pre-entry check a security guard runs before opening the
    gate — does NOT itself create an access log entry (see POST
    /access-log for that, once the guard decides to let the vehicle in)."""
    assert_society_access(user, society_id)
    return ParkingService(db).validate_vehicle_at_gate(society_id, vehicle_number)


# ── Access logs ───────────────────────────────────────────────────────────────
@router.post("/access-log", response_model=AccessLogOut, status_code=201)
def log_access(data: AccessLogCreate, db: Session = Depends(get_db),
               user: User = Depends(security_above)):
    return ParkingService(db).log_access(data, user)

@router.get("/access-log/society/{society_id}", response_model=List[AccessLogOut],
            dependencies=[Depends(security_above)])
def society_access_logs(society_id: UUID, skip: int = 0, limit: int = 100,
                         db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return ParkingService(db).get_access_logs(society_id, user, skip, limit)

@router.get("/access-log/vehicle/{vehicle_number}", response_model=List[AccessLogOut],
            dependencies=[Depends(security_above)])
def vehicle_access_history(vehicle_number: str, society_id: Optional[UUID] = Query(None, description="Platform admins only"),
                           db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """A plate's gate history in the caller's own society."""
    return ParkingService(db).get_vehicle_access_history(vehicle_number, user, society_id)


# ── The vehicle report ────────────────────────────────────────────────────────
_XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
REPORT_SCREEN_ROWS = 100          # rows per list on the screen; the printout and the file carry them all


@router.get("/report/{society_id}", dependencies=[Depends(require_manager_above)])
def vehicle_report(society_id: UUID, month: Optional[str] = Query(None, pattern=r"^\d{4}-\d{2}$"),
                   wing_id: Optional[UUID] = None, flat_id: Optional[UUID] = None,
                   db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Vehicles, parking, the month's violations and fines, and the month's gate movements - narrowed to a wing or a flat."""
    return VehicleReportService(db).build(society_id, user, month, wing_id, flat_id, limit=REPORT_SCREEN_ROWS)


@router.get("/report/{society_id}/file", dependencies=[Depends(require_manager_above)])
def vehicle_report_file(society_id: UUID, format: str = Query("pdf", pattern="^(pdf|xlsx)$"),
                        month: Optional[str] = Query(None, pattern=r"^\d{4}-\d{2}$"),
                        wing_id: Optional[UUID] = None, flat_id: Optional[UUID] = None,
                        db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """The same report in full, as a PDF to print or an Excel file."""
    data = VehicleReportService(db).build(society_id, user, month, wing_id, flat_id, limit=None)
    society = db.query(Society).filter(Society.id == society_id).first()
    stem = f"Vehicle-Report-{data['month']}"
    if format == "xlsx":
        return Response(content=render_vehicle_report_xlsx(data, society), media_type=_XLSX,
                        headers={"Content-Disposition": f"attachment; filename={stem}.xlsx"})
    return Response(content=render_vehicle_report_pdf(data, society), media_type="application/pdf",
                    headers={"Content-Disposition": f"inline; filename={stem}.pdf"})


# ── Rented parking register (a record only: no billing, no accounts) ──────────
_RENT_STATUS = "^(upcoming|active|ended)$"


@router.post("/rents", response_model=ParkingRentOut, status_code=201)
def add_parking_rent(data: ParkingRentCreate, request: Request, db: Session = Depends(get_db),
                     user: User = Depends(admin_committee)):
    return ParkingRentService(db).create(data, user, request)


@router.put("/rents/{rent_id}", response_model=ParkingRentOut)
def change_parking_rent(rent_id: UUID, data: ParkingRentIn, request: Request, db: Session = Depends(get_db),
                        user: User = Depends(admin_committee)):
    return ParkingRentService(db).update(rent_id, data, user, request)


@router.delete("/rents/{rent_id}", status_code=204)
def remove_parking_rent(rent_id: UUID, request: Request, db: Session = Depends(get_db),
                        user: User = Depends(admin_committee)):
    ParkingRentService(db).remove(rent_id, user, request)


@router.get("/rents/society/{society_id}", response_model=List[ParkingRentOut])
def parking_rent_register(society_id: UUID, status: Optional[str] = Query(None, pattern=_RENT_STATUS),
                          db: Session = Depends(get_db), user: User = Depends(admin_committee)):
    return ParkingRentService(db).register(society_id, user, status)


@router.get("/rents/society/{society_id}/file")
def parking_rent_file(society_id: UUID, format: str = Query("pdf", pattern="^(pdf|xlsx)$"),
                      status: Optional[str] = Query(None, pattern=_RENT_STATUS),
                      db: Session = Depends(get_db), user: User = Depends(admin_committee)):
    rows = ParkingRentService(db).register(society_id, user, status)
    society = db.query(Society).filter(Society.id == society_id).first()
    if format == "xlsx":
        return Response(content=render_parking_rent_xlsx(rows, society), media_type=_XLSX,
                        headers={"Content-Disposition": "attachment; filename=Rented-Parking.xlsx"})
    return Response(content=render_parking_rent_pdf(rows, society), media_type="application/pdf",
                    headers={"Content-Disposition": "inline; filename=Rented-Parking.pdf"})
