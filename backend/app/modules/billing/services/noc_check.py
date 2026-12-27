"""Why a let-out flat has, or has no, non-occupancy charge on its latest bill. Read only.

Lists every flat that is marked tenant occupied or has a current tenant on record, with one reason each, in the order
the calculator decides it: the percentage in Rules, the flat's mark, the bill, the service charges on it."""
import re
from decimal import Decimal
from uuid import UUID

from sqlalchemy.orm import Session, joinedload, selectinload

from app.models.flat import Flat, OccupancyStatus
from app.models.tenant import Tenant
from app.models.wing import Wing
from app.modules.billing.models.billing import (
    BillStatus, InvoiceLineItem, MaintenanceBill, MaintenanceSettings,
)
from app.modules.billing.services.bill_pdf import flat_label

ZERO = Decimal("0.00")
UNISSUED = (BillStatus.DRAFT, BillStatus.GENERATED)


def _natural(text: str) -> list:
    return [(int(p), "") if p.isdigit() else (-1, p.lower()) for p in re.split(r"(\d+)", text or "") if p]


def _reason(pct, rented, tenant, bill, noc, service) -> str:
    if not pct:
        return "Non-occupancy percentage is 0 in Rules"
    if not rented:
        if tenant.move_in_date is None:
            return "Tenant has no move-in date: open the tenant and press Move In"
        return "Tenant is moved in but the flat is not marked rented: tell support"
    if bill is None:
        return "No bill yet: it will be added when the bill is generated"
    if noc > 0:
        return "Non-occupancy charge is on the bill"
    if service <= 0:
        return "No service charges on this bill: check the charge heads marked Service charge and the flat's area"
    if bill.bill_status in UNISSUED and not bill.paid_amount and bill.issued_at is None:
        return "Bill was made without it: press Regenerate bills"
    if bill.paid_amount:
        return "Bill was made without it and has a payment, so Regenerate keeps it"
    return "Bill was made without it and is issued: cancel the bill, then Regenerate bills"


def noc_check(db: Session, society_id: UUID) -> dict:
    settings = db.query(MaintenanceSettings).filter(MaintenanceSettings.society_id == society_id).first()
    pct = (settings.non_occupancy_pct if settings else None) or ZERO
    flats = (db.query(Flat).join(Wing, Flat.wing_id == Wing.id).options(joinedload(Flat.wing))
             .filter(Wing.society_id == society_id, Flat.is_active == True).all())          # noqa: E712
    ids = [f.id for f in flats]
    tenants = {}
    for t in (db.query(Tenant).filter(Tenant.flat_id.in_(ids), Tenant.is_active == True,    # noqa: E712
                                      Tenant.move_out_date.is_(None)).order_by(Tenant.created_at)):
        if t.flat_id not in tenants or t.move_in_date is not None:
            tenants[t.flat_id] = t
    wanted = [f for f in flats if f.occupancy_status == OccupancyStatus.TENANT_OCCUPIED or f.id in tenants]
    bills = {}
    for b in (db.query(MaintenanceBill)
              .options(selectinload(MaintenanceBill.line_items).joinedload(InvoiceLineItem.charge_config))
              .filter(MaintenanceBill.society_id == society_id, MaintenanceBill.is_active == True,     # noqa: E712
                      MaintenanceBill.bill_status != BillStatus.CANCELLED,
                      MaintenanceBill.flat_id.in_([f.id for f in wanted]))
              .order_by(MaintenanceBill.period_start, MaintenanceBill.created_at)):
        bills[b.flat_id] = b                                                                # the latest one wins

    rows = []
    for flat in wanted:
        tenant, bill = tenants.get(flat.id), bills.get(flat.id)
        rented = flat.occupancy_status == OccupancyStatus.TENANT_OCCUPIED
        lines = bill.line_items if bill else []
        noc = sum((l.amount for l in lines if l.description.lower().startswith("non-occupancy")), ZERO)
        service = sum((l.amount for l in lines if l.charge_config and l.charge_config.is_service_charge), ZERO)
        rows.append({
            "flat": flat_label(flat), "tenant": tenant.full_name if tenant else None, "marked_rented": rented,
            "move_in_date": tenant.move_in_date.isoformat() if tenant and tenant.move_in_date else None,
            "tenant_added": tenant.created_at.date().isoformat() if tenant and tenant.created_at else None,
            "bill_id": str(bill.id) if bill else None, "invoice_number": bill.invoice_number if bill else None,
            "bill_status": bill.bill_status.value if bill else None,
            "bill_made": bill.created_at.date().isoformat() if bill and bill.created_at else None,
            "service_charges": str(service), "noc_amount": str(noc), "ok": bool(pct) and rented and noc > 0,
            "reason": _reason(pct, rented, tenant, bill, noc, service),
        })
    rows.sort(key=lambda r: (r["ok"], _natural(r["flat"])))
    return {"percentage": str(pct), "rows": rows}
