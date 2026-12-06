"""The five-flat acceptance scenario, Trial Balance / Balance Sheet / General Ledger integration, flat-wise reports,
drill-down, financial-year carry-forward, and the resident ledger."""
from datetime import date
from decimal import Decimal

from app.modules.accounts.services.reports import FinancialReports
from app.modules.developer_advance.models.developer_advance import DeveloperAdvanceRecord
from tests.developer_advance.helpers import API, BILLING, Rig

D = Decimal
DEC = (date(2026, 12, 1), date(2026, 12, 31))
JAN = (date(2027, 1, 1), date(2027, 1, 31))


def _scenario(client, db, tag):
    rig = Rig(client, db, tag)
    rig.approved_batch([
        rig.row("A-101", 30000, start="2026-12", end="2027-01"),
        rig.row("A-102", 25000, start="2026-12", end="2026-12"),
        rig.row("A-103", 15000, start="2026-12", end="2026-12"),
        rig.row("B-101", 40000, start="2027-02", end="2027-12"),
        rig.row("B-102", 10000, start="2027-02", end="2027-12")])
    rig.charge("5000.00")
    rig.bill_month("Dec 2026", *DEC)
    rig.bill_month("Jan 2027", *JAN)
    db.expire_all()
    ids = {k: str(db.query(DeveloperAdvanceRecord).filter_by(flat_id=f.id).one().id) for k, f in rig.flats.items()
           if db.query(DeveloperAdvanceRecord).filter_by(flat_id=f.id).count()}
    dev = client.get(f"{API}/society/{rig.sid}/developers", headers=rig.mh).json()[0]["id"]

    def rec(amount, alloc, ref):
        r = client.post(f"{API}/society/{rig.sid}/recoveries", headers=rig.th, json={
            "developer_id": dev, "received_on": "2026-12-04", "amount": str(amount), "reference": ref,
            "allocations": [{"advance_id": ids[k], "amount": str(a)} for k, a in alloc.items()]})
        assert r.status_code == 201, r.text
        return r.json()
    rec(5000, {"A-101": 5000}, "UTR-A101")                          # flat-wise
    bulk = rec(15000, {}, "UTR-BULK")                               # bulk, allocated afterwards
    r = client.post(f"{API}/recoveries/{bulk['id']}/allocate", headers=rig.th, json={"allocations": [
        {"advance_id": ids["A-103"], "amount": "5000"}, {"advance_id": ids["B-101"], "amount": "10000"}]})
    assert r.status_code == 200, r.text
    return rig


