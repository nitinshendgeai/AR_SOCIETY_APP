"""The Accounts Agent's accounting skill: an entry in the person's own words is sorted into the right accounting entry,
or the agent asks the one thing it needs, or says where it belongs — and nothing it drafts is ever outside the books'
own rules."""
from datetime import date
from decimal import Decimal
from uuid import UUID

import pytest
from fastapi import HTTPException

from app.modules.accounts.models.accounts import Voucher
from app.modules.accounts_agent.assist import accounting_skill as skill, entries
from app.modules.accounts_agent.services.engine import get_settings
from tests.accounts_agent.legal_helpers import LRig

API = "/api/v1/accounts-agent"
D = Decimal


@pytest.fixture
def rig(db):
    return LRig(db, "skl")


def draft(rig, db, body, save=False):
    return entries.draft(db, rig.sid, rig.admin["user"], body, get_settings(db, rig.sid), save=save)


def lines(out):
    return [(l["account"], l["debit"], l["credit"]) for l in out["lines"]]


def names(rig, *keys):
    return [rig.chart[k].name for k in keys]


# ── Recognising the entry (no database, no AI) ─────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("text,key", [
    ("Bought a new printer for the office, 18500", "capital_purchase"),
    ("Purchased 4 new chairs for the committee room", "capital_purchase"),
    ("Installed a new water pump 45000", "capital_purchase"),
    ("Paid 20000 advance to ABC Lift Services", "vendor_advance"),
    ("Paid insurance premium for next year 24000", "prepaid_expense"),
    ("Deposited TDS challan for October 6200", "tds_deposit"),
    ("Paid GST challan on the portal 9000", "gst_deposit"),
    ("Refunded 10000 security deposit to the tenant of A-101", "deposit_refund"),
    ("Refunded 3000 excess maintenance to A-101", "member_refund"),
    ("Paid loan instalment 50000 to the bank", "loan_repayment"),
    ("Paid lift overhaul 120000 from the sinking fund", "fund_expense"),
    ("Booked a fixed deposit of 500000", "fd_investment"),
    ("Received savings bank interest 1850", "bank_interest"),
    ("Received FD interest 32400", "fd_interest"),
    ("FD matured, received 541000 in the bank", "fd_maturity"),
    ("Received 10000 security deposit from the tenant of A-101", "deposit_received"),
    ("Received 500 share money from new member", "share_capital"),
    ("Loan of 1000000 received from the bank", "loan_received"),
    ("Vendor returned 5000 of the advance", "advance_returned"),
    ("Withdrew 10000 cash from the bank", "cash_withdrawal"),
    ("Deposited 25000 cash in the bank", "cash_deposit"),
    ("Gave 5000 to petty cash", "petty_cash_topup"),
    ("Provide 15000 for audit fees, not yet paid", "accrual_provision"),
    ("Charge depreciation for the year", "depreciation"),
    ("Write off the arrears of A-101", "write_off"),
    # Marathi and Hindi
    ("कर्जाचा हप्ता 40000 भरला", "loan_repayment"),
    ("नवीन पंप खरेदी केला 25000", "capital_purchase"),
    ("बँकेतून रोख काढले 10000", "cash_withdrawal"),
    ("रोख 25000 बँकेत जमा केली", "cash_deposit"),
])
def test_the_description_is_recognised(text, key):
    found = skill.candidates(text)
    assert found and found[0][0] == key, found


@pytest.mark.parametrize("text", [
    "Paid 4500 for lift AMC",                       # a service contract is an expense, not a purchase
    "Repaired the water pump 3500",                 # a repair is an expense
    "Bought stationery 450",                        # a consumable is an expense
    "Paid new vendor bill for computer repair",     # 'new' and 'computer', but it is a repair
    "Received maintenance advance from A-101",      # a member's advance is not a vendor advance
    "Paid electricity bill 8450",
])
def test_ordinary_or_look_alike_entries_are_not_mistaken_for_a_special_one(text):
    assert skill.candidates(text) == []


def test_a_security_deposit_received_is_not_cash_deposited_in_the_bank():
    found = skill.candidates("Received security deposit in cash 5000")
    assert [k for k, _ in found] == ["deposit_received"]


