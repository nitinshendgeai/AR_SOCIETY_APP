"""Audit phase 3: rules written from the 2014 model bye-laws the society says it has adopted (cash payments, cash in hand,
year-end finalisation, write-offs). All are 'suspected' / 'potential', never confirmed."""
from datetime import date, datetime, timedelta

import pytest

from app.modules.accounts.models.accounts import Account, FinancialYearClosing
from app.modules.accounts.services.accounts_service import Line, fiscal_year, fiscal_year_bounds
from app.modules.accounts_agent.legal import byelaw_scan
from app.modules.accounts_agent.legal.compliance import Scan
from app.modules.accounts_agent.legal.models import LegalProfile
from tests.accounts_agent.helpers import D, codes
from tests.accounts_agent.legal_helpers import LRig


@pytest.fixture
def r(db):
    return LRig(db, "ph3")


def _v(r, vtype, dr, cr, amount, days_ago=1, narration="Entry", reference=None, on=None, flat=None):
    lines = [Line(r.chart[dr], debit=D(str(amount)), flat_id=flat.id if flat and dr == "members_dues" else None),
             Line(r.chart[cr], credit=D(str(amount)), flat_id=flat.id if flat and cr == "members_dues" else None)]
    v = r.svc.build_voucher(r.sid, vtype, on or r.today - timedelta(days=days_ago), lines, narration=narration,
                            reference=reference, user=r.manager["user"])
    v.approved_by, v.approval_status = r.admin["user"].id, "approved"
    r.db.commit()
    return v


def _cash_key(r):
    return "cash" if "cash" in r.chart else "cash_in_hand"


def test_payment_above_1500_out_of_cash_is_suspected(r):
    v = _v(r, "payment", "office_expenses", _cash_key(r), 4000)
    d = [x for x in r.analyse(v) if x.rule_code == "R-PAY-CASH-01"]
    assert len(d) == 1 and d[0].finding_class == "suspected" and "144" in d[0].explanation


def test_small_cash_payment_and_bank_payment_are_not_flagged(r):
    small = _v(r, "payment", "office_expenses", _cash_key(r), 1500)
    bank = _v(r, "payment", "office_expenses", "bank", 90000)
    assert "R-PAY-CASH-01" not in codes(r.analyse(small)) and "R-PAY-CASH-01" not in codes(r.analyse(bank))


def test_write_off_without_authority_is_questioned_and_with_authority_is_not(r):
    flat = r.flat_rows[0]
    bare = _v(r, "journal", "office_expenses", "members_dues", 8000, narration="Write off of irrecoverable dues", flat=flat)
    ok = _v(r, "journal", "office_expenses", "members_dues", 8000, flat=flat,
            narration="Write off of dues sanctioned by General Body resolution 7, auditor certificate attached")
    assert [x.rule_code for x in r.analyse(bare) if x.rule_code == "R-JRN-03"] == ["R-JRN-03"]
    assert "R-JRN-03" not in codes(r.analyse(ok))


def test_cash_held_above_limit_for_three_days_is_flagged(r):
    cash = r.db.get(Account, r.chart[_cash_key(r)].id)
    cash.opening_balance, cash.opening_type = D("20000.00"), "dr"
    r.db.commit()
    s = Scan(r.db, r.sid)
    f = byelaw_scan.chk_cash_in_hand(s)
    assert len(f) == 1 and f[0].finding_class == "POTENTIAL_NON_COMPLIANCE"


def test_small_cash_balance_is_not_flagged(r):
    cash = r.db.get(Account, r.chart[_cash_key(r)].id)
    cash.opening_balance, cash.opening_type = D("3000.00"), "dr"
    r.db.commit()
    assert byelaw_scan.chk_cash_in_hand(Scan(r.db, r.sid)) == []


def test_year_end_not_closed_after_45_days_is_flagged_and_closing_clears_it(r):
    prof = r.db.query(LegalProfile).filter(LegalProfile.society_id == r.sid).first()
    if prof is None:
        prof = LegalProfile(society_id=r.sid)
        r.db.add(prof)
    prof.registration_date = date(2001, 1, 1)
    r.db.commit()
    s = Scan(r.db, r.sid)
    s.today = date(2026, 6, 1)                                   # 62 days after 31 Mar 2026
    _v(r, "payment", "office_expenses", "bank", 500, on=date(2026, 2, 1))
    f = byelaw_scan.chk_year_end_finalisation(s)
    assert len(f) == 1 and f[0].subject == "2025-26"
    s.today = date(2026, 5, 1)                                   # still inside the 45 days
    assert byelaw_scan.chk_year_end_finalisation(s) == []
    s.today = date(2026, 6, 1)
    r.db.add(FinancialYearClosing(society_id=r.sid, fiscal_year="2025-26", year_start=date(2025, 4, 1), year_end=date(2026, 3, 31),
                                  closed_at=datetime(2026, 5, 2)))
    r.db.commit()
    assert byelaw_scan.chk_year_end_finalisation(s) == []
