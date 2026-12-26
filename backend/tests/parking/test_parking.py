"""Parking management tests — zone, slot, allocation workflow, RBAC."""
import pytest
from tests.conftest import make_user, make_society


def _create_zone(client, headers, society_id, name="Block A"):
    r = client.post(
        "/api/v1/parking/zones",
        json={"society_id": str(society_id), "name": name, "code": name[:2].upper()},
        headers=headers,
    )
    return r


def _create_slot(client, headers, society_id, zone_id, slot_num="P-001"):
    r = client.post(
        "/api/v1/parking/slots",
        json={
            "society_id": str(society_id),
            "zone_id":    str(zone_id),
            "slot_number": slot_num,
            "slot_type":  "resident",
        },
        headers=headers,
    )
    return r


def test_create_zone_success(client, db):
    admin   = make_user(db, "adm@park.com", role="Society Admin")
    society = make_society(db, "Parking Society")
    r = _create_zone(client, admin["headers"], society.id)
    assert r.status_code == 201
    assert r.json()["name"] == "Block A"


def test_create_zone_requires_admin_or_committee(client, db):
    resident = make_user(db, "res@park.com", role="Resident")
    society  = make_society(db, "Parking Society 2")
    r = _create_zone(client, resident["headers"], society.id, "Resident Zone")
    assert r.status_code == 403


def test_create_slot_success(client, db):
    admin   = make_user(db, "adm2@park.com", role="Society Admin")
    society = make_society(db, "Parking Society 3")
    zr      = _create_zone(client, admin["headers"], society.id, "Zone C")
    zone_id = zr.json()["id"]
    r = _create_slot(client, admin["headers"], society.id, zone_id)
    assert r.status_code == 201
    assert r.json()["slot_number"] == "P-001"
    assert r.json()["status"] == "available"


def test_list_slots_by_zone(client, db):
    admin   = make_user(db, "adm3@park.com", role="Society Admin")
    society = make_society(db, "Parking Society 4")
    zr      = _create_zone(client, admin["headers"], society.id, "Zone D")
    zone_id = zr.json()["id"]
    _create_slot(client, admin["headers"], society.id, zone_id, "P-101")
    _create_slot(client, admin["headers"], society.id, zone_id, "P-102")
    r = client.get(f"/api/v1/parking/slots/zone/{zone_id}",
                   headers=admin["headers"])
    assert r.status_code == 200
    assert len(r.json()) >= 2


def test_allocate_slot_to_resident(client, db):
    admin    = make_user(db, "adm4@park.com", role="Society Admin")
    resident = make_user(db, "res2@park.com", role="Resident")
    society  = make_society(db, "Parking Society 5")
    zr       = _create_zone(client, admin["headers"], society.id, "Zone E")
    zone_id  = zr.json()["id"]
    sr       = _create_slot(client, admin["headers"], society.id, zone_id, "P-201")
    slot_id  = sr.json()["id"]
    from datetime import date
    r = client.post(
        "/api/v1/parking/allocations",
        json={
            "society_id":        str(society.id),
            "slot_id":           slot_id,
            "allocated_to_user": str(resident["user"].id),
            "allocation_type":   "resident",
            "start_date":        str(date.today()),
        },
        headers=admin["headers"],
    )
    assert r.status_code == 201
    assert r.json()["slot_id"] == slot_id


def test_duplicate_allocation_rejected(client, db):
    admin   = make_user(db, "adm5@park.com", role="Society Admin")
    society = make_society(db, "Parking Society 6")
    zr      = _create_zone(client, admin["headers"], society.id, "Zone F")
    zone_id = zr.json()["id"]
    sr      = _create_slot(client, admin["headers"], society.id, zone_id, "P-301")
    slot_id = sr.json()["id"]
    from datetime import date
    payload = {
        "society_id":      str(society.id),
        "slot_id":         slot_id,
        "allocation_type": "staff",          # a resident / tenant slot must name its flat (see the no-vehicle tests below)
        "start_date":      str(date.today()),
    }
    r1 = client.post("/api/v1/parking/allocations", json=payload,
                     headers=admin["headers"])
    assert r1.status_code == 201
    r2 = client.post("/api/v1/parking/allocations", json=payload,
                     headers=admin["headers"])
    assert r2.status_code in (400, 409)