@pytest.mark.parametrize("text,ledger,kind", [
    ("Paid 450 for stationery", "printing_stationery", "payment"),
    ("Paid the electrician 1200", "repairs_electrical", "payment"),
    ("Paid auditor fees 15000", "audit_fees", "payment"),
    ("Paid salary to the manager 25000", "salaries", "payment"),
    ("Paid MSEDCL common electricity bill", "electricity", "payment"),
    ("Paid for tea at the AGM", "meeting_expenses", "payment"),
    ("hall rent 8000", "hall_booking", "receipt"),
])
def test_an_ordinary_entry_is_sorted_to_its_ledger_by_the_words(text, ledger, kind):
    assert skill.ledger_key_from_words(text, kind) == ledger


def test_every_example_in_the_playbook_is_recognised_as_its_own_entry_type():
    plain = {"expense_payment", "income_receipt"}
    for t in skill.TREATMENTS.values():
        found = skill.candidates(t.example)
        if t.key in plain:
            assert not found, (t.key, found)
        else:
            assert found and found[0][0] == t.key, (t.key, t.example, found)


# ── Every entry the skill drafts is a valid, balanced entry the books accept ───────────────────────────────────────

ANSWERS = {"loan_repayment": {"interest": "12000"}, "fd_maturity": {"interest": "41000"},
           "member_refund": {}, "accrual_provision": {}}


@pytest.mark.parametrize("key", [k for k, t in skill.TREATMENTS.items() if t.kind in skill.KINDS and k not in ("expense_payment", "income_receipt")])
def test_every_entry_type_drafts_a_balanced_voucher_the_books_accept(rig, db, key):
    t = skill.TREATMENTS[key]
    flat = rig.flat_rows[0]
    text = t.example.replace("A-101", f"A-{flat.flat_number}")
    before = db.query(Voucher).filter(Voucher.society_id == rig.sid).count()
    out = draft(rig, db, {"text": text, "amount": "50000", "answers": ANSWERS.get(key, {})}, save=True)
    assert out["saved"] is True, out
    assert out["voucher_type"] == t.kind and out["skill"]["key"] == key and out["skill"]["accounting"].startswith("Dr ")
    debit = sum(D(l["debit"]) for l in out["lines"])
    credit = sum(D(l["credit"]) for l in out["lines"])
    assert debit == credit == D("50000.00")
    v = db.query(Voucher).filter(Voucher.id == UUID(out["voucher_id"])).one()
    assert v.approval_status == "pending" and v.voucher_type == t.kind          # it counts only after someone approves it
    assert db.query(Voucher).filter(Voucher.society_id == rig.sid).count() == before + 1


# ── What each entry type books ─────────────────────────────────────────────────────────────────────────────────────

def test_buying_an_asset_is_capitalised_not_expensed(rig, db):
    out = draft(rig, db, {"text": "Bought a new printer for the office", "amount": "18500"})
    assert lines(out) == [(rig.chart["office_equipment"].name, "18500.00", "0.00"), (rig.chart["bank"].name, "0.00", "18500.00")]
    assert out["skill"]["name"] == "Purchase of an asset" and any("Depreciation" in c for c in out["skill"]["cautions"])
    # a pump is plant & machinery, a chair is furniture
    assert draft(rig, db, {"text": "Installed a new water pump", "amount": "45000"})["lines"][0]["account"] == rig.chart["plant_machinery"].name
    assert draft(rig, db, {"text": "Purchased new chairs", "amount": "9000"})["lines"][0]["account"] == rig.chart["furniture"].name


def test_an_asset_of_an_unknown_kind_is_asked_for(rig, db):
    out = draft(rig, db, {"text": "Bought equipment for the gym", "amount": "30000", "treatment": "capital_purchase"})
    q = out["questions"]["questions"][0]
    assert out["lines"] == [] and q["id"] == "asset" and {o["value"] for o in q["options"]} >= {"office_equipment", "furniture"}
    out = draft(rig, db, {"text": "Bought equipment for the gym", "amount": "30000", "treatment": "capital_purchase",
                          "answers": {"asset": "plant_machinery"}})
    assert out["lines"][0]["account"] == rig.chart["plant_machinery"].name


