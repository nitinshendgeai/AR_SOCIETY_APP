"""Phase 1 fund accounting: what a fund contribution is credited to, when a bill is refused, and that the books agree.

D1 special levy, D2 additional charges, D3 fund elements, D4 the same charge twice, D5 charge head effective dates.
"""
from datetime import date, timedelta
from decimal import Decimal as D
from uuid import UUID, uuid4

import pytest

from app.modules.accounts.models.accounts import Account, Voucher, VoucherEntry
from app.modules.billing.models.billing import (
    BillingCycle, ChargeType, FlatCharge, FlatChargeKind, InvoiceLineItem, MaintenanceBill, MaintenanceElement,
)
from app.modules.levy.models.levy import LevyPlan
from tests.billing.test_maintenance_billing import _charge
from tests.conftest import make_flat, make_society, make_user, make_wing, place_in

A, B, P = "/api/v1/accounts", "/api/v1/billing", "/api/v1/levy-plans"
TODAY = date.today()


class Soc:
    def __init__(self, client, db, tag, flats=2):
        self.client, self.db = client, db
        self.society = make_society(db, f"Fund CHS {tag}")
        wing = make_wing(db, self.society.id, "A")
        self.flats = [make_flat(db, wing.id, str(101 + i)) for i in range(flats)]
        manager = make_user(db, f"mgr@fund{tag}.test", role="Manager")
        admin = make_user(db, f"adm@fund{tag}.test", role="Society Admin")
        for u in (manager, admin):
            place_in(db, u, self.society)
        db.commit()
        self.h, self.admin, self.sid = manager["headers"], admin["headers"], str(self.society.id)
        assert client.post(f"{A}/sync/{self.sid}", headers=self.h).status_code == 200

    # ── ledgers, elements, heads ─────────────────────────────────────────────
    def ledger(self, name):
        r = self.client.get(f"{B}/credit-ledgers/{self.sid}", headers=self.h)
        assert r.status_code == 200, r.text
        return next(x["id"] for x in r.json() if x["name"] == name)

    def element(self, code):
        r = self.client.get(f"{B}/elements/{self.sid}", headers=self.h)
        return next(e for e in r.json() if e["code"] == code)

    def head(self, name, amount="1000.00", **extra):
        r = _charge(self.client, self.h, self.sid, name=name, amount=amount, **extra)
        assert r.status_code == 201, r.text
        return r.json()

    def maintenance(self):
        """An ordinary head, which a cycle needs before it can bill anything."""
        self.head("Maintenance", "1000.00")
        return self

    # ── cycles and bills ─────────────────────────────────────────────────────
    def cycle(self, name, start=TODAY, days=29):
        r = self.client.post(f"{B}/cycles", headers=self.h, json={
            "society_id": self.sid, "name": name, "cycle_start": str(start),
            "cycle_end": str(start + timedelta(days=days)), "due_date": str(start + timedelta(days=10))})
        assert r.status_code == 201, r.text
        return r.json()["id"]

    def generate(self, cycle_id):
        return self.client.post(f"{B}/cycles/{cycle_id}/generate-bills", headers=self.h)

    def preview(self, cycle_id):
        r = self.client.get(f"{B}/cycles/{cycle_id}/preview", headers=self.h)
        assert r.status_code == 200, r.text
        return r.json()

    def run(self, cycle_id):
        r = self.generate(cycle_id)
        assert r.status_code == 200, r.text
        r = self.client.post(f"{B}/cycles/{cycle_id}/issue-all", headers=self.h)
        assert r.status_code == 200, r.text

    def bills(self, cycle_id):
        self.db.expire_all()
        return self.db.query(MaintenanceBill).filter_by(cycle_id=UUID(cycle_id)).all()

    def lines(self, cycle_id, flat=0):
        bill = next(b for b in self.bills(cycle_id) if b.flat_id == self.flats[flat].id)
        return {li.description: li for li in self.db.query(InvoiceLineItem).filter_by(bill_id=bill.id)}

    # ── the books ────────────────────────────────────────────────────────────
    def net_credit(self, ledger_id):
        """Credits less debits of every live voucher entry on one ledger."""
        self.db.expire_all()
        rows = (self.db.query(VoucherEntry).join(Voucher, Voucher.id == VoucherEntry.voucher_id)
                .filter(VoucherEntry.account_id == UUID(ledger_id), Voucher.is_cancelled.is_(False)))
        return sum((e.credit - e.debit for e in rows), D(0))

    def system_ledger(self, key):
        acc = self.db.query(Account).filter_by(society_id=self.society.id, system_key=key).one()
        return str(acc.id)

    def assert_every_voucher_balances(self):
        self.db.expire_all()
        for v in self.db.query(Voucher).filter_by(society_id=self.society.id):
            assert sum(e.debit for e in v.entries) == sum(e.credit for e in v.entries), v.voucher_number

    def report(self, name):
        r = self.client.get(f"{A}/reports/{self.sid}/{name}", headers=self.h)
        assert r.status_code == 200, r.text
        return r.json()

    def report_row(self, name, label):
        """The amounts of the statement rows with this label, and the side each sits on."""
        rep = self.report(name)
        return [(side["title"], D(str(r["amounts"][0]))) for side in rep["sides"] for sec in side["sections"]
                for r in sec["rows"] if r["label"] == label]

    # ── levy ─────────────────────────────────────────────────────────────────
    def levy(self, ledger_id=None, works="200000"):
        body = {"title": "Terrace repairs", "works_cost": works, "other_cost": "0", "contingency_pct": "0",
                "professional_pct": "0", "fund_available": "0", "basis": "equal", "instalment_count": 1,
                "first_due_on": str(TODAY)}
        if ledger_id:
            body["credit_ledger_id"] = ledger_id
        r = self.client.post(P, headers=self.admin, json=body)
        assert r.status_code == 201, r.text
        plan = r.json()
        r = self.client.post(f"{P}/{plan['id']}/approve", headers=self.admin,
                             json={"approved_on": str(TODAY), "approval_reference": "SGM 1"})
        assert r.status_code == 200, r.text
        return plan["id"]

    def post_levy(self, plan_id, **body):
        return self.client.post(f"{P}/{plan_id}/post", headers=self.admin, json=body or None)

    def extra(self, flat=0, title="Terrace repairs", amount="500.00", **kw):
        return self.client.post(f"{B}/flat-charges", headers=self.h, json={
            "society_id": self.sid, "flat_id": str(self.flats[flat].id), "kind": "extra", "title": title,
            "reason": "Resolved at the general body meeting", "amount": amount, "effective_date": str(TODAY), **kw})


