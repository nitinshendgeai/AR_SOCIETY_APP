"""Audit phase 2: detection gaps that need no bye-law text (AA-04, AA-05, AA-06, AA-07). All read-only and never confirmed."""
from datetime import timedelta

import pytest

from app.modules.accounts.models.accounts import Account
from app.modules.accounts.services.accounts_service import Line
from tests.accounts_agent.helpers import D, codes
from tests.accounts_agent.legal_helpers import LRig


@pytest.fixture
def r(db):
    return LRig(db, "ph2")


def _v(r, vtype, dr, cr, amount, days_ago=1, flat=None, narration="Entry", reference=None):
    lines = [Line(r.chart[dr], debit=D(str(amount)), flat_id=flat.id if flat and dr == "members_dues" else None),
             Line(r.chart[cr], credit=D(str(amount)), flat_id=flat.id if flat and cr == "members_dues" else None)]
    v = r.svc.build_voucher(r.sid, vtype, r.today - timedelta(days=days_ago), lines, narration=narration,
                            reference=reference, user=r.manager["user"])
    v.approved_by, v.approval_status = r.admin["user"].id, "approved"
    r.db.commit()
    return v


def test_two_manual_receipts_same_flat_and_amount_with_different_references_are_suspected(r):
    flat = r.flat_rows[1]
    a = _v(r, "receipt", "bank", "members_dues", 3000, flat=flat, reference="CHQ-1001")
    b = _v(r, "receipt", "bank", "members_dues", 3000, flat=flat, reference="CHQ-1002")
    d = [x for x in r.analyse(b) if x.rule_code == "R-RCP-DUP-05"]
    assert len(d) == 1 and d[0].finding_class == "suspected" and d[0].severity == "LOW"
    assert [x for x in r.analyse(a) if x.rule_code == "R-RCP-DUP-05"] == []       # only the later receipt is flagged


def test_receipts_for_different_flats_or_amounts_are_not_flagged(r):
    _v(r, "receipt", "bank", "members_dues", 3000, flat=r.flat_rows[1], reference="A")
    other_flat = _v(r, "receipt", "bank", "members_dues", 3000, flat=r.flat_rows[2], reference="B")
    other_amt = _v(r, "receipt", "bank", "members_dues", 3100, flat=r.flat_rows[1], reference="C")
    assert "R-RCP-DUP-05" not in codes(r.analyse(other_flat)) and "R-RCP-DUP-05" not in codes(r.analyse(other_amt))


def test_a_large_manual_entry_with_no_support_gets_an_informational_note(r):
    v = _v(r, "receipt", "bank", "members_dues", 25000, flat=r.flat_rows[0], narration="", reference=None)
    d = [x for x in r.analyse(v) if x.rule_code == "R-SUP-01"]
    assert len(d) == 1 and d[0].finding_class == "informational"


def test_support_present_or_small_amount_raises_nothing(r):
    with_ref = _v(r, "receipt", "bank", "members_dues", 25000, flat=r.flat_rows[0], narration="", reference="UTR123")
    small = _v(r, "receipt", "bank", "members_dues", 500, flat=r.flat_rows[0], narration="", reference=None)
    assert "R-SUP-01" not in codes(r.analyse(with_ref)) and "R-SUP-01" not in codes(r.analyse(small))


def test_journal_crediting_member_dues_without_authority_is_questioned(r):
    flat = r.flat_rows[0]
    bare = _v(r, "journal", "office_expenses", "members_dues", 5000, flat=flat, narration="Adjustment")
    ok = _v(r, "journal", "office_expenses", "members_dues", 5000, flat=flat, narration="Waiver as per committee resolution 4/2026")
    refd = _v(r, "journal", "office_expenses", "members_dues", 5000, flat=flat, narration="Adjustment", reference="RES-4")
    d = [x for x in r.analyse(bare) if x.rule_code == "R-JRN-02"]
    assert len(d) == 1 and d[0].finding_class == "suspected"
    assert "R-JRN-02" not in codes(r.analyse(ok)) and "R-JRN-02" not in codes(r.analyse(refd))


def test_unbalanced_opening_balances_are_flagged_by_the_scan(r):
    r.db.get(Account, r.chart["bank"].id).opening_balance = D("50000.00")
    r.db.get(Account, r.chart["bank"].id).opening_type = "dr"
    r.db.commit()
    r.scan()
    f = [x for x in r.findings() if x.rule_code == "A-OPN-01"]
    assert len(f) == 1 and f[0].finding_class == "SUSPECTED_ACCOUNTING_ANOMALY"


def test_balanced_openings_raise_nothing(r):
    r.scan()
    assert not [x for x in r.findings() if x.rule_code == "A-OPN-01"]
