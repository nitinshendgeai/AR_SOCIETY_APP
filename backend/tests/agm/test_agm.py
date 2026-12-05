"""AGM manager: meeting rules, the notice generator and its notice-period check, the dispatch tracker, proxies, and quorum."""
from datetime import date, timedelta

from tests.conftest import make_flat, make_society, make_user, make_wing

A = "/api/v1/agm"
G = "/api/v1/governance"
TODAY = date.today()


def _member(db, email, role, society):
    who = make_user(db, email, role=role)
    who["user"].society_id = society.id
    db.commit()
    return who["headers"]


def _rig(db, tag, flats=8):
    society = make_society(db, f"Agm Society {tag}")
    wing = make_wing(db, society.id, f"Wing {tag}")
    admin = _member(db, f"adm@agm{tag}.test", "Society Admin", society)
    return society, [make_flat(db, wing.id, str(100 + i)) for i in range(flats)], admin


def _rules(client, h, **over):
    body = {"notice_days_general": 14, "notice_days_committee": 3, "quorum_percent": "25", "quorum_minimum": 2,
            "adjourned_waives_quorum": True, "max_proxies_per_holder": 1, **over}
    r = client.put(f"{A}/rules", headers=h, json=body)
    assert r.status_code == 200, r.text
    return r.json()


def _meeting(client, h, society, kind="agm", days_ahead=20, **over):
    body = {"title": "Annual General Meeting 2026", "meeting_type": kind, "meeting_date": str(TODAY + timedelta(days=days_ahead)),
            "start_time": "18:30:00", "venue": "Clubhouse", "agenda": "Repair of the terrace\nSecurity contract", "announce": False, **over}
    r = client.post(f"{G}/meetings/society/{society.id}", headers=h, json=body)
    assert r.status_code == 201, r.text
    return r.json()


# ── Rules ────────────────────────────────────────────────────────────────────

def test_rules_default_until_the_society_sets_its_own(client, db):
    society, _, h = _rig(db, "r1")
    d = client.get(f"{A}/rules/{society.id}", headers=h).json()
    assert d["is_default"] is True and d["notice_days_general"] == 14
    saved = _rules(client, h, notice_days_general=21)
    assert saved["is_default"] is False and saved["notice_days_general"] == 21
    assert client.get(f"{A}/rules/{society.id}", headers=h).json()["notice_days_general"] == 21


def test_rules_are_validated_and_kept_inside_the_society(client, db):
    society, _, h = _rig(db, "r2")
    bad = {"notice_days_general": 0, "notice_days_committee": 3, "quorum_percent": "25", "quorum_minimum": 1,
           "max_proxies_per_holder": 1}
    assert client.put(f"{A}/rules", headers=h, json=bad).status_code == 422
    assert client.put(f"{A}/rules", headers=h, json={**bad, "notice_days_general": 14, "quorum_percent": "0"}).status_code == 422
    other, _, _ = _rig(db, "r2b")
    assert client.get(f"{A}/rules/{other.id}", headers=h).status_code in (403, 404)


# ── Notice generator ─────────────────────────────────────────────────────────

def test_an_agm_notice_has_the_standard_items_the_agenda_and_the_adjournment_clause(client, db):
    society, _, h = _rig(db, "n1")
    _rules(client, h)
    m = _meeting(client, h, society)
    r = client.post(f"{A}/meetings/{m['id']}/notice/draft", headers=h, json={"signed_by": "Meena Rao", "designation": "Hon. Secretary"})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["compliant"] is True and d["required_days"] == 14 and d["days_given"] == 20
    assert "NOTICE OF ANNUAL GENERAL MEETING" in d["body"] and "Clubhouse" in d["body"] and "6:30 PM" in d["body"]
    assert d["agenda"][-1].startswith("To transact any other business")      # AOB stays last
    assert "Repair of the terrace" in d["agenda"] and "Security contract" in d["agenda"]
    assert d["agenda"][0].startswith("To read and confirm the minutes")
    assert "adjourned" in d["body"] and "Meena Rao" in d["body"] and "Hon. Secretary" in d["body"]
    assert d["warnings"] == []