# ── D1: Special Levy ──────────────────────────────────────────────────────────
def test_a_two_lakh_levy_for_a_fund_is_credited_to_the_fund_and_not_to_income(client, db):
    s = Soc(client, db, "l1").maintenance()
    fund, other = s.ledger("Major Repair Fund"), s.ledger("Other Charges Recovered")
    plan = s.levy(fund)
    r = s.post_levy(plan)
    assert r.status_code == 200, r.text
    cycle = s.cycle("Levy")
    s.run(cycle)

    assert s.net_credit(fund) == D("200000") and s.net_credit(other) == 0
    assert s.net_credit(s.system_ledger("members_dues")) == D("-202000")       # Dr Members' Dues: levy + maintenance
    line, = [li for li in s.lines(cycle).values() if li.flat_charge_id]
    assert str(line.credit_ledger_id) == fund and line.total == D("100000")
    s.assert_every_voucher_balances()
    assert s.report("trial-balance")["balanced"] is True
    assert s.report("balance-sheet")["balanced"] is True
    assert [amount for _, amount in s.report_row("balance-sheet", "Major Repair Fund")] == [D("200000")]
    assert s.report_row("income-expenditure", "Major Repair Fund") == []
    assert s.report_row("income-expenditure", "Other Charges Recovered") == []


def test_a_levy_that_is_operating_income_is_credited_to_that_income_ledger(client, db):
    s = Soc(client, db, "l2").maintenance()
    income, fund = s.ledger("Other Charges Recovered"), s.ledger("Major Repair Fund")
    assert s.post_levy(s.levy(income)).status_code == 200
    s.run(s.cycle("Levy"))
    assert s.net_credit(income) == D("200000") and s.net_credit(fund) == 0
    assert [amount for _, amount in s.report_row("income-expenditure", "Other Charges Recovered")] == [D("200000")]


def test_a_levy_without_a_ledger_cannot_be_posted_until_one_is_chosen(client, db):
    s = Soc(client, db, "l3")
    plan = s.levy()
    r = s.post_levy(plan)
    assert r.status_code == 422 and "what this levy is for" in r.json()["detail"]
    assert db.query(FlatCharge).filter_by(society_id=s.society.id).count() == 0
    fund = s.ledger("Sinking Fund")
    assert s.post_levy(plan, credit_ledger_id=fund).status_code == 200
    assert {str(c.credit_ledger_id) for c in db.query(FlatCharge).filter_by(society_id=s.society.id)} == {fund}


def test_a_levy_ledger_must_be_a_fund_or_income_ledger_of_the_same_society(client, db):
    s, rival = Soc(client, db, "l4"), Soc(client, db, "l4x")
    theirs = rival.ledger("Sinking Fund")
    bank = s.system_ledger("bank")
    plan = s.levy()
    for bad in (theirs, bank):
        assert s.post_levy(plan, credit_ledger_id=bad).status_code == 422
    body = {"title": "X", "works_cost": "1000", "other_cost": "0", "contingency_pct": "0", "professional_pct": "0",
            "fund_available": "0", "basis": "equal", "instalment_count": 1, "first_due_on": str(TODAY),
            "credit_ledger_id": theirs}
    assert client.post(P, headers=s.admin, json=body).status_code == 422
    assert client.get(f"{B}/credit-ledgers/{rival.sid}", headers=s.h).status_code == 403


