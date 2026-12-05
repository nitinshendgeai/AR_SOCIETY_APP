"""Share register: certificates (issue, cancel, transfer), the share ledger, and nominees."""
from datetime import date, timedelta

from tests.conftest import make_flat, make_society, make_user, make_wing

S = "/api/v1/shares"
TODAY = date.today().isoformat()
LONG_AGO = "2015-04-01"


def _member(db, email, role, society):
    who = make_user(db, email, role=role)
    who["user"].society_id = society.id
    db.commit()
    return who["headers"]


def _rig(db, tag, flats=("101", "102")):
    society = make_society(db, f"Shares Society {tag}")
    wing = make_wing(db, society.id, f"Wing {tag}")
    admin = _member(db, f"adm@shares{tag}.test", "Society Admin", society)
    return society, [make_flat(db, wing.id, n) for n in flats], admin


def _cert(client, h, flat, number="1", **over):
    body = {"flat_id": str(flat.id), "holder_name": "Asha Mehta", "certificate_number": number, "share_count": 5,
            "face_value": "50.00", "issue_date": LONG_AGO, **over}
    return client.post(f"{S}/certificates", headers=h, json=body)


def _nominee(client, h, flat, name="Ravi Mehta", percent="50", **over):
    body = {"flat_id": str(flat.id), "member_name": "Asha Mehta", "nominee_name": name, "share_percent": percent,
            "relationship_to_member": "Son", "nomination_date": LONG_AGO, **over}
    return client.post(f"{S}/nominees", headers=h, json=body)


# ── Certificates ─────────────────────────────────────────────────────────────

def test_a_certificate_is_issued_with_its_amount_and_flat(client, db):
    society, (f1, _), h = _rig(db, "c1")
    r = _cert(client, h, f1, "  1 ", distinctive_from=1, distinctive_to=5)
    assert r.status_code == 201, r.text
    c = r.json()
    assert c["certificate_number"] == "1" and c["amount"] == "250.00" and c["status"] == "issued"
    assert c["flat_label"].endswith("101") and c["society_id"] == str(society.id)
    assert client.get(f"{S}/certificates/{c['id']}", headers=h).json()["holder_name"] == "Asha Mehta"


def test_distinctive_numbers_must_match_the_share_count(client, db):
    _, (f1, _), h = _rig(db, "c2")
    assert _cert(client, h, f1, "1", distinctive_from=1, distinctive_to=6).status_code == 422
    assert _cert(client, h, f1, "1", distinctive_from=5, distinctive_to=1).status_code == 422
    assert _cert(client, h, f1, "1", distinctive_from=1).status_code == 422            # one end only


def test_a_certificate_number_and_share_numbers_are_used_once(client, db):
    _, (f1, f2), h = _rig(db, "c3")
    assert _cert(client, h, f1, "1", distinctive_from=1, distinctive_to=5).status_code == 201
    assert _cert(client, h, f2, "1").status_code == 409                                   # same number
    assert _cert(client, h, f2, "2", distinctive_from=3, distinctive_to=7).status_code == 409   # overlapping shares
    assert _cert(client, h, f2, "2", distinctive_from=6, distinctive_to=10).status_code == 201


def test_bad_values_are_refused(client, db):
    _, (f1, _), h = _rig(db, "c4")
    assert _cert(client, h, f1, "1", share_count=0).status_code == 422
    assert _cert(client, h, f1, "1", face_value="0").status_code == 422
    assert _cert(client, h, f1, "1", holder_name="   ").status_code == 422
    assert _cert(client, h, f1, "1", issue_date=str((date.today() + timedelta(days=5)))).status_code == 422


def test_a_cancelled_certificate_frees_its_number_and_stays_in_the_register(client, db):
    society, (f1, _), h = _rig(db, "c5")
    c = _cert(client, h, f1, "1").json()
    r = client.post(f"{S}/certificates/{c['id']}/cancel", headers=h, json={"ended_on": TODAY, "reason": "Lost"})
    assert r.status_code == 200 and r.json()["status"] == "cancelled" and r.json()["ended_reason"] == "Lost"
    assert client.post(f"{S}/certificates/{c['id']}/cancel", headers=h,
                       json={"ended_on": TODAY, "reason": "Again"}).status_code == 409
    assert _cert(client, h, f1, "1").status_code == 201                                   # number free again
    allc = client.get(f"{S}/certificates/society/{society.id}", headers=h).json()
    assert len(allc) == 2
    assert [x["status"] for x in client.get(f"{S}/certificates/society/{society.id}", headers=h,
                                            params={"status": "cancelled"}).json()] == ["cancelled"]


def test_a_certificate_cannot_end_before_it_was_issued(client, db):
    _, (f1, _), h = _rig(db, "c6")
    c = _cert(client, h, f1, "1", issue_date="2020-01-01").json()
    r = client.post(f"{S}/certificates/{c['id']}/cancel", headers=h, json={"ended_on": "2019-01-01", "reason": "x"})
    assert r.status_code == 422


