"""Phase 5: the two approved posting changes.

* P3-01: a payroll payment voucher carries a payslip id (checkable by the agent); the duplicate guard also accepts the old
  uuid5 id, so a voucher posted before the change still blocks a second posting.
* P3-03: a manual Sundry Creditors line must name its vendor (on the line, or the vendor the voucher is made out to).
"""
import uuid
from decimal import Decimal

import pytest
from fastapi import HTTPException

from app.modules.accounts.models.accounts import Voucher
from app.modules.accounts.services.postings import AccountPostings
from app.modules.accounts_agent.services import engine
from tests.accounts_agent.helpers import Rig, codes
from tests.payroll.test_payroll_runs import MONTH, P, TODAY, YEAR, _admin, _ready, _run

D = Decimal


@pytest.fixture
def rig(db):
    return Rig(db, "p5")


def manual(rig, entries, vendor_id=None, vtype="payment"):
    data = {"society_id": rig.sid, "voucher_type": vtype, "voucher_date": rig.today, "narration": "Advance to vendor",
            "entries": entries}
    if vendor_id is not None:
        data["vendor_id"] = vendor_id
    return rig.svc.create_manual_voucher(data, rig.admin["user"])


def creditors_debit(rig, **extra):
    return [{"account_id": rig.chart["sundry_creditors"].id, "debit": D(800), "credit": D(0), **extra},
            {"account_id": rig.chart["bank"].id, "debit": D(0), "credit": D(800)}]


# ── P3-03 ──────────────────────────────────────────────────────────────────────────────────────────────────────────

def test_p3_03_a_creditors_line_without_a_vendor_is_refused(rig, db):
    before = db.query(Voucher).filter(Voucher.society_id == rig.sid).count()
    with pytest.raises(HTTPException) as e:
        manual(rig, creditors_debit(rig))
    assert e.value.status_code == 422 and "Choose the vendor" in e.value.detail
    assert db.query(Voucher).filter(Voucher.society_id == rig.sid).count() == before       # nothing was posted


def test_p3_03_a_vendor_on_the_line_is_accepted_and_the_agent_is_quiet(rig, db):
    vendor = rig.vendor()
    v = manual(rig, creditors_debit(rig, vendor_id=vendor.id), vendor_id=vendor.id)
    assert "R-SUB-05" not in codes(engine.analyse(db, v, "voucher.created"))


def test_p3_03_a_vendor_on_the_voucher_alone_is_not_enough_for_the_line(rig, db):
    vendor = rig.vendor()
    with pytest.raises(HTTPException) as e:
        manual(rig, creditors_debit(rig), vendor_id=vendor.id)
    assert e.value.status_code == 422 and "Choose the vendor" in e.value.detail


def test_p3_03_a_journal_credit_to_creditors_also_needs_the_vendor(rig, db):
    vendor = rig.vendor()
    lines = [{"account_id": rig.chart["office_expenses"].id, "debit": D(700), "credit": D(0)},
             {"account_id": rig.chart["sundry_creditors"].id, "debit": D(0), "credit": D(700)}]
    with pytest.raises(HTTPException):
        manual(rig, lines, vtype="journal")
    lines[1]["vendor_id"] = vendor.id
    assert manual(rig, lines, vtype="journal").amount == D(700)


def test_p3_03_other_ledgers_need_no_vendor(rig, db):
    v = manual(rig, [{"account_id": rig.chart["office_expenses"].id, "debit": D(500), "credit": D(0)},
                     {"account_id": rig.chart["bank"].id, "debit": D(0), "credit": D(500)}])
    assert v.amount == D(500)


def test_p3_03_editing_cannot_drop_the_vendor_of_a_creditors_line(rig, db):
    vendor = rig.vendor()
    v = manual(rig, creditors_debit(rig, vendor_id=vendor.id), vendor_id=vendor.id)
    data = {"voucher_date": v.voucher_date, "narration": "edited", "reference": None, "reason": "fix",
            "entries": creditors_debit(rig), "vendor_id": None}
    with pytest.raises(HTTPException) as e:
        rig.svc.update_manual_voucher(v.id, data, rig.admin["user"])
    assert e.value.status_code == 422


