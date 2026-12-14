"""Phase 3 (P1-04 … P1-07): every deterministic rule that had no test now has a positive test (it fires on a deliberately
wrong voucher) and a negative test (it stays silent on the legitimate voucher the app really posts), the three Phase 3
rule changes are pinned, and the agent is shown never to change a balance.

Vouchers are built through the real AccountsService / AccountPostings (so they obey the real rules); a wrong voucher is made
by editing the stored rows afterwards, the way a bad import or a direct database edit would.
"""
import uuid
from datetime import timedelta
from decimal import Decimal

import pytest
from fastapi import HTTPException

from app.modules.accounts.models.accounts import FinancialYearClosing, Voucher, VoucherEntry
from app.modules.accounts.services.accounts_service import Line
from app.modules.accounts_agent import worker
from app.modules.accounts_agent.models.agent import AgentFinding, AgentProposal
from app.modules.accounts_agent.services import engine, proposals, rules
from app.utils.local_time import society_today
from tests.accounts_agent.helpers import Rig, codes
from tests.accounts_agent.legal_helpers import ChargeType, LRig

D = Decimal


@pytest.fixture
def rig(db):
    return LRig(db, "p3")


@pytest.fixture
def other(db):
    return LRig(db, "p3o")


def fired(rig, v, event="voucher.created"):
    db = rig.db
    db.flush()
    db.refresh(v)
    return codes(engine.analyse(db, v, event))


def line_on(v, account):
    return next(e for e in v.entries if e.account_id == account.id)


def bank_payment(rig, amount=500, dr="office_expenses", **kw):
    lines = [Line(rig.chart[dr], debit=D(amount)), Line(rig.chart["bank"], credit=D(amount))]
    v = rig.svc.build_voucher(rig.sid, "payment", rig.today, lines, narration="Stationery", user=rig.manager["user"], **kw)
    v.approved_by, v.approval_status = rig.admin["user"].id, "approved"
    rig.db.flush()
    return v


def creditor_line_payment(rig, vendor=None, line_vendor=True):
    """Dr Sundry Creditors (an advance to the vendor) / Cr Bank, entered by hand."""
    v = rig.svc.build_voucher(
        rig.sid, "payment", rig.today,
        [Line(rig.chart["sundry_creditors"], debit=D(800), vendor_id=vendor.id if (vendor and line_vendor) else None),
         Line(rig.chart["bank"], credit=D(800))],
        narration="Advance", vendor_id=vendor.id if vendor else None, user=rig.manager["user"])
    rig.db.flush()
    return v


# ── balance & ledger rules ─────────────────────────────────────────────────────────────────────────────────────────

def test_r_bal_02_fires_when_the_voucher_total_disagrees_with_its_lines(rig):
    v = bank_payment(rig)
    assert "R-BAL-02" not in fired(rig, v)
    v.amount = D(999)
    assert "R-BAL-02" in fired(rig, v)


def test_r_acc_01_fires_on_a_line_on_another_societys_ledger(rig, other):
    v = bank_payment(rig)
    assert "R-ACC-01" not in fired(rig, v)
    line_on(v, rig.chart["office_expenses"]).account_id = other.chart["office_expenses"].id
    assert "R-ACC-01" in fired(rig, v)


def test_r_acc_02_fires_on_an_inactive_ledger_only_for_new_or_edited_vouchers(rig):
    v = bank_payment(rig)
    assert "R-ACC-02" not in fired(rig, v)
    rig.chart["office_expenses"].is_active = False
    assert "R-ACC-02" in fired(rig, v)
    assert "R-ACC-02" not in fired(rig, v, "voucher.approval_changed")      # an old voucher is not re-judged by a later switch


# ── sub-ledger rules ───────────────────────────────────────────────────────────────────────────────────────────────

def dues_receipt(rig):
    flat = rig.flat_rows[0]
    v = rig.svc.build_voucher(rig.sid, "receipt", rig.today,
                              [Line(rig.chart["bank"], debit=D(700)),
                               Line(rig.chart["members_dues"], credit=D(700), flat_id=flat.id)],
                              narration="Maintenance received", user=rig.manager["user"])
    rig.db.flush()
    return v, flat


def test_r_sub_01_fires_on_members_dues_without_a_flat(rig):
    v, _ = dues_receipt(rig)
    assert "R-SUB-01" not in fired(rig, v)
    line_on(v, rig.chart["members_dues"]).flat_id = None
    assert "R-SUB-01" in fired(rig, v)


