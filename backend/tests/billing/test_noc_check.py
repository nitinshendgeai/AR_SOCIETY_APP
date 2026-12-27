"""The read-only NOC check: one reason for each let-out flat."""
from datetime import date

from app.models.flat import OccupancyStatus
from app.models.tenant import Tenant
from app.modules.billing.models.billing import MaintenanceSettings
from tests.billing.test_maintenance_billing import _charge, _cycle, _rig

B = "/api/v1/billing"


def _rows(client, h, society):
    r = client.get(f"{B}/noc-check/society/{society.id}", headers=h)
    assert r.status_code == 200, r.text
    return {row["flat"].split()[-1][-3:]: row for row in r.json()["rows"]}


def test_each_rented_flat_gets_its_reason(client, db):
    society, flat1, flat2, manager, resident, _o = _rig(db, "noc1")
    h = manager["headers"]
    db.add(MaintenanceSettings(society_id=society.id, non_occupancy_pct=10))
    db.add_all([Tenant(flat_id=flat1.id, full_name="Ravi", move_in_date=date.today()),
                Tenant(flat_id=flat2.id, full_name="Meena")])
    db.commit()
    rows = _rows(client, h, society)
    assert rows["102"]["reason"].startswith("Tenant has no move-in date") and not rows["102"]["ok"]
    # the bill is made while flat 101 is not yet marked rented
    _charge(client, h, society.id, is_service_charge=True)
    cycle = _cycle(client, h, society.id).json()
    assert client.post(f"{B}/cycles/{cycle['id']}/generate-bills", headers=h).status_code in (200, 201)
    flat1.occupancy_status = OccupancyStatus.TENANT_OCCUPIED
    db.commit()
    row = _rows(client, h, society)["101"]
    assert row["reason"] == "Bill was made without it: press Regenerate bills" and row["service_charges"] == "2500.00"
    assert client.post(f"{B}/cycles/{cycle['id']}/regenerate-bills", headers=h).status_code == 200
    row = _rows(client, h, society)["101"]
    assert row["ok"] and row["noc_amount"] == "250.00"
    assert client.get(f"{B}/noc-check/society/{society.id}", headers=resident["headers"]).status_code == 403
