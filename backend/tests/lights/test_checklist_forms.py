"""Checklist forms: a checklist set up as floor-wise or common-area is a data-entry form for the staff of that trade,
filled in per wing and floor (or per common area), every submission kept with the date, time and person."""
import pytest

from app.models.floor import Floor
from app.modules.lights.models.lights import CommonArea
from app.modules.staff.models.staff import Staff, StaffDepartment, StaffStatus
from tests.conftest import make_society, make_user, make_wing

API = "/api/v1/staff/checklist-forms"
STAFF = "/api/v1/staff"


def _member(db, email, role, society, name=None):
    who = make_user(db, email, role=role, full_name=name or email.split("@")[0])
    who["user"].society_id = society.id
    db.commit()
    return who


def _staff_record(db, who, society, department, code):
    db.add(Staff(society_id=society.id, user_id=who["user"].id, employee_code=code, full_name=who["user"].full_name,
                 mobile="9" + code[-9:].rjust(9, "0"), department=department, status=StaffStatus.ACTIVE))
    db.commit()


@pytest.fixture
def rig(db, client):
    society = make_society(db, "Forms Society")
    other = make_society(db, "Other Forms Society")
    wing = make_wing(db, society.id, "Wing A")
    for n in (1, 2):
        db.add(Floor(wing_id=wing.id, society_id=society.id, floor_number=n, floor_name=f"Floor {n}"))
    area = CommonArea(society_id=society.id, name="Parking")
    db.add(area)
    db.commit()
    r = {
        "society": society, "sid": str(society.id), "wing": str(wing.id), "area": str(area.id),
        "electrician": _member(db, "elec@forms.test", "Technical Staff", society, "Eli Electrician"),
        "plumber": _member(db, "plum@forms.test", "Technical Staff", society, "Pia Plumber"),
        "manager": _member(db, "mgr@forms.test", "Manager", society, "Mona Manager"),
        "resident": _member(db, "res@forms.test", "Resident", society),
        "other_admin": _member(db, "adm@other-forms.test", "Society Admin", other),
    }
    _staff_record(db, r["electrician"], society, StaffDepartment.ELECTRICAL, "EMP-9001")
    _staff_record(db, r["plumber"], society, StaffDepartment.PLUMBING, "EMP-9002")
    return r


def _template(client, rig, scope, department="electrical", name="Floor round", items=None):
    items = items if items is not None else [
        {"title": "Lights", "description": "All working", "is_required": True},
        {"title": "Fire extinguisher", "is_required": True},
        {"title": "Notice board", "is_required": False}]
    r = client.post(f"{STAFF}/checklist-templates", headers=rig["manager"]["headers"], json={
        "society_id": rig["sid"], "department": department, "name": name, "scope": scope, "items": items})
    assert r.status_code == 201, r.text
    return r.json()


def _answers(sheet, result="ok", **special):
    return [{"item_id": i["item_id"], "result": special.get(i["title"], {}).get("result", result),
             "note": special.get(i["title"], {}).get("note")} for i in sheet["items"]]


def _sheet(client, rig, who, tid, **params):
    r = client.get(f"{API}/{rig['sid']}/{tid}/sheet", params=params, headers=who["headers"])
    assert r.status_code == 200, r.text
    return r.json()


def test_the_manager_chooses_how_a_checklist_is_filled_in_and_it_defaults_to_a_duty(client, rig):
    t = _template(client, rig, "floor")
    assert t["scope"] == "floor"
    plain = client.post(f"{STAFF}/checklist-templates", headers=rig["manager"]["headers"], json={
        "society_id": rig["sid"], "department": "electrical", "name": "Plain", "items": []})
    assert plain.json()["scope"] == "duty"
    bad = client.post(f"{STAFF}/checklist-templates", headers=rig["manager"]["headers"], json={
        "society_id": rig["sid"], "department": "electrical", "name": "Bad", "scope": "wing"})
    assert bad.status_code == 422
    changed = client.patch(f"{STAFF}/checklist-templates/{plain.json()['id']}", headers=rig["manager"]["headers"],
                           json={"scope": "common"})
    assert changed.status_code == 200 and changed.json()["scope"] == "common"


def test_staff_of_the_trade_see_the_form_in_their_list_and_other_trades_do_not(client, rig):
    t = _template(client, rig, "floor", "electrical")
    shared = _template(client, rig, "common", "maintenance", name="Common round")
    duty = _template(client, rig, "duty", "electrical", name="A duty")
    mine = client.get(f"{API}/{rig['sid']}", headers=rig["electrician"]["headers"]).json()
    assert {f["name"] for f in mine} == {"Floor round", "Common round"}             # not the plain duty checklist
    assert next(f for f in mine if f["name"] == "Floor round")["item_count"] == 3
    assert next(f for f in mine if f["name"] == "Floor round")["required_count"] == 2
    plumber = client.get(f"{API}/{rig['sid']}", headers=rig["plumber"]["headers"]).json()
    assert {f["name"] for f in plumber} == {"Common round"}                          # the shared round only
    everyone = client.get(f"{API}/{rig['sid']}", headers=rig["manager"]["headers"]).json()
    assert {f["name"] for f in everyone} == {"Floor round", "Common round"}
    assert client.get(f"{API}/{rig['sid']}/{t['id']}/sheet", params={"wing_id": rig["wing"], "floor_number": 1},
                      headers=rig["plumber"]["headers"]).status_code == 403
    assert duty["id"]