def test_r_sub_02_fires_on_a_flat_tagged_on_an_ordinary_ledger(rig):
    v = bank_payment(rig)
    assert "R-SUB-02" not in fired(rig, v)
    line_on(v, rig.chart["office_expenses"]).flat_id = rig.flat_rows[0].id
    assert "R-SUB-02" in fired(rig, v)


def test_r_sub_03_fires_on_a_flat_of_another_society(rig, other):
    v, _ = dues_receipt(rig)
    assert "R-SUB-03" not in fired(rig, v)
    line_on(v, rig.chart["members_dues"]).flat_id = other.flat_rows[0].id
    assert "R-SUB-03" in fired(rig, v)


def test_r_sub_04_fires_on_a_vendor_tagged_on_the_wrong_ledger(rig):
    vendor = rig.vendor()
    v = bank_payment(rig)
    assert "R-SUB-04" not in fired(rig, v)
    line_on(v, rig.chart["office_expenses"]).vendor_id = vendor.id
    assert "R-SUB-04" in fired(rig, v)


def test_r_vnd_02_fires_on_an_inactive_vendor_for_new_vouchers_only(rig):
    vendor = rig.vendor()
    v = creditor_line_payment(rig, vendor)
    assert "R-VND-02" not in fired(rig, v)
    vendor.is_active = False
    assert "R-VND-02" in fired(rig, v)
    assert "R-VND-02" not in fired(rig, v, "voucher.approval_changed")


def test_r_vnd_03_fires_on_a_vendor_on_a_non_payment_voucher(rig):
    vendor = rig.vendor()
    v = creditor_line_payment(rig, vendor)
    assert "R-VND-03" not in fired(rig, v)
    v.voucher_type = "journal"
    assert "R-VND-03" in fired(rig, v)
    v.source_type, v.source_id = "vendor_invoice", uuid.uuid4()      # an automatic posting is not judged by this rule
    assert "R-VND-03" not in fired(rig, v)


# ── integrity rules ────────────────────────────────────────────────────────────────────────────────────────────────

def test_r_fy_01_fires_when_the_financial_year_does_not_match_the_date(rig):
    v = bank_payment(rig)
    assert "R-FY-01" not in fired(rig, v)
    v.fiscal_year = "1999-00"
    assert "R-FY-01" in fired(rig, v)


def test_r_fy_02_fires_on_a_voucher_created_after_its_year_was_closed(rig):
    v = bank_payment(rig)
    assert "R-FY-02" not in fired(rig, v)
    start = v.voucher_date.replace(month=4, day=1) if v.voucher_date.month >= 4 else v.voucher_date.replace(year=v.voucher_date.year - 1, month=4, day=1)
    rig.db.add(FinancialYearClosing(society_id=rig.sid, fiscal_year=v.fiscal_year, year_start=start,
                                    year_end=start.replace(year=start.year + 1) - timedelta(days=1),
                                    closed_at=v.created_at - timedelta(days=1)))
    assert "R-FY-02" in fired(rig, v)
    assert "R-FY-02" not in fired(rig, v, "voucher.approval_changed")       # judged at creation only


def test_r_src_01_fires_on_a_source_type_without_a_source_id(rig):
    v = bank_payment(rig)
    v.source_type, v.source_id = "vendor_invoice", uuid.uuid4()
    assert "R-SRC-01" not in fired(rig, v)
    v.source_id = None
    assert "R-SRC-01" in fired(rig, v)


def test_r_src_02_fires_on_a_missing_source_document(rig):
    v = bank_payment(rig)
    v.source_type, v.source_id = "maintenance_bill", uuid.uuid4()
    assert "R-SRC-02" in fired(rig, v)


def test_r_src_03_fires_on_a_source_of_another_society(db, rig, other):
    bill = other.bill(other.flat_rows[0], other.cycle(rig.today.replace(day=1), rig.today), [(ChargeType.MAINTENANCE, "Maint", 100, 100)])
    v = bank_payment(rig)
    v.source_type, v.source_id = "maintenance_bill", bill.id
    assert "R-SRC-03" in fired(rig, v)
    own = rig.bill(rig.flat_rows[0], rig.cycle(rig.today.replace(day=1), rig.today), [(ChargeType.MAINTENANCE, "Maint", 100, 100)])
    v.source_id = own.id
    assert "R-SRC-03" not in fired(rig, v) and "R-SRC-02" not in fired(rig, v)


