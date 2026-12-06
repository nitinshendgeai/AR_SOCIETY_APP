"""Tests 7 and 13 and the settlement / reversal paths of developer recoveries."""
from datetime import date
from decimal import Decimal

from app.modules.developer_advance.models.developer_advance import DeveloperAdvanceRecord, DeveloperRecovery
from tests.developer_advance.helpers import API, Rig

D = Decimal


def _ids(rig):
    rig.db.expire_all()
    recs = rig.db.query(DeveloperAdvanceRecord).all()
    by_flat = {}
    for r in recs:
        for k, f in rig.flats.items():
            if f.id == r.flat_id:
                by_flat[k] = str(r.id)
    return by_flat


def _dev(rig):
    return client_get(rig)[0]["id"]


def client_get(rig):
    return rig.client.get(f"{API}/society/{rig.sid}/developers", headers=rig.mh).json()


def _recover(rig, amount, allocations=None, ref="UTR-1", headers=None, **kw):
    body = {"developer_id": _dev(rig), "received_on": "2026-12-04", "amount": str(amount), "reference": ref,
            "allocations": allocations or [], **kw}
    return rig.client.post(f"{API}/society/{rig.sid}/recoveries", json=body, headers=headers or rig.th)


def test_flat_wise_recovery_posts_bank_and_reduces_only_the_recoverable(client, db):
    rig = Rig(client, db, "rec1")
    rig.approved_batch([rig.row("A-101", 30000)])
    ids = _ids(rig)
    r = _recover(rig, 10000, [{"advance_id": ids["A-101"], "amount": "10000"}])
    assert r.status_code == 201, r.text
    [v] = rig.vouchers("developer_recovery")
    assert rig.lines(v) == [("bank", D("10000.00"), D("0.00")), ("developer_advance_recoverable", D("0.00"), D("10000.00"))]
    assert v.voucher_type == "receipt"
    assert rig.balance("bank") == D("10000.00")
    assert rig.balance("developer_advance_recoverable") == D("20000.00")
    assert rig.balance("resident_advance_liability") == D("-30000.00")          # residents' credit is untouched
    assert r.json()["allocation_status"] == "FULLY_ALLOCATED" and r.json()["unapplied"] == "0.00"
    # partial, then another recovery: multiple recoveries against one advance, never beyond what is owed
    assert _recover(rig, 5000, [{"advance_id": ids["A-101"], "amount": "5000"}], ref="UTR-2").status_code == 201
    over = _recover(rig, 25000, [{"advance_id": ids["A-101"], "amount": "25000"}], ref="UTR-3")
    assert over.status_code == 409
    assert rig.balance("developer_advance_recoverable") == D("15000.00")


def test_bulk_recovery_stays_unapplied_until_allocated(client, db):
    rig = Rig(client, db, "bulk1")
    rig.approved_batch([rig.row("A-101", 30000), rig.row("A-102", 25000)])
    ids = _ids(rig)
    r = _recover(rig, 50000, ref="UTR-BULK")
    assert r.status_code == 201, r.text
    rc = r.json()
    assert rc["unapplied"] == "50000.00" and rc["allocation_status"] == "UNAPPLIED"
    [v] = rig.vouchers("developer_recovery")
    assert rig.lines(v) == [("bank", D("50000.00"), D("0.00")), ("developer_recovery_unapplied", D("0.00"), D("50000.00"))]
    # nothing was spread over the flats
    assert rig.balance("developer_advance_recoverable") == D("55000.00")
    assert rig.balance("developer_recovery_unapplied") == D("-50000.00")
    dash = client.get(f"{API}/society/{rig.sid}/dashboard", headers=rig.mh).json()
    assert dash["amounts"]["Unapplied bulk recoveries"] == "50000.00"
    # allocation: not more than is unapplied, not more than the flat owes
    bad = client.post(f"{API}/recoveries/{rc['id']}/allocate", headers=rig.th,
                      json={"allocations": [{"advance_id": ids["A-101"], "amount": "30000"}, {"advance_id": ids["A-102"], "amount": "25000"}]})
    assert bad.status_code == 409
    bad = client.post(f"{API}/recoveries/{rc['id']}/allocate", headers=rig.th,
                      json={"allocations": [{"advance_id": ids["A-101"], "amount": "30001"}]})
    assert bad.status_code == 409
    ok = client.post(f"{API}/recoveries/{rc['id']}/allocate", headers=rig.th,
                     json={"allocations": [{"advance_id": ids["A-101"], "amount": "20000"}, {"advance_id": ids["A-102"], "amount": "10000"}]})
    assert ok.status_code == 200, ok.text
    assert ok.json()["unapplied"] == "20000.00" and ok.json()["allocation_status"] == "PARTIALLY_ALLOCATED"
    [alloc_v] = rig.vouchers("developer_recovery_allocation")
    assert sorted(rig.lines(alloc_v)) == sorted([("developer_recovery_unapplied", D("30000.00"), D("0.00")),
        ("developer_advance_recoverable", D("0.00"), D("20000.00")), ("developer_advance_recoverable", D("0.00"), D("10000.00"))])
    assert rig.balance("developer_recovery_unapplied") == D("-20000.00")
    assert rig.balance("developer_advance_recoverable") == D("25000.00")
    assert rig.flat_balance("developer_advance_recoverable", "A-101") == D("10000.00")
    # the allocation history is kept; one allocation can be taken back, returning the money to unapplied
    al = ok.json()["allocations"][0]
    assert client.post(f"{API}/allocations/{al['id']}/reverse", json={"reason": "wrong flat"}, headers=rig.th).status_code == 200
    rec = client.get(f"{API}/society/{rig.sid}/recoveries", headers=rig.th).json()[0]
    assert rec["unapplied"] == "40000.00" or rec["unapplied"] == "30000.00"
    assert len(rec["allocations"]) == 2 and sum(a["reversed"] for a in rec["allocations"]) == 1
    assert client.get(f"{API}/society/{rig.sid}/reconciliation", headers=rig.mh).json()["ok"] is True