def test_an_advance_is_an_asset_not_an_expense_and_does_not_settle_bills(rig, db):
    ven = rig.vendor("ABC Lifts")
    out = draft(rig, db, {"text": "Paid advance to ABC Lifts", "amount": "20000", "vendor_id": str(ven.id)})
    assert out["lines"][0]["account"] == rig.chart["advances"].name and "redirect" not in out


def test_tds_and_gst_paid_to_the_government_clear_the_liability(rig, db):
    out = draft(rig, db, {"text": "Deposited TDS challan for October", "amount": "6200"})
    assert out["lines"][0]["account"] == rig.chart["tds_payable"].name
    assert draft(rig, db, {"text": "Paid GST challan on the portal", "amount": "9000"})["lines"][0]["account"] == rig.chart["gst_payable"].name


def test_a_returned_deposit_clears_the_deposit_not_an_expense(rig, db):
    out = draft(rig, db, {"text": "Refunded security deposit to the tenant", "amount": "10000"})
    assert out["lines"][0]["account"] == rig.chart["member_deposits"].name
    out = draft(rig, db, {"text": "Refunded the clubhouse booking deposit", "amount": "5000"})
    assert out["lines"][0]["account"] == rig.chart["amenity_deposits"].name


def test_a_refund_to_a_member_comes_out_of_that_flats_account(rig, db):
    flat = rig.flat_rows[0]
    out = draft(rig, db, {"text": f"Refunded excess maintenance to A-{flat.flat_number}", "amount": "3000"}, save=True)
    assert out["lines"][0]["account"] == rig.chart["members_dues"].name and out["saved"]
    no_flat = draft(rig, db, {"text": "Refunded excess maintenance to a member", "amount": "3000"})
    q = no_flat["questions"]["questions"][0]
    assert no_flat["lines"] == [] and q["id"] == "flat" and q["kind"] == "text"
    again = draft(rig, db, {"text": "Refunded excess maintenance to a member", "amount": "3000",
                            "answers": {"flat": f"A-{flat.flat_number}"}})
    assert again["lines"][0]["account"] == rig.chart["members_dues"].name


def test_a_loan_instalment_splits_principal_and_interest(rig, db):
    ask = draft(rig, db, {"text": "Paid loan instalment", "amount": "50000"})
    q = ask["questions"]["questions"][0]
    assert ask["lines"] == [] and q["id"] == "interest" and q["kind"] == "amount" and q["default"] == "0"
    out = draft(rig, db, {"text": "Paid loan instalment", "amount": "50000", "answers": {"interest": "12000"}})
    assert lines(out) == [(rig.chart["loans"].name, "38000.00", "0.00"), (rig.chart["interest_on_loans"].name, "12000.00", "0.00"),
                          (rig.chart["bank"].name, "0.00", "50000.00")]
    only = draft(rig, db, {"text": "Paid loan instalment", "amount": "50000", "answers": {"interest": "0"}})
    assert [l["account"] for l in only["lines"]] == [rig.chart["loans"].name, rig.chart["bank"].name]
    with pytest.raises(HTTPException):
        draft(rig, db, {"text": "Paid loan instalment", "amount": "50000", "answers": {"interest": "60000"}})


def test_spending_from_a_fund_is_charged_to_that_fund(rig, db):
    out = draft(rig, db, {"text": "Paid lift overhaul from the sinking fund", "amount": "120000"})
    assert out["lines"][0]["account"] == rig.chart["sinking_fund"].name
    assert any("resolution" in c for c in out["skill"]["cautions"])
    generic = draft(rig, db, {"text": "Paid roof repair out of fund", "amount": "90000"})
    q = generic["questions"]["questions"][0]
    assert generic["lines"] == [] and q["id"] == "fund" and "sinking_fund" in {o["value"] for o in q["options"]}
    assert draft(rig, db, {"text": "Paid roof repair out of fund", "amount": "90000",
                           "answers": {"fund": "major_repair_fund"}})["lines"][0]["account"] == rig.chart["major_repair_fund"].name


