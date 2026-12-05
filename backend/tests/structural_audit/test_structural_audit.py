"""Structural audit tracker: planning, recording the report, the repairs it calls for, progress and the summary."""
from datetime import date, timedelta

from tests.conftest import make_society, make_user

P = "/api/v1/structural-audits"
TODAY = date.today()


def _admin(db, tag):
    society = make_society(db, f"Audit Society {tag}")
    who = make_user(db, f"adm@audit{tag}.test", role="Society Admin")
    who["user"].society_id = society.id
    db.commit()
    return society, who["headers"]


def _done(client, h, **over):
    body = {"scope": "Whole society", "auditor_name": "R. Patil, Structural Engineer", "auditor_registration": "STE/123",
            "audited_on": str(TODAY - timedelta(days=30)), "category": "C2B", "cycle_years": 3,
            "summary": "Cracks in terrace slab", **over}
    r = client.post(P, headers=h, json=body)
    assert r.status_code == 201, r.text
    return r.json()


def test_an_audit_can_be_planned_and_then_completed(client, db):
    society, h = _admin(db, "a1")
    planned = client.post(P, headers=h, json={"scope": "Wing A", "scheduled_for": str(TODAY + timedelta(days=60))}).json()
    assert planned["status"] == "scheduled" and planned["due_status"] == "upcoming" and planned["next_due_on"] is None
    done = client.put(f"{P}/{planned['id']}", headers=h, json={
        "scope": "Wing A", "auditor_name": "R. Patil", "audited_on": str(TODAY), "category": "C3", "cycle_years": 5}).json()
    assert done["status"] == "completed" and done["category"] == "C3" and "minor repairs" in done["category_label"]
    assert done["next_due_on"] == str(TODAY.replace(year=TODAY.year + 5)) if not (TODAY.month == 2 and TODAY.day == 29) else True
    assert done["alert"] is None and done["due_status"] == "ok"
    back = client.put(f"{P}/{planned['id']}", headers=h, json={"scope": "Wing A", "scheduled_for": str(TODAY + timedelta(days=5))})
    assert back.status_code == 422                                          # a completed audit stays completed


def test_the_report_is_validated(client, db):
    society, h = _admin(db, "a2")
    base = {"scope": "Whole society", "auditor_name": "R. Patil", "audited_on": str(TODAY), "category": "C3"}
    assert client.post(P, headers=h, json={"scope": "X"}).status_code == 422                       # neither planned nor done
    assert client.post(P, headers=h, json={**base, "category": None}).status_code == 422
    assert client.post(P, headers=h, json={**base, "auditor_name": None}).status_code == 422
    assert client.post(P, headers=h, json={**base, "audited_on": str(TODAY + timedelta(days=1))}).status_code == 422
    assert client.post(P, headers=h, json={**base, "category": "C9"}).status_code == 422
    assert client.post(P, headers=h, json={**base, "cycle_years": 0}).status_code == 422
    assert client.post(P, headers=h, json={**base, "presented_on": str(TODAY - timedelta(days=9))}).status_code == 422
    assert client.post(P, headers=h, json={"scope": "X", "scheduled_for": str(TODAY), "category": "C3"}).status_code == 422
    assert client.post(P, headers=h, json={"scope": "  ", "scheduled_for": str(TODAY)}).status_code == 422


def test_dangerous_categories_raise_an_alert_and_the_due_date_is_tracked(client, db):
    society, h = _admin(db, "a3")
    c1 = _done(client, h, category="C1")
    assert "vacated" in c1["alert"]
    old = _done(client, h, scope="Wing B", category="C3", audited_on=str(TODAY - timedelta(days=4 * 365)), cycle_years=3)
    assert old["due_status"] == "overdue"
    soon = _done(client, h, scope="Wing C", category="C3", audited_on=str(TODAY - timedelta(days=3 * 365 - 30)), cycle_years=3)
    assert soon["due_status"] == "due_soon"
    late = client.post(P, headers=h, json={"scope": "Wing D", "scheduled_for": str(TODAY - timedelta(days=3))}).json()
    assert late["due_status"] == "overdue"


