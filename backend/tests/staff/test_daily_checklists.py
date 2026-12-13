"""A daily checklist made for a role shows up for everyone holding that role, whatever the role (an accountant, a role the
society made up), is ticked per person per day, and is never shown to anyone else."""
from app.models.role import Role
from tests.conftest import make_society, make_user, place_in

S = "/api/v1/staff"
D = f"{S}/daily-checklists"


def _team(db, tag):
    society = make_society(db, f"Daily Society {tag}")
    t = {"society": society, "sid": str(society.id)}
    for key, role in (("admin", "Society Admin"), ("manager", "Manager"), ("entry", "Accounts Entry"),
                      ("entry2", "Accounts Entry"), ("resident", "Resident")):
        t[key] = place_in(db, make_user(db, f"{key}@{tag}.arsociety.com", role=role), society)["headers"]
    return t


def _role_id(db, name):
    return str(db.query(Role).filter(Role.name == name, Role.society_id.is_(None)).one().id)


def _make(client, t, roles_ids, name="Month-end close", items=("Match bank book", "Post accruals")):
    r = client.post(f"{S}/checklist-templates", headers=t["manager"], json={
        "society_id": t["sid"], "department": "admin", "name": name, "scope": "daily",
        "items": [{"title": i, "sequence": n} for n, i in enumerate(items)]})
    assert r.status_code == 201, r.text
    tid = r.json()["id"]
    put = client.put(f"{D}/templates/{tid}/roles", headers=t["manager"], json={"role_ids": roles_ids})
    assert put.status_code == 200, put.text
    return tid


def test_the_checklist_shows_for_that_role_only(client, db):
    t = _team(db, "a")
    _make(client, t, [_role_id(db, "Accounts Entry")])
    mine = client.get(f"{D}/mine", headers=t["entry"]).json()
    assert [c["name"] for c in mine["checklists"]] == ["Month-end close"]
    assert [i["title"] for i in mine["checklists"][0]["items"]] == ["Match bank book", "Post accruals"]
    assert mine["checklists"][0]["done_count"] == 0 and mine["checklists"][0]["total"] == 2
    for other in ("resident", "manager", "admin"):
        assert client.get(f"{D}/mine", headers=t[other]).json()["checklists"] == []


def test_ticks_are_per_person_and_can_be_undone(client, db):
    t = _team(db, "b")
    _make(client, t, [_role_id(db, "Accounts Entry")])
    item = client.get(f"{D}/mine", headers=t["entry"]).json()["checklists"][0]["items"][0]["id"]
    assert client.post(f"{D}/items/{item}/tick", headers=t["entry"], json={"done": True}).status_code == 200
    assert client.post(f"{D}/items/{item}/tick", headers=t["entry"], json={"done": True}).status_code == 200  # idempotent
    mine = client.get(f"{D}/mine", headers=t["entry"]).json()["checklists"][0]
    assert mine["done_count"] == 1 and mine["items"][0]["done"] is True
    assert client.get(f"{D}/mine", headers=t["entry2"]).json()["checklists"][0]["done_count"] == 0
    client.post(f"{D}/items/{item}/tick", headers=t["entry"], json={"done": False})
    assert client.get(f"{D}/mine", headers=t["entry"]).json()["checklists"][0]["done_count"] == 0


def test_someone_without_the_role_cannot_tick_it(client, db):
    t = _team(db, "c")
    _make(client, t, [_role_id(db, "Accounts Entry")])
    item = client.get(f"{D}/mine", headers=t["entry"]).json()["checklists"][0]["items"][0]["id"]
    assert client.post(f"{D}/items/{item}/tick", headers=t["resident"], json={"done": True}).status_code == 404


def test_another_society_never_sees_it(client, db):
    t, u = _team(db, "d"), _team(db, "e")
    _make(client, t, [_role_id(db, "Accounts Entry")])
    assert client.get(f"{D}/mine", headers=u["entry"]).json()["checklists"] == []