def test_p3_03_tenant_isolation_the_vendor_must_be_of_this_society(rig, db):
    other = Rig(db, "p5o")
    foreign = other.vendor()
    with pytest.raises(HTTPException) as e:
        manual(rig, creditors_debit(rig, vendor_id=foreign.id), vendor_id=foreign.id)
    assert e.value.status_code == 422


# ── P3-01 ──────────────────────────────────────────────────────────────────────────────────────────────────────────

def paid_run(client, db, tag):
    society, h = _admin(db, tag)
    from app.modules.accounts.services.accounts_service import AccountsService
    AccountsService(db).ensure_chart(society.id)
    db.commit()
    _ready(client, db, h, society)
    run = _run(client, h).json()
    client.post(f"{P}/runs/{run['id']}/finalize", headers=h)
    assert client.post(f"{P}/runs/{run['id']}/pay", headers=h,
                       json={"paid_on": str(TODAY), "mode": "bank_transfer", "reference": "NEFT5"}).status_code == 200
    v = db.query(Voucher).filter(Voucher.society_id == society.id, Voucher.source_type == "payroll_payment").one()
    return society, run, v


def test_p3_01_the_payment_voucher_carries_a_payslip_id_the_agent_can_verify(client, db):
    society, run, v = paid_run(client, db, "p5a")
    from app.modules.payroll.models.payroll import Payslip
    assert v.source_id in {s.id for s in db.query(Payslip).filter(Payslip.run_id == uuid.UUID(run["id"]))}
    found = codes(engine.analyse(db, v, "voucher.created"))
    assert not {"R-SRC-01", "R-SRC-02", "R-SRC-03"} & set(found)


def test_p3_01_a_payslip_of_another_society_is_critical(client, db):
    society, run, v = paid_run(client, db, "p5b")
    _, other_run, _ = paid_run(client, db, "p5c")
    from app.modules.payroll.models.payroll import Payslip
    v.source_id = db.query(Payslip).filter(Payslip.run_id == uuid.UUID(other_run["id"])).first().id
    db.flush()
    assert "R-SRC-03" in codes(engine.analyse(db, v, "voucher.created"))


def test_p3_01_an_old_uuid5_voucher_is_not_a_false_positive_and_still_blocks_a_second_posting(client, db):
    from app.modules.payroll.models.payroll import Payslip, PayrollRun
    society, run, v = paid_run(client, db, "p5d")
    slips = db.query(Payslip).filter(Payslip.run_id == uuid.UUID(run["id"])).all()
    legacy = uuid.uuid5(uuid.NAMESPACE_OID, "payroll-payment:" + ",".join(sorted(str(p.id) for p in slips)))
    v.source_id = legacy                                                    # as an older voucher was posted
    db.flush()
    assert not {"R-SRC-01", "R-SRC-02", "R-SRC-03"} & set(codes(engine.analyse(db, v, "voucher.created")))
    before = db.query(Voucher).filter(Voucher.society_id == society.id, Voucher.source_type == "payroll_payment").count()
    assert AccountPostings(db).post_payroll_payment(db.get(PayrollRun, uuid.UUID(run["id"])), slips, "bank_transfer",
                                                    TODAY, "NEFT5") is None
    assert db.query(Voucher).filter(Voucher.society_id == society.id, Voucher.source_type == "payroll_payment").count() == before


def test_p3_01_posting_the_same_batch_twice_posts_once(client, db):
    from app.modules.payroll.models.payroll import Payslip, PayrollRun
    society, run, v = paid_run(client, db, "p5e")
    slips = db.query(Payslip).filter(Payslip.run_id == uuid.UUID(run["id"])).all()
    assert AccountPostings(db).post_payroll_payment(db.get(PayrollRun, uuid.UUID(run["id"])), slips, "bank_transfer",
                                                    TODAY, "NEFT5") is None
    assert db.query(Voucher).filter(Voucher.society_id == society.id, Voucher.source_type == "payroll_payment").count() == 1
