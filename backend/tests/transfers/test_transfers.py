"""Transfer / NOC workflow: fee calculator, one open application per flat, checklist, approval gates, NOC, completion."""
from datetime import date
from decimal import Decimal

from tests.conftest import make_flat, make_society, make_user, make_wing

T = "/api/v1/transfers"
TODAY = date.today().isoformat()
LONG_AGO = "2015-04-01"


def _member(db, email, role, society):
    who = make_user(db, email, role=role)
    who["user"].society_id = society.id
    db.commit()
    return who["headers"]


def _rig(db, tag, flats=("101", "102")):
    society = make_society(db, f"Transfer Society {tag}")
    wing = make_wing(db, society.id, f"Wing {tag}")
    admin = _member(db, f"adm@transfers{tag}.test", "Society Admin", society)
    return society, [make_flat(db, wing.id, n) for n in flats], admin


def _settings(client, h, **over):
    body = {"transfer_fee": "5000", "entrance_fee": "100", "share_fee": "50", "premium_percent": "2",
            "premium_cap": "20000", "premium_minimum": "1000", **over}
    r = client.put(f"{T}/settings", headers=h, json=body)
    assert r.status_code == 200, r.text
    return r.json()


def _apply(client, h, flat, kind="sale", **over):
    body = {"flat_id": str(flat.id), "transfer_type": kind, "transferor_name": "Asha Mehta",
            "transferee_name": "Rohan Shah", "consideration": "5000000" if kind == "sale" else None,
            "applied_on": LONG_AGO, **over}
    return client.post(T, headers=h, json=body)


def _ready(client, h, app):
    """Receive every document and the fees."""
    for item in app["checklist"]:
        r = client.post(f"{T}/{app['id']}/checklist/{item['id']}", headers=h, json={"done": True})
        assert r.status_code == 200, r.text
    r = client.post(f"{T}/{app['id']}/fees-paid", headers=h, json={"paid_on": TODAY, "reference": "RCPT-1"})
    assert r.status_code == 200, r.text
    return r.json()


def _approve(client, h, app_id, **over):
    return client.post(f"{T}/{app_id}/approve", headers=h,
                       json={"approved_on": TODAY, "approval_reference": "Committee meeting 5", **over})


# ── Calculator and settings ──────────────────────────────────────────────────

def test_the_calculator_applies_percentage_cap_and_minimum(client, db):
    society, _, h = _rig(db, "k1")
    _settings(client, h)
    calc = lambda price, kind="sale": client.post(f"{T}/calculate", headers=h, json={
        "transfer_type": kind, "consideration": price}).json()
    mid = calc("1000000")                        # 2% = 20,000 = the cap exactly
    assert Decimal(mid["premium"]) == Decimal("20000.00") and Decimal(mid["total"]) == Decimal("25150.00")
    big = calc("9000000")                        # 2% = 180,000 -> capped
    assert Decimal(big["premium"]) == Decimal("20000.00") and any("cap" in n for n in big["notes"])
    small = calc("10000")                        # 2% = 200 -> minimum
    assert Decimal(small["premium"]) == Decimal("1000.00") and any("minimum" in n.lower() for n in small["notes"])
    gift = calc(None, "gift")                    # no premium on a gift, other fees still apply
    assert Decimal(gift["premium"]) == 0 and Decimal(gift["total"]) == Decimal("5150.00")


def test_settings_are_validated_and_stay_within_the_society(client, db):
    _, _, h = _rig(db, "k2")
    bad = client.put(f"{T}/settings", headers=h, json={"premium_cap": "100", "premium_minimum": "500"})
    assert bad.status_code == 422
    assert client.put(f"{T}/settings", headers=h, json={"premium_percent": "150"}).status_code == 422
    _settings(client, h)
    other, _, h2 = _rig(db, "k2b")
    assert client.get(f"{T}/settings/{other.id}", headers=h).status_code in (403, 404)
    assert client.get(f"{T}/settings/{other.id}", headers=h2).json()["transfer_fee"] is None