def test_the_ledger_is_fixed_once_part_of_the_levy_is_on_a_bill(client, db):
    s = Soc(client, db, "l5").maintenance()
    fund = s.ledger("Sinking Fund")
    plan = s.levy(fund)
    assert s.post_levy(plan).status_code == 200
    s.run(s.cycle("Levy"))
    r = s.post_levy(plan, credit_ledger_id=s.ledger("Major Repair Fund"))
    assert r.status_code == 409 and "already on bills" in r.json()["detail"]
    assert s.post_levy(plan).status_code == 200                                   # same ledger: safe to repeat


def test_receipt_and_cancellation_of_a_levy_bill(client, db):
    s = Soc(client, db, "l6").maintenance()
    fund, dues = s.ledger("Sinking Fund"), None
    assert s.post_levy(s.levy(fund)).status_code == 200
    cycle = s.cycle("Levy")
    s.run(cycle)
    dues = s.system_ledger("members_dues")
    paid, unpaid = (next(b for b in s.bills(cycle) if b.flat_id == f.id) for f in s.flats)
    r = client.post(f"{B}/payments", headers=s.h, json={
        "bill_id": str(paid.id), "flat_id": str(paid.flat_id), "amount": "100000", "payment_date": str(TODAY),
        "payment_mode": "cash"})
    assert r.status_code == 201, r.text
    assert s.net_credit(fund) == D("200000")                                       # a receipt doesn't move the fund
    assert s.net_credit(dues) == D("-102000")                                     # less the 1,00,000 received

    assert paid.total_amount == unpaid.total_amount == D("101000")
    r = client.post(f"{B}/bills/{unpaid.id}/cancel", json={"reason": "Raised in error"}, headers=s.admin)
    assert r.status_code == 200, r.text
    assert s.net_credit(fund) == D("100000")                                      # reversed from the same ledger
    assert s.net_credit(dues) == D("-1000")
    assert s.report("trial-balance")["balanced"] is True
    s.assert_every_voucher_balances()


# ── D2: additional charges ───────────────────────────────────────────────────
def test_an_additional_charge_goes_to_the_ledger_chosen_for_it_whatever_it_is_called(client, db):
    s = Soc(client, db, "x1").maintenance()
    fund, income = s.ledger("Major Repair Fund"), s.ledger("Other Charges Recovered")
    assert s.extra(title="Lobby work", credit_ledger_id=fund).status_code == 201
    r = s.extra(title="Festival Fund", amount="200.00", credit_ledger_id=income)       # named like a fund, is income
    assert r.status_code == 201 and r.json()["credit_kind"] == "income"
    s.run(s.cycle("C1"))
    assert s.net_credit(fund) == D("500") and s.net_credit(income) == D("200")


def test_an_additional_charge_needs_a_ledger_of_this_society_and_a_fine_does_not(client, db):
    s, rival = Soc(client, db, "x2"), Soc(client, db, "x2x")
    r = s.extra()
    assert r.status_code == 422 and "Choose what this charge is for" in r.json()["detail"]
    assert s.extra(credit_ledger_id=rival.ledger("Sinking Fund")).status_code == 422
    assert s.extra(credit_ledger_id=s.system_ledger("members_dues")).status_code == 422
    r = client.post(f"{B}/flat-charges", headers=s.h, json={
        "society_id": s.sid, "flat_id": str(s.flats[0].id), "kind": "fine", "title": "Parking", "reason": "Visitor bay",
        "amount": "100", "effective_date": str(TODAY)})
    assert r.status_code == 201 and r.json()["credit_ledger_id"] is None


def test_the_same_charge_on_many_flats_credits_the_chosen_fund(client, db):
    s = Soc(client, db, "x3", flats=3).maintenance()
    body = {"society_id": s.sid, "kind": "extra", "title": "Painting", "reason": "AGM", "amount": "1000",
            "effective_date": str(TODAY), "flat_ids": [str(f.id) for f in s.flats]}
    assert client.post(f"{B}/flat-charges/bulk", headers=s.h, json=body).status_code == 422
    fund = s.ledger("Major Repair Fund")
    r = client.post(f"{B}/flat-charges/bulk", headers=s.h, json={**body, "credit_ledger_id": fund})
    assert r.status_code == 200, r.text
    s.run(s.cycle("C1"))
    assert s.net_credit(fund) == D("3000")


# ── D3: fund elements ────────────────────────────────────────────────────────
def _custom_element(s, name, **extra):
    r = s.client.post(f"{B}/elements", headers=s.admin, json={"society_id": s.sid, "name": name,
                                                              "category": "other", **extra})
    assert r.status_code == 201, r.text
    return r.json()


def _head_from(s, element, amount="300.00"):
    r = s.client.post(f"{B}/charges/from-elements", headers=s.h, json={
        "society_id": s.sid, "items": [{"element_id": element["id"], "amount": amount}]})
    assert r.status_code == 201, r.text
    return r.json()[0]