def test_repairs_need_a_report_and_are_tracked_to_done(client, db):
    society, h = _admin(db, "r1")
    planned = client.post(P, headers=h, json={"scope": "Wing A", "scheduled_for": str(TODAY)}).json()
    assert client.post(f"{P}/{planned['id']}/actions", headers=h, json={"description": "Fix slab"}).status_code == 409
    audit = _done(client, h)
    r = client.post(f"{P}/{audit['id']}/actions", headers=h, json={
        "description": "Waterproof and repair the terrace slab", "location": "Terrace", "priority": "high",
        "estimated_cost": "250000", "due_on": str(TODAY + timedelta(days=90))})
    assert r.status_code == 201, r.text
    a = r.json()["actions"][0]
    assert a["status"] == "open" and a["priority_label"] == "High" and a["overdue"] is False
    client.post(f"{P}/{audit['id']}/actions", headers=h, json={"description": "Repaint columns", "estimated_cost": "50000"})
    assert client.post(f"{P}/{audit['id']}/actions", headers=h, json={"description": " "}).status_code == 422
    assert client.post(f"{P}/{audit['id']}/actions", headers=h, json={"description": "x", "priority": "urgent"}).status_code == 422

    prog = client.patch(f"{P}/actions/{a['id']}", headers=h, json={"status": "in_progress"}).json()["progress"]
    assert prog["done"] == 0 and prog["total"] == 2 and prog["percent"] == 0
    out = client.patch(f"{P}/actions/{a['id']}", headers=h, json={"status": "done", "actual_cost": "270000"}).json()
    done = next(x for x in out["actions"] if x["id"] == a["id"])
    assert done["status"] == "done" and done["done_on"] == str(TODAY) and float(done["actual_cost"]) == 270000
    assert out["progress"]["percent"] == 50 and float(out["progress"]["estimated_cost"]) == 300000
    assert float(out["progress"]["actual_cost"]) == 270000
    reopened = client.patch(f"{P}/actions/{a['id']}", headers=h, json={"status": "open"}).json()
    again = next(x for x in reopened["actions"] if x["id"] == a["id"])
    assert again["done_on"] is None and again["actual_cost"] is None
    assert client.patch(f"{P}/actions/{a['id']}", headers=h, json={"actual_cost": "5"}).status_code == 422   # not done yet
    cancelled = client.patch(f"{P}/actions/{a['id']}", headers=h, json={"status": "cancelled"}).json()
    assert cancelled["progress"]["total"] == 1                                                    # cancelled work is not counted


def test_an_overdue_repair_is_flagged(client, db):
    society, h = _admin(db, "r2")
    audit = _done(client, h)
    out = client.post(f"{P}/{audit['id']}/actions", headers=h, json={"description": "Late job", "due_on": str(TODAY - timedelta(days=2))}).json()
    assert out["actions"][0]["overdue"] is True


def test_the_summary_pulls_it_together(client, db):
    society, h = _admin(db, "s1")
    empty = client.get(f"{P}/summary/{society.id}", headers=h).json()
    assert empty["audits"] == 0 and empty["latest_category"] is None and empty["next_due_on"] is None and empty["due_status"] == "ok"
    audit = _done(client, h, category="C2A")
    for body in ({"description": "Shore up beam", "priority": "immediate", "estimated_cost": "100000"},
                 {"description": "Plaster", "estimated_cost": "20000", "due_on": str(TODAY - timedelta(days=1))}):
        out = client.post(f"{P}/{audit['id']}/actions", headers=h, json=body).json()
    client.patch(f"{P}/actions/{out['actions'][1]['id']}", headers=h, json={"status": "done", "actual_cost": "22000"})
    client.post(P, headers=h, json={"scope": "Wing Z", "scheduled_for": str(TODAY + timedelta(days=20))})
    s = client.get(f"{P}/summary/{society.id}", headers=h).json()
    assert s["audits"] == 2 and s["latest_category"] == "C2A" and "vacated" in s["alert"]
    assert s["open_actions"] == 1 and s["immediate_open"] == 1 and s["overdue_actions"] == 0
    assert float(s["remaining_estimate"]) == 100000 and float(s["spent"]) == 22000
    assert s["next_due_on"] == str(TODAY + timedelta(days=20)) and s["due_status"] == "due_soon"
    rows = client.get(f"{P}/society/{society.id}", headers=h).json()
    assert len(rows) == 2 and {r["scope"] for r in rows} == {"Whole society", "Wing Z"}


def test_access_is_limited_to_the_committee_of_the_society(client, db):
    society, h = _admin(db, "x1")
    audit = _done(client, h)
    action = client.post(f"{P}/{audit['id']}/actions", headers=h, json={"description": "Fix"}).json()["actions"][0]
    res = make_user(db, "res@auditx1.test", role="Society Member")
    res["user"].society_id = society.id
    db.commit()
    assert client.get(f"{P}/{audit['id']}", headers=res["headers"]).status_code == 403
    assert client.get(f"{P}/society/{society.id}", headers=res["headers"]).status_code == 403
    assert client.post(P, headers=res["headers"], json={"scope": "X", "scheduled_for": str(TODAY)}).status_code == 403
    other, outsider = _admin(db, "x1b")
    assert client.get(f"{P}/{audit['id']}", headers=outsider).status_code == 404
    assert client.put(f"{P}/{audit['id']}", headers=outsider, json={"scope": "X", "scheduled_for": str(TODAY)}).status_code == 404
    assert client.patch(f"{P}/actions/{action['id']}", headers=outsider, json={"status": "done"}).status_code == 404
    assert client.post(f"{P}/{audit['id']}/actions", headers=outsider, json={"description": "x"}).status_code == 404
    assert client.get(f"{P}/society/{society.id}", headers=outsider).status_code in (403, 404)
    assert client.get(f"{P}/summary/{society.id}", headers=outsider).status_code in (403, 404)