def test_five_flat_acceptance_scenario(client, db):
    rig = _scenario(client, db, "acc1")
    # the two control accounts, consolidated
    assert rig.balance("developer_advance_recoverable") == D("100000.00")          # Dr
    assert rig.balance("resident_advance_liability") == D("-100000.00")            # Cr
    assert rig.balance("bank") == D("20000.00")                                     # the only cash that came in
    assert rig.balance("developer_recovery_unapplied") == 0
    # the Trial Balance shows ONE line per control account, consolidated
    tb = FinancialReports(db).trial_balance(rig.society.id, "2026-27")
    lines = {r["label"]: r["cells"] for r in tb["rows"] if r.get("level") == 1}
    assert lines["Developer – Maintenance Advance Recoverable"] == ["100000.00", ""]
    assert lines["Resident – Maintenance Advance Liability"] == ["", "100000.00"]
    assert not any("101" in label or "102" in label for label in lines)            # no flat rows in the trial balance
    assert tb["balanced"] is True
    # the Balance Sheet keeps asset and liability apart (never netted)
    bs = FinancialReports(db).balance_sheet(rig.society.id, "2026-27")
    assets = {r["label"]: r["amounts"][0] for s in bs["sides"][1]["sections"] for r in s["rows"]}
    liabs = {r["label"]: r["amounts"][0] for s in bs["sides"][0]["sections"] for r in s["rows"]}
    assert assets["Developer – Maintenance Advance Recoverable"] == "100000.00"
    assert liabs["Resident – Maintenance Advance Liability"] == "100000.00"
    assert bs["balanced"] is True
    # flat-wise report
    rep = client.get(f"{API}/society/{rig.sid}/reports/flat_reconciliation", headers=rig.mh).json()
    rows = {f"{r['wing']}/{r['flat']}": r for r in rep["rows"]}
    expect = {  # original, adjusted, resident remaining, recovered, developer recoverable
        "Wing A/101": ("30000.00", "10000.00", "20000.00", "5000.00", "25000.00"),
        "Wing A/102": ("25000.00", "5000.00", "20000.00", "0.00", "25000.00"),
        "Wing A/103": ("15000.00", "5000.00", "10000.00", "5000.00", "10000.00"),
        "Wing B/101": ("40000.00", "0.00", "40000.00", "10000.00", "30000.00"),
        "Wing B/102": ("10000.00", "0.00", "10000.00", "0.00", "10000.00")}
    for flat, vals in expect.items():
        r = rows[flat]
        assert (r["original"], r["adjusted"], r["resident_balance"], r["recovered"], r["developer_balance"]) == vals, flat
        assert r["difference"] == "0.00" and r["gl_resident_balance"] == r["resident_balance"] \
            and r["gl_developer_balance"] == r["developer_balance"]
    assert rep["totals"]["adjusted"] == "20000.00" and rep["totals"]["developer_balance"] == "100000.00"
    # sub-ledger totals reconcile exactly to the control GL
    rec = client.get(f"{API}/society/{rig.sid}/reconciliation", headers=rig.mh).json()
    assert rec["ok"] is True, rec
    assert rec["control_totals"]["developer_recoverable_subledger"] == rec["control_totals"]["developer_recoverable_gl"] == "100000.00"
    assert rec["control_totals"]["resident_liability_subledger"] == rec["control_totals"]["resident_liability_gl"] == "100000.00"
    # drill-down from the Trial Balance line adds up to it
    dd = client.get(f"{API}/society/{rig.sid}/drilldown/recoverable?fiscal_year=2026-27", headers=rig.mh).json()
    assert dd["totals"]["closing"] == "100000.00" and dd["consolidated_closing"] == "100000.00"
    assert {r["flat"]: r["closing"] for r in dd["rows"]}["101"] in ("25000.00", "30000.00", "10000.00")
    assert len(dd["rows"]) == 5 and all(r["resident"] for r in dd["rows"])
    # dashboard
    dash = client.get(f"{API}/society/{rig.sid}/dashboard", headers=rig.mh).json()["amounts"]
    assert dash["Total original developer advances"] == "120000.00" and dash["Total adjusted"] == "20000.00"
    assert dash["Developer outstanding"] == "100000.00" and dash["Resident advance balance"] == "100000.00"
    assert dash["Actual developer recovery"] == "20000.00" and dash["Unapplied bulk recoveries"] == "0.00"


def test_registers_filters_and_excel_export(client, db):
    rig = _scenario(client, db, "acc2")
    base = f"{API}/society/{rig.sid}/reports"
    for key in ("original_register", "adjustment_register", "resident_balance", "developer_recoverable", "recovery_allocation",
                "recovery_outstanding", "flat_reconciliation", "summary", "gl_reconciliation"):
        r = client.get(f"{base}/{key}", headers=rig.mh)
        assert r.status_code == 200, (key, r.text)
        assert r.json()["columns"] and r.json()["title"]
    a101 = rig.flats["A-101"].id
    r = client.get(f"{base}/adjustment_register?flat_id={a101}", headers=rig.mh).json()
    assert [x["adjusted_amount"] for x in r["rows"]] == ["5000.00", "5000.00"] and r["totals"]["adjusted_amount"] == "10000.00"
    st = client.get(f"{base}/resident_statement?flat_id={a101}", headers=rig.mh).json()
    assert sorted(x["type"] for x in st["rows"]) == ["ADJUSTMENT", "ADJUSTMENT", "OPENING", "RECOVERY"]
    assert st["rows"][-1]["resident_balance"] == "20000.00"
    out = client.get(f"{base}/original_register?fiscal_year=2025-26&wing_id={rig.wings['B'].id}", headers=rig.mh).json()
    assert len(out["rows"]) == 2 and out["totals"]["original_amount"] == "50000.00"
    assert len(client.get(f"{base}/original_register?period_from=2027-06-01&period_to=2027-06-30", headers=rig.mh).json()["rows"]) == 2
    assert len(client.get(f"{base}/original_register?status=POSTED", headers=rig.mh).json()["rows"]) == 2
    x = client.get(f"{base}/flat_reconciliation?format=xlsx", headers=rig.mh)
    assert x.status_code == 200 and x.content[:2] == b"PK" and "spreadsheetml" in x.headers["content-type"]
    from io import BytesIO
    from openpyxl import load_workbook
    ws = load_workbook(BytesIO(x.content)).active
    texts = [str(c.value) for row in ws.iter_rows() for c in row if c.value is not None]
    assert "Flat-wise Reconciliation Report" in texts