def test_a_short_notice_is_flagged_with_the_latest_date_to_issue(client, db):
    society, _, h = _rig(db, "n2")
    _rules(client, h)
    m = _meeting(client, h, society, days_ahead=10)
    d = client.post(f"{A}/meetings/{m['id']}/notice/draft", headers=h, json={}).json()
    assert d["compliant"] is False and d["days_given"] == 10
    assert d["latest_notice_date"] == str(TODAY + timedelta(days=10) - timedelta(days=14))
    assert any("14 are required" in w for w in d["warnings"])


def test_default_rules_and_missing_details_are_warned_about(client, db):
    society, _, h = _rig(db, "n3")
    m = _meeting(client, h, society, venue=None, start_time=None, agenda=None)
    d = client.post(f"{A}/meetings/{m['id']}/notice/draft", headers=h, json={"standard_items": False}).json()
    w = " ".join(d["warnings"])
    assert "defaults" in w and "venue" in w and "start time" in w and "agenda is empty" in w


def test_a_committee_notice_has_no_standard_items_and_the_shorter_period(client, db):
    society, _, h = _rig(db, "n4")
    _rules(client, h)
    m = _meeting(client, h, society, "committee", days_ahead=4, title="Committee meeting")
    d = client.post(f"{A}/meetings/{m['id']}/notice/draft", headers=h, json={}).json()
    assert d["required_days"] == 3 and d["compliant"] is True
    assert d["agenda"] == ["Repair of the terrace", "Security contract"]
    assert "adjourned" not in d["body"] and "proxy" not in d["body"]


def test_issuing_keeps_the_text_and_numbers_the_revisions(client, db):
    society, _, h = _rig(db, "n5")
    _rules(client, h)
    m = _meeting(client, h, society)
    first = client.post(f"{A}/meetings/{m['id']}/notice", headers=h, json={"signed_by": "Meena Rao"})
    assert first.status_code == 201, first.text
    assert first.json()["revision"] == 1 and "Meena Rao" in first.json()["body"]
    again = client.post(f"{A}/meetings/{m['id']}/notice", headers=h, json={"extra_items": ["Ratify the water tank repair"]})
    assert again.json()["revision"] == 2 and "Ratify the water tank repair" in again.json()["body"]
    assert [n["revision"] for n in client.get(f"{A}/meetings/{m['id']}/notices", headers=h).json()] == [1, 2]


def test_a_held_meeting_gets_no_notice_and_a_notice_cannot_post_date_the_meeting(client, db):
    society, _, h = _rig(db, "n6")
    m = _meeting(client, h, society)
    late = client.post(f"{A}/meetings/{m['id']}/notice", headers=h, json={"notice_date": str(TODAY + timedelta(days=40))})
    assert late.status_code == 422
    client.patch(f"{G}/meetings/{m['id']}", headers=h, json={"status": "held"})
    assert client.post(f"{A}/meetings/{m['id']}/notice", headers=h, json={}).status_code == 409


# ── Dispatch tracker ─────────────────────────────────────────────────────────

def _notice(client, h, society, **kw):
    m = _meeting(client, h, society, **kw)
    n = client.post(f"{A}/meetings/{m['id']}/notice", headers=h, json={}).json()
    return m, n


def test_dispatch_serves_the_flats_asked_then_the_rest(client, db):
    society, flats, h = _rig(db, "d1")
    _rules(client, h)
    m, n = _notice(client, h, society)
    assert n["members"] == 8 and n["served"] == 0
    part = client.post(f"{A}/notices/{n['id']}/dispatch", headers=h, json={
        "mode": "hand", "dispatched_on": str(TODAY), "flat_ids": [str(flats[0].id), str(flats[1].id)]}).json()
    assert part["served"] == 2 and part["late"] == 0
    rest = client.post(f"{A}/notices/{n['id']}/dispatch", headers=h, json={"mode": "email", "dispatched_on": str(TODAY)}).json()
    assert rest["served"] == 8
    modes = {r["flat_label"].split()[-1]: r["mode"] for r in rest["rows"]}
    assert modes["100"] == "hand" and modes["107"] == "email"          # the first two were not overwritten by "the rest"


