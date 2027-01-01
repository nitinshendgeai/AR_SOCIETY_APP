"""A society with two owned flats and the office logins the shifting tests need."""
from datetime import date
from decimal import Decimal

from app.models.resident import Resident, ResidentType
from app.modules.billing.models.billing import (
    BillingCycle, BillStatus, ChargeType, InvoiceLineItem, MaintenanceBill,
)
from tests.conftest import make_flat, make_society, make_user, make_wing, place_in

API = "/api/v1/shifting"


def login(db, society, role, email):
    return place_in(db, make_user(db, email, role=role), society)


def rig(client, db, code="shf"):
    society = make_society(db, f"Shifting Society {code}")
    wing = make_wing(db, society.id, "Tower A")
    flat1, flat2 = make_flat(db, wing.id, "101"), make_flat(db, wing.id, "102")
    manager = login(db, society, "Manager", f"{code}-mgr@t.com")
    admin = login(db, society, "Society Admin", f"{code}-adm@t.com")
    secretary = login(db, society, "Committee Secretary", f"{code}-sec@t.com")
    member = login(db, society, "Committee Member", f"{code}-mem@t.com")
    owner = login(db, society, "Resident", f"{code}-own@t.com")
    co_owner = login(db, society, "Resident", f"{code}-co@t.com")
    family = login(db, society, "Resident", f"{code}-fam@t.com")
    for person, flat, kind, primary in ((owner, flat1, ResidentType.OWNER, True),
                                        (co_owner, flat1, ResidentType.CO_OWNER, False),
                                        (family, flat1, ResidentType.FAMILY, False)):
        db.add(Resident(flat_id=flat.id, user_id=person["user"].id, full_name=f"{kind.value} {code}",
                        resident_type=kind, is_primary=primary, is_active=True))
    db.add(Resident(flat_id=flat2.id, full_name=f"Other owner {code}", resident_type=ResidentType.OWNER,
                    is_primary=True, is_active=True))
    db.commit()
    return dict(society=society, sid=str(society.id), flat1=flat1, flat2=flat2, manager=manager, admin=admin,
                secretary=secretary, member=member, owner=owner, co_owner=co_owner, family=family)


def configure(client, r, who="admin", expect=200, **extra):
    res = client.put(f"{API}/settings/{r['sid']}", headers=r[who]["headers"], json=extra)
    assert res.status_code == expect, res.text
    return res.json()


def ask(client, r, who="manager", flat="flat1", kind="outward", expect=201, **extra):
    body = {"society_id": r["sid"], "flat_id": str(r[flat].id), "shifting_type": kind,
            "expected_date": str(date.today()), "tenant_name": "Asha Tenant", "contact_number": "9876543210", **extra}
    res = client.post(f"{API}/requests", headers=r[who]["headers"], json=body)
    assert res.status_code == expect, res.text
    return res.json()


def act(client, r, req, action, who, expect=200, **body):
    res = client.post(f"{API}/requests/{req['id']}/{action}", headers=r[who]["headers"], json=body)
    assert res.status_code == expect, res.text
    return res.json()



def approved(client, r, who="owner", **kw):
    req = ask(client, r, who=who, **kw)
    return act(client, r, req, "approve", "admin")


def pay(client, r, req, who="manager", expect=201, **extra):
    body = {"payment_date": str(date.today()), "payment_mode": "cash", "amount": req["amount"], **extra}
    res = client.post(f"{API}/requests/{req['id']}/payment", headers=r[who]["headers"], json=body)
    assert res.status_code == expect, res.text
    return res.json()


def billed(db, r, description="In & Out Charges", amount="5000", paid="0", status=None, flat="flat1"):
    """A maintenance bill of the flat carrying one line, as the society billed shifting before there were requests."""
    amount, paid = Decimal(amount), Decimal(paid)
    n = db.query(MaintenanceBill).filter_by(society_id=r["society"].id).count() + 1
    cycle = BillingCycle(society_id=r["society"].id, name=f"Cycle {n}", cycle_start=date(2026, 4, 1),
                         cycle_end=date(2026, 4, 30), due_date=date(2026, 5, 10))
    db.add(cycle)
    db.flush()
    status = status or (BillStatus.PAID if paid >= amount else
                        BillStatus.PARTIALLY_PAID if paid else BillStatus.ISSUED)
    bill = MaintenanceBill(society_id=r["society"].id, cycle_id=cycle.id, flat_id=r[flat].id,
                           invoice_number=f"INV-{r['society'].id.hex[:6]}-{n}", bill_status=status,
                           bill_date=date(2026, 4, 1), due_date=date(2026, 5, 10), subtotal=amount,
                           total_amount=amount, paid_amount=paid, outstanding=amount - paid)
    db.add(bill)
    db.flush()
    line = InvoiceLineItem(bill_id=bill.id, charge_type=ChargeType.OTHER, description=description, unit_rate=amount,
                           amount=amount, total=amount)
    db.add(line)
    db.commit()
    return bill, line
