"""A resident signs in with their mobile number, sees their flat's bills and gets the minutes the office uploaded."""
from datetime import date, timedelta
from decimal import Decimal

from app.core.security import hash_password
from app.models.resident import Resident, ResidentType
from app.models.user import User
from app.modules.billing.models.billing import BillStatus, BillingCycle, MaintenanceBill
from tests.governance.test_governance import PDF, _rig, _upload


def test_resident_signs_in_by_mobile_sees_own_bills_and_downloads_minutes(client, db):
    society, admin, f1, f2 = _rig(db, "mob")
    res = _resident_with_phone(db, society, f1, "9876500011")
    cycle = BillingCycle(society_id=society.id, name="This month", cycle_start=date.today(),
                         cycle_end=date.today(), due_date=date.today() + timedelta(days=15))
    db.add(cycle)
    db.flush()
    for flat, number in ((f1, "INV-MOB-1"), (f2, "INV-MOB-2")):
        db.add(MaintenanceBill(society_id=society.id, cycle_id=cycle.id, flat_id=flat.id, invoice_number=number,
                               bill_date=date.today(), due_date=date.today() + timedelta(days=15),
                               bill_status=BillStatus.ISSUED, total_amount=Decimal("1500"),
                               outstanding=Decimal("1500")))
    db.commit()

    login = client.post("/api/v1/auth/login", json={"email": "+91 98765 00011", "password": "Resident@123"})
    assert login.status_code == 200, login.text
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}

    mine = client.get("/api/v1/billing/bills/me", headers=headers).json()
    assert [b["invoice_number"] for b in mine["bills"]] == ["INV-MOB-1"]      # not the neighbour's

    up = _upload(client, admin, society, name="सभा इतिवृत्त.pdf", title="Minutes December", category="minutes")
    assert up.status_code == 201, up.text
    docs = client.get(f"/api/v1/governance/documents/society/{society.id}", headers=headers).json()
    assert [(d["title"], d["category"]) for d in docs] == [("Minutes December", "minutes")]

    dl = client.get(f"/api/v1/governance/documents/{up.json()['id']}/download", headers=headers)
    assert dl.status_code == 200 and dl.content == PDF
    assert dl.headers["content-type"] == "application/pdf"
    assert "filename*=UTF-8''%E0%A4%B8" in dl.headers["content-disposition"]
    assert res.id is not None


def _resident_with_phone(db, society, flat, phone):
    from tests.conftest import make_user
    user = make_user(db, f"res.{phone}@t.com", role="Resident")["user"]
    user.society_id, user.phone = society.id, phone
    user.hashed_password = hash_password("Resident@123")
    db.add(Resident(flat_id=flat.id, user_id=user.id, full_name="Mobile Resident",
                    resident_type=ResidentType.OWNER, is_primary=True))
    db.commit()
    return user