def test_a_floor_wise_form_is_filled_in_per_wing_and_floor_and_kept_with_the_person(client, rig):
    t = _template(client, rig, "floor")
    floors = client.get(f"{API}/{rig['sid']}/{t['id']}/floors", params={"wing_id": rig["wing"]},
                        headers=rig["electrician"]["headers"]).json()
    assert [f["floor_number"] for f in floors] == [1, 2] and not any(f["done_today"] for f in floors)
    sheet = _sheet(client, rig, rig["electrician"], t["id"], wing_id=rig["wing"], floor_number=1)
    assert [i["title"] for i in sheet["items"]] == ["Lights", "Fire extinguisher", "Notice board"]
    assert sheet["target"] == "Wing A, Floor 1" and sheet["done_today"] is False
    r = client.post(f"{API}/{rig['sid']}/{t['id']}/submit", headers=rig["electrician"]["headers"], json={
        "wing_id": rig["wing"], "floor_number": 1,
        "results": _answers(sheet, "ok", **{"Fire extinguisher": {"result": "issue", "note": "Expired"},
                                                               "Notice board": {"result": "na"}})})
    assert r.status_code == 201, r.text
    assert r.json()["issues"] == 1 and r.json()["not_applicable"] == 1 and r.json()["target"] == "Wing A, Floor 1"
    floors = client.get(f"{API}/{rig['sid']}/{t['id']}/floors", params={"wing_id": rig["wing"]},
                        headers=rig["electrician"]["headers"]).json()
    assert floors[0]["done_today"] is True and floors[0]["last_issue_count"] == 1 and floors[1]["done_today"] is False
    again = _sheet(client, rig, rig["manager"], t["id"], wing_id=rig["wing"], floor_number=1)
    assert again["done_today"] is True and again["last_submitted_by"] == "Eli Electrician"
    assert {i["title"]: i["last_result"] for i in again["items"]}["Fire extinguisher"] == "issue"
    other_floor = _sheet(client, rig, rig["manager"], t["id"], wing_id=rig["wing"], floor_number=2)
    assert other_floor["done_today"] is False and all(i["last_result"] is None for i in other_floor["items"])
    hist = client.get(f"{API}/{rig['sid']}/{t['id']}/history", headers=rig["manager"]["headers"]).json()
    assert hist[0]["target"] == "Wing A, Floor 1" and hist[0]["submitted_by"] == "Eli Electrician"
    assert hist[0]["issues"] == [{"title": "Fire extinguisher", "note": "Expired"}]
    assert client.get(f"{API}/{rig['sid']}/{t['id']}/history", params={"issues_only": "true"},
                      headers=rig["manager"]["headers"]).json()[0]["issue_count"] == 1
    assert [(l["title"], l["result"]) for l in hist[0]["lines"]] == [
        ("Lights", "ok"), ("Fire extinguisher", "issue"), ("Notice board", "na")]
    # By date: the day it was filled in shows it, with every line; any other day shows nothing.
    from datetime import date, timedelta
    day = date.today()
    for d in (day - timedelta(days=1), day, day + timedelta(days=1)):   # the society's local day may differ from UTC's by one
        got = client.get(f"{API}/{rig['sid']}/{t['id']}/history", params={"for_date": d.isoformat()},
                         headers=rig["manager"]["headers"]).json()
        assert len(got) in (0, 1)
    found = sum(len(client.get(f"{API}/{rig['sid']}/{t['id']}/history", params={"for_date": d.isoformat()},
                               headers=rig["manager"]["headers"]).json())
                for d in (day - timedelta(days=1), day, day + timedelta(days=1)))
    assert found == 1
    assert client.get(f"{API}/{rig['sid']}/{t['id']}/history", params={"for_date": (day - timedelta(days=30)).isoformat()},
                      headers=rig["manager"]["headers"]).json() == []


