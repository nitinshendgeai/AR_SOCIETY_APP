"""Only one bike (motorcycle or scooter) per flat - on registering, editing and importing vehicles."""
import pytest

from tests.master.test_flat_people_import import VEH, _veh, _lines, rig as import_rig  # noqa: F401
from tests.master.test_vehicle import rig                                               # noqa: F401

V = "/api/v1/vehicles/"


def _add(client, rig, number, vtype):
    return client.post(V, json={"society_id": str(rig["society"].id), "flat_id": str(rig["flat"].id),
                                "vehicle_number": number, "vehicle_type": vtype}, headers=rig["admin"]["headers"])


def test_a_second_bike_on_the_same_flat_is_refused(client, db, rig):
    assert _add(client, rig, "MH12BK0001", "motorcycle").status_code == 201
    r = _add(client, rig, "MH12BK0002", "scooter")                       # a scooter is a bike too
    assert r.status_code == 409 and "Only one bike per flat" in r.json()["detail"]
    assert _add(client, rig, "MH12BK0003", "car").status_code == 201     # cars are not limited
    assert _add(client, rig, "MH12BK0004", "car").status_code == 201


def test_a_removed_bike_makes_room_for_another(client, db, rig):
    first = _add(client, rig, "MH12BK0011", "motorcycle").json()
    assert client.delete(f"{V}{first['id']}", headers=rig["admin"]["headers"]).status_code == 204
    assert _add(client, rig, "MH12BK0012", "scooter").status_code == 201


def test_changing_a_car_into_a_second_bike_is_refused(client, db, rig):
    assert _add(client, rig, "MH12BK0021", "motorcycle").status_code == 201
    car = _add(client, rig, "MH12BK0022", "car").json()
    r = client.patch(f"{V}{car['id']}", json={"vehicle_type": "scooter"}, headers=rig["admin"]["headers"])
    assert r.status_code == 409
    # editing the bike itself (not changing it into a second one) is fine
    bike = client.get(f"{V}flat/{rig['flat'].id}", headers=rig["admin"]["headers"]).json()
    bike = next(v for v in bike if v["vehicle_type"] == "motorcycle")
    assert client.patch(f"{V}{bike['id']}", json={"color": "Red"}, headers=rig["admin"]["headers"]).status_code == 200


@pytest.mark.usefixtures("import_rig")
def test_the_import_accepts_one_bike_per_flat_in_a_dry_run_too(client, db, import_rig):
    rows = _lines([
        {"wing": "A", "flat_number": "101", "vehicle_number": "MH12IM0001", "vehicle_type": "Bike"},
        {"wing": "A", "flat_number": "101", "vehicle_number": "MH12IM0002", "vehicle_type": "Activa"},
        {"wing": "A", "flat_number": "101", "vehicle_number": "MH12IM0003", "vehicle_type": "Car"},
    ])
    for dry in (True, False):
        out = client.post(VEH, json={"rows": rows, "dry_run": dry}, headers=import_rig["h"]).json()
        assert [r["status"] for r in out] == ["created", "error", "created"], out
        assert "one bike" in out[1]["message"].lower()
        if dry:
            continue
    # the sheet cannot add a bike to a flat that already has one on file
    again = client.post(VEH, json={"rows": _lines([
        {"wing": "A", "flat_number": "101", "vehicle_number": "MH12IM0009", "vehicle_type": "Bike"}]), "dry_run": True},
        headers=import_rig["h"]).json()
    assert again[0]["status"] == "error"