def test_a_fixed_deposit_made_and_matured(rig, db):
    assert draft(rig, db, {"text": "Booked a fixed deposit", "amount": "500000"})["lines"][0]["account"] == rig.chart["fixed_deposits"].name
    out = draft(rig, db, {"text": "FD matured, received in bank", "amount": "541000", "answers": {"interest": "41000"}})
    assert lines(out) == [(rig.chart["bank"].name, "541000.00", "0.00"), (rig.chart["fixed_deposits"].name, "0.00", "500000.00"),
                          (rig.chart["interest_fd"].name, "0.00", "41000.00")]
    assert draft(rig, db, {"text": "FD matured, received in bank", "amount": "541000"})["questions"]["questions"][0]["id"] == "interest"


def test_interest_deposits_and_capital_received(rig, db):
    assert draft(rig, db, {"text": "Received savings bank interest", "amount": "1850"})["lines"][1]["account"] == rig.chart["interest_sb"].name
    assert draft(rig, db, {"text": "Received FD interest", "amount": "32400"})["lines"][1]["account"] == rig.chart["interest_fd"].name
    dep = draft(rig, db, {"text": "Received security deposit from the tenant", "amount": "10000"})
    assert dep["lines"][1]["account"] == rig.chart["member_deposits"].name              # a liability, never income
    hall = draft(rig, db, {"text": "Received hall booking deposit", "amount": "5000"})
    assert hall["lines"][1]["account"] == rig.chart["amenity_deposits"].name
    assert draft(rig, db, {"text": "Received share money from new member", "amount": "500"})["lines"][1]["account"] == rig.chart["share_capital"].name
    loan = draft(rig, db, {"text": "Loan received from the bank", "amount": "1000000"})
    assert loan["lines"][1]["account"] == rig.chart["loans"].name and any("resolution" in c for c in loan["skill"]["cautions"])


def test_moving_money_between_cash_and_bank_is_a_contra_not_income_or_expense(rig, db):
    out = draft(rig, db, {"text": "Withdrew cash from the bank", "amount": "10000"}, save=True)
    assert out["voucher_type"] == "contra" and out["saved"]
    assert lines(out) == [(rig.chart["cash"].name, "10000.00", "0.00"), (rig.chart["bank"].name, "0.00", "10000.00")]
    out = draft(rig, db, {"text": "Deposited cash in the bank", "amount": "25000"})
    assert lines(out) == [(rig.chart["bank"].name, "25000.00", "0.00"), (rig.chart["cash"].name, "0.00", "25000.00")]
    out = draft(rig, db, {"text": "Gave money to petty cash", "amount": "5000"})
    assert lines(out) == [(rig.chart["petty_cash"].name, "5000.00", "0.00"), (rig.chart["bank"].name, "0.00", "5000.00")]


def test_an_expense_not_yet_paid_is_a_journal_with_no_money_moving(rig, db):
    out = draft(rig, db, {"text": "Provide for audit fees, not yet paid", "amount": "15000"}, save=True)
    assert out["voucher_type"] == "journal" and out["saved"]
    assert lines(out) == [(rig.chart["audit_fees"].name, "15000.00", "0.00"), (rig.chart["outstanding_expenses"].name, "0.00", "15000.00")]
    assert any("twice" in c for c in out["skill"]["cautions"])
    ask = draft(rig, db, {"text": "Provision for the year-end bill, not yet paid", "amount": "7000"})
    q = ask["questions"]["questions"][0]
    assert ask["lines"] == [] and q["id"] == "ledger_id" and q["options"]
    done = draft(rig, db, {"text": "Provision for the year-end bill, not yet paid", "amount": "7000",
                           "treatment": "accrual_provision", "answers": {"ledger_id": q["options"][0]["value"]}})
    assert done["voucher_type"] == "journal" and done["lines"][1]["account"] == rig.chart["outstanding_expenses"].name


def test_depreciation_and_write_offs_are_sent_where_they_belong(rig, db):
    out = draft(rig, db, {"text": "Charge depreciation for the year", "amount": "42000"})
    assert out["lines"] == [] and out["advice"]["route"] == "depreciation" and out["saved"] is False
    out = draft(rig, db, {"text": "Write off the arrears of A-101", "amount": "9000"})
    assert out["advice"]["route"] == "resolutions" and "resolution" in out["advice"]["message"].lower()


# ── Sorting an ordinary entry, and asking when it cannot ───────────────────────────────────────────────────────────

