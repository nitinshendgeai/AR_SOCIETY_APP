"""Parking billing set up in one form.

Parking is billed to the flats that own a four-wheeler slot in the chosen zone (the Tower), from these parts:

- the fixed car-parking charge per slot per month (the zone's monthly rate),
- the shared running costs of that parking - Tower AMC, the parking meter bill, the wallet (attendant) salary, fire
  AMC - each one charge head tied to the zone, billed per slot held,
- the bike charge, once per flat with an allotted bike slot (only one bike per flat is allowed).

Saving the form writes the ordinary charge heads and the zone rate, so every monthly cycle picks them up in the
maintenance bill with no other step. How each cost is billed:

  actual       the approved expenses of the cycle on the ledgers linked to the cost's element, shared equally per slot
  monthly      a fixed total per month, shared equally over all slots in the zone (a salary)
  per_slot     a fixed amount per slot per month
"""
from decimal import Decimal
from typing import Dict, List, Optional
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.models.audit_log import AuditAction
from app.models.user import User
from app.modules.accounts.models.accounts import Account
from app.modules.billing.models.billing import ChargeBasis, ChargeType, MaintenanceChargeConfig, MaintenanceElement
from app.modules.billing.services.billing_service import BillingService
from app.modules.billing.services.period_expenses import MODE_PERIOD, MODE_TRAILING
from app.modules.billing.services.standard_elements import seed_standard_elements
from app.modules.parking.models.parking import ParkingZone

ZERO = Decimal(0)
MODES = ("actual", "monthly", "per_slot")

#: element code -> (heading in the form, name of the charge head it makes = the line on the bill, default mode)
ITEMS = {
    "tower_parking_amc": ("Tower parking AMC", "Tower Parking AMC", "monthly"),
    "tower_parking_electricity": ("Parking meter bill", "Parking Meter Bill", "actual"),
    "tower_parking_wallet": ("Wallet salary", "Wallet Salary", "monthly"),
    "tower_parking_fire_amc": ("Tower parking fire AMC", "Tower Parking Fire AMC", "monthly"),
}


def _mode_of(head: MaintenanceChargeConfig) -> str:
    if head.auto_from_expenses and head.expense_mode == MODE_PERIOD:
        return "actual"
    return "per_slot" if (head.basis or ChargeBasis.FIXED) == ChargeBasis.FIXED else "monthly"


def _amount_of(head: MaintenanceChargeConfig, mode: str) -> Optional[Decimal]:
    if head.default_amount is None or mode == "actual":
        return None
    return head.default_amount / 12 if mode == "monthly" else head.default_amount      # the head keeps a yearly budget


def _parking_head(db: Session, society_id: UUID) -> Optional[MaintenanceChargeConfig]:
    return db.query(MaintenanceChargeConfig).filter(
        MaintenanceChargeConfig.society_id == society_id, MaintenanceChargeConfig.basis == ChargeBasis.PARKING,
        MaintenanceChargeConfig.is_active == True).order_by(MaintenanceChargeConfig.created_at).first()  # noqa: E712


def _elements(db: Session, society_id: UUID) -> Dict[str, MaintenanceElement]:
    seed_standard_elements(db, society_id)                 # idempotent: adds only the standard elements still missing
    codes = list(ITEMS) + ["parking"]
    return {e.code: e for e in db.query(MaintenanceElement).filter(
        MaintenanceElement.society_id == society_id, MaintenanceElement.code.in_(codes))}


def _head_for(db: Session, society_id: UUID, element_id: UUID) -> Optional[MaintenanceChargeConfig]:
    """The one head a cost lives in: an active one first, then any earlier one (switched on again by the form)."""
    return db.query(MaintenanceChargeConfig).filter(
        MaintenanceChargeConfig.society_id == society_id, MaintenanceChargeConfig.element_id == element_id,
    ).order_by(MaintenanceChargeConfig.is_active.desc(), MaintenanceChargeConfig.created_at).first()