def test_r_rev_01_fires_on_a_reversal_of_a_voucher_that_does_not_exist(rig):
    v = bank_payment(rig)
    assert "R-REV-01" not in fired(rig, v)
    with rig.db.no_autoflush:           # the foreign key forbids this on a healthy database; the rule is the second line
        v.reversal_of_id = uuid.uuid4()
        assert "R-REV-01" in codes(engine.analyse(rig.db, v, "voucher.created"))
    rig.db.expire(v)


def test_r_rev_02_and_r_rev_04_fire_on_cross_society_and_double_reversals(rig, other):
    orig = bank_payment(rig)
    rev1 = rig.svc.build_voucher(rig.sid, "receipt", rig.today,
                                 [Line(rig.chart["bank"], debit=D(500)), Line(rig.chart["office_expenses"], credit=D(500))],
                                 narration="Reversal", reversal_of_id=orig.id, user=rig.manager["user"])
    assert {"R-REV-02", "R-REV-04"} & set(fired(rig, rev1)) == set()
    rev2 = rig.svc.build_voucher(rig.sid, "receipt", rig.today,
                                 [Line(rig.chart["bank"], debit=D(500)), Line(rig.chart["office_expenses"], credit=D(500))],
                                 narration="Reversal again", reversal_of_id=orig.id, user=rig.manager["user"])
    assert "R-REV-04" in fired(rig, rev2)
    foreign = bank_payment(other)
    rev1.reversal_of_id = foreign.id
    assert "R-REV-02" in fired(rig, rev1)


# ── P1-04: a flat on the member advance ledgers is legitimate ──────────────────────────────────────────────────────

def advance_receipt(rig, flat):
    """What billing posts for a payment bigger than the bill: the due part on Members' Dues, the rest on Advance
    Maintenance, both tagged with the flat (postings._post_member_receipt)."""
    v = rig.svc.build_voucher(
        rig.sid, "receipt", rig.today,
        [Line(rig.chart["bank"], debit=D(6000)), Line(rig.chart["members_dues"], credit=D(5000), flat_id=flat.id),
         Line(rig.chart["advance_maintenance"], credit=D(1000), flat_id=flat.id)],
        narration="Received", source_type="online_payment", source_id=uuid.uuid4(), user=rig.manager["user"])
    rig.db.flush()
    return v


def test_p1_04_advance_receipt_is_not_a_misplaced_flat(rig):
    assert "R-SUB-02" not in fired(rig, advance_receipt(rig, rig.flat_rows[0]))


def test_p1_04_advance_setoff_journal_is_not_a_misplaced_flat(rig):
    flat = rig.flat_rows[0]
    v = rig.svc.build_voucher(
        rig.sid, "journal", rig.today,
        [Line(rig.chart["advance_maintenance"], debit=D(1000), flat_id=flat.id),
         Line(rig.chart["members_dues"], credit=D(1000), flat_id=flat.id)],
        narration="Advance set off", source_type="advance_allocation", source_id=uuid.uuid4(), user=rig.manager["user"])
    assert "R-SUB-02" not in fired(rig, v)


def test_p1_04_developer_advance_ledgers_may_carry_a_flat(rig):
    flat = rig.flat_rows[0]
    rec, liab = (rig.svc.system_account(rig.sid, k) for k in ("developer_advance_recoverable", "resident_advance_liability"))
    v = rig.svc.build_voucher(rig.sid, "journal", rig.today,
                              [Line(rec, debit=D(900), flat_id=flat.id), Line(liab, credit=D(900), flat_id=flat.id)],
                              narration="Developer advance opening", source_type="developer_advance_opening",
                              source_id=uuid.uuid4(), user=rig.manager["user"])
    assert "R-SUB-02" not in fired(rig, v)


def test_p1_04_a_flat_on_an_expense_or_bank_ledger_is_still_wrong_even_on_an_advance_voucher(rig):
    v = advance_receipt(rig, rig.flat_rows[0])
    line_on(v, rig.chart["bank"]).flat_id = rig.flat_rows[0].id
    assert fired(rig, v).count("R-SUB-02") == 1
    line_on(v, rig.chart["bank"]).flat_id = None
    line_on(v, rig.chart["advance_maintenance"]).flat_id = rig.flat_rows[1].id
    assert "R-SUB-02" not in fired(rig, v)                  # another flat of the same society is not R-SUB-02's business


def test_p1_04_a_foreign_flat_on_the_advance_ledger_is_still_caught(rig, other):
    v = advance_receipt(rig, rig.flat_rows[0])
    line_on(v, rig.chart["advance_maintenance"]).flat_id = other.flat_rows[0].id
    assert "R-SUB-03" in fired(rig, v)