def test_a_notice_served_too_late_is_counted_late(client, db):
    society, flats, h = _rig(db, "d2")
    _rules(client, h)
    m, n = _notice(client, h, society, days_ahead=15)
    out = client.post(f"{A}/notices/{n['id']}/dispatch", headers=h, json={
        "mode": "post", "dispatched_on": str(TODAY), "flat_ids": [str(flats[0].id)]}).json()
    assert out["late"] == 0                                                     # 15 days >= 14
    client.patch(f"{G}/meetings/{m['id']}", headers=h, json={"meeting_date": str(TODAY + timedelta(days=10))})
    assert client.get(f"{A}/notices/{n['id']}", headers=h).json()["late"] == 1   # the meeting moved closer


def test_dispatch_and_acknowledgement_are_validated(client, db):
    society, flats, h = _rig(db, "d3")
    m, n = _notice(client, h, society)
    bad_day = client.post(f"{A}/notices/{n['id']}/dispatch", headers=h, json={
        "mode": "hand", "dispatched_on": str(TODAY - timedelta(days=1))})
    assert bad_day.status_code == 422
    assert client.post(f"{A}/notices/{n['id']}/dispatch", headers=h, json={
        "mode": "carrier pigeon", "dispatched_on": str(TODAY)}).status_code == 422
    _, (foreign, *_), _ = _rig(db, "d3b")
    assert client.post(f"{A}/notices/{n['id']}/dispatch", headers=h, json={
        "mode": "hand", "dispatched_on": str(TODAY), "flat_ids": [str(foreign.id)]}).status_code == 404
    flat = str(flats[0].id)
    assert client.post(f"{A}/notices/{n['id']}/flats/{flat}/acknowledge", headers=h, json={"acknowledged_on": str(TODAY)}).status_code == 404
    client.post(f"{A}/notices/{n['id']}/dispatch", headers=h, json={"mode": "hand", "dispatched_on": str(TODAY), "flat_ids": [flat]})
    ok = client.post(f"{A}/notices/{n['id']}/flats/{flat}/acknowledge", headers=h, json={"acknowledged_on": str(TODAY)})
    assert ok.status_code == 200 and ok.json()["acknowledged"] == 1


# ── Proxies ──────────────────────────────────────────────────────────────────

def _proxy(client, h, m, flat, holder_flat=None, **over):
    body = {"flat_id": str(flat.id), "given_by": "Asha Mehta", "holder_name": "Ravi Kulkarni",
            "received_on": str(TODAY), **({"holder_flat_id": str(holder_flat.id)} if holder_flat else {}), **over}
    return client.post(f"{A}/meetings/{m['id']}/proxies", headers=h, json=body)


def test_a_proxy_is_recorded_once_per_flat_and_can_be_revoked_and_replaced(client, db):
    society, flats, h = _rig(db, "p1")
    m = _meeting(client, h, society)
    r = _proxy(client, h, m, flats[0], flats[1])
    assert r.status_code == 201, r.text
    assert r.json()["holder_flat_label"].endswith("101")
    assert _proxy(client, h, m, flats[0], flats[2]).status_code == 409           # one live proxy per flat
    assert client.post(f"{A}/proxies/{r.json()['id']}/revoke", headers=h).json()["revoked"] is True
    assert _proxy(client, h, m, flats[0], flats[2]).status_code == 201
    assert len(client.get(f"{A}/meetings/{m['id']}/proxies", headers=h).json()) == 2


def test_proxy_limits_per_holder_and_own_flat_and_late_receipt(client, db):
    society, flats, h = _rig(db, "p2")
    _rules(client, h, max_proxies_per_holder=1)
    m = _meeting(client, h, society)
    assert _proxy(client, h, m, flats[0], flats[5]).status_code == 201
    assert _proxy(client, h, m, flats[1], flats[5]).status_code == 409           # holder already has one
    assert _proxy(client, h, m, flats[2], flats[2]).status_code == 422           # their own flat
    assert _proxy(client, h, m, flats[3], received_on=str(TODAY + timedelta(days=60))).status_code == 422
    _rules(client, h, max_proxies_per_holder=2)
    assert _proxy(client, h, m, flats[1], flats[5]).status_code == 201


