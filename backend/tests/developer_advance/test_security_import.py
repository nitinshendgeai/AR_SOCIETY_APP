"""Tenant isolation, permissions, maker-checker, import validation, failed-posting rollback, regression of normal payments."""
from decimal import Decimal

from app.modules.accounts.models.accounts import Voucher
from app.modules.developer_advance.models.developer_advance import DeveloperAdvanceBatch, DeveloperAdvanceRecord
from tests.conftest import make_user, place_in
from tests.developer_advance.helpers import API, Rig

D = Decimal


def test_tenant_isolation_returns_404_not_data(client, db):
    a = Rig(client, db, "ten-a")
    b = Rig(client, db, "ten-b", layout={"B": ["201"]})
    bid = a.approved_batch([a.row("A-101", 30000)])
    # society B's users cannot see or touch society A's batch / records / reports
    assert client.get(f"{API}/batches/{bid}", headers=b.ah).status_code == 404
    assert client.post(f"{API}/batches/{bid}/reject", json={"reason": "x"}, headers=b.ah).status_code == 404
    assert client.get(f"{API}/society/{a.sid}/dashboard", headers=b.ah).status_code in (403, 404)
    assert client.get(f"{API}/society/{a.sid}/reports/original_register", headers=b.ah).status_code in (403, 404)
    assert client.get(f"{API}/society/{b.sid}/reports/original_register", headers=b.ah).json()["rows"] == []
    # society A's flat cannot be imported into society B
    out = client.post(f"{API}/society/{b.sid}/import", headers=b.mh, json={"developer_name": "D", "dry_run": True,
                      "rows": [a.row("A-101", 100)]})
    assert out.status_code == 200 and out.json()["summary"]["ready"] == 0


def test_permissions_and_maker_checker(client, db):
    rig = Rig(client, db, "perm1")
    out = rig.import_rows([rig.row("A-101", 30000)])
    bid = out["batch"]["id"]
    resident = place_in(db, make_user(db, "res@perm1.com", role="Resident"), rig.society)
    assert client.get(f"{API}/society/{rig.sid}/dashboard", headers=resident["headers"]).status_code == 403
    assert client.post(f"{API}/society/{rig.sid}/import", headers=resident["headers"], json={"rows": [], "developer_name": "x"}).status_code == 403
    client.post(f"{API}/batches/{bid}/verify", json={}, headers=rig.mh)
    client.post(f"{API}/batches/{bid}/submit", json={"control_total": out["batch"]["total_amount"]}, headers=rig.mh)
    client.post(f"{API}/batches/{bid}/handover", json={"accepted": True, "reference": "R1"}, headers=rig.ah)
    # a manager can verify but cannot approve or post
    assert client.post(f"{API}/batches/{bid}/approve", json={}, headers=rig.mh).status_code == 403
    assert client.post(f"{API}/batches/{bid}/post", json={}, headers=rig.mh).status_code == 403
    # posting before approval is refused
    assert client.post(f"{API}/batches/{bid}/post", json={}, headers=rig.th).status_code == 409
    assert client.post(f"{API}/batches/{bid}/approve", json={}, headers=rig.th).status_code == 200
    assert client.post(f"{API}/batches/{bid}/post", json={}, headers=rig.th).status_code == 200
    rid = str(db.query(DeveloperAdvanceRecord).one().id)
    assert client.post(f"{API}/records/{rid}/reverse", json={"reason": "x"}, headers=rig.mh).status_code == 403


def test_approval_needs_handover_and_matching_control_total(client, db):
    rig = Rig(client, db, "wf1")
    out = rig.import_rows([rig.row("A-101", 30000)])
    bid = out["batch"]["id"]
    client.post(f"{API}/batches/{bid}/verify", json={}, headers=rig.mh)
    assert client.post(f"{API}/batches/{bid}/submit", json={"control_total": "29999.00"}, headers=rig.mh).status_code == 409
    assert client.post(f"{API}/batches/{bid}/submit", json={"control_total": "30000.00"}, headers=rig.mh).status_code == 200
    assert client.post(f"{API}/batches/{bid}/approve", json={}, headers=rig.ah).status_code == 409    # handover pending
    assert rig.vouchers("developer_advance_opening") == []


def test_import_validation_blocks_the_whole_file(client, db):
    rig = Rig(client, db, "imp1")
    bad = [rig.row("A-101", 100), rig.row("Z-999", 100), {**rig.row("A-102", -5)},
           {**rig.row("A-103", 100), "payment_date": "not-a-date"}, {**rig.row("B-101", 100), "start_period": "2027-05", "end_period": "2027-01"},
           rig.row("A-101", 100)]
    out = rig.import_rows(bad, dry_run=True)
    assert out["summary"]["errors"] >= 5
    codes = " ".join(str(e) for r in out["rows"] for e in r.get("errors", [])).lower()
    for word in ("flat", "amount", "date", "period", "duplicate"):
        assert word in codes, word
    r = client.post(f"{API}/society/{rig.sid}/import", json={"rows": bad, "developer_name": "D"}, headers=rig.mh)
    assert r.status_code in (200, 422)
    assert db.query(DeveloperAdvanceRecord).count() == 0 or r.json().get("batch", {}).get("status") in (None, "DRAFT", "VALIDATION_FAILED")
    assert rig.vouchers("developer_advance_opening") == []
    tpl = client.get(f"{API}/import/template", headers=rig.mh)
    assert tpl.status_code == 200 and b"flat_number" in tpl.content.lower().replace(b" ", b"_")


def test_posting_failure_rolls_back_atomically(client, db, monkeypatch):
    rig = Rig(client, db, "atom1")
    bid = rig.approved_batch([rig.row("A-101", 30000), rig.row("A-102", 20000)], post=False)
    from app.modules.developer_advance.services import batches as bm
    real = bm.AdvanceLedger.move
    calls = {"n": 0}

    def boom(self, *a, **k):
        calls["n"] += 1
        if calls["n"] == 2:
            raise RuntimeError("simulated failure mid-posting")
        return real(self, *a, **k)
    monkeypatch.setattr(bm.AdvanceLedger, "move", boom)
    try:
        r = client.post(f"{API}/batches/{bid}/post", json={}, headers=rig.th)
        assert r.status_code >= 400
    except RuntimeError:
        pass
    db.expire_all()
    assert rig.vouchers("developer_advance_opening") == []
    assert db.query(DeveloperAdvanceBatch).one().status == "APPROVED"
    assert {r.status for r in db.query(DeveloperAdvanceRecord).all()} <= {"APPROVED"}
    monkeypatch.setattr(bm.AdvanceLedger, "move", real)
    assert client.post(f"{API}/batches/{bid}/post", json={}, headers=rig.th).status_code == 200
    assert rig.balance("developer_advance_recoverable") == D("50000.00")


def test_normal_payment_flow_is_unchanged_without_an_advance(client, db):
    rig = Rig(client, db, "reg1")
    rig.charge("5000.00")
    from datetime import date
    rig.bill_month("Dec 2026", date(2026, 12, 1), date(2026, 12, 31))
    b = rig.bill("A-101")
    assert b.paid_amount == 0 and b.outstanding == D("5000.00")
    assert rig.vouchers("developer_advance_adjustment") == []
    assert client.get(f"/api/v1/billing/bills/{b.id}", headers=rig.mh).json()["developer_advance"]["settlement_status"] == "UNPAID"
    assert rig.balance("developer_advance_recoverable") == 0 and rig.balance("resident_advance_liability") == 0