def test_list_all_slots_by_society(client, db):
    admin   = make_user(db, "adm7@park.com", role="Society Admin")
    society = make_society(db, "Parking Society 8")
    zr      = _create_zone(client, admin["headers"], society.id, "Zone H")
    zone_id = zr.json()["id"]
    _create_slot(client, admin["headers"], society.id, zone_id, "H-01")
    _create_slot(client, admin["headers"], society.id, zone_id, "H-02")
    r = client.get(f"/api/v1/parking/slots/society/{society.id}",
                   headers=admin["headers"])
    assert r.status_code == 200, r.text
    assert len(r.json()) >= 2


def test_unauthenticated_cannot_create_zone(client, db):
    r = client.post("/api/v1/parking/zones", json={"name": "Sneaky"})
    assert r.status_code in (401, 403)


def test_allocation_out_includes_slot_flat_vehicle_details(client, db):
    """AllocationOut enriches the raw slot_id/flat_id/vehicle_id with their
    human-readable slot number, flat number, wing name, and vehicle number
    (via read-only model properties) — the mobile allocations screen
    displays these directly without an extra per-row lookup."""
    from tests.conftest import make_wing, make_flat
    admin   = make_user(db, "adm6@park.com", role="Society Admin")
    society = make_society(db, "Parking Society 7")
    wing    = make_wing(db, society.id, "Wing P")
    flat    = make_flat(db, wing.id, "P-101")

    vr = client.post("/api/v1/vehicles/", json={
        "society_id": str(society.id), "flat_id": str(flat.id),
        "vehicle_number": "MH12CC0001",
    }, headers=admin["headers"])
    vehicle_id = vr.json()["id"]

    zr      = _create_zone(client, admin["headers"], society.id, "Zone P")
    zone_id = zr.json()["id"]
    sr      = _create_slot(client, admin["headers"], society.id, zone_id, "P-P1")
    slot_id = sr.json()["id"]

    from datetime import date
    r = client.post("/api/v1/parking/allocations", json={
        "society_id": str(society.id), "slot_id": slot_id,
        "flat_id": str(flat.id), "vehicle_id": vehicle_id,
        "allocation_type": "resident", "start_date": str(date.today()),
    }, headers=admin["headers"])
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["slot_number"] == "P-P1"
    assert body["flat_number"] == "P-101"
    assert body["wing_name"] == "Wing P"
    assert body["vehicle_number"] == "MH12CC0001"
    assert body["vehicle_type"] == "car"               # the default type; lets reports split 2- and 4-wheelers


def test_allocation_out_reports_a_two_wheelers_type(client, db):
    """The allocations list carries the vehicle type so the parking screens can filter two- and four-wheelers."""
    from tests.conftest import make_wing, make_flat
    from datetime import date
    admin   = make_user(db, "adm7@park.com", role="Society Admin")
    society = make_society(db, "Parking Society 8")
    flat    = make_flat(db, make_wing(db, society.id, "Wing Q").id, "Q-101")
    vr = client.post("/api/v1/vehicles/", json={
        "society_id": str(society.id), "flat_id": str(flat.id),
        "vehicle_number": "MH12SC0002", "vehicle_type": "scooter",
    }, headers=admin["headers"])
    assert vr.status_code in (200, 201), vr.text
    zone_id = _create_zone(client, admin["headers"], society.id, "Zone Q").json()["id"]
    slot_id = _create_slot(client, admin["headers"], society.id, zone_id, "Q-T1").json()["id"]
    r = client.post("/api/v1/parking/allocations", json={
        "society_id": str(society.id), "slot_id": slot_id, "flat_id": str(flat.id),
        "vehicle_id": vr.json()["id"], "allocation_type": "resident", "start_date": str(date.today()),
    }, headers=admin["headers"])
    assert r.status_code == 201, r.text
    assert r.json()["vehicle_type"] == "scooter"
    listed = client.get(f"/api/v1/parking/allocations/society/{society.id}", headers=admin["headers"])
    assert listed.status_code == 200, listed.text
    assert [a["vehicle_type"] for a in listed.json()] == ["scooter"]