def test_a_fund_element_without_a_ledger_stops_the_bills_and_a_mapped_one_bills_to_the_fund(client, db):
    s = Soc(client, db, "e1")
    element = _custom_element(s, "Lift Replacement", is_fund_contribution=True)
    _head_from(s, element)
    cycle = s.cycle("C1")
    blockers = s.preview(cycle)["blockers"]
    assert len(blockers) == 1 and "Lift Replacement" in blockers[0]
    r = s.generate(cycle)
    assert r.status_code == 422 and "Lift Replacement" in r.json()["detail"]
    assert s.bills(cycle) == []

    fund = s.ledger("Major Repair Fund")
    r = client.patch(f"{B}/elements/{element['id']}", headers=s.admin, json={"credit_ledger_id": fund})
    assert r.status_code == 200, r.text
    assert s.preview(cycle)["blockers"] == []
    s.run(cycle)
    assert s.net_credit(fund) == D("600")


def test_an_element_is_not_a_fund_just_because_of_its_name(client, db):
    s = Soc(client, db, "e2")
    element = _custom_element(s, "Ganpati Fund")
    _head_from(s, element)
    cycle = s.cycle("C1")
    r = s.generate(cycle)
    assert r.status_code == 422 and "whether it is a fund" in r.json()["detail"]      # asked, not guessed
    assert client.patch(f"{B}/elements/{element['id']}", headers=s.admin,
                        json={"is_fund_contribution": False}).status_code == 200
    s.run(cycle)
    assert s.net_credit(s.ledger("Other Charges Recovered")) == D("600")


def test_element_ledger_choice_is_checked_and_needs_admin_or_committee(client, db):
    s, rival = Soc(client, db, "e3"), Soc(client, db, "e3x")
    element = _custom_element(s, "Lift Replacement", is_fund_contribution=True)
    url = f"{B}/elements/{element['id']}"
    income, fund = s.ledger("Other Charges Recovered"), s.ledger("Sinking Fund")
    assert client.patch(url, headers=s.admin, json={"credit_ledger_id": income}).status_code == 422
    assert client.patch(url, headers=s.admin, json={"credit_ledger_id": rival.ledger("Sinking Fund")}).status_code == 422
    assert client.patch(url, headers=s.admin, json={"is_fund_contribution": False, "credit_ledger_id": fund}).status_code == 422
    assert client.patch(url, headers=s.h, json={"credit_ledger_id": fund}).status_code == 403
    assert client.patch(url, headers=s.h, json={"name": "Lift"}).status_code == 200     # a manager still edits the rest


def test_standard_fund_and_maintenance_heads_keep_working(client, db):
    s = Soc(client, db, "e4")
    for code in ("sinking_fund", "repair_fund"):
        s.head(code, "100.00", element_id=s.element(code)["id"], basis="fixed")
    s.head("Maintenance", "2000.00")
    s.run(s.cycle("C1"))
    assert s.net_credit(s.system_ledger("sinking_fund")) == D("200")
    assert s.net_credit(s.system_ledger("repair_fund")) == D("200")
    assert s.net_credit(s.system_ledger("service_charges")) == D("4000")


# ── D4: the same charge twice ────────────────────────────────────────────────
def test_a_head_is_not_billed_twice_for_the_same_days_but_other_heads_and_periods_are(client, db):
    s = Soc(client, db, "d1")
    first_head = s.head("Maintenance", "2000.00")
    first = s.cycle("April")
    s.run(first)

    again = s.cycle("April again", start=TODAY + timedelta(days=29))          # shares the last day of April
    r = s.generate(again)
    assert r.status_code == 409, r.text
    assert "Maintenance" in r.json()["detail"] and "Already billed" in r.json()["detail"]
    assert any(b.startswith("Already billed") for b in s.preview(again)["blockers"])
    assert s.bills(again) == []

    nxt = s.cycle("May", start=TODAY + timedelta(days=30))
    s.run(nxt)                                                                 # a new period
    assert client.patch(f"{B}/charges/{first_head['id']}", headers=s.h, json={"is_active": False}).status_code == 200
    s.head("Water", "300.00", charge_type="water")
    s.run(s.cycle("April water"))                                             # same days, a different head
    s.assert_every_voucher_balances()


def test_removing_a_head_and_adding_it_again_does_not_get_round_the_check(client, db):
    s = Soc(client, db, "d2")
    head = s.head("Maintenance", "2000.00")
    s.run(s.cycle("April"))
    assert client.patch(f"{B}/charges/{head['id']}", headers=s.h, json={"is_active": False}).status_code == 200
    s.head("Maintenance", "2500.00")
    assert s.generate(s.cycle("April again")).status_code == 409