# ── P1-05: source documents of the other automatic postings ────────────────────────────────────────────────────────

def test_p1_05_every_source_type_the_app_posts_is_either_checked_or_deliberately_not():
    import re
    from pathlib import Path
    root = Path(rules.__file__).resolve().parents[2]
    posted = set()
    for p in (root / "accounts/services/postings.py", root / "developer_advance/services/ledger.py"):
        posted |= set(re.findall(r'source_type="([a-z_]+)"', p.read_text()))
        posted |= set(re.findall(r'^SRC_[A-Z_]+ = "([a-z_]+)"', p.read_text(), re.M))
    covered = set(rules.SOURCE_MODELS) | set(rules.UNVERIFIABLE_SOURCES)
    assert posted - covered == set(), f"posted but neither checked nor listed as unverifiable: {posted - covered}"


@pytest.mark.parametrize("source_type", ["advance_allocation", "amenity_deposit", "amenity_deposit_refund",
                                         "developer_advance_opening", "developer_advance_adjustment",
                                         "developer_recovery", "developer_recovery_allocation", "developer_settlement"])
def test_p1_05_a_voucher_with_an_invented_source_is_caught(rig, source_type):
    v = bank_payment(rig)
    v.source_type, v.source_id = source_type, uuid.uuid4()
    assert "R-SRC-02" in fired(rig, v)


@pytest.mark.parametrize("source_type", ["payroll_payment", "developer_advance_reversal"])
def test_p1_05_the_unverifiable_sources_are_not_false_positives(rig, source_type):
    v = bank_payment(rig)
    v.source_type, v.source_id = source_type, uuid.uuid4()
    assert not {"R-SRC-01", "R-SRC-02", "R-SRC-03"} & set(fired(rig, v))


# ── P1-06: Sundry Creditors lines need a vendor ────────────────────────────────────────────────────────────────────

def test_p1_06_a_creditors_line_without_a_vendor_is_flagged_as_suspected(rig):
    v = creditor_line_payment(rig, vendor=None)
    drafts = engine.analyse(rig.db, v, "voucher.created")
    hit = [d for d in drafts if d.rule_code == "R-SUB-05"]
    assert len(hit) == 1 and hit[0].finding_class == rules.SUSPECTED


def test_p1_06_a_creditors_line_with_a_vendor_is_clean(rig):
    assert "R-SUB-05" not in fired(rig, creditor_line_payment(rig, rig.vendor()))


def test_p1_06_a_vendor_named_on_the_voucher_covers_its_lines(rig):
    assert "R-SUB-05" not in fired(rig, creditor_line_payment(rig, rig.vendor(), line_vendor=False))


def test_p1_06_vendor_invoice_and_payment_postings_are_clean(rig):
    vendor = rig.vendor()
    v = rig.svc.build_voucher(rig.sid, "journal", rig.today,
                              [Line(rig.chart["office_expenses"], debit=D(1000)),
                               Line(rig.chart["sundry_creditors"], credit=D(1000), vendor_id=vendor.id)],
                              narration="Bill", source_type="vendor_invoice", source_id=uuid.uuid4(), user=rig.manager["user"])
    assert "R-SUB-05" not in fired(rig, v)


def test_p1_06_a_reversal_is_left_to_the_reversal_rules(rig):
    orig = creditor_line_payment(rig)
    rev = rig.svc.build_voucher(rig.sid, "receipt", rig.today,
                                [Line(rig.chart["bank"], debit=D(800)), Line(rig.chart["sundry_creditors"], credit=D(800))],
                                narration="Reversal", reversal_of_id=orig.id, user=rig.manager["user"])
    assert "R-SUB-05" not in fired(rig, rev)


def test_p1_06_other_ledgers_are_not_asked_for_a_vendor(rig):
    assert "R-SUB-05" not in fired(rig, bank_payment(rig))


# ── legitimate real flows: no false positives ──────────────────────────────────────────────────────────────────────

def test_the_amenity_deposit_and_refund_vouchers_are_clean(rig):
    held = rig.svc.system_account(rig.sid, "amenity_deposits")
    v = rig.svc.build_voucher(rig.sid, "receipt", rig.today,
                              [Line(rig.chart["bank"], debit=D(2000)), Line(held, credit=D(2000))],
                              narration="Deposit received", user=rig.manager["user"])
    assert not {"R-SUB-01", "R-SUB-02", "R-SUB-03", "R-SUB-04", "R-SUB-05"} & set(fired(rig, v))