# ── Applications ─────────────────────────────────────────────────────────────

def test_an_application_snapshots_fees_and_gets_a_checklist(client, db):
    _, (f1, _), h = _rig(db, "a1")
    _settings(client, h)
    r = _apply(client, h, f1)
    assert r.status_code == 201, r.text
    a = r.json()
    assert a["status"] == "applied" and a["application_number"].startswith("TRF/") and a["application_number"].endswith("/0001")
    assert Decimal(a["fees"]["premium"]) == Decimal("20000.00") and Decimal(a["fees"]["total"]) == Decimal("25150.00")
    assert {i["code"] for i in a["checklist"]} >= {"sale_agreement", "stamp_duty_receipt", "original_share_certificate"}
    assert a["events"][0]["event"] == "applied"
    assert any("document" in b for b in a["blockers"]) and any("fees" in b for b in a["blockers"])
    # Changing the rates later does not change a filed application.
    _settings(client, h, transfer_fee="9999")
    assert Decimal(client.get(f"{T}/{a['id']}", headers=h).json()["fees"]["transfer_fee"]) == Decimal("5000.00")


def test_a_sale_needs_a_price_and_inheritance_a_different_checklist(client, db):
    _, (f1, f2), h = _rig(db, "a2")
    assert _apply(client, h, f1, consideration=None).status_code == 422
    inh = _apply(client, h, f2, "inheritance", heir_relationship="Son").json()
    assert "death_certificate" in {i["code"] for i in inh["checklist"]}
    assert "sale_agreement" not in {i["code"] for i in inh["checklist"]}


def test_only_one_open_transfer_per_flat_and_numbers_run_on(client, db):
    _, (f1, f2), h = _rig(db, "a3")
    first = _apply(client, h, f1).json()
    assert _apply(client, h, f1).status_code == 409
    second = _apply(client, h, f2).json()
    assert second["application_number"].endswith("/0002")
    client.post(f"{T}/{first['id']}/withdraw", headers=h, json={"reason": "Buyer backed out"})
    assert _apply(client, h, f1).status_code == 201          # the flat is free again


def test_a_flat_of_another_society_is_not_found(client, db):
    _, _, h = _rig(db, "a4")
    _, (foreign, _), _ = _rig(db, "a4b")
    assert _apply(client, h, foreign).status_code == 404


def test_the_application_can_be_corrected_until_it_is_decided(client, db):
    _, (f1, _), h = _rig(db, "a5")
    _settings(client, h)
    a = _apply(client, h, f1).json()
    r = client.patch(f"{T}/{a['id']}", headers=h, json={"transferee_name": "  Rohan  K Shah ", "consideration": "500000"})
    assert r.status_code == 200, r.text
    assert r.json()["transferee_name"] == "Rohan K Shah"
    assert Decimal(r.json()["fees"]["premium"]) == Decimal("10000.00")            # follows the new price
    assert client.patch(f"{T}/{a['id']}", headers=h, json={"consideration": None}).status_code == 422
    client.post(f"{T}/{a['id']}/reject", headers=h, json={"reason": "Incomplete"})
    assert client.patch(f"{T}/{a['id']}", headers=h, json={"remarks": "x"}).status_code == 409


# ── Approval gates ───────────────────────────────────────────────────────────

def test_approval_waits_for_documents_and_fees(client, db):
    _, (f1, _), h = _rig(db, "g1")
    _settings(client, h)
    a = _apply(client, h, f1).json()
    r = _approve(client, h, a["id"])
    assert r.status_code == 409 and "document" in r.text and "fees" in r.text
    # Mark everything but one required document: still blocked.
    for item in a["checklist"][:-1]:
        client.post(f"{T}/{a['id']}/checklist/{item['id']}", headers=h, json={"done": True})
    assert client.post(f"{T}/{a['id']}/fees-paid", headers=h, json={"paid_on": TODAY}).status_code == 200
    assert _approve(client, h, a["id"]).status_code == 200      # the last document (lender NOC) is optional