def test_a_societys_own_role_can_be_chosen(client, db):
    t = _team(db, "f")
    role = Role(name="Cashier", society_id=t["society"].id)
    db.add(role); db.commit()
    roles = client.get(f"{D}/roles/{t['sid']}", headers=t["manager"]).json()
    assert {"Cashier", "Accounts Entry", "Resident"} <= {r["name"] for r in roles}
    assert "Platform Admin" not in {r["name"] for r in roles}


def test_only_a_manager_or_above_sets_it_up(client, db):
    t = _team(db, "g")
    tid = _make(client, t, [])
    assert client.put(f"{D}/templates/{tid}/roles", headers=t["resident"], json={"role_ids": []}).status_code == 403
    duty = client.post(f"{S}/checklist-templates", headers=t["manager"], json={
        "society_id": t["sid"], "department": "admin", "name": "Plain duty", "scope": "duty",
        "items": [{"title": "x"}]}).json()["id"]
    # any kind of checklist can be given to roles now
    assert client.put(f"{D}/templates/{duty}/roles", headers=t["manager"],
                      json={"role_ids": [_role_id(db, "Resident")]}).status_code == 200


def test_the_manager_sees_who_ticked_what(client, db):
    t = _team(db, "h")
    tid = _make(client, t, [_role_id(db, "Accounts Entry")])
    first = client.get(f"{D}/mine", headers=t["entry"]).json()["checklists"][0]["items"][0]["id"]
    client.post(f"{D}/items/{first}/tick", headers=t["entry"], json={"done": True})
    rep = client.get(f"{D}/templates/{tid}/report", headers=t["manager"])
    assert rep.status_code == 200, rep.text
    people = rep.json()["people"]
    assert len(people) == 2                                   # both Accounts Entry people, ticked or not
    done = [p for p in people if p["done_count"] == 1]
    assert len(done) == 1 and done[0]["total"] == 2 and done[0]["roles"] == ["Accounts Entry"]
    assert [i["done"] for i in done[0]["items"]] == [True, False] and done[0]["items"][0]["ticked_at"]
    assert [p["done_count"] for p in people if p is not done[0]] == [0]
    # another day is empty, and a resident may not look
    assert all(p["done_count"] == 0 for p in client.get(
        f"{D}/templates/{tid}/report?for_date=2020-01-01", headers=t["manager"]).json()["people"])
    assert client.get(f"{D}/templates/{tid}/report", headers=t["resident"]).status_code == 403


# ── Giving any kind of checklist to roles and named people ───────────────────

def _wing_and_form(client, db, t, scope="common", dept="electrical", name="Electric Common Area"):
    r = client.post(f"{S}/checklist-templates", headers=t["manager"], json={
        "society_id": t["sid"], "department": dept, "name": name, "scope": scope, "items": [{"title": "Check MCBs"}]})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _forms(client, headers, sid):
    r = client.get(f"/api/v1/staff/checklist-forms/{sid}", headers=headers)
    if r.status_code == 403:
        return []                                     # not staff and nothing given to them: kept out
    assert r.status_code == 200, r.text
    return [f["name"] for f in r.json()]


def test_a_form_given_to_a_role_shows_for_that_role_even_outside_its_trade(client, db):
    t = _team(db, "i")
    tid = _wing_and_form(client, db, t)
    assert _forms(client, t["entry"], t["sid"]) == []                       # given to nobody: its trade's staff only
    r = client.put(f"{D}/templates/{tid}/assignees", headers=t["manager"],
                   json={"role_ids": [_role_id(db, "Accounts Entry")], "user_ids": []})
    assert r.status_code == 200, r.text
    assert _forms(client, t["entry"], t["sid"]) == ["Electric Common Area"]
    assert _forms(client, t["resident"], t["sid"]) == []
    assert _forms(client, t["manager"], t["sid"]) == ["Electric Common Area"]   # management still sees every form


