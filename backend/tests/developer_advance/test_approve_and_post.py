"""Approve and post in one step: same rules as the separate steps, one transaction."""
from decimal import Decimal
from uuid import UUID

from tests.conftest import make_user, place_in
from tests.developer_advance.helpers import API, Rig

D = Decimal


def _submitted(rig, rows, handover=True):
    out = rig.import_rows(rows)
    bid, c = out["batch"]["id"], rig.client
    assert c.post(f"{API}/batches/{bid}/verify", json={}, headers=rig.mh).status_code == 200
    r = c.post(f"{API}/batches/{bid}/submit", json={"control_total": out["batch"]["total_amount"]}, headers=rig.mh)
    assert r.status_code == 200, r.text
    if handover:
        r = c.post(f"{API}/batches/{bid}/handover", json={"accepted": True, "reference": "Resolution 4 of 2026-12"}, headers=rig.ah)
        assert r.status_code == 200, r.text
    return bid


def test_one_step_approves_and_posts(client, db):
    rig = Rig(client, db, "ap1")
    bid = _submitted(rig, [rig.row("A-101", 30000), rig.row("A-102", 25000)])
    r = client.post(f"{API}/batches/{bid}/approve-and-post", json={"note": "seen the preview"}, headers=rig.ah)
    assert r.status_code == 200, r.text
    assert r.json()["batch"]["status"] == "POSTED"
    [v] = rig.vouchers("developer_advance_opening")
    lines = rig.lines(v)
    assert sum(d for _, d, _ in lines) == sum(c for _, _, c in lines) == D("55000.00")
    assert all(k not in ("bank", "cash") for k, _, _ in lines)
    again = client.post(f"{API}/batches/{bid}/approve-and-post", json={}, headers=rig.ah)
    assert again.status_code == 409                                  # cannot be posted twice
    assert len(rig.vouchers("developer_advance_opening")) == 1


def test_it_keeps_every_rule_of_the_separate_steps(client, db):
    rig = Rig(client, db, "ap2")
    no_handover = _submitted(rig, [rig.row("A-101", 30000)], handover=False)
    r = client.post(f"{API}/batches/{no_handover}/approve-and-post", json={}, headers=rig.ah)
    assert r.status_code == 409 and "handover" in r.text.lower()
    assert rig.vouchers("developer_advance_opening") == []           # nothing approved, nothing posted
    from app.modules.developer_advance.models.developer_advance import DeveloperAdvanceBatch
    db.expire_all()
    assert db.get(DeveloperAdvanceBatch, UUID(no_handover)).status == "PENDING_ACCEPTANCE"
    # the preparer has no approval permission
    assert client.post(f"{API}/batches/{no_handover}/approve-and-post", json={}, headers=rig.mh).status_code == 403
    # a batch that was never submitted cannot be pushed through
    out = rig.import_rows([rig.row("A-102", 1000)], developer="Other Developers")
    assert client.post(f"{API}/batches/{out['batch']['id']}/approve-and-post", json={}, headers=rig.ah).status_code == 409


def test_an_already_approved_batch_is_just_posted(client, db):
    rig = Rig(client, db, "ap3")
    bid = rig.approved_batch([rig.row("A-101", 30000)], post=False)
    r = client.post(f"{API}/batches/{bid}/approve-and-post", json={}, headers=rig.ah)
    assert r.status_code == 200, r.text
    assert r.json()["batch"]["status"] == "POSTED"


def test_a_batch_shows_who_prepared_and_submitted_it(client, db):
    rig = Rig(client, db, "ap4")
    bid = _submitted(rig, [rig.row("A-101", 30000)])
    rows = client.get(f"{API}/society/{rig.sid}/batches", headers=rig.mh).json()
    b = next(x for x in rows if x["id"] == bid)
    assert b["created_by_name"] and b["submitted_by_name"] == b["created_by_name"]
    assert b["you_prepared"] is True
    admin_view = next(x for x in client.get(f"{API}/society/{rig.sid}/batches", headers=rig.ah).json() if x["id"] == bid)
    assert admin_view["you_prepared"] is False and admin_view["created_by_name"] == b["created_by_name"]


def _two_admins_prepare(rig):
    """Admin A imports and verifies, admin B submits: both took part in preparing the batch."""
    admin2 = place_in(rig.db, make_user(rig.db, f"admin2@{rig.tag}.com", role="Society Admin"), rig.society)
    c = rig.client
    out = c.post(f"{API}/society/{rig.sid}/import", headers=rig.ah,
                 json={"rows": [rig.row("A-101", 30000)], "developer_name": "Sunrise Developers", "dry_run": False})
    assert out.status_code == 200, out.text
    bid, total = out.json()["batch"]["id"], out.json()["batch"]["total_amount"]
    assert c.post(f"{API}/batches/{bid}/verify", json={}, headers=rig.ah).status_code == 200
    r = c.post(f"{API}/batches/{bid}/submit", json={"control_total": total}, headers=admin2["headers"])
    assert r.status_code == 200, r.text
    r = c.post(f"{API}/batches/{bid}/handover", json={"accepted": True, "reference": "HD-01"}, headers=rig.ah)
    assert r.status_code == 200, r.text
    return bid, admin2


def test_when_every_other_approver_also_prepared_it_the_batch_is_not_left_stuck(client, db):
    from app.models.user import User
    rig = Rig(client, db, "ap5")
    db.query(User).filter(User.id == rig.treasurer["user"].id).update({"is_active": False})   # no independent approver
    db.commit()
    bid, _ = _two_admins_prepare(rig)
    r = client.post(f"{API}/batches/{bid}/approve-and-post", json={"note": "ok"}, headers=rig.ah)
    assert r.status_code == 200, r.text
    assert r.json()["batch"]["status"] == "POSTED"


def test_the_preparer_still_cannot_approve_while_an_independent_approver_exists(client, db):
    rig = Rig(client, db, "ap6")       # the treasurer is active and took no part
    bid, _ = _two_admins_prepare(rig)
    r = client.post(f"{API}/batches/{bid}/approve-and-post", json={}, headers=rig.ah)
    assert r.status_code == 403 and "prepared the batch" in r.text