def test_an_ordinary_expense_is_sorted_to_a_ledger_from_the_words(rig, db):
    out = draft(rig, db, {"text": "Paid the electrician for the stair light", "amount": "1200"})
    assert out["voucher_type"] == "payment" and out["lines"][0]["account"] == rig.chart["repairs_electrical"].name
    assert any("sorted from your description" in b for b in out["basis"])
    assert out["skill"]["key"] == "expense_payment"
    stationery = draft(rig, db, {"text": "Paid for stationery", "amount": "450"})
    assert stationery["lines"][0]["account"] == rig.chart["printing_stationery"].name


def test_the_direction_is_read_from_the_words_when_the_person_does_not_say(rig, db):
    out = draft(rig, db, {"text": "hall rent from an outside party", "amount": "8000"})
    assert out["voucher_type"] == "receipt" and out["lines"][1]["account"] == rig.chart["hall_booking"].name
    ask = draft(rig, db, {"text": "5000 A-3 thing", "amount": "5000"})
    assert ask["lines"] == [] and ask["questions"]["questions"][0]["id"] == "treatment"


def test_a_ledger_the_agent_cannot_tell_is_offered_as_a_choice(rig, db):
    out = draft(rig, db, {"text": "Paid for something", "amount": "700", "voucher_type": "payment"})
    q = out["questions"]["questions"][0]
    assert out["lines"] == [] and q["id"] == "ledger_id" and len(q["options"]) >= 5
    ids = {o["value"] for o in q["options"]}
    assert str(rig.chart["bank"].id) not in ids and str(rig.chart["members_dues"].id) not in ids
    done = draft(rig, db, {"text": "Paid for something", "amount": "700", "voucher_type": "payment",
                           "answers": {"ledger_id": q["options"][0]["value"]}})
    assert done["voucher_type"] == "payment" and done["lines"][0]["account"] and "questions" not in done


def test_two_equally_likely_entry_types_are_asked_not_guessed(rig, db):
    out = draft(rig, db, {"text": "Received share money and a deposit from the new member", "amount": "5500"})
    q = out["questions"]["questions"][0]
    keys = {o["value"] for o in q["options"]}
    assert out["lines"] == [] and q["id"] == "treatment" and {"deposit_received", "share_capital"} <= keys
    done = draft(rig, db, {"text": "Received share money and a deposit from the new member", "amount": "5500",
                           "answers": {"treatment": "share_capital"}})
    assert done["lines"][1]["account"] == rig.chart["share_capital"].name


def test_the_person_can_name_the_entry_type_or_fall_back_to_an_ordinary_entry(rig, db):
    text = {"text": "Bought a new printer for the office", "amount": "18500"}
    asset = draft(rig, db, text)
    assert asset["skill"]["key"] == "capital_purchase"
    assert {"expense_payment"} <= {a["key"] for a in asset["skill"]["alternatives"]}
    plain = draft(rig, db, {**text, "treatment": "expense_payment", "ledger_id": str(rig.chart["office_expenses"].id)})
    assert plain["lines"][0]["account"] == rig.chart["office_expenses"].name and plain["skill"]["key"] == "expense_payment"
    with pytest.raises(HTTPException):
        draft(rig, db, {**text, "treatment": "no_such_entry"})
    with pytest.raises(HTTPException):                   # Receipt chosen, but a purchase is a payment
        draft(rig, db, {**text, "voucher_type": "receipt", "treatment": "capital_purchase"})


# ── What did not change ────────────────────────────────────────────────────────────────────────────────────────────

def test_a_members_payment_still_goes_to_billing_and_vendor_bills_still_settle_first(rig, db):
    flat = rig.flat_rows[0]
    out = draft(rig, db, {"text": f"received 3,500 cash from A-{flat.flat_number} for november"})
    assert out["redirect"]["kind"] == "member_receipt"
    ven = rig.vendor("Bill Co")
    from app.modules.vendor.models.vendor import VendorInvoice
    db.add(VendorInvoice(society_id=rig.sid, vendor_id=ven.id, invoice_number="BC-1", invoice_date=rig.today,
                         amount=D("9000"), total_amount=D("9000"), paid_amount=D("0"), is_paid=False))
    db.commit()
    out = draft(rig, db, {"text": "Bought a new printer from Bill Co", "amount": "9000", "vendor_id": str(ven.id)})
    assert out["redirect"]["kind"] == "vendor_bill_payment"              # a booked bill is settled, not bought again
    adv = draft(rig, db, {"text": "Paid advance to Bill Co", "amount": "9000", "vendor_id": str(ven.id)})
    assert adv["skill"]["key"] == "vendor_advance" and "redirect" not in adv