def test_a_fully_prepared_application_is_approved(client, db):
    _, (f1, _), h = _rig(db, "g2")
    _settings(client, h)
    a = _ready(client, h, _apply(client, h, f1).json())
    assert a["blockers"] == []
    r = _approve(client, h, a["id"])
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["status"] == "approved" and d["approval_reference"] == "Committee meeting 5"
    assert [e["event"] for e in d["events"]][-1] == "approved"
    assert _approve(client, h, a["id"]).status_code == 409              # decided once


def test_zero_fees_need_no_payment(client, db):
    _, (f1, _), h = _rig(db, "g3")                       # no settings: nothing to pay
    a = _apply(client, h, f1, "gift").json()
    for item in a["checklist"]:
        client.post(f"{T}/{a['id']}/checklist/{item['id']}", headers=h, json={"done": True})
    assert _approve(client, h, a["id"]).status_code == 200


def test_dues_block_approval_unless_the_committee_overrides(client, db, monkeypatch):
    from app.modules.transfers.services.transfer_service import TransferService
    _, (f1, _), h = _rig(db, "g4")
    a = _apply(client, h, f1, "gift").json()
    for item in a["checklist"]:
        client.post(f"{T}/{a['id']}/checklist/{item['id']}", headers=h, json={"done": True})
    monkeypatch.setattr(TransferService, "_dues", lambda self, s, f: Decimal("1500.00"))
    r = _approve(client, h, a["id"])
    assert r.status_code == 409 and "1,500.00" in r.text
    assert Decimal(client.get(f"{T}/{a['id']}", headers=h).json()["dues_now"]) == Decimal("1500.00")
    ok = _approve(client, h, a["id"], dues_override_reason="Committee resolved to clear dues from sale proceeds")
    assert ok.status_code == 200 and ok.json()["dues_override_reason"].startswith("Committee resolved")


def test_checklist_and_fee_dates_are_validated(client, db):
    _, (f1, _), h = _rig(db, "g5")
    a = _apply(client, h, f1).json()
    item = a["checklist"][0]["id"]
    assert client.post(f"{T}/{a['id']}/checklist/{item}", headers=h, json={"done": True, "done_on": "2999-01-01"}).status_code == 422
    assert client.post(f"{T}/{a['id']}/checklist/{a['id']}", headers=h, json={"done": True}).status_code == 404
    assert client.post(f"{T}/{a['id']}/fees-paid", headers=h, json={"paid_on": "2014-01-01"}).status_code == 422


# ── NOC and completion ───────────────────────────────────────────────────────

def _approved(client, h, flat, kind="sale"):
    a = _ready(client, h, _apply(client, h, flat, kind).json())
    assert _approve(client, h, a["id"]).status_code == 200
    return a["id"]


def test_the_noc_is_issued_through_certificates_and_only_once(client, db):
    _, (f1, _), h = _rig(db, "n1")
    _settings(client, h)
    app_id = _approved(client, h, f1)
    r = client.post(f"{T}/{app_id}/noc", headers=h, json={"also_no_dues": True})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["noc_number"].startswith("NOC/") and d["no_dues_number"].startswith("ND/")
    assert {"noc_issued", "no_dues_issued"} <= {e["event"] for e in d["events"]}
    assert client.post(f"{T}/{app_id}/noc", headers=h, json={}).status_code == 409
    # With a NOC out, the application can only be completed, not withdrawn.
    assert client.post(f"{T}/{app_id}/withdraw", headers=h, json={"reason": "changed mind"}).status_code == 409


def test_the_noc_needs_an_approved_application(client, db):
    _, (f1, _), h = _rig(db, "n2")
    a = _apply(client, h, f1).json()
    assert client.post(f"{T}/{a['id']}/noc", headers=h, json={}).status_code == 409


