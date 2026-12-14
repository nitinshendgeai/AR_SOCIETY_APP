"""Payroll posts to the books by itself: the month's cost on finalising, the payment when paid, and staff advances
(design: docs/audit/ACCOUNTS_AGENT_AUTOPOSTING_DESIGN.md §3.1)."""
from decimal import Decimal as D

from app.modules.accounts.models.accounts import Voucher
from app.modules.accounts.services.accounts_service import AccountsService
from tests.payroll.test_payroll_runs import P, TODAY, YEAR, MONTH, _admin, _ready, _run, _staff


def _chart(db, society):
    svc = AccountsService(db)
    svc.ensure_chart(society.id)
    db.commit()
    return svc


def _bal(svc, society, key):
    return svc.balances(society.id)[svc.system_account(society.id, key).id]


def _live(db, society, source_type):
    return db.query(Voucher).filter(Voucher.society_id == society.id, Voucher.source_type == source_type,
                                    Voucher.is_cancelled == False).all()  # noqa: E712


def test_finalising_books_the_cost_and_what_is_owed(client, db):
    society, h = _admin(db, "pp1")
    svc = _chart(db, society)
    _ready(client, db, h, society)
    run = _run(client, h).json()
    slip = run["payslips"][0]
    assert client.post(f"{P}/runs/{run['id']}/finalize", headers=h).status_code == 200
    v = _live(db, society, "payroll_run")
    assert len(v) == 1
    gross, net = D(slip["gross"]), D(slip["net"])
    assert _bal(svc, society, "salaries") == gross                             # the expense, a debit
    assert _bal(svc, society, "salary_payable") == -net                        # owed to the staff, a credit
    total_dr = sum(D(e.debit) for e in v[0].entries)
    assert total_dr == sum(D(e.credit) for e in v[0].entries) and total_dr >= gross
    # finalising twice is refused and posts nothing more
    assert client.post(f"{P}/runs/{run['id']}/finalize", headers=h).status_code == 409
    assert len(_live(db, society, "payroll_run")) == 1


def test_paying_settles_the_salary_payable(client, db):
    society, h = _admin(db, "pp2")
    svc = _chart(db, society)
    _ready(client, db, h, society)
    run = _run(client, h).json()
    net = D(run["payslips"][0]["net"])
    client.post(f"{P}/runs/{run['id']}/finalize", headers=h)
    r = client.post(f"{P}/runs/{run['id']}/pay", headers=h, json={"paid_on": str(TODAY), "mode": "bank_transfer", "reference": "NEFT1"})
    assert r.status_code == 200
    assert len(_live(db, society, "payroll_payment")) == 1
    assert _bal(svc, society, "salary_payable") == D(0)
    assert _bal(svc, society, "bank") == -net


def test_cash_pay_comes_out_of_cash_in_hand(client, db):
    society, h = _admin(db, "pp3")
    svc = _chart(db, society)
    _ready(client, db, h, society)
    run = _run(client, h).json()
    net = D(run["payslips"][0]["net"])
    client.post(f"{P}/runs/{run['id']}/finalize", headers=h)
    client.post(f"{P}/runs/{run['id']}/pay", headers=h, json={"paid_on": str(TODAY), "mode": "cash"})
    assert _bal(svc, society, "cash") == -net and _bal(svc, society, "bank") == D(0)


def test_an_advance_is_booked_when_given_recovered_in_the_run_and_waived_for_the_rest(client, db):
    society, h = _admin(db, "pp4")
    svc = _chart(db, society)
    staff = _ready(client, db, h, society)
    adv = client.post(f"{P}/advances", headers=h, json={"staff_id": str(staff.id), "amount": "1500", "given_on": str(TODAY),
                                                         "monthly_recovery": "1000"}).json()
    assert len(_live(db, society, "staff_advance")) == 1 and _bal(svc, society, "advances") == D(1500)
    run = _run(client, h).json()
    client.post(f"{P}/runs/{run['id']}/finalize", headers=h)
    assert _bal(svc, society, "advances") == D(500)                              # 1,000 recovered through the payslip
    client.post(f"{P}/advances/{adv['id']}/waive", headers=h, json={"note": "Written off by the committee"})
    assert len(_live(db, society, "staff_advance_waiver")) == 1 and _bal(svc, society, "advances") == D(0)


def test_a_posting_failure_never_stops_payroll(client, db):
    society, h = _admin(db, "pp5")                                               # no chart of accounts
    _ready(client, db, h, society)
    run = _run(client, h).json()
    assert client.post(f"{P}/runs/{run['id']}/finalize", headers=h).status_code == 200
