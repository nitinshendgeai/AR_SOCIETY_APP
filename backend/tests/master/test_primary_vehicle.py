"""A flat may register several bikes and cars; one of each kind is primary, and that is what the gate lets in."""
from app.models.user import User
from app.models.resident import Resident, ResidentType
from tests.conftest import make_user
from tests.master.test_vehicle import rig                                               # noqa: F401

V = "/api/v1/vehicles/"


def _add(client, rig, number, vtype, **extra):
    r = client.post(V, json={"society_id": str(rig["society"].id), "flat_id": str(rig["flat"].id),
                             "vehicle_number": number, "vehicle_type": vtype, **extra}, headers=rig["admin"]["headers"])
    assert r.status_code == 201, r.text
    return r.json()


def _primary(client, rig):
    r = client.get(f"{V}flat/{rig['flat'].id}", headers=rig["admin"]["headers"])
    return sorted(v["vehicle_number"] for v in r.json() if v["is_primary"])


def _gate(client, rig, number):
    r = client.get(f"/api/v1/parking/gate/validate/{rig['society'].id}/{number}", headers=rig["admin"]["headers"])
    assert r.status_code == 200, r.text
    return r.json()


def test_one_bike_and_one_car_are_both_primary(client, db, rig):
    assert _add(client, rig, "MH12PR0001", "motorcycle")["is_primary"] is True
    assert _add(client, rig, "MH12PR0002", "car")["is_primary"] is True


def test_the_first_of_a_kind_stays_primary_until_another_is_chosen_or_it_goes(client, db, rig):
    first = _add(client, rig, "MH12PR0011", "motorcycle")
    second = _add(client, rig, "MH12PR0012", "scooter")               # a second bike may now be registered
    assert second["is_primary"] is False and _primary(client, rig) == ["MH12PR0011"]
    r = client.post(f"{V}{second['id']}/primary", headers=rig["admin"]["headers"])
    assert r.status_code == 200 and r.json()["is_primary"] is True
    assert _primary(client, rig) == ["MH12PR0012"]
    assert client.delete(f"{V}{second['id']}", headers=rig["admin"]["headers"]).status_code == 204
    assert _primary(client, rig) == [first["vehicle_number"]]


def test_the_gate_lets_in_only_the_primary_bike(client, db, rig):
    _add(client, rig, "MH12PR0021", "motorcycle", parking_slot="T1")
    other = _add(client, rig, "MH12PR0022", "scooter", parking_slot="T2")
    assert _gate(client, rig, "MH12PR0021")["status"] == "allowed"
    refused = _gate(client, rig, "MH12PR0022")
    assert (refused["status"], refused["authorized"]) == ("not_primary", False)
    assert "MH12PR0021" in refused["message"]
    client.post(f"{V}{other['id']}/primary", headers=rig["admin"]["headers"])
    assert _gate(client, rig, "MH12PR0022")["status"] == "allowed"
    assert _gate(client, rig, "MH12PR0021")["status"] == "not_primary"


def test_a_car_gets_in_only_with_a_slot_of_its_own(client, db, rig):
    _add(client, rig, "MH12PR0031", "car", parking_slot="C1")
    _add(client, rig, "MH12PR0032", "car", parking_slot="C2")
    _add(client, rig, "MH12PR0033", "car")
    assert _gate(client, rig, "MH12PR0032")["status"] == "allowed"
    assert _gate(client, rig, "MH12PR0033")["status"] == "no_parking"


def test_the_primary_bike_needs_no_slot(client, db, rig):
    _add(client, rig, "MH12PR0051", "motorcycle")
    assert _gate(client, rig, "MH12PR0051")["status"] == "allowed"


def test_the_car_with_the_slot_is_primary_by_default(client, db, rig):
    _add(client, rig, "MH12PR0061", "car")
    _add(client, rig, "MH12PR0062", "car", parking_slot="C9")
    assert _primary(client, rig) == ["MH12PR0062"]


def test_a_resident_chooses_for_their_own_flat_only(client, db, rig):
    _add(client, rig, "MH12PR0041", "car")
    second = _add(client, rig, "MH12PR0042", "car")
    me = make_user(db, "prim.res@t.com", role="Resident")
    me["user"].society_id = rig["society"].id
    stranger = make_user(db, "prim.other@t.com", role="Resident")
    stranger["user"].society_id = rig["society"].id
    db.add(Resident(flat_id=rig["flat"].id, user_id=me["user"].id, full_name="Own Er", resident_type=ResidentType.OWNER))
    db.commit()
    assert client.post(f"{V}{second['id']}/primary", headers=stranger["headers"]).status_code == 404
    assert client.post(f"{V}{second['id']}/primary", headers=me["headers"]).status_code == 200
    assert _primary(client, rig) == ["MH12PR0042"]


def test_the_import_accepts_a_second_bike(client, db, rig):
    rows = [{"line": i, "wing": rig["wing"].name, "flat_number": rig["flat"].flat_number,
             "vehicle_number": f"MH12IM00{i:02d}", "vehicle_type": "Bike"} for i in (1, 2)]
    out = client.post(f"{V}import", json={"rows": rows, "dry_run": False}, headers=rig["admin"]["headers"]).json()
    assert [r["status"] for r in out] == ["created", "created"], out
    assert _primary(client, rig) == ["MH12IM0001"]