def test_a_sale_cannot_complete_without_its_noc(client, db):
    _, (f1, _), h = _rig(db, "n3")
    app_id = _approved(client, h, f1)
    assert client.post(f"{T}/{app_id}/complete", headers=h, json={"completed_on": TODAY}).status_code == 409
    client.post(f"{T}/{app_id}/noc", headers=h, json={})
    done = client.post(f"{T}/{app_id}/complete", headers=h, json={"completed_on": TODAY})
    assert done.status_code == 200 and done.json()["status"] == "completed"
    assert [e["event"] for e in done.json()["events"]][-1] == "completed"


def test_a_gift_completes_without_a_noc_and_frees_the_flat(client, db):
    _, (f1, _), h = _rig(db, "n4")
    app_id = _approved(client, h, f1, "gift")
    assert client.post(f"{T}/{app_id}/complete", headers=h, json={"completed_on": TODAY}).status_code == 200
    assert _apply(client, h, f1, "gift").status_code == 201


def test_completion_moves_the_share_certificate_atomically(client, db):
    _, (f1, _), h = _rig(db, "n5")
    cert = client.post("/api/v1/shares/certificates", headers=h, json={
        "flat_id": str(f1.id), "holder_name": "Asha Mehta", "certificate_number": "7", "share_count": 5,
        "face_value": "50.00", "issue_date": LONG_AGO}).json()
    app_id = _approved(client, h, f1, "gift")
    new = {"holder_name": "Rohan Shah", "certificate_number": "8", "share_count": 5, "face_value": "50.00",
           "issue_date": TODAY}
    r = client.post(f"{T}/{app_id}/complete", headers=h, json={"completed_on": TODAY, "share_certificate": new})
    assert r.status_code == 200, r.text
    assert r.json()["share_certificate_id"] is not None
    assert "share_certificate_transferred" in {e["event"] for e in r.json()["events"]}
    old = client.get(f"/api/v1/shares/certificates/{cert['id']}", headers=h).json()
    assert old["status"] == "transferred" and old["replaced_by_id"] == r.json()["share_certificate_id"]


def test_a_failed_certificate_transfer_leaves_the_application_open(client, db):
    _, (f1, _), h = _rig(db, "n6")                       # the flat has no certificate to transfer
    app_id = _approved(client, h, f1, "gift")
    new = {"holder_name": "Rohan Shah", "certificate_number": "8", "share_count": 5, "face_value": "50.00",
           "issue_date": TODAY}
    assert client.post(f"{T}/{app_id}/complete", headers=h, json={"completed_on": TODAY, "share_certificate": new}).status_code == 409
    assert client.get(f"{T}/{app_id}", headers=h).json()["status"] == "approved"


# ── Listing and access ───────────────────────────────────────────────────────

def test_listing_filters_and_searches(client, db):
    society, (f1, f2), h = _rig(db, "l1")
    a = _apply(client, h, f1).json()
    _apply(client, h, f2, "gift", transferee_name="Meera Iyer")
    client.post(f"{T}/{a['id']}/reject", headers=h, json={"reason": "Incomplete"})
    allr = client.get(f"{T}/society/{society.id}", headers=h).json()
    assert len(allr) == 2
    assert [r["status"] for r in client.get(f"{T}/society/{society.id}?status=applied", headers=h).json()] == ["applied"]
    assert [r["transferee_name"] for r in client.get(f"{T}/society/{society.id}?q=meera", headers=h).json()] == ["Meera Iyer"]
    assert client.get(f"{T}/society/{society.id}?status=bogus", headers=h).status_code == 422


def test_members_and_other_societies_are_kept_out(client, db):
    society, (f1, _), h = _rig(db, "x1")
    resident = _member(db, "res@transfersx1.test", "Society Member", society)
    assert client.get(f"{T}/society/{society.id}", headers=resident).status_code == 403
    assert _apply(client, resident, f1).status_code == 403
    a = _apply(client, h, f1).json()
    _, _, outsider = _rig(db, "x1b")
    assert client.get(f"{T}/{a['id']}", headers=outsider).status_code == 404
    assert client.get(f"{T}/society/{society.id}", headers=outsider).status_code in (403, 404)