def test_recovery_needs_the_bank_reference_and_is_idempotent(client, db):
    rig = Rig(client, db, "rec2")
    rig.approved_batch([rig.row("A-101", 30000)])
    ids = _ids(rig)
    assert _recover(rig, 1000, ref="  ").status_code == 422
    a = [{"advance_id": ids["A-101"], "amount": "1000"}]
    one = _recover(rig, 1000, a, ref="UTR-IDEM", idempotency_key="k-1")
    two = _recover(rig, 1000, a, ref="UTR-IDEM", idempotency_key="k-1")
    assert one.status_code == two.status_code == 201 and one.json()["id"] == two.json()["id"]
    assert len(rig.vouchers("developer_recovery")) == 1
    # an advance that is not in the books cannot be recovered
    out = rig.import_rows([rig.row("A-102", 9000)])
    pend = db.query(DeveloperAdvanceRecord).filter_by(batch_id=__import__("uuid").UUID(str(out["batch"]["id"]))).one()
    assert _recover(rig, 100, [{"advance_id": str(pend.id), "amount": "100"}], ref="UTR-X").status_code == 409


def test_recovery_reversal_uses_a_mirror_voucher(client, db):
    rig = Rig(client, db, "rec3")
    rig.approved_batch([rig.row("A-101", 30000)])
    ids = _ids(rig)
    rc = _recover(rig, 10000, [{"advance_id": ids["A-101"], "amount": "10000"}]).json()
    assert client.post(f"{API}/recoveries/{rc['id']}/reverse", json={"reason": "cheque bounced"}, headers=rig.mh).status_code == 403
    r = client.post(f"{API}/recoveries/{rc['id']}/reverse", json={"reason": "cheque bounced"}, headers=rig.th)
    assert r.status_code == 200 and r.json()["reversed"] is True
    assert rig.balance("bank") == 0 and rig.balance("developer_advance_recoverable") == D("30000.00")
    [rev] = rig.vouchers("developer_advance_reversal")
    assert rev.reversal_of_id is not None
    # the original voucher is still in the books, untouched
    [orig] = rig.vouchers("developer_recovery")
    assert orig.is_cancelled is False


def test_authorised_settlement_reduces_only_the_recoverable(client, db):
    """The two control accounts can then differ — and each still reconciles to its own sub-ledger."""
    rig = Rig(client, db, "set1")
    rig.approved_batch([rig.row("A-101", 30000)])
    ids = _ids(rig)
    body = {"developer_id": _dev(rig), "settled_on": "2026-12-05", "allocations": [{"advance_id": ids["A-101"], "amount": "8000"}],
            "reference": "Settlement agreement 7/2026", "reason": "Set off against unpaid dues of the developer-owned flats",
            "supporting_document": "agreement.pdf"}
    assert client.post(f"{API}/society/{rig.sid}/settlements", json=body, headers=rig.mh).status_code == 403
    r = client.post(f"{API}/society/{rig.sid}/settlements", json={**body, "reason": ""}, headers=rig.ah)
    assert r.status_code == 422
    r = client.post(f"{API}/society/{rig.sid}/settlements", json=body, headers=rig.ah)
    assert r.status_code == 201, r.text
    [v] = rig.vouchers("developer_settlement")
    assert ("misc_expenses", D("8000.00"), D("0.00")) in rig.lines(v) and all(k != "bank" for k, _, _ in rig.lines(v))
    assert rig.balance("developer_advance_recoverable") == D("22000.00")
    assert rig.balance("resident_advance_liability") == D("-30000.00")
    assert rig.balance("bank") == 0
    rec = client.get(f"{API}/society/{rig.sid}/reconciliation", headers=rig.mh).json()
    assert rec["ok"] is True
    assert rec["control_totals"]["developer_recoverable_subledger"] == "22000.00"
    assert rec["control_totals"]["resident_liability_subledger"] == "30000.00"
    # an unallocated recovery makes the books differ in yet another way, still reconciling
    _recover(rig, 4000, ref="UTR-U")
    rec = client.get(f"{API}/society/{rig.sid}/reconciliation", headers=rig.mh).json()
    assert rec["ok"] is True and rec["control_totals"]["unapplied_gl"] == "4000.00"