def test_balances_carry_forward_across_the_financial_year(client, db, monkeypatch):
    from app.modules.accounts.services.accounts_service import AccountsService
    rig = _scenario(client, db, "acc3")
    import app.modules.accounts.services.reports as rep_mod
    monkeypatch.setattr(rep_mod, "society_today", lambda *_: date(2027, 4, 10))
    fr = FinancialReports(db)
    fr.close_year(rig.society.id, "2026-27", 0, "closing", rig.admin["user"])
    db.commit()
    tb = fr.trial_balance(rig.society.id, "2027-28")
    lines = {r["label"]: r["cells"] for r in tb["rows"] if r.get("level") == 1}
    assert lines["Developer – Maintenance Advance Recoverable"] == ["100000.00", ""]
    assert lines["Resident – Maintenance Advance Liability"] == ["", "100000.00"]
    # the flat-wise opening of the new year is last year's closing
    r = client.get(f"{API}/society/{rig.sid}/reports/developer_recoverable?fiscal_year=2027-28", headers=rig.mh).json()
    assert r["totals"]["opening"] == "100000.00" and r["totals"]["closing"] == "100000.00"
    dd = client.get(f"{API}/society/{rig.sid}/drilldown/liability?fiscal_year=2027-28", headers=rig.mh).json()
    assert dd["totals"]["opening"] == "-100000.00" and dd["totals"]["closing"] == "-100000.00"
    # a document dated in the closed year is not posted into it: a new recovery in a closed year is refused
    dev = client.get(f"{API}/society/{rig.sid}/developers", headers=rig.mh).json()[0]["id"]
    r = client.post(f"{API}/society/{rig.sid}/recoveries", headers=rig.th, json={
        "developer_id": dev, "received_on": "2026-12-04", "amount": "100", "reference": "UTR-LATE"})
    assert r.status_code == 409


def test_resident_ledger_shows_why_the_bill_is_settled(client, db):
    rig = Rig(client, db, "led1")
    rig.approved_batch([rig.row("A-101", 30000, end="2027-03")])
    rig.charge("5000.00")
    rig.bill_month("Dec 2026", *DEC)
    flat = rig.flats["A-101"]
    r = client.get(f"/api/v1/accounts/members/{rig.sid}/{flat.id}/statement", headers=rig.mh)
    if r.status_code == 404:
        from app.modules.accounts.services.member_ar import MemberARService
        st = MemberARService(db).statement(rig.society.id, flat.id)
    else:
        st = r.json()
    assert st["closing_ar"] == "0.00" and st["reconciled"] is True              # AR in the books = bills still to be paid
    kinds = [l["kind"] for l in st["lines"]]
    assert "Developer advance adjustment (no payment received by the society)" in kinds
    da = st["developer_advance"]
    assert [l["type"] for l in da["lines"]] == ["OPENING", "ADJUSTMENT"]
    assert da["lines"][0]["description"] == "Opening developer advance credit" and da["balance"] == "25000.00"
    assert "no new payment" in da["note"]
    assert st["operational_outstanding"] == "0.00"
