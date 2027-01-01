"""Admin's "Create missing logins": makes and links resident logins, leaves doubtful cases alone."""
from app.core.security import hash_password
from app.models.resident import Resident, ResidentType
from app.models.user import User
from tests.conftest import make_flat, make_society, make_user, make_wing

URL = "/api/v1/residents/login-status/create-logins"


def _rig(db, tag, role="Society Admin"):
    society = make_society(db, f"Bulk {tag}")
    wing = make_wing(db, society.id, "W")
    who = make_user(db, f"bulk.{tag}@t.com", role=role)
    who["user"].society_id = society.id
    db.commit()
    return society, wing, who


def _res(db, wing, number, name, phone):
    flat = make_flat(db, wing.id, number)
    r = Resident(flat_id=flat.id, full_name=name, phone=phone, resident_type=ResidentType.OWNER, is_primary=True)
    db.add(r)
    db.commit()
    return r


def _login(db, society, tag, name, phone, role="Resident"):
    u = make_user(db, f"bulk.login.{tag}@t.com", role=role)["user"]
    u.society_id, u.full_name, u.phone = society.id, name, phone
    u.hashed_password = hash_password("Existing@123")
    db.commit()
    return u


def test_preview_changes_nothing_then_run_creates_links_and_skips(client, db):
    society, wing, admin = _rig(db, "a")
    asha = _res(db, wing, "1", "Asha K", "+91 98111 00001")
    asha2 = _res(db, wing, "2", "Asha K", "9811100001")           # same person, second flat: one login
    bela = _res(db, wing, "3", "Bela M", "9811100002")            # login exists with her name: link it
    chet = _res(db, wing, "4", "Chetan P", "9811100003")          # number belongs to a guard's login: leave alone
    dina = _res(db, wing, "5", "Dina R", "9811100004")            # shared by two people in two flats
    emil = _res(db, wing, "6", "Emil S", "9811100004")
    bad = _res(db, wing, "7", "Farah T", "12345")
    nophone = _res(db, wing, "8", "Gita U", None)
    bela_login = _login(db, society, "bela", "bela  m", "9811100002")
    _login(db, society, "guard", "Night Guard", "9811100003", role="Security Staff")
    users_before = db.query(User).count()

    plan = client.post(URL, json={}, headers=admin["headers"]).json()     # dry run is the default
    assert plan["dry_run"] and plan["remaining"] == 1 and len(plan["link"]) == 1
    assert plan["create"][0]["flat"] == "W / 1, W / 2" and "password" not in plan["create"][0]
    assert {s["name"] for s in plan["skipped"]} == {"Chetan P", "Dina R", "Emil S", "Farah T"}
    assert db.query(User).count() == users_before

    done = client.post(URL, json={"dry_run": False}, headers=admin["headers"]).json()
    assert done["remaining"] == 0 and len(done["create"]) == 1
    for r in (asha, asha2, bela, chet, dina, emil, bad, nophone):
        db.refresh(r)
    assert asha.user_id is not None and asha.user_id == asha2.user_id
    assert bela.user_id == bela_login.id
    assert [r.user_id for r in (chet, dina, emil, bad, nophone)] == [None] * 5

    signin = client.post("/api/v1/auth/login",
                         json={"email": "9811100001", "password": done["create"][0]["password"]})
    assert signin.status_code == 200, signin.text

    again = client.post(URL, json={"dry_run": False}, headers=admin["headers"]).json()
    assert again["create"] == [] and again["link"] == []


def test_new_logins_are_made_in_batches(db):
    from app.services.resident_login_bulk import create_missing_logins
    society, wing, admin = _rig(db, "b")
    for i in range(3):
        _res(db, wing, str(i), f"Person {i}", f"982220000{i}")
    first = create_missing_logins(db, society.id, False, admin["user"], limit=2)
    assert len(first["create"]) == 2 and first["remaining"] == 1
    second = create_missing_logins(db, society.id, False, admin["user"], limit=2)
    assert len(second["create"]) == 1 and second["remaining"] == 0


def test_only_the_admin_may_run_it(client, db):
    for i, role in enumerate(("Committee Secretary", "Committee Chairman", "Resident")):
        _, _, who = _rig(db, f"c{i}", role=role)
        assert client.post(URL, json={}, headers=who["headers"]).status_code == 403


def test_two_people_of_one_flat_each_sign_in_with_their_own_number(client, db):
    society, wing, admin = _rig(db, "one")
    owner = _res(db, wing, "1", "Owner One", "9811100021")
    wife = Resident(flat_id=owner.flat_id, full_name="Wife One", phone="9811100022", resident_type=ResidentType.FAMILY)
    db.add(wife)
    db.commit()
    for member, number in ((owner, "9811100021"), (wife, "9811100022")):
        r = client.post(f"/api/v1/residents/{member.id}/login", headers=admin["headers"])
        assert r.status_code == 200, r.text
        password = r.json()["message"].split("Password: ", 1)[1].split(" ", 1)[0]
        signin = client.post("/api/v1/auth/login", json={"email": number, "password": password})
        assert signin.status_code == 200, signin.text
        h = {"Authorization": f"Bearer {signin.json()['access_token']}"}
        assert client.get("/api/v1/residents/me", headers=h).json()["flat_id"] == str(owner.flat_id)
    again = client.post(f"/api/v1/residents/{wife.id}/login", headers=admin["headers"])
    assert again.status_code == 409


def test_only_the_admin_of_the_society_may_give_one_login(client, db):
    society, wing, admin = _rig(db, "two")
    r = _res(db, wing, "1", "Kin Two", "9811100031")
    _, _, manager = _rig(db, "three", role="Manager")
    _, _, other_admin = _rig(db, "four")
    assert client.post(f"/api/v1/residents/{r.id}/login", headers=manager["headers"]).status_code == 403
    assert client.post(f"/api/v1/residents/{r.id}/login", headers=other_admin["headers"]).status_code == 404