def get_setup(db: Session, society_id: UUID) -> dict:
    elements = _elements(db, society_id)
    db.commit()
    zones = db.query(ParkingZone).filter(ParkingZone.society_id == society_id).order_by(ParkingZone.name).all()
    heads = {code: _head_for(db, society_id, el.id) for code, el in elements.items() if code in ITEMS}
    zone_id = next((h.parking_zone_id for h in heads.values() if h and h.is_active and h.parking_zone_id), None)
    zone = next((z for z in zones if z.id == zone_id), None)
    parking = _parking_head(db, society_id)
    items = []
    for code, (label, head_name, default_mode) in ITEMS.items():
        el, head = elements.get(code), heads.get(code)
        active = bool(head and head.is_active)
        mode = _mode_of(head) if head else default_mode
        amount = _amount_of(head, mode) if head else None
        ledgers = db.query(Account).filter(Account.society_id == society_id,
                                           Account.maintenance_element_id == el.id,
                                           Account.is_active == True).count() if el else 0       # noqa: E712
        items.append({"code": code, "label": label, "head_name": head.name if head else head_name,
                      "enabled": active, "mode": mode,
                      "amount": str(amount.quantize(Decimal("0.01"))) if amount is not None else None,
                      "head_id": str(head.id) if head else None, "ledgers_linked": ledgers})
    return {
        "zone_id": str(zone.id) if zone else None, "zone_name": zone.name if zone else None,
        "zones": [{"id": str(z.id), "name": z.name, "monthly_rate": str(z.monthly_rate) if z.monthly_rate is not None else None}
                  for z in zones],
        "car_rate": str(zone.monthly_rate) if zone and zone.monthly_rate is not None else None,
        "bike_rate": str(parking.two_wheeler_rate) if parking and parking.two_wheeler_rate is not None else None,
        "items": items,
    }


def save_setup(db: Session, society_id: UUID, data: dict, user: User) -> dict:
    svc = BillingService(db)
    zone = db.query(ParkingZone).filter(ParkingZone.id == data["zone_id"], ParkingZone.society_id == society_id).first()
    if zone is None:
        raise HTTPException(422, "Choose one of this society's parking zones")
    elements = _elements(db, society_id)
    seen = set()
    for it in data["items"]:
        if it["code"] not in ITEMS:
            raise HTTPException(422, f"Unknown parking cost: {it['code']}")
        if it["code"] in seen:
            raise HTTPException(422, f"{ITEMS[it['code']][0]} is listed twice")
        seen.add(it["code"])
        if it["enabled"] and it["mode"] != "actual" and not (it.get("amount") and Decimal(it["amount"]) > 0):
            raise HTTPException(422, f"Enter the amount for {ITEMS[it['code']][0]}")
        if it["enabled"] and it["mode"] == "actual":
            # another head already billing this element's expenses would charge the same spend twice
            mine = _head_for(db, society_id, elements[it["code"]].id)
            svc._check_one_auto_head(society_id, True, elements[it["code"]].id, exclude_id=mine.id if mine else None)

    changed = []
    for it in data["items"]:
        el = elements[it["code"]]
        head = _head_for(db, society_id, el.id)
        mode = it["mode"]
        if mode == "actual":
            basis, auto, exp_mode, amount = ChargeBasis.BUDGET_EQUAL, True, MODE_PERIOD, head.default_amount if head else None
        elif mode == "monthly":
            basis, auto, exp_mode, amount = ChargeBasis.BUDGET_EQUAL, False, MODE_TRAILING, \
                (Decimal(it["amount"]) * 12 if it.get("amount") else None)
        else:
            basis, auto, exp_mode, amount = ChargeBasis.FIXED, False, MODE_TRAILING, \
                (Decimal(it["amount"]) if it.get("amount") else None)
        if head is None:
            if not it["enabled"]:
                continue                                    # never switched on and still off: nothing to make
            head = MaintenanceChargeConfig(
                society_id=society_id, element_id=el.id, charge_type=ChargeType.PARKING, name=ITEMS[it["code"]][1],
                basis=basis, default_amount=amount, is_service_charge=False, gst_applicable=el.gst_applicable,
                is_per_sqft=False)
            db.add(head)
        else:
            head.basis, head.default_amount, head.is_per_sqft = basis, amount, False
        head.auto_from_expenses, head.expense_mode = auto, exp_mode
        head.parking_zone_id, head.charge_type, head.category_id = zone.id, ChargeType.PARKING, None
        head.is_active = bool(it["enabled"])
        db.flush()
        changed.append(head.name)

    zone.monthly_rate = data.get("car_rate")
    parking = _parking_head(db, society_id)
    if parking is None and (data.get("car_rate") is not None or data.get("bike_rate") is not None):
        el = elements["parking"]
        parking = MaintenanceChargeConfig(
            society_id=society_id, element_id=el.id, charge_type=ChargeType.PARKING, name=el.name,
            basis=ChargeBasis.PARKING, default_amount=data.get("car_rate"), is_service_charge=False,
            gst_applicable=el.gst_applicable, is_per_sqft=False)
        db.add(parking)
        db.flush()
    if parking is not None:
        parking.two_wheeler_rate = data.get("bike_rate")
    db.flush()
    svc._audit(AuditAction.UPDATE, zone, "ParkingBillingSetup", user,
               new_values={"zone": zone.name, "car_rate": str(data.get("car_rate")),
                           "bike_rate": str(data.get("bike_rate")), "heads": ", ".join(changed)})
    db.commit()
    return get_setup(db, society_id)
