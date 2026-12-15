"""The same people, vehicles and advances imported into two different societies: nothing in one society may make the
other's import fail or be skipped as a duplicate. (A repeat inside ONE society is still caught — see the other import
tests.) Phone, email and vehicle number are only unique inside a society; an RFID tag is the one platform-wide value."""
import pytest
from sqlalchemy.exc import IntegrityError

from app.models.resident import Resident, ResidentType
from app.models.user import User, UserStatus
from app.models.vehicle import Vehicle, VehicleType
from tests.billing.test_advance_import import _post as advance_post, _row as advance_row
from tests.billing.test_maintenance_billing import _rig as billing_rig
from tests.conftest import make_flat, make_society, make_user, make_wing

VEH = "/api/v1/vehicles/import"
FAM = "/api/v1/residents/family-import"

PHONE = "9876543210"
EMAIL = "same.person@x.test"
PLATE = "MH12AB1234"


def _society_rig(db, tag):
    """A society with one wing, flat 101 and a primary owner, plus the admin who imports for it."""
    society = make_society(db, f"Two Society {tag}")
    admin = make_user(db, f"two-admin-{tag}@x.test", role="Society Admin")
    admin["user"].society_id = society.id
    flat = make_flat(db, make_wing(db, society.id, "Wing A").id, "101")
    db.add(Resident(flat_id=flat.id, full_name="Asha Rao", resident_type=ResidentType.OWNER, is_primary=True))
    db.commit()
    return {"h": admin["headers"], "society": society, "flat": flat}


def _lines(rows):
    return [{**r, "line": i + 2} for i, r in enumerate(rows)]


VEHICLE_ROWS = _lines([{"wing": "A", "flat_number": "101", "vehicle_number": PLATE, "vehicle_type": "Car",
                        "owner_name": "Asha Rao"}])
FAMILY_ROWS = _lines([{"wing": "A", "flat_number": "101", "full_name": "Sunita Rao", "relationship": "Wife",
                       "phone": PHONE, "email": EMAIL}])


def test_the_same_vehicle_number_imports_into_two_societies(client, db):
    a, b = _society_rig(db, "veh-a"), _society_rig(db, "veh-b")
    first = client.post(VEH, json={"rows": VEHICLE_ROWS, "dry_run": False}, headers=a["h"]).json()
    second = client.post(VEH, json={"rows": VEHICLE_ROWS, "dry_run": False}, headers=b["h"]).json()
    assert [r["status"] for r in first] == ["created"] and [r["status"] for r in second] == ["created"], (first, second)

    cars = db.query(Vehicle).filter(Vehicle.vehicle_number == PLATE).all()
    assert {v.society_id for v in cars} == {a["society"].id, b["society"].id}
    assert {v.flat_id for v in cars} == {a["flat"].id, b["flat"].id}

    # Each society still catches its own repeat.
    again = client.post(VEH, json={"rows": VEHICLE_ROWS, "dry_run": False}, headers=b["h"]).json()
    assert again[0]["status"] == "skipped"
    assert db.query(Vehicle).filter(Vehicle.vehicle_number == PLATE).count() == 2


def test_the_same_phone_and_email_import_into_two_societies(client, db):
    a, b = _society_rig(db, "fam-a"), _society_rig(db, "fam-b")
    first = client.post(FAM, json={"rows": FAMILY_ROWS, "dry_run": False}, headers=a["h"]).json()
    second = client.post(FAM, json={"rows": FAMILY_ROWS, "dry_run": False}, headers=b["h"]).json()
    assert [r["status"] for r in first] == ["created"] and [r["status"] for r in second] == ["created"], (first, second)

    people = db.query(Resident).filter(Resident.full_name == "Sunita Rao").all()
    assert len(people) == 2 and {p.phone for p in people} == {PHONE} and {p.email for p in people} == {EMAIL}
    assert {p.flat_id for p in people} == {a["flat"].id, b["flat"].id}


def test_a_login_with_the_same_phone_and_email_can_exist_in_two_societies_but_not_twice_in_one(db):
    a, b = make_society(db, "Login Society A"), make_society(db, "Login Society B")

    def login(society, email=EMAIL, phone=PHONE):
        u = User(society_id=society.id, email=email, phone=phone, full_name="Same Person", hashed_password="x",
                 status=UserStatus.ACTIVE)
        db.add(u)
        db.commit()
        return u

    login(a)
    login(b)                                                       # another society: fine
    assert db.query(User).filter(User.email == EMAIL).count() == 2
    with pytest.raises(IntegrityError):                            # the same society: refused
        login(a)
    db.rollback()


def test_an_rfid_tag_is_the_one_value_shared_across_societies(db):
    """Documented exception: Vehicle.rfid_tag is unique platform-wide, so a tag copied between societies is refused."""
    a, b = _society_rig(db, "rfid-a"), _society_rig(db, "rfid-b")

    def car(rig, number):
        db.add(Vehicle(society_id=rig["society"].id, flat_id=rig["flat"].id, vehicle_number=number,
                       vehicle_type=VehicleType.CAR, rfid_tag="TAG-0001"))
        db.commit()

    car(a, "MH12AB0001")
    with pytest.raises(IntegrityError):
        car(b, "MH12AB0002")
    db.rollback()


def test_the_same_advance_imports_into_two_societies(client, db):
    society_a, _fa1, _fa2, manager_a, *_ = billing_rig(db, "two-a")
    society_b, _fb1, _fb2, manager_b, *_ = billing_rig(db, "two-b")
    rows = [advance_row(2, "101", "6000")]                         # same flat, amount, date and UTR in both

    first = advance_post(client, manager_a["headers"], rows, society=society_a).json()
    second = advance_post(client, manager_b["headers"], rows, society=society_b).json()
    assert [r["status"] for r in first] == ["recorded"] and [r["status"] for r in second] == ["recorded"], (first, second)

    # A repeat in the same society is still refused.
    again = advance_post(client, manager_b["headers"], rows, society=society_b).json()
    assert again[0]["status"] == "error" and "Already recorded" in again[0]["message"]
