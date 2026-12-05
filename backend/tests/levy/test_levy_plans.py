"""Special levy plans over the API: working out, exemptions, approval and what is frozen."""
from datetime import date, timedelta
from decimal import Decimal as D

from tests.conftest import make_flat, make_society, make_user, make_wing

P = "/api/v1/levy-plans"
TODAY = date.today()
FIRST = str(TODAY + timedelta(days=30))


def _society(db, tag, areas=(500, 700, 800)):
    society = make_society(db, f"Levy Society {tag}")
    who = make_user(db, f"adm@levy{tag}.test", role="Society Admin")
    who["user"].society_id = society.id
    wing = make_wing(db, society.id, "A")
    flats = []
    for i, area in enumerate(areas):
        f = make_flat(db, wing.id, str(101 + i))
        f.area_sqft = area
        flats.append(f)
    db.commit()
    return society, who["headers"], flats


def _body(**over):
    return {"title": "Terrace and slab repairs", "works_cost": "900000", "other_cost": "0", "contingency_pct": "5",
            "professional_pct": "5", "fund_available": "0", "basis": "equal", "instalment_count": 1, "first_due_on": FIRST, **over}


def test_a_plan_is_worked_out_and_shared_equally(client, db):
    society, h, flats = _society(db, "a1")
    r = client.post(P, headers=h, json=_body())
    assert r.status_code == 201, r.text
    p = r.json()
    b = p["breakdown"]
    assert D(b["requirement"]) == D("990000.00") and D(b["amount_to_collect"]) == D("990000")
    assert b["flats_charged"] == 3 and D(b["average_share"]) == D("330000.00") and b["blockers"] == []
    assert [D(s["amount"]) for s in p["shares"]] == [D(330000)] * 3 and p["status"] == "draft"
    assert {s["flat_label"] for s in p["shares"]} == {"A 101", "A 102", "A 103"}


def test_an_area_levy_follows_the_areas_and_adds_up(client, db):
    society, h, flats = _society(db, "a2")
    p = client.post(P, headers=h, json=_body(basis="area", fund_available="40000.50", instalment_count=3)).json()
    amounts = [D(s["amount"]) for s in p["shares"]]
    assert sum(amounts) == D(p["breakdown"]["amount_to_collect"]) == D("950000")
    assert amounts[0] < amounts[1] < amounts[2]
    first = p["shares"][0]["instalments"]
    assert len(first) == 3 and sum(D(i["amount"]) for i in first) == amounts[0] and first[0]["no"] == 1


def test_an_area_levy_is_blocked_while_a_flat_has_no_area(client, db):
    society, h, flats = _society(db, "a3", areas=(500, None, 800))
    p = client.post(P, headers=h, json=_body(basis="area")).json()
    assert "Area is missing for 1 flat(s)" in p["breakdown"]["blockers"][0] and all(D(s["amount"]) == 0 for s in p["shares"])
    r = client.post(f"{P}/{p['id']}/approve", headers=h, json={"approved_on": str(TODAY), "approval_reference": "SGM 12/2026"})
    assert r.status_code == 422 and "Area is missing" in r.json()["detail"]
    ex = client.post(f"{P}/{p['id']}/exemptions", headers=h, json={"flat_id": str(flats[1].id), "reason": "Caretaker's room"}).json()
    assert ex["breakdown"]["blockers"] == [] and ex["breakdown"]["flats_exempt"] == 1


def test_the_preview_works_without_saving(client, db):
    society, h, flats = _society(db, "a4")
    r = client.post(f"{P}/preview", headers=h, json=_body())
    assert r.status_code == 200 and D(r.json()["breakdown"]["amount_to_collect"]) == D("990000")
    assert client.get(f"{P}/society/{society.id}", headers=h).json() == []
    assert client.post(f"{P}/preview", headers=h, json=_body(works_cost="0")).status_code == 422


def test_the_inputs_are_validated(client, db):
    society, h, flats = _society(db, "v1")
    for bad in ({"title": "  "}, {"works_cost": "-5"}, {"contingency_pct": "150"}, {"basis": "income"}, {"instalment_count": 0},
                {"instalment_count": 25}, {"first_due_on": "1999-01-01"}, {"fund_available": "-1"}):
        assert client.post(P, headers=h, json=_body(**bad)).status_code == 422, bad


def test_exemptions_move_the_load_to_the_other_flats(client, db):
    society, h, flats = _society(db, "e1")
    p = client.post(P, headers=h, json=_body()).json()
    ex = client.post(f"{P}/{p['id']}/exemptions", headers=h, json={"flat_id": str(flats[0].id), "reason": "Society office"}).json()
    by = {s["flat_label"]: s for s in ex["shares"]}
    assert D(by["A 101"]["amount"]) == 0 and by["A 101"]["exempt_reason"] == "Society office" and D(by["A 102"]["amount"]) == D(495000)
    assert client.post(f"{P}/{p['id']}/exemptions", headers=h, json={"flat_id": str(flats[0].id), "reason": ""}).status_code == 422
    back = client.delete(f"{P}/{p['id']}/exemptions/{flats[0].id}", headers=h).json()
    assert back["breakdown"]["flats_exempt"] == 0
    assert client.delete(f"{P}/{p['id']}/exemptions/{flats[0].id}", headers=h).status_code == 404
    other, _, other_flats = _society(db, "e1b")
    assert client.post(f"{P}/{p['id']}/exemptions", headers=h, json={"flat_id": str(other_flats[0].id), "reason": "x"}).status_code == 404