def test_proxies_are_for_general_meetings_only(client, db):
    society, flats, h = _rig(db, "p3")
    c = _meeting(client, h, society, "committee")
    assert _proxy(client, h, c, flats[0]).status_code == 422


# ── Attendance and quorum ────────────────────────────────────────────────────

def _attend(client, h, m, entries):
    return client.put(f"{A}/meetings/{m['id']}/attendance", headers=h, json={"entries": entries})


def test_quorum_is_percent_of_flats_with_a_floor_and_counts_proxies(client, db):
    society, flats, h = _rig(db, "q1")                      # 8 flats
    _rules(client, h, quorum_percent="30", quorum_minimum=2)   # 30% of 8 = 2.4 -> 3
    m = _meeting(client, h, society)
    q = client.get(f"{A}/meetings/{m['id']}/quorum", headers=h).json()
    assert q["members"] == 8 and q["required"] == 3 and q["present"] == 0 and q["met"] is False and q["shortfall"] == 3
    assert "adjourned" in q["adjourned_note"]
    _proxy(client, h, m, flats[2])
    out = _attend(client, h, m, [{"flat_id": str(flats[0].id), "mode": "self"}, {"flat_id": str(flats[1].id), "mode": "self"},
                                 {"flat_id": str(flats[2].id), "mode": "proxy"}])
    assert out.status_code == 200, out.text
    q = out.json()
    assert q["present_self"] == 2 and q["present_proxy"] == 1 and q["present"] == 3 and q["met"] is True
    assert q["shortfall"] == 0 and q["adjourned_note"] is None and q["proxies_used"] == 1
    assert len(q["present_flats"]) == 3
    assert {(e["flat_id"], e["mode"]) for e in q["entries"]} == {
        (str(flats[0].id), "self"), (str(flats[1].id), "self"), (str(flats[2].id), "proxy")}


def test_the_minimum_floor_applies_and_the_quorum_never_exceeds_the_members(client, db):
    society, flats, h = _rig(db, "q2", flats=3)
    _rules(client, h, quorum_percent="10", quorum_minimum=5)
    m = _meeting(client, h, society)
    assert client.get(f"{A}/meetings/{m['id']}/quorum", headers=h).json()["required"] == 3     # capped at 3 members


def test_attendance_is_replaced_not_added_and_checked(client, db):
    society, flats, h = _rig(db, "q3")
    _rules(client, h)
    m = _meeting(client, h, society)
    _attend(client, h, m, [{"flat_id": str(flats[0].id), "mode": "self"}, {"flat_id": str(flats[1].id), "mode": "self"}])
    assert _attend(client, h, m, [{"flat_id": str(flats[3].id), "mode": "self"}]).json()["present"] == 1
    assert _attend(client, h, m, [{"flat_id": str(flats[0].id), "mode": "proxy"}]).status_code == 422   # no proxy on record
    dup = _attend(client, h, m, [{"flat_id": str(flats[0].id), "mode": "self"}, {"flat_id": str(flats[0].id), "mode": "self"}])
    assert dup.status_code == 422
    _, (foreign, *_), _ = _rig(db, "q3b")
    assert _attend(client, h, m, [{"flat_id": str(foreign.id), "mode": "self"}]).status_code == 404


def test_a_proxy_counted_in_attendance_cannot_be_revoked(client, db):
    society, flats, h = _rig(db, "q4")
    _rules(client, h)
    m = _meeting(client, h, society)
    p = _proxy(client, h, m, flats[0]).json()
    _attend(client, h, m, [{"flat_id": str(flats[0].id), "mode": "proxy"}])
    assert client.post(f"{A}/proxies/{p['id']}/revoke", headers=h).status_code == 409
    _attend(client, h, m, [])
    assert client.post(f"{A}/proxies/{p['id']}/revoke", headers=h).status_code == 200