def test_a_transfer_closes_the_old_certificate_and_issues_the_new_one(client, db):
    society, (f1, _), h = _rig(db, "c7")
    old = _cert(client, h, f1, "1", distinctive_from=1, distinctive_to=5).json()
    r = client.post(f"{S}/certificates/{old['id']}/transfer", headers=h, json={
        "holder_name": "Kiran Shah", "certificate_number": "9", "share_count": 5, "face_value": "50.00",
        "distinctive_from": 1, "distinctive_to": 5, "issue_date": TODAY})
    assert r.status_code == 201, r.text
    new = r.json()
    assert new["holder_name"] == "Kiran Shah" and new["flat_id"] == str(f1.id) and new["status"] == "issued"
    closed = client.get(f"{S}/certificates/{old['id']}", headers=h).json()
    assert closed["status"] == "transferred" and closed["replaced_by_id"] == new["id"]
    ledger = client.get(f"{S}/ledger/society/{society.id}", headers=h).json()
    assert [l["holder_name"] for l in ledger["lines"]] == ["Kiran Shah"]
    # A certificate that already ended cannot be transferred again.
    assert client.post(f"{S}/certificates/{old['id']}/transfer", headers=h, json={
        "holder_name": "X", "certificate_number": "10", "share_count": 5, "face_value": "50", "issue_date": TODAY}
    ).status_code == 409


def test_the_ledger_totals_shares_and_capital_and_names_flats_without_shares(client, db):
    society, (f1, f2), h = _rig(db, "l1", flats=("101", "102"))
    _cert(client, h, f1, "1", share_count=5)
    cancelled = _cert(client, h, f2, "2", share_count=10).json()
    client.post(f"{S}/certificates/{cancelled['id']}/cancel", headers=h, json={"ended_on": TODAY, "reason": "Ceased"})
    ledger = client.get(f"{S}/ledger/society/{society.id}", headers=h).json()
    assert ledger["total_shares"] == 5 and ledger["total_capital"] == "250.00" and ledger["flats_with_shares"] == 1
    assert len(ledger["flats_without_shares"]) == 1 and ledger["flats_without_shares"][0].endswith("102")


def test_another_societys_flat_or_certificate_is_not_found(client, db):
    _, (f1, _), h = _rig(db, "x1")
    _, (g1, _), other = _rig(db, "x2")
    assert _cert(client, h, g1, "1").status_code == 404                                   # a flat of another society
    c = _cert(client, h, f1, "1").json()
    assert client.get(f"{S}/certificates/{c['id']}", headers=other).status_code == 404
    soc2 = g1.wing.society_id
    assert client.get(f"{S}/ledger/society/{soc2}", headers=h).status_code == 403


def test_a_resident_cannot_use_the_register(client, db):
    society, (f1, _), _ = _rig(db, "x3")
    resident = make_user(db, "res@sharesx3.test", role="Resident")
    resident["user"].society_id = society.id
    db.commit()
    assert _cert(client, resident["headers"], f1, "1").status_code == 403
    assert client.get(f"{S}/ledger/society/{society.id}", headers=resident["headers"]).status_code == 403


# ── Nominees ─────────────────────────────────────────────────────────────────

def test_nominations_for_a_flat_cannot_add_up_to_more_than_100_percent(client, db):
    _, (f1, _), h = _rig(db, "n1")
    assert _nominee(client, h, f1, "Ravi", "60").status_code == 201
    assert _nominee(client, h, f1, "Sita", "50").status_code == 409
    assert _nominee(client, h, f1, "Sita", "40").status_code == 201


def test_the_nominee_register_shows_totals_and_flats_without_a_nominee(client, db):
    society, (f1, f2), h = _rig(db, "n2")
    _nominee(client, h, f1, "Ravi", "60")
    reg = client.get(f"{S}/nominees/society/{society.id}", headers=h).json()
    row = reg["rows"][0]
    assert row["total_percent"] == "60.00" and row["complete"] is False and len(row["nominees"]) == 1
    assert len(reg["flats_without_nominee"]) == 1 and reg["flats_without_nominee"][0].endswith("102")
    _nominee(client, h, f1, "Sita", "40")
    row = client.get(f"{S}/nominees/society/{society.id}", headers=h).json()["rows"][0]
    assert row["complete"] is True


def test_a_minor_nominee_needs_a_guardian(client, db):
    _, (f1, _), h = _rig(db, "n3")
    minor = str(date.today().replace(year=date.today().year - 10))
    assert _nominee(client, h, f1, "Tina", "100", date_of_birth=minor).status_code == 422
    r = _nominee(client, h, f1, "Tina", "100", date_of_birth=minor, guardian_name="Asha Mehta")
    assert r.status_code == 201 and r.json()["is_minor"] is True


def test_editing_and_removing_a_nominee(client, db):
    society, (f1, _), h = _rig(db, "n4")
    a = _nominee(client, h, f1, "Ravi", "60").json()
    b = _nominee(client, h, f1, "Sita", "40").json()
    assert client.patch(f"{S}/nominees/{a['id']}", headers=h, json={"share_percent": "70"}).status_code == 409
    r = client.patch(f"{S}/nominees/{a['id']}", headers=h, json={"share_percent": "50", "phone": "98765 43210"})
    assert r.status_code == 200 and r.json()["share_percent"] == "50.00" and r.json()["phone"] == "9876543210"
    assert client.delete(f"{S}/nominees/{b['id']}", headers=h).status_code == 204
    row = client.get(f"{S}/nominees/society/{society.id}", headers=h).json()["rows"][0]
    assert [n["nominee_name"] for n in row["nominees"]] == ["Ravi"]
    assert client.delete(f"{S}/nominees/{b['id']}", headers=h).status_code == 404


def test_bad_nominee_values_are_refused(client, db):
    _, (f1, _), h = _rig(db, "n5")
    assert _nominee(client, h, f1, "Ravi", "0").status_code == 422
    assert _nominee(client, h, f1, "Ravi", "101").status_code == 422
    assert _nominee(client, h, f1, "  ", "50").status_code == 422
    assert _nominee(client, h, f1, "Ravi", "50", phone="12").status_code == 422
    assert _nominee(client, h, f1, "Ravi", "50", nomination_date=str(date.today() + timedelta(days=3))).status_code == 422