def _flat_rig(client, db, tag):
    from tests.conftest import make_wing, make_flat
    admin = make_user(db, f"adm-{tag}@park.com", role="Society Admin")
    society = make_society(db, f"Parking Society {tag}")
    wing = make_wing(db, society.id, "A")
    flat = make_flat(db, wing.id, "101")
    db.commit()
    zone_id = _create_zone(client, admin["headers"], society.id, "Tower").json()["id"]
    slot_id = _create_slot(client, admin["headers"], society.id, zone_id, "T-1").json()["id"]
    return admin["headers"], society, flat, slot_id


def test_parking_can_be_allotted_to_a_flat_that_has_no_vehicle(client, db):
    """An owner without a vehicle is still allotted the slot (and pays the four-wheeler charge): a vehicle is not
    required, the flat is."""
    from datetime import date
    h, society, flat, slot_id = _flat_rig(client, db, "nv1")
    r = client.post("/api/v1/parking/allocations", headers=h, json={
        "society_id": str(society.id), "slot_id": slot_id, "flat_id": str(flat.id),
        "allocation_type": "resident", "start_date": str(date.today())})
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["flat_id"] == str(flat.id) and body["vehicle_id"] is None and body["vehicle_number"] is None


def test_a_resident_slot_with_neither_flat_nor_vehicle_is_refused(client, db):
    from datetime import date
    h, society, _flat, slot_id = _flat_rig(client, db, "nv2")
    r = client.post("/api/v1/parking/allocations", headers=h, json={
        "society_id": str(society.id), "slot_id": slot_id, "allocation_type": "resident",
        "start_date": str(date.today())})
    assert r.status_code == 422 and "flat" in r.json()["detail"].lower()


def test_a_vehicle_allotment_takes_the_flat_from_the_vehicle(client, db):
    """So the slot is billed to the vehicle's flat even when the form sent only the vehicle."""
    from datetime import date
    from app.models.vehicle import Vehicle, VehicleType
    h, society, flat, slot_id = _flat_rig(client, db, "nv3")
    v = Vehicle(society_id=society.id, flat_id=flat.id, vehicle_number="MH12NV3", vehicle_type=VehicleType.CAR)
    db.add(v)
    db.commit()
    r = client.post("/api/v1/parking/allocations", headers=h, json={
        "society_id": str(society.id), "slot_id": slot_id, "vehicle_id": str(v.id), "allocation_type": "resident",
        "start_date": str(date.today())})
    assert r.status_code == 201, r.text
    assert r.json()["flat_id"] == str(flat.id)


def _edit_rig(client, db, tag):
    """Two flats, two slots, a car on the first flat, and that car allotted to the first slot."""
    from datetime import date
    from tests.conftest import make_wing, make_flat
    admin = make_user(db, f"adm-{tag}@park.com", role="Society Admin")
    society = make_society(db, f"Parking Edit {tag}")
    wing = make_wing(db, society.id, "A")
    flats = [make_flat(db, wing.id, n) for n in ("101", "102")]
    db.commit()
    h = admin["headers"]
    zone = _create_zone(client, h, society.id, "Tower").json()["id"]
    slots = [_create_slot(client, h, society.id, zone, n).json()["id"] for n in ("T-1", "T-2")]
    car = client.post("/api/v1/vehicles/", json={"society_id": str(society.id), "flat_id": str(flats[0].id),
                                                 "vehicle_number": "MH12ED0001"}, headers=h).json()["id"]
    r = client.post("/api/v1/parking/allocations", json={
        "society_id": str(society.id), "slot_id": slots[0], "flat_id": str(flats[0].id), "vehicle_id": car,
        "allocation_type": "resident", "start_date": str(date.today())}, headers=h)
    assert r.status_code == 201, r.text
    return society, h, flats, slots, car, r.json()["id"]