def test_approving_freezes_the_shares(client, db):
    society, h, flats = _society(db, "p1")
    p = client.post(P, headers=h, json=_body()).json()
    ok = {"approved_on": str(TODAY), "approval_reference": "SGM resolution 4, 1 Dec 2026"}
    assert client.post(f"{P}/{p['id']}/approve", headers=h, json={**ok, "approval_reference": " "}).status_code == 422
    assert client.post(f"{P}/{p['id']}/approve", headers=h, json={**ok, "approved_on": str(TODAY + timedelta(days=1))}).status_code == 422
    done = client.post(f"{P}/{p['id']}/approve", headers=h, json=ok).json()
    assert done["status"] == "approved" and done["approval_reference"] == ok["approval_reference"]
    assert D(done["breakdown"]["amount_to_collect"]) == D(990000)
    # flats and areas change afterwards; the approved shares do not
    flats[0].area_sqft = 9999
    flats[0].flat_number = "999"
    db.commit()
    again = client.get(f"{P}/{p['id']}", headers=h).json()
    assert [s["flat_label"] for s in again["shares"]] == ["A 101", "A 102", "A 103"] and D(again["shares"][0]["amount"]) == D(330000)
    assert client.put(f"{P}/{p['id']}", headers=h, json=_body(title="x")).status_code == 409
    assert client.post(f"{P}/{p['id']}/exemptions", headers=h, json={"flat_id": str(flats[1].id), "reason": "x"}).status_code == 409
    assert client.post(f"{P}/{p['id']}/approve", headers=h, json=ok).status_code == 409
    rows = client.get(f"{P}/society/{society.id}", headers=h).json()
    assert len(rows) == 1 and rows[0]["status"] == "approved" and D(rows[0]["amount_to_collect"]) == D(990000)


def test_nothing_to_collect_cannot_be_approved(client, db):
    society, h, flats = _society(db, "p2")
    p = client.post(P, headers=h, json=_body(fund_available="5000000")).json()
    assert D(p["breakdown"]["amount_to_collect"]) == 0 and p["breakdown"]["notes"]
    r = client.post(f"{P}/{p['id']}/approve", headers=h, json={"approved_on": str(TODAY), "approval_reference": "SGM 1"})
    assert r.status_code == 422 and "nothing to collect" in r.json()["detail"]


def test_a_plan_can_be_edited_while_a_draft_and_cancelled(client, db):
    society, h, flats = _society(db, "c1")
    p = client.post(P, headers=h, json=_body()).json()
    edited = client.put(f"{P}/{p['id']}", headers=h, json=_body(works_cost="1000000", contingency_pct="0", professional_pct="0")).json()
    assert D(edited["breakdown"]["amount_to_collect"]) == D(1000000)
    assert client.post(f"{P}/{p['id']}/cancel", headers=h, json={"reason": ""}).status_code == 422
    gone = client.post(f"{P}/{p['id']}/cancel", headers=h, json={"reason": "Members voted it down"}).json()
    assert gone["status"] == "cancelled" and gone["cancel_reason"] == "Members voted it down"
    assert client.post(f"{P}/{p['id']}/cancel", headers=h, json={"reason": "again"}).status_code == 409
    assert client.post(f"{P}/{p['id']}/approve", headers=h, json={"approved_on": str(TODAY), "approval_reference": "x"}).status_code == 409


def test_a_plan_can_point_at_a_structural_audit_of_the_same_society(client, db):
    society, h, flats = _society(db, "l1")
    audit = client.post("/api/v1/structural-audits", headers=h, json={
        "scope": "Whole society", "auditor_name": "R. Patil", "audited_on": str(TODAY), "category": "C2B"}).json()
    p = client.post(P, headers=h, json=_body(audit_id=audit["id"]))
    assert p.status_code == 201 and p.json()["audit_scope"] == "Whole society"
    _, other, _ = _society(db, "l1b")
    assert client.post(P, headers=other, json=_body(audit_id=audit["id"])).status_code == 404


def test_access_is_limited_to_the_committee_of_the_society(client, db):
    society, h, flats = _society(db, "x1")
    p = client.post(P, headers=h, json=_body()).json()
    res = make_user(db, "res@levyx1.test", role="Society Member")
    res["user"].society_id = society.id
    db.commit()
    assert client.get(f"{P}/{p['id']}", headers=res["headers"]).status_code == 403
    assert client.post(P, headers=res["headers"], json=_body()).status_code == 403
    assert client.get(f"{P}/society/{society.id}", headers=res["headers"]).status_code == 403
    other, outsider, _ = _society(db, "x1b")
    assert client.get(f"{P}/{p['id']}", headers=outsider).status_code == 404
    assert client.put(f"{P}/{p['id']}", headers=outsider, json=_body()).status_code == 404
    assert client.post(f"{P}/{p['id']}/approve", headers=outsider, json={"approved_on": str(TODAY), "approval_reference": "x"}).status_code == 404
    assert client.post(f"{P}/{p['id']}/cancel", headers=outsider, json={"reason": "x"}).status_code == 404
    assert client.get(f"{P}/society/{society.id}", headers=outsider).status_code in (403, 404)