def test_a_form_can_be_given_to_one_named_person(client, db):
    t = _team(db, "j")
    tid = _wing_and_form(client, db, t)
    people = client.get(f"{D}/people/{t['sid']}", headers=t["manager"]).json()
    assert len(people) >= 5
    entry_user = next(p for p in people if "Accounts Entry" in p["roles"])
    r = client.put(f"{D}/templates/{tid}/assignees", headers=t["manager"],
                   json={"role_ids": [], "user_ids": [entry_user["id"]]})
    assert r.status_code == 200 and [u["id"] for u in r.json()["users"]] == [entry_user["id"]]
    seen = [_forms(client, t[k], t["sid"]) for k in ("entry", "entry2")]
    assert sorted(len(x) for x in seen) == [0, 1]                        # only that one person, not their role-mate


def test_a_daily_checklist_can_be_given_to_a_named_person(client, db):
    t = _team(db, "k")
    tid = _make(client, t, [])
    people = client.get(f"{D}/people/{t['sid']}", headers=t["manager"]).json()
    resident = next(p for p in people if p["roles"] == ["Resident"])
    client.put(f"{D}/templates/{tid}/assignees", headers=t["manager"], json={"role_ids": [], "user_ids": [resident["id"]]})
    assert [c["name"] for c in client.get(f"{D}/mine", headers=t["resident"]).json()["checklists"]] == ["Month-end close"]
    rep = client.get(f"{D}/templates/{tid}/report", headers=t["manager"]).json()["people"]
    assert [p["roles"] for p in rep] == [["Named person"]]


def test_the_assignee_endpoints_reject_outsiders(client, db):
    t, u = _team(db, "l"), _team(db, "m")
    tid = _wing_and_form(client, db, t)
    other = next(p for p in client.get(f"{D}/people/{u['sid']}", headers=u["manager"]).json())
    assert client.put(f"{D}/templates/{tid}/assignees", headers=t["manager"],
                      json={"role_ids": [], "user_ids": [other["id"]]}).status_code == 422
    assert client.put(f"{D}/templates/{tid}/assignees", headers=t["resident"],
                      json={"role_ids": [], "user_ids": []}).status_code == 403


def test_residents_stay_out_of_the_forms_unless_one_is_given_to_them(client, db):
    t = _team(db, "n")
    tid = _wing_and_form(client, db, t)
    assert client.get(f"/api/v1/staff/checklist-forms/{t['sid']}", headers=t["resident"]).status_code == 403
    client.put(f"{D}/templates/{tid}/assignees", headers=t["manager"],
               json={"role_ids": [_role_id(db, "Resident")], "user_ids": []})
    assert _forms(client, t["resident"], t["sid"]) == ["Electric Common Area"]


def test_any_other_day_is_read_only_and_keeps_its_own_ticks(client, db):
    from datetime import date, timedelta
    t = _team(db, "date")
    _make(client, t, [_role_id(db, "Accounts Entry")])
    today = client.get(f"{D}/mine", headers=t["entry"]).json()
    assert today["editable"] is True
    item = today["checklists"][0]["items"][0]["id"]
    client.post(f"{D}/items/{item}/tick", headers=t["entry"], json={"done": True})
    day = date.fromisoformat(today["date"])
    yesterday = client.get(f"{D}/mine", params={"for_date": (day - timedelta(days=1)).isoformat()}, headers=t["entry"]).json()
    assert yesterday["editable"] is False and yesterday["checklists"][0]["done_count"] == 0
    again = client.get(f"{D}/mine", params={"for_date": day.isoformat()}, headers=t["entry"]).json()
    assert again["editable"] is True and again["checklists"][0]["done_count"] == 1
    tomorrow = client.get(f"{D}/mine", params={"for_date": (day + timedelta(days=1)).isoformat()}, headers=t["entry"]).json()
    assert tomorrow["editable"] is False