def test_a_recurring_charge_is_not_billed_twice_and_a_cancelled_bill_frees_its_period(client, db):
    s = Soc(client, db, "d3").maintenance()
    assert s.extra(title="Club fee", recurring=True, credit_ledger_id=s.ledger("Other Charges Recovered")).status_code == 201
    first = s.cycle("April")
    s.run(first)
    again = s.cycle("April again")
    r = s.generate(again)
    assert r.status_code == 409 and "Club fee" in r.json()["detail"]
    for bill in s.bills(first):
        assert client.post(f"{B}/bills/{bill.id}/cancel", json={"reason": "Wrong"}, headers=s.admin).status_code == 200
    assert s.generate(again).status_code == 200


# ── D5: effective dates ──────────────────────────────────────────────────────
@pytest.mark.parametrize("tag,dates,billed", [
    ("before", {"effective_from": 30}, False),           # starts the day after the cycle ends
    ("starts", {"effective_from": 29}, True),            # starts on its last day
    ("ended", {"effective_to": -1}, False),              # ended the day before it starts
    ("ends", {"effective_to": 0}, True),                 # ends on its first day
    ("within", {"effective_from": -5, "effective_to": 90}, True),
])
def test_a_head_is_billed_only_while_it_is_in_force(client, db, tag, dates, billed):
    s = Soc(client, db, f"f{tag}")
    s.head("Maintenance", "1000.00")
    head = s.head("Clubhouse", "500.00", **{k: str(TODAY + timedelta(days=v)) for k, v in dates.items()})
    assert {k: head[k] for k in dates} == {k: str(TODAY + timedelta(days=v)) for k, v in dates.items()}
    cycle = s.cycle("C1")
    pv = s.preview(cycle)
    previewed = {l["description"] for f in pv["flats"] for l in f["lines"]}
    assert ("Clubhouse" in previewed) is billed
    assert any("Clubhouse" in w and "not billed" in w for w in pv["warnings"]) is not billed
    s.run(cycle)
    assert set(s.lines(cycle)) == previewed


def test_effective_dates_leave_earlier_bills_alone_and_cannot_be_back_to_front(client, db):
    s = Soc(client, db, "f9")
    head = s.head("Maintenance", "1000.00")
    first = s.cycle("April")
    s.run(first)
    url = f"{B}/charges/{head['id']}"
    r = client.patch(url, headers=s.h, json={"effective_to": str(TODAY - timedelta(days=1))})
    assert r.status_code == 200, r.text
    assert [b.total_amount for b in s.bills(first)] == [D("1000.00")] * 2
    assert client.patch(url, headers=s.h, json={"effective_from": str(TODAY)}).status_code == 422
    r = client.patch(url, headers=s.h, json={"effective_to": None})              # cleared: in force again
    assert r.status_code == 200 and r.json()["effective_to"] is None


# ── A custom element's ledger, from the API to the books and back ────────────
def test_a_custom_fund_element_keeps_its_ledger_from_the_api_to_the_reversal(client, db):
    s = Soc(client, db, "p1")
    fund, other_fund = s.ledger("Major Repair Fund"), s.ledger("Sinking Fund")
    made = _custom_element(s, "Lift Replacement", is_fund_contribution=True, credit_ledger_id=fund)
    assert (made["is_fund_contribution"], made["credit_ledger_id"]) == (True, fund)      # sent back on create
    assert s.element(made["code"])["credit_ledger_id"] == fund                           # and on a later read
    db.expire_all()
    row = db.get(MaintenanceElement, UUID(made["id"]))
    assert (row.is_fund_contribution, str(row.credit_ledger_id)) == (True, fund)

    _head_from(s, made)
    cycle = s.cycle("C1")
    assert s.preview(cycle)["blockers"] == []
    s.run(cycle)
    assert str(s.lines(cycle)[made["name"]].credit_ledger_id) == fund
    assert s.net_credit(fund) == D("600")

    # remapping the element later moves new bills only
    assert client.patch(f"{B}/elements/{made['id']}", headers=s.admin,
                        json={"credit_ledger_id": other_fund}).status_code == 200
    assert str(s.lines(cycle)[made["name"]].credit_ledger_id) == fund
    bill = s.bills(cycle)[0]
    r = client.post(f"{B}/bills/{bill.id}/cancel", json={"reason": "Raised in error"}, headers=s.admin)
    assert r.status_code == 200, r.text
    assert s.net_credit(fund) == D("300") and s.net_credit(other_fund) == D("0")         # reversed where it went
    s.assert_every_voucher_balances()

    # clearing it leaves a fund with no ledger, which stops the next bills
    assert client.patch(f"{B}/elements/{made['id']}", headers=s.admin,
                        json={"credit_ledger_id": None}).status_code == 200
    r = s.generate(s.cycle("C2", start=TODAY + timedelta(days=30)))
    assert r.status_code == 422 and "no valid fund ledger" in r.json()["detail"]


