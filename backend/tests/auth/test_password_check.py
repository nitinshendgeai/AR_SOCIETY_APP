"""Admin's "Check passwords", and a first password can't be "changed" to itself."""
from datetime import datetime

from app.core.security import hash_password
from tests.conftest import make_society, make_user

URL = "/api/v1/users/password-check"
DEFAULT = "Welcome@123"


def _person(db, society, email, password, must_change, signed_in, role="Resident"):
    who = make_user(db, email, role=role)
    u = who["user"]
    u.society_id, u.full_name, u.hashed_password = society.id, email.split("@")[0], hash_password(password)
    u.must_change_password = must_change
    u.last_login = datetime.utcnow() if signed_in else None
    db.commit()
    return who


def test_admin_sees_who_still_has_the_default(client, db):
    society = make_society(db, "Pw check")
    admin = _person(db, society, "pw.admin@t.com", "Admin#Own99", False, True, role="Society Admin")
    _person(db, society, "pw.new@t.com", DEFAULT, True, False)
    _person(db, society, "pw.legacy@t.com", DEFAULT, False, True)      # an old account nobody forced to change
    _person(db, society, "pw.changed@t.com", "Mine#Own12", False, True)
    _person(db, make_society(db, "Pw other"), "pw.other@t.com", DEFAULT, True, False)

    out = client.post(URL, json={"password": DEFAULT}, headers=admin["headers"]).json()
    got = {p["name"]: (p["matches"], p["state"]) for p in out["people"]}
    assert got == {"pw.admin": (False, "own_password"), "pw.new": (True, "never_signed_in"),
                   "pw.legacy": (True, "own_password"), "pw.changed": (False, "own_password")}
    assert out["total"] == 4 and out["next_offset"] is None
    assert DEFAULT not in str(out)

    flags = client.post(URL, json={}, headers=admin["headers"]).json()
    assert [p["matches"] for p in flags["people"]] == [None] * 4


def test_only_the_admin_may_check(client, db):
    society = make_society(db, "Pw roles")
    for i, role in enumerate(("Committee Secretary", "Resident")):
        who = _person(db, society, f"pw.role{i}@t.com", "Some#Pass12", False, True, role=role)
        assert client.post(URL, json={"password": DEFAULT}, headers=who["headers"]).status_code == 403


def test_the_new_password_must_differ(client, db):
    who = _person(db, make_society(db, "Pw same"), "pw.same@t.com", DEFAULT, True, False)
    r = client.post("/api/v1/auth/change-password", headers=who["headers"],
                    json={"current_password": DEFAULT, "new_password": DEFAULT})
    assert r.status_code == 400 and "different" in r.text
    db.refresh(who["user"])
    assert who["user"].must_change_password is True