def test_quorum_is_for_general_meetings_and_the_rule_note_follows_the_society(client, db):
    society, flats, h = _rig(db, "q5")
    _rules(client, h, adjourned_waives_quorum=False)
    c = _meeting(client, h, society, "committee")
    assert client.get(f"{A}/meetings/{c['id']}/quorum", headers=h).status_code == 422
    g = _meeting(client, h, society, "sgm", title="Special General Meeting")
    assert "do not let the adjourned meeting" in client.get(f"{A}/meetings/{g['id']}/quorum", headers=h).json()["adjourned_note"]


# ── Access ───────────────────────────────────────────────────────────────────

def test_members_and_other_societies_are_kept_out(client, db):
    society, flats, h = _rig(db, "x1")
    m = _meeting(client, h, society)
    resident = _member(db, "res@agmx1.test", "Society Member", society)
    assert client.get(f"{A}/rules/{society.id}", headers=resident).status_code == 403
    assert client.post(f"{A}/meetings/{m['id']}/notice/draft", headers=resident, json={}).status_code == 403
    _, _, outsider = _rig(db, "x1b")
    assert client.post(f"{A}/meetings/{m['id']}/notice/draft", headers=outsider, json={}).status_code in (403, 404)
    assert client.get(f"{A}/meetings/{m['id']}/quorum", headers=outsider).status_code in (403, 404)


# ── Notice PDF ───────────────────────────────────────────────────────────────

def _pdf_text(content: bytes) -> str:
    from io import BytesIO
    from pdfminer.high_level import extract_text
    return " ".join(extract_text(BytesIO(content)).split())


def test_the_notice_pdf_prints_the_notice_as_issued(client, db):
    society, _, h = _rig(db, "f1")
    _rules(client, h)
    m = _meeting(client, h, society)
    n = client.post(f"{A}/meetings/{m['id']}/notice", headers=h, json={"signed_by": "Meena Rao", "designation": "Hon. Secretary"}).json()
    r = client.get(f"{A}/notices/{n['id']}/pdf", headers=h)
    assert r.status_code == 200 and r.headers["content-type"] == "application/pdf" and r.content.startswith(b"%PDF")
    assert "notice-" in r.headers["content-disposition"]
    text = _pdf_text(r.content)
    assert "NOTICE OF ANNUAL GENERAL MEETING" in text and "Clubhouse" in text and "Repair of the terrace" in text
    assert "Meena Rao" in text and "Hon. Secretary" in text
    assert "1. To read and confirm the minutes" in text.replace(" ", " ")


def test_a_reprint_matches_the_issued_text_even_after_the_meeting_changes(client, db):
    society, _, h = _rig(db, "f2")
    _rules(client, h)
    m = _meeting(client, h, society)
    n = client.post(f"{A}/meetings/{m['id']}/notice", headers=h, json={}).json()
    client.patch(f"{G}/meetings/{m['id']}", headers=h, json={"venue": "Community Hall"})
    text = _pdf_text(client.get(f"{A}/notices/{n['id']}/pdf", headers=h).content)
    assert "Clubhouse" in text and "Community Hall" not in text


def test_a_revision_is_named_so_and_the_pdf_is_kept_inside_the_society(client, db):
    society, _, h = _rig(db, "f3")
    m = _meeting(client, h, society)
    client.post(f"{A}/meetings/{m['id']}/notice", headers=h, json={})
    n2 = client.post(f"{A}/meetings/{m['id']}/notice", headers=h, json={}).json()
    assert "-rev2" in client.get(f"{A}/notices/{n2['id']}/pdf", headers=h).headers["content-disposition"]
    resident = _member(db, "res@agmf3.test", "Society Member", society)
    assert client.get(f"{A}/notices/{n2['id']}/pdf", headers=resident).status_code == 403
    _, _, outsider = _rig(db, "f3b")
    assert client.get(f"{A}/notices/{n2['id']}/pdf", headers=outsider).status_code in (403, 404)
    assert client.get(f"{A}/notices/00000000-0000-0000-0000-000000000000/pdf", headers=h).status_code == 404