@pytest.mark.parametrize("category", ["sinking_fund", "repair_fund"])
def test_a_custom_element_of_a_fund_type_needs_its_own_ledger_chosen(client, db, category):
    s = Soc(client, db, f"ct{category[0]}")
    element = _custom_element(s, "Tower B works", category=category)
    _head_from(s, element)
    cycle = s.cycle("C1")
    r = s.generate(cycle)
    assert r.status_code == 422 and "no valid fund ledger" in r.json()["detail"], r.text
    fund = s.ledger("Major Repair Fund")
    assert client.patch(f"{B}/elements/{element['id']}", headers=s.admin,
                        json={"credit_ledger_id": fund}).status_code == 200
    s.run(cycle)
    assert s.net_credit(fund) == D("600")


def test_a_closed_income_ledger_on_an_element_stops_the_bills(client, db):
    s = Soc(client, db, "cl")
    income = s.ledger("Other Charges Recovered")
    element = _custom_element(s, "Festival", is_fund_contribution=False, credit_ledger_id=income)
    _head_from(s, element)
    db.get(Account, UUID(income)).is_active = False
    db.commit()
    r = s.generate(s.cycle("C1"))
    assert r.status_code == 422 and "closed or missing" in r.json()["detail"], r.text


def test_saving_a_levy_draft_without_the_ledger_field_keeps_the_choice(client, db):
    s = Soc(client, db, "lv")
    fund = s.ledger("Sinking Fund")
    body = {"title": "Lift", "works_cost": "1000", "basis": "equal", "instalment_count": 1,
            "first_due_on": str(TODAY)}
    r = client.post(P, headers=s.admin, json={**body, "credit_ledger_id": fund})
    assert r.status_code == 201, r.text
    r = client.put(f"{P}/{r.json()['id']}", headers=s.admin, json=body)          # as an older app sends it
    assert r.status_code == 200 and r.json()["credit_ledger_id"] == fund, r.text


def test_an_unspecified_custom_other_element_has_to_be_classified(client, db):
    s = Soc(client, db, "p2")
    element = _custom_element(s, "Corpus")                              # nothing in the name, nothing said
    _head_from(s, element)
    cycle = s.cycle("C1")
    r = s.generate(cycle)
    assert r.status_code == 422 and "Corpus" in r.json()["detail"]
    income = s.ledger("Other Charges Recovered")
    assert client.patch(f"{B}/elements/{element['id']}", headers=s.admin,
                        json={"credit_ledger_id": income}).status_code == 200
    s.run(cycle)
    assert s.net_credit(income) == D("600")


# ── Heads typed by hand ──────────────────────────────────────────────────────
@pytest.mark.parametrize("tag,name,kind", [
    ("o", "Corpus", "other"), ("s", "Terrace", "special_assessment"), ("n", "Painting Fund", "maintenance")])
def test_a_hand_typed_head_that_does_not_say_what_it_is_stops_the_bills(client, db, tag, name, kind):
    s = Soc(client, db, f"h{tag}").maintenance()
    head = s.head(name, "250.00", charge_type=kind)
    cycle = s.cycle("C1")
    assert [b for b in s.preview(cycle)["blockers"] if name in b]
    r = s.generate(cycle)
    assert r.status_code == 422 and "Credit to" in r.json()["detail"]
    assert s.bills(cycle) == [] and s.net_credit(s.ledger("Other Charges Recovered")) == D("0")

    url, fund = f"{B}/charges/{head['id']}", s.ledger("Major Repair Fund")
    assert client.patch(url, headers=s.h, json={"credit_ledger_id": fund}).status_code == 403    # a manager may not
    r = client.patch(url, headers=s.admin, json={"credit_ledger_id": fund})
    assert r.status_code == 200 and r.json()["credit_ledger_id"] == fund, r.text
    assert client.patch(url, headers=s.h, json={"default_amount": "300", "credit_ledger_id": fund}).status_code == 200
    s.run(cycle)
    assert s.net_credit(fund) == D("600")


def test_a_hand_typed_income_head_bills_to_the_income_ledger_chosen_for_it(client, db):
    s = Soc(client, db, "hi")
    income = s.ledger("Other Charges Recovered")
    r = _charge(client, s.admin, s.sid, name="Festival Fund", amount="100.00", charge_type="other",
                credit_ledger_id=income)
    assert r.status_code == 201 and r.json()["credit_ledger_id"] == income, r.text
    s.run(s.cycle("C1"))
    assert s.net_credit(income) == D("200")


def test_a_charge_head_ledger_is_checked(client, db):
    s, rival = Soc(client, db, "hc"), Soc(client, db, "hcx")
    element = s.element("sinking_fund")
    income = s.ledger("Other Charges Recovered")
    for body in ({"element_id": element["id"], "credit_ledger_id": income},          # the element decides
                 {"charge_type": "sinking_fund", "credit_ledger_id": income},        # a fund type needs a fund
                 {"charge_type": "other", "credit_ledger_id": rival.ledger("Sinking Fund")}):
        r = _charge(client, s.admin, s.sid, name="X", amount="10", **body)
        assert r.status_code == 422, (body, r.text)


