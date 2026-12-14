"""AUDIT PROBES (read-only observation). Each test records what the Accounts Agent does on a scenario the audit asked
about and asserts the OBSERVED behaviour, so a later change in behaviour shows up. Nothing here is a requirement."""
from datetime import timedelta
from decimal import Decimal

import pytest

from app.modules.accounts.services.accounts_service import Line
from tests.accounts_agent.helpers import D, codes
from tests.accounts_agent.legal_helpers import LRig


@pytest.fixture
def r(db):
    return LRig(db, "aud")


def _v(r, vtype, dr, cr, amount, days_ago=1, flat=None, narration="Audit probe", reference=None, approved=True):
    lines = [Line(r.chart[dr], debit=D(str(amount)), flat_id=flat.id if flat and dr == "members_dues" else None),
             Line(r.chart[cr], credit=D(str(amount)), flat_id=flat.id if flat and cr == "members_dues" else None)]
    v = r.svc.build_voucher(r.sid, vtype, r.today - timedelta(days=days_ago), lines, narration=narration,
                            reference=reference, user=r.manager["user"])
    if approved:
        v.approved_by, v.approval_status = r.admin["user"].id, "approved"
    r.db.commit()
    return v


def test_chart_keys_present(r):
    print("CHART KEYS:", sorted(r.chart))
    for k in ("bank", "members_dues", "office_expenses"):
        assert k in r.chart


def test_p01_large_cash_payment_raises_nothing(r):
    """Bye-law 145 (payment method / cheque threshold): a ₹1,50,000 payment out of Cash in Hand."""
    key = "cash" if "cash" in r.chart else "cash_in_hand"
    v = _v(r, "payment", "office_expenses", key, 150000, narration="Paid in cash")
    got = codes(r.analyse(v))
    r.scan()
    scan_rules = sorted({f.rule_code for f in r.findings()})
    print("P01 engine:", got, "scan:", scan_rules)
    assert got == ["R-AMT-LIM-01"]          # only the generic "large expense in a young society" advisory
    assert not any("CASH" in c or "CHEQUE" in c for c in scan_rules)


def test_p02_journal_credit_to_members_dues_is_not_questioned(r):
    """A waiver-type journal crediting a flat's dues is accepted and not flagged."""
    flat = r.flat_rows[0]
    v = _v(r, "journal", "office_expenses", "members_dues", 5000, flat=flat, narration="Waiver")
    got = codes(r.analyse(v))
    r.scan()
    print("P02 engine:", got, "scan:", sorted({f.rule_code for f in r.findings()}))
    assert "R-BAL-01" not in got


def test_p03_two_manual_receipts_same_flat_amount_date_different_refs(r):
    flat = r.flat_rows[1]
    a = _v(r, "receipt", "bank", "members_dues", 3000, flat=flat, reference="CHQ-1001")
    b = _v(r, "receipt", "bank", "members_dues", 3000, flat=flat, reference="CHQ-1002")
    got = codes(r.analyse(b))
    print("P03 engine on 2nd receipt:", got)
    assert isinstance(got, list)


def test_p04_manual_receipt_with_no_reference_or_narration(r):
    flat = r.flat_rows[2]
    v = _v(r, "receipt", "bank", "members_dues", 2500, flat=flat, narration="", reference=None)
    got = codes(r.analyse(v))
    print("P04 engine:", got)
    assert isinstance(got, list)


def test_p05_opening_balance_on_members_dues_is_not_examined(r):
    from app.modules.accounts.models.accounts import Account
    acct = r.chart["members_dues"]
    acct = r.db.get(Account, acct.id)
    before = getattr(acct, "opening_balance", None)
    acct.opening_balance = D("987654.00")
    r.db.commit()
    r.scan()
    rules = sorted({f.rule_code for f in r.findings()})
    print("P05 opening was", before, "-> 987654.00; scan findings:", rules)
    assert not any(c.startswith("A-OPN") or "OPENING" in c for c in rules)


def test_p06_expense_posted_to_a_fund_ledger_without_resolution(r):
    key = next((k for k in r.chart if "sinking" in k), None)
    assert key, sorted(r.chart)
    v = _v(r, "payment", key, "bank", 40000, narration="Paid vendor from sinking fund")
    got = codes(r.analyse(v))
    r.scan()
    print("P06 engine:", got, "scan:", sorted({f.rule_code for f in r.findings()}))


def test_p07_payment_to_future_date_is_refused_by_service(r):
    from fastapi import HTTPException
    lines = [Line(r.chart["office_expenses"], debit=D("100")), Line(r.chart["bank"], credit=D("100"))]
    raised = None
    try:
        r.svc.create_manual_voucher({"society_id": r.sid, "voucher_type": "payment", "voucher_date": r.today + timedelta(days=900),
                                     "narration": "x", "entries": [
                                         {"account_id": r.chart["office_expenses"].id, "debit": D("100"), "credit": D("0")},
                                         {"account_id": r.chart["bank"].id, "debit": D("0"), "credit": D("100")}]},
                                    r.manager["user"])
    except HTTPException as e:
        raised = (e.status_code, str(e.detail)[:120])
    print("P07 future-dated voucher:", raised)
    assert raised is not None