def _slot_status(client, h, slot_id):
    return client.get(f"/api/v1/parking/slots/{slot_id}", headers=h).json()["status"]


def _vehicle_slot(db, vehicle_id):
    from uuid import UUID
    from app.models.vehicle import Vehicle
    db.expire_all()
    return db.query(Vehicle).filter(Vehicle.id == UUID(vehicle_id)).one().parking_slot


def test_editing_an_allocation_moves_the_slot_flat_vehicle_and_charge(client, db):
    society, h, flats, slots, car, aid = _edit_rig(client, db, "ed1")
    url = f"/api/v1/parking/allocations/{aid}"
    r = client.patch(url, json={"slot_id": slots[1]}, headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["slot_number"] == "T-2" and r.json()["vehicle_number"] == "MH12ED0001"
    assert (_slot_status(client, h, slots[0]), _slot_status(client, h, slots[1])) == ("available", "occupied")
    assert _vehicle_slot(db, car) == "T-2"

    r = client.patch(url, json={"flat_id": str(flats[1].id), "vehicle_id": None, "monthly_charge": 250}, headers=h)
    assert r.status_code == 200, r.text
    assert (r.json()["flat_number"], r.json()["vehicle_number"], r.json()["monthly_charge"]) == ("102", None, 250)
    assert _vehicle_slot(db, car) is None


def test_editing_an_allocation_follows_the_allotting_rules(client, db):
    society, h, flats, slots, car, aid = _edit_rig(client, db, "ed2")
    url = f"/api/v1/parking/allocations/{aid}"
    # the car belongs to flat 101
    assert client.patch(url, json={"flat_id": str(flats[1].id)}, headers=h).status_code == 422
    other = client.post("/api/v1/parking/allocations", json={
        "society_id": str(society.id), "slot_id": slots[1], "flat_id": str(flats[1].id),
        "allocation_type": "resident", "start_date": "2026-01-01"}, headers=h)
    assert other.status_code == 201, other.text
    r = client.patch(url, json={"slot_id": slots[1]}, headers=h)
    assert r.status_code == 409 and "not available" in r.json()["detail"]
    assert client.patch(url, json={"flat_id": None, "vehicle_id": None}, headers=h).status_code == 422
    assert _vehicle_slot(db, car) == "T-1" and _slot_status(client, h, slots[0]) == "occupied"

    resident = make_user(db, "res-ed2@park.com", role="Resident")
    assert client.patch(url, json={"monthly_charge": 1}, headers=resident["headers"]).status_code == 403
    client.post(f"{url}/release", headers=h)
    assert client.patch(url, json={"monthly_charge": 1}, headers=h).status_code == 409


def test_the_active_only_list_is_not_cut_off_at_a_page(client, db):
    from datetime import date
    society, h, flats, slots, car, aid = _edit_rig(client, db, "ed3")
    zone = _create_zone(client, h, society.id, "Open").json()["id"]
    for i in range(55):
        slot = _create_slot(client, h, society.id, zone, f"O-{i}").json()["id"]
        assert client.post("/api/v1/parking/allocations", json={
            "society_id": str(society.id), "slot_id": slot, "flat_id": str(flats[1].id),
            "allocation_type": "resident", "start_date": str(date.today())}, headers=h).status_code == 201
    client.post(f"/api/v1/parking/allocations/{aid}/release", headers=h)
    url = f"/api/v1/parking/allocations/society/{society.id}"
    assert len(client.get(url, headers=h).json()) == 50
    everything = client.get(url, params={"active_only": "true"}, headers=h).json()
    assert len(everything) == 55 and {a["status"] for a in everything} == {"active"}
