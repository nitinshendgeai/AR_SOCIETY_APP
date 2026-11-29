"""Charge heads against the elements they were made from.

A charge head is a copy of its element's default calculation (basis and amount) taken when the head was created; editing
the element later never changes it (see BillingService.update_element). The bill uses the heads. So the two can drift
apart, and this shows it and brings them back together:

  marks(...)   a marker per element for the Elements page: do its charge heads bill what the element says?
  preview(...) the heads whose basis or amount differs from their element's default
  apply(...)   copy the element's basis and amount onto chosen heads (future bills only)

Left alone, and said so: heads that bill the cycle's actual expenses (the amount follows the books), heads tied to a
parking zone (set in the parking billing form), and elements with no default amount ("amount set per society").
"""
from decimal import Decimal
from typing import Dict, List, Optional
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.models.audit_log import AuditAction
from app.models.user import User
from app.modules.billing.models.billing import ChargeBasis, MaintenanceChargeConfig, MaintenanceElement

SAME, DIFFERS, ACTUAL, ZONE, NO_DEFAULT, NO_HEAD = "in_sync", "differs", "actual_expenses", "parking_form", "no_default", "no_head"


def _money(v) -> str:
    return f"₹{Decimal(v):,.2f}"


def rate_label(basis, amount) -> str:
    """The same wording the app uses for a calculation (basisRateLabel)."""
    basis = basis.value if hasattr(basis, "value") else (basis or "fixed")
    if amount is None:
        return "amount not set"
    return {
        "per_sqft": f"{_money(amount)} / sq ft / month",
        "construction_cost_pct": f"{Decimal(amount):f}% of construction cost / yr",
        "service_charge_pct": f"{Decimal(amount):f}% of service charges",
        "budget_equal": f"{_money(amount)} / yr, split equally",
        "budget_area": f"{_money(amount)} / yr, split by area",
        "parking": f"{_money(amount)} / slot / month",
    }.get(basis, f"{_money(amount)} / flat / month")


def head_state(element: MaintenanceElement, head: MaintenanceChargeConfig) -> str:
    if head.parking_zone_id:
        return ZONE
    if head.auto_from_expenses:
        return ACTUAL                                # the amount comes from the books, not from a typed rate
    if element.default_amount is None:
        return NO_DEFAULT
    same = ((head.basis or ChargeBasis.FIXED) == element.default_basis
            and head.default_amount is not None and Decimal(head.default_amount) == Decimal(element.default_amount))
    return SAME if same else DIFFERS


def _active_heads(db: Session, society_id: UUID) -> Dict[UUID, List[MaintenanceChargeConfig]]:
    out: Dict[UUID, List[MaintenanceChargeConfig]] = {}
    for h in db.query(MaintenanceChargeConfig).filter(
            MaintenanceChargeConfig.society_id == society_id, MaintenanceChargeConfig.is_active == True,  # noqa: E712
            MaintenanceChargeConfig.element_id.isnot(None)).order_by(MaintenanceChargeConfig.created_at).all():
        out.setdefault(h.element_id, []).append(h)
    return out


def marks(db: Session, society_id: UUID, elements: List[MaintenanceElement]) -> Dict[UUID, dict]:
    """element id -> {billing_status, billing_note} for the Elements page."""
    heads = _active_heads(db, society_id)
    out = {}
    for el in elements:
        mine = heads.get(el.id, [])
        if not mine:
            out[el.id] = {"billing_status": NO_HEAD, "billing_note": "No charge head bills this element yet"}
            continue
        states = [(h, head_state(el, h)) for h in mine]
        kinds = {s for _, s in states}
        status = (DIFFERS if DIFFERS in kinds else ACTUAL if ACTUAL in kinds else ZONE if ZONE in kinds
                  else NO_DEFAULT if NO_DEFAULT in kinds else SAME)
        if status == DIFFERS:
            h = next(h for h, s in states if s == DIFFERS)
            note = f"“{h.name}” bills {rate_label(h.basis, h.default_amount)}; the default is {rate_label(el.default_basis, el.default_amount)}"
        elif status == ACTUAL:
            note = "Billed from the actual expenses of each cycle, not a typed rate"
        elif status == ZONE:
            note = "Billed to one parking zone: set in the parking billing form"
        elif status == NO_DEFAULT:
            note = "The element has no default amount; the charge head's own amount is billed"
        else:
            note = "Charge head bills the default"
        out[el.id] = {"billing_status": status, "billing_note": note}
    return out


def preview(db: Session, society_id: UUID) -> dict:
    elements = {e.id: e for e in db.query(MaintenanceElement).filter(MaintenanceElement.society_id == society_id)}
    rows = []
    for el_id, heads in _active_heads(db, society_id).items():
        el = elements.get(el_id)
        if el is None:
            continue
        for h in heads:
            if head_state(el, h) == DIFFERS:
                rows.append({
                    "element_id": str(el.id), "element_name": el.name, "head_id": str(h.id), "head_name": h.name,
                    "from_label": rate_label(h.basis, h.default_amount),
                    "to_label": rate_label(el.default_basis, el.default_amount),
                })
    rows.sort(key=lambda r: r["element_name"].lower())
    return {"differences": rows, "count": len(rows)}


def apply(db: Session, society_id: UUID, head_ids: List[UUID], user: User) -> dict:
    from app.modules.billing.services.billing_service import BillingService
    svc = BillingService(db)
    elements = {e.id: e for e in db.query(MaintenanceElement).filter(MaintenanceElement.society_id == society_id)}
    heads = {h.id: h for h in db.query(MaintenanceChargeConfig).filter(
        MaintenanceChargeConfig.society_id == society_id, MaintenanceChargeConfig.id.in_(head_ids))}
    changed, skipped = [], []
    for hid in dict.fromkeys(head_ids):
        h = heads.get(hid)
        if h is None:
            skipped.append({"head_id": str(hid), "name": "", "reason": "Not a charge head of this society"})
            continue
        el = elements.get(h.element_id)
        reason = None
        if not h.is_active:
            reason = "This head is switched off"
        elif el is None:
            reason = "Not made from an element"
        else:
            state = head_state(el, h)
            reason = {SAME: "Already bills the element's default", ACTUAL: "Billed from actual expenses, not a typed rate",
                      ZONE: "Billed to a parking zone: set in the parking billing form",
                      NO_DEFAULT: "The element has no default amount"}.get(state)
        if reason:
            skipped.append({"head_id": str(hid), "name": h.name, "reason": reason})
            continue
        before = {"basis": (h.basis or ChargeBasis.FIXED).value, "amount": str(h.default_amount)}
        h.basis, h.default_amount = el.default_basis, el.default_amount
        h.is_per_sqft = el.default_basis == ChargeBasis.PER_SQFT
        if el.default_basis != ChargeBasis.PARKING:
            h.two_wheeler_rate = None                 # a head that leaves parking drops its two-wheeler rate
        svc._audit(AuditAction.UPDATE, h, "ChargeConfig", user, old_values=before,
                   new_values={"basis": el.default_basis.value, "amount": str(el.default_amount),
                               "synced_from_element": el.name})
        changed.append({"head_id": str(h.id), "name": h.name, "now": rate_label(h.basis, h.default_amount)})
    db.commit()
    return {"changed": changed, "skipped": skipped}