# ── Additional charges entered before a ledger had to be chosen ──────────────
def test_an_unclassified_additional_charge_stops_the_bills_until_a_ledger_is_chosen(client, db):
    s = Soc(client, db, "u1").maintenance()
    old = FlatCharge(society_id=s.society.id, flat_id=s.flats[0].id, kind=FlatChargeKind.EXTRA, title="Terrace",
                     reason="Before the upgrade", amount=D("500"), effective_date=TODAY, recurring=False)
    db.add(old)
    db.commit()
    charge_id = str(old.id)
    listed = client.get(f"{B}/flat-charges/society/{s.sid}", headers=s.h).json()
    assert [c["needs_ledger"] for c in listed] == [True]
    cycle = s.cycle("C1")
    assert [b for b in s.preview(cycle)["blockers"] if "Terrace" in b]
    r = s.generate(cycle)
    assert r.status_code == 422 and "Terrace" in r.json()["detail"] and s.bills(cycle) == []

    fund = s.ledger("Sinking Fund")
    r = client.post(f"{B}/flat-charges/{charge_id}/ledger", headers=s.h, json={"credit_ledger_id": fund})
    assert r.status_code == 200 and r.json()["needs_ledger"] is False, r.text
    s.run(cycle)
    assert s.net_credit(fund) == D("500")
    r = client.post(f"{B}/flat-charges/{charge_id}/ledger", headers=s.h, json={"credit_ledger_id": fund})
    assert r.status_code == 409                                                       # on a bill now


def test_fines_and_charges_from_other_modules_need_no_choice(client, db):
    s = Soc(client, db, "u2").maintenance()
    common = dict(society_id=s.society.id, flat_id=s.flats[0].id, reason="r", effective_date=TODAY, recurring=False)
    fine = FlatCharge(kind=FlatChargeKind.FINE, title="Parking", amount=D("100"), **common)
    booking = FlatCharge(kind=FlatChargeKind.EXTRA, title="Hall booking", amount=D("200"),
                         charge_type=ChargeType.AMENITIES, source_type="amenity_booking", source_id=uuid4(), **common)
    db.add_all([fine, booking])
    db.commit()
    assert client.post(f"{B}/flat-charges/{fine.id}/ledger", headers=s.h,
                       json={"credit_ledger_id": s.ledger("Sinking Fund")}).status_code == 409
    cycle = s.cycle("C1")
    assert s.preview(cycle)["blockers"] == []
    s.run(cycle)
    assert s.net_credit(s.system_ledger("fines_penalties")) == D("100")


# ── Bills made before the upgrade, not yet issued ────────────────────────────
def _as_made_before_the_upgrade(db, bills):
    for bill in bills:
        for li in bill.line_items:
            li.credit_ledger_id = li.charge_config_id = li.flat_charge_id = None
    db.commit()


def _books(db, s):
    """Every voucher of the society with its entries, to show that some of them did not change."""
    db.expire_all()
    return {str(v.id): (v.voucher_number, v.is_cancelled,
                        sorted((str(e.account_id), e.debit, e.credit) for e in v.entries))
            for v in db.query(Voucher).filter_by(society_id=s.society.id)}


def test_an_old_bill_paid_without_being_issued_is_not_posted_unclassified(client, db):
    s = Soc(client, db, "d4").maintenance()
    fund = s.ledger("Sinking Fund")
    r = s.extra(title="Terrace", credit_ledger_id=fund)
    cycle = s.cycle("C1")
    assert s.generate(cycle).status_code == 200
    _as_made_before_the_upgrade(db, s.bills(cycle))
    db.get(FlatCharge, UUID(r.json()["id"])).credit_ledger_id = None
    db.commit()
    bill = next(b for b in s.bills(cycle) if b.flat_id == s.flats[0].id)
    number, bill_id = bill.invoice_number, str(bill.id)
    r = client.post(f"{B}/payments", headers=s.h, json={
        "bill_id": bill_id, "amount": "100", "payment_mode": "cash", "payment_date": str(TODAY)})
    assert r.status_code == 201, r.text

    r = client.post(f"{A}/sync/{s.sid}", headers=s.h)
    assert r.status_code == 200 and number in r.text, r.text
    assert s.net_credit(s.ledger("Other Charges Recovered")) == D("0")

    # cancelling gives the payment back as credit, and the bill can then be made again
    r = client.post(f"{B}/bills/{bill_id}/cancel", json={"reason": "To classify"}, headers=s.admin)
    assert r.status_code == 200, r.text
    r = client.post(f"{B}/flat-charges/{db.query(FlatCharge.id).filter_by(society_id=s.society.id).scalar()}/ledger",
                    headers=s.h, json={"credit_ledger_id": fund})
    assert r.status_code == 200, r.text
    r = client.post(f"{B}/cycles/{cycle}/regenerate-bills", headers=s.h)
    assert r.status_code == 200, r.text
    assert client.post(f"{B}/cycles/{cycle}/issue-all", headers=s.h).status_code == 200
    assert s.net_credit(fund) == D("500")
    s.assert_every_voucher_balances()