# ── what the agent must never do ───────────────────────────────────────────────────────────────────────────────────

def snapshot(db, sid):
    rows = db.query(VoucherEntry, Voucher).join(Voucher, Voucher.id == VoucherEntry.voucher_id).filter(Voucher.society_id == sid).all()
    return sorted((str(e.id), str(e.account_id), str(e.debit), str(e.credit), str(e.flat_id), str(e.vendor_id), str(v.id),
                   str(v.amount), v.is_cancelled) for e, v in rows)


def test_detection_of_the_new_rules_never_changes_a_balance(db, rig):
    v1 = advance_receipt(rig, rig.flat_rows[0])
    v2 = creditor_line_payment(rig)
    v3 = bank_payment(rig)
    v3.source_type, v3.source_id = "developer_recovery", uuid.uuid4()
    db.commit()
    before = snapshot(db, rig.sid)
    worker.drain(db, "w")
    db.commit()
    after = snapshot(db, rig.sid)
    assert before == after
    found = {f.rule_code for f in db.query(AgentFinding).filter(AgentFinding.society_id == rig.sid)}
    assert {"R-SUB-05", "R-SRC-02"} <= found and "R-SUB-02" not in found
    for v in (v1, v2, v3):
        db.refresh(v)
        assert rules.money(v.amount) == sum((rules.money(e.debit) for e in v.entries), D("0"))


def test_new_findings_are_isolated_per_society(db, rig, other):
    creditor_line_payment(rig)
    worker.drain(db, "w")
    mine = db.query(AgentFinding).filter(AgentFinding.society_id == rig.sid, AgentFinding.rule_code == "R-SUB-05").count()
    theirs = db.query(AgentFinding).filter(AgentFinding.society_id == other.sid, AgentFinding.rule_code == "R-SUB-05").count()
    assert mine == 1 and theirs == 0


def test_a_new_suspected_finding_has_no_automatic_correction(db, rig):
    creditor_line_payment(rig)
    worker.drain(db, "w")
    f = db.query(AgentFinding).filter(AgentFinding.society_id == rig.sid, AgentFinding.rule_code == "R-SUB-05").one()
    assert db.query(AgentProposal).filter(AgentProposal.finding_id == f.id).count() == 0      # nothing prepared by itself
    with pytest.raises(HTTPException) as e:                                                    # and none can be derived
        proposals.create_proposal(db, rig.sid, f.id, rig.admin["user"])
    assert e.value.status_code == 422


def invented_source_finding(db, rig):
    v = bank_payment(rig)
    v.source_type, v.source_id = "amenity_deposit", uuid.uuid4()
    db.commit()
    worker.drain(db, "w")
    f = db.query(AgentFinding).filter(AgentFinding.society_id == rig.sid, AgentFinding.rule_code == "R-SRC-02").one()
    return v, f


def test_source_review_is_acknowledge_only_and_changes_no_books(db, rig):
    v, f = invented_source_finding(db, rig)
    p = proposals.create_proposal(db, rig.sid, f.id, rig.admin["user"])
    assert p.action_type == "source_review"
    before = snapshot(db, rig.sid)
    proposals.approve_proposal(db, rig.sid, p.id, rig.chair["user"], "reviewed")
    db.commit()
    assert snapshot(db, rig.sid) == before


def test_executable_corrections_keep_maker_checker_and_stale_protection(db):
    """The Phase 3 rules did not touch the correction path: a duplicate's cancel proposal is still maker–checker and
    stale-protected, and a refused or stale approval changes no balance."""
    from tests.accounts_agent.test_phase2_reliability import duplicate_with_proposal
    r = Rig(db, "p3mc")
    a, b, f, p = duplicate_with_proposal(r, db)
    before = snapshot(db, r.sid)
    with pytest.raises(HTTPException) as e:
        proposals.approve_proposal(db, r.sid, p.id, r.admin["user"], None)               # the maker cannot check
    assert e.value.status_code == 403 and snapshot(db, r.sid) == before
    b.narration = "Edited after the proposal was made"
    db.commit()
    with pytest.raises(HTTPException) as e:
        proposals.approve_proposal(db, r.sid, p.id, r.chair["user"], None)
    assert e.value.status_code == 409 and db.get(AgentProposal, p.id).status == "STALE"
    assert [x for x in snapshot(db, r.sid) if x[-1]] == []                                 # nothing was cancelled