def test_a_ledger_chosen_by_the_person_still_makes_an_ordinary_entry(rig, db):
    out = draft(rig, db, {"text": "Paid 450", "amount": "450", "ledger_id": str(rig.chart["office_expenses"].id)})
    assert out["voucher_type"] == "payment" and out["lines"][0]["account"] == rig.chart["office_expenses"].name
    out = draft(rig, db, {"text": "Received 800", "amount": "800", "ledger_id": str(rig.chart["misc_income"].id)})
    assert out["voucher_type"] == "receipt" and out["lines"][1]["account"] == rig.chart["misc_income"].name


# ── The API ────────────────────────────────────────────────────────────────────────────────────────────────────────

def test_the_api_lists_the_entry_types_and_takes_answers(client, rig, db):
    h = rig.admin["headers"]
    r = client.get(f"{API}/entries/treatments", headers=h)
    assert r.status_code == 200
    items = r.json()["items"]
    assert {i["key"] for i in items} == set(skill.TREATMENTS) and all(i["example"] and i["summary"] for i in items)
    r = client.post(f"{API}/entries/draft", json={"text": "Paid loan instalment", "amount": "50000"}, headers=h)
    assert r.status_code == 200 and r.json()["questions"]["questions"][0]["id"] == "interest"
    r = client.post(f"{API}/entries/draft", json={"text": "Paid loan instalment", "amount": "50000",
                                                  "treatment": "loan_repayment", "answers": {"interest": "12000"}}, headers=h)
    assert r.status_code == 200 and len(r.json()["lines"]) == 3
    res_user = __import__("tests.conftest", fromlist=["make_user"]).make_user(db, "res@skl.com", role="Resident")
    res_user["user"].society_id = rig.sid
    db.commit()
    assert client.get(f"{API}/entries/treatments", headers=res_user["headers"]).status_code == 403


def test_the_word_cash_inside_petty_cash_does_not_make_the_bank_the_cash_box(rig, db):
    from_bank = draft(rig, db, {"text": "Gave 5000 to petty cash", "amount": "5000"})
    assert from_bank["lines"][1]["account"] == rig.chart["bank"].name
    from_cash = draft(rig, db, {"text": "Gave 2000 from the cash box to petty cash", "amount": "2000"})
    assert from_cash["lines"][1]["account"] == rig.chart["cash"].name


def test_a_repair_is_not_charged_to_the_repair_fund_unless_the_fund_is_named(rig, db):
    named = draft(rig, db, {"text": "Paid roof repair from the repair fund", "amount": "90000"})
    assert named["lines"][0]["account"] == rig.chart["repair_fund"].name
    loose = draft(rig, db, {"text": "Paid roof repair out of fund", "amount": "90000"})
    assert loose["lines"] == [] and loose["questions"]["questions"][0]["id"] == "fund"


def test_a_flat_written_with_its_wing_letter_is_found_and_a_receipt_naming_a_flat_goes_to_billing(rig, db):
    from app.models.wing import Wing
    from tests.conftest import make_flat
    wing = Wing(society_id=rig.sid, name="B Wing", code="B")
    db.add(wing)
    db.commit()
    flat = make_flat(db, wing.id, "B201")                     # the number already carries the wing: "B201"
    db.commit()
    out = draft(rig, db, {"text": "received 3500 from B-201 for november"})
    assert out["redirect"]["kind"] == "member_receipt" and out["redirect"]["flat_id"] == str(flat.id)
    refund = draft(rig, db, {"text": "Refunded excess maintenance to B-201", "amount": "2500"})
    assert refund["lines"][0]["account"] == rig.chart["members_dues"].name
    # a flat that exists nowhere is still a member's payment: Billing is where it is recorded, so the person is sent there
    other = draft(rig, db, {"text": "received 900 from Z-9 for november"})
    assert other["redirect"]["kind"] == "member_receipt" and other["redirect"]["flat_id"] is None