def test_an_old_unissued_bill_with_a_charge_from_another_module_still_issues(client, db):
    s = Soc(client, db, "d5").maintenance()
    db.add(FlatCharge(society_id=s.society.id, flat_id=s.flats[0].id, kind=FlatChargeKind.EXTRA, title="Hall booking",
                      reason="r", amount=D("200"), effective_date=TODAY, recurring=False, source_type="amenity_booking",
                      source_id=uuid4()))
    db.commit()
    cycle = s.cycle("C1")
    assert s.generate(cycle).status_code == 200
    _as_made_before_the_upgrade(db, s.bills(cycle))
    r = client.post(f"{B}/cycles/{cycle}/issue-all", headers=s.h)
    assert r.status_code == 200, r.text
    assert s.net_credit(s.ledger("Other Charges Recovered")) == D("200")


def test_an_old_unissued_bill_with_an_unclassified_line_is_not_posted(client, db):
    s = Soc(client, db, "d1").maintenance()
    s.extra(title="Terrace", credit_ledger_id=s.ledger("Sinking Fund"))
    cycle = s.cycle("C1")
    assert s.generate(cycle).status_code == 200
    _as_made_before_the_upgrade(db, s.bills(cycle))
    r = client.post(f"{B}/cycles/{cycle}/issue-all", headers=s.h)
    assert r.status_code == 422 and "Terrace" in r.json()["detail"], r.text
    assert db.query(Voucher).filter_by(society_id=s.society.id).count() == 0

    r = client.post(f"{B}/cycles/{cycle}/regenerate-bills", headers=s.h)
    assert r.status_code == 200, r.text
    assert client.post(f"{B}/cycles/{cycle}/issue-all", headers=s.h).status_code == 200
    assert s.net_credit(s.ledger("Sinking Fund")) == D("500")


def test_an_old_unissued_bill_with_only_ordinary_heads_still_issues(client, db):
    s = Soc(client, db, "d2").maintenance()
    s.head("sinking", "100.00", element_id=s.element("sinking_fund")["id"], basis="fixed")
    cycle = s.cycle("C1")
    assert s.generate(cycle).status_code == 200
    _as_made_before_the_upgrade(db, s.bills(cycle))
    assert client.post(f"{B}/cycles/{cycle}/issue-all", headers=s.h).status_code == 200
    assert s.net_credit(s.system_ledger("sinking_fund")) == D("200")


def test_charges_already_on_an_old_unissued_bill_can_be_classified_and_regenerated(client, db):
    s = Soc(client, db, "d3").maintenance()
    fund = s.ledger("Sinking Fund")
    earlier = s.cycle("C0", start=TODAY - timedelta(days=60))
    s.run(earlier)
    _as_made_before_the_upgrade(db, s.bills(earlier))
    issued = _books(db, s)
    plan = s.levy(fund)
    assert s.post_levy(plan).status_code == 200
    r = s.extra(title="Gate repair", credit_ledger_id=fund)
    cycle = s.cycle("C1")
    assert s.generate(cycle).status_code == 200
    # as the data stands after the upgrade: the bill, the charges and the plan carry no ledger
    _as_made_before_the_upgrade(db, s.bills(cycle))
    for fc in db.query(FlatCharge).filter_by(society_id=s.society.id):
        fc.credit_ledger_id = None
    db.get(LevyPlan, UUID(plan)).credit_ledger_id = None
    db.commit()

    listed = client.get(f"{B}/flat-charges/society/{s.sid}", headers=s.h).json()
    assert {c["needs_ledger"] for c in listed if c["title"] == "Gate repair"} == {True}
    assert s.post_levy(plan, credit_ledger_id=fund).status_code == 200
    charge_id = r.json()["id"]
    r = client.post(f"{B}/flat-charges/{charge_id}/ledger", headers=s.h, json={"credit_ledger_id": fund})
    assert r.status_code == 200, r.text
    assert client.post(f"{B}/cycles/{cycle}/issue-all", headers=s.h).status_code == 422       # the old lines still
    r = client.post(f"{B}/cycles/{cycle}/regenerate-bills", headers=s.h)
    assert r.status_code == 200, r.text
    assert client.post(f"{B}/cycles/{cycle}/issue-all", headers=s.h).status_code == 200
    assert s.net_credit(fund) == D("200500")
    # once issued, it is settled
    r = client.post(f"{B}/flat-charges/{charge_id}/ledger", headers=s.h, json={"credit_ledger_id": fund})
    assert r.status_code == 409

    bill = next(b for b in s.bills(cycle) if b.flat_id == s.flats[0].id)        # the flat with both charges
    r = client.post(f"{B}/bills/{bill.id}/cancel", json={"reason": "Raised in error"}, headers=s.admin)
    assert r.status_code == 200, r.text
    assert s.net_credit(fund) == D("100000")                                    # less its 1,00,000 levy and 500
    s.assert_every_voucher_balances()
    assert {k: v for k, v in _books(db, s).items() if k in issued} == issued    # what was issued before is as it was