def test_a_common_area_form_is_filled_in_per_area(client, rig):
    t = _template(client, rig, "common", name="Parking round")
    areas = client.get(f"{API}/{rig['sid']}/{t['id']}/areas", headers=rig["electrician"]["headers"]).json()
    assert [a["name"] for a in areas] == ["Parking"]
    sheet = _sheet(client, rig, rig["electrician"], t["id"], area_id=rig["area"])
    r = client.post(f"{API}/{rig['sid']}/{t['id']}/submit", headers=rig["electrician"]["headers"],
                    json={"area_id": rig["area"], "results": _answers(sheet), "note": "All fine"})
    assert r.status_code == 201 and r.json()["target"] == "Parking" and r.json()["issues"] == 0
    assert client.get(f"{API}/{rig['sid']}/{t['id']}/areas", headers=rig["electrician"]["headers"]).json()[0]["done_today"]
    wrong = client.get(f"{API}/{rig['sid']}/{t['id']}/floors", params={"wing_id": rig["wing"]},
                       headers=rig["electrician"]["headers"])
    assert wrong.status_code == 422


def test_every_line_must_be_answered_required_lines_not_skipped_and_an_issue_explained(client, rig):
    t = _template(client, rig, "floor")
    sheet = _sheet(client, rig, rig["electrician"], t["id"], wing_id=rig["wing"], floor_number=1)
    url = f"{API}/{rig['sid']}/{t['id']}/submit"
    h = rig["electrician"]["headers"]
    base = {"wing_id": rig["wing"], "floor_number": 1}
    missing = client.post(url, headers=h, json={**base, "results": _answers(sheet)[:2]})
    assert missing.status_code == 422 and "Notice board" in missing.json()["detail"]
    required_na = client.post(url, headers=h, json={**base, "results": _answers(sheet, **{"Lights": {"result": "na"}})})
    assert required_na.status_code == 422 and "required" in required_na.json()["detail"]
    no_note = client.post(url, headers=h, json={**base, "results": _answers(sheet, **{"Lights": {"result": "issue"}})})
    assert no_note.status_code == 422 and "issue" in no_note.json()["detail"].lower()
    twice = _answers(sheet) + _answers(sheet)[:1]
    assert client.post(url, headers=h, json={**base, "results": twice}).status_code == 422
    alien = _answers(sheet)
    alien[0]["item_id"] = "00000000-0000-0000-0000-000000000000"
    assert client.post(url, headers=h, json={**base, "results": alien}).status_code == 422
    assert client.post(url, headers=h, json={"results": _answers(sheet)}).status_code == 422          # no wing or floor
    assert client.post(url, headers=h, json={**base, "floor_number": 9, "results": _answers(sheet)}).status_code == 404
    assert client.get(f"{API}/{rig['sid']}/{t['id']}/history", headers=h).json() == []                 # nothing was kept


def test_a_form_is_not_assigned_as_a_duty_and_other_societies_and_residents_are_kept_out(client, db, rig):
    t = _template(client, rig, "floor")
    staff = db.query(Staff).filter(Staff.user_id == rig["electrician"]["user"].id).one()
    r = client.post(f"{STAFF}/duties", headers=rig["manager"]["headers"], json={
        "staff_id": str(staff.id), "society_id": rig["sid"], "duty_name": "Round",
        "duty_date": "2026-12-08", "checklist_template_id": t["id"]})
    assert r.status_code == 422 and "filled in as a floor-wise" in r.json()["detail"]
    assert client.get(f"{API}/{rig['sid']}", headers=rig["other_admin"]["headers"]).status_code == 403
    assert client.get(f"{API}/{rig['sid']}/{t['id']}/sheet", params={"wing_id": rig["wing"], "floor_number": 1},
                      headers=rig["other_admin"]["headers"]).status_code == 403
    assert client.get(f"{API}/{rig['sid']}", headers=rig["resident"]["headers"]).status_code == 403


def test_a_form_without_lines_is_not_offered_and_editing_the_checklist_keeps_old_submissions(client, rig):
    empty = _template(client, rig, "floor", name="Empty", items=[])
    t = _template(client, rig, "floor", name="Has lines")
    names = {f["name"] for f in client.get(f"{API}/{rig['sid']}", headers=rig["electrician"]["headers"]).json()}
    assert names == {"Has lines"} and empty["id"]
    sheet = _sheet(client, rig, rig["electrician"], t["id"], wing_id=rig["wing"], floor_number=1)
    assert client.post(f"{API}/{rig['sid']}/{t['id']}/submit", headers=rig["electrician"]["headers"],
                       json={"wing_id": rig["wing"], "floor_number": 1, "results": _answers(sheet)}).status_code == 201
    edited = client.patch(f"{STAFF}/checklist-templates/{t['id']}", headers=rig["manager"]["headers"],
                          json={"items": [{"title": "Only this now", "is_required": True}]})
    assert edited.status_code == 200
    hist = client.get(f"{API}/{rig['sid']}/{t['id']}/history", headers=rig["manager"]["headers"]).json()
    assert len(hist) == 1                                          # what was recorded stays
    new = _sheet(client, rig, rig["electrician"], t["id"], wing_id=rig["wing"], floor_number=1)
    assert [i["title"] for i in new["items"]] == ["Only this now"] and new["items"][0]["last_result"] is None
