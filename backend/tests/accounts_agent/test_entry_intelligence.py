"""Draft an Entry: the agent's reading, ledger recommendation, double-entry preview, duplicate and GST warnings, the record
kept for the approver, and learning from approved entries only. Claude is never called (the app's own reading is used).
Nothing here posts anything: every saved entry is a pending voucher until a different person approves it."""
import uuid
from datetime import timedelta
from decimal import Decimal

import pytest
from fastapi import HTTPException

from app.modules.accounts.models.accounts import Voucher
from app.modules.accounts.services.accounts_service import AccountsService
from app.modules.accounts_agent.assist import entries, entry_checks
from app.modules.accounts_agent.models.agent import AgentEntryDraft
from app.modules.accounts_agent.services.engine import get_settings
from app.modules.accounts_agent.services.learning import Profile
from tests.accounts_agent.legal_helpers import LRig

API = "/api/v1/accounts-agent"


@pytest.fixture
def rig(db):
    return LRig(db, "eint")


def draft(rig, body, save=False):
    return entries.draft(rig.db, rig.sid, rig.admin["user"], body, get_settings(rig.db, rig.sid), save=save)


def dated(rig, days_ago=2):
    d = rig.today - timedelta(days=days_ago)
    return d, f"{d.day} {d.strftime('%B')}"


# ── Reading the description (A) ─────────────────────────────────────────────────────────────────────────────────────

def test_a_payment_description_is_read_into_the_existing_fields(rig):
    vendor = rig.vendor("ABC Electricals")
    d, words = dated(rig)
    out = draft(rig, {"text": f"Paid ₹15,000 to ABC Electricals for lift repair through bank on {words}"})
    assert out["voucher_type"] == "payment" and out["amount"] == "15000.00" and out["voucher_date"] == str(d)
    assert out["vendor_id"] == str(vendor.id)
    f = out["read"]["fields"]
    assert f["amount"] == "15000" and f["voucher_type"] == "payment" and f["vendor"]["name"] == "ABC Electricals"
    assert f["voucher_date"] == str(d) and f["money_account"] == "bank"
    assert out["lines"][0]["account"] == rig.chart["lift_maintenance"].name       # the lift ledger, not guessed elsewhere
    assert out["saved"] is False and out["read"]["by"] == "the app"


def test_a_receipt_description_is_a_receipt_with_bank_debited(rig):
    out = draft(rig, {"text": "Received ₹8,000 hall rent from an outside party in cash"})
    assert out["voucher_type"] == "receipt" and out["amount"] == "8000.00"
    assert out["lines"][0]["account"] == rig.chart["cash"].name and out["lines"][0]["debit"] == "8000.00"
    assert out["lines"][1]["credit"] == "8000.00"
    assert out["balance"] == {"debit": "8000.00", "credit": "8000.00", "balanced": True}


def test_the_agent_decides_the_type_from_the_words_when_the_person_does_not_say(rig):
    assert draft(rig, {"text": "Paid 2,500 electrician for wiring"})["voucher_type"] == "payment"
    assert draft(rig, {"text": "Received 1,200 rent from hoarding"})["voucher_type"] == "receipt"


def test_cash_and_bank_are_picked_from_the_words_and_can_be_set_by_hand(rig):
    cash = draft(rig, {"text": "Paid 500 cash for stationery"})
    bank = draft(rig, {"text": "Paid 500 by UPI for stationery"})
    assert cash["lines"][1]["account"] == rig.chart["cash"].name and bank["lines"][1]["account"] == rig.chart["bank"].name
    by_hand = draft(rig, {"amount": "500", "ledger_id": rig.chart["office_expenses"].id, "money_account": "cash"})
    assert by_hand["lines"][1]["account"] == rig.chart["cash"].name


def test_a_date_written_as_day_and_month_is_not_taken_for_an_amount(rig):
    _, words = dated(rig)
    out = draft(rig, {"text": f"Paid 700 for stationery on {words}"})
    assert out["amount"] == "700.00" and not out["unclear"]


def test_a_vendor_is_found_by_gstin_and_by_full_name_and_never_guessed_between_two(rig):
    a, b = rig.vendor("ABC Electricals"), rig.vendor("ABC Electricals Pune")
    a.gst_number = "27ABCDE1234F1Z5"
    rig.db.commit()
    vs = entries._vendors(rig.db, rig.sid)
    assert entry_checks.match_vendor("paid 100 to 27ABCDE1234F1Z5", vs)[0] == str(a.id)
    assert entry_checks.match_vendor("paid 100 to ABC Electricals Pune", vs)[0] == str(b.id)       # the longest full name wins
    assert entry_checks.match_vendor("paid 100 to electricals", vs) == (None, None)               # a word is not a name


def test_a_resident_named_in_a_receipt_is_found_and_handed_to_billing(rig):
    out = draft(rig, {"text": "Received 5000 maintenance from A-101 by UPI"})
    assert out["redirect"]["kind"] == "member_receipt" and "101" in out["redirect"]["flat"]
    assert out["lines"] == [] and out["saved"] is False


def test_what_the_person_changed_from_the_agents_reading_is_listed(rig):
    out = draft(rig, {"text": "Paid 4,500 cash for lift repair", "amount": "5000", "money_account": "bank"})
    fields = {e["field"] for e in out["edits"]}
    assert {"amount", "bank / cash"} <= fields
    plain = draft(rig, {"text": "Paid 4,500 cash for lift repair", "amount": "4500", "money_account": "cash"})
    assert plain["edits"] == []


# ── Ledger recommendation (B) ───────────────────────────────────────────────────────────────────────────────────────

def test_the_recommended_ledger_comes_with_a_reason_a_confidence_and_alternatives(rig):
    rig.seed_history()
    out = draft(rig, {"amount": "6100", "vendor_id": rig.clean.id})
    s = out["ledger_suggestion"]
    assert s["ledger"] == "Housekeeping & Cleaning" and s["source"] == "vendor_history" and s["confidence"] in ("high", "medium")
    assert "4 of this vendor's 4 approved payments" in s["reason"]
    assert s["agent_recommended"]["ledger_id"] == s["ledger_id"] and len(s["alternatives"]) <= 3
    assert s["ledger_id"] not in {a["ledger_id"] for a in s["alternatives"]}


def test_a_ledger_the_person_chose_is_kept_and_the_agents_own_pick_is_shown_beside_it(rig):
    rig.seed_history()
    out = draft(rig, {"amount": "6100", "vendor_id": rig.clean.id, "ledger_id": rig.chart["office_expenses"].id})
    s = out["ledger_suggestion"]
    assert s["source"] == "user" and s["followed_recommendation"] is False
    assert s["agent_recommended"]["ledger"] == "Housekeeping & Cleaning"
    assert any(a["ledger"] == "Housekeeping & Cleaning" for a in s["alternatives"])
    assert out["edits"] == [{"field": "ledger", "agent": "Housekeeping & Cleaning", "you": rig.chart["office_expenses"].name}]
    assert out["lines"][0]["account"] == rig.chart["office_expenses"].name


@pytest.mark.parametrize("bad", ["bank", "members_dues", "housekeeping_inactive", "income_for_payment"])
def test_an_unsupported_or_inactive_ledger_is_rejected_not_swapped(rig, bad):
    if bad == "housekeeping_inactive":
        rig.chart["housekeeping"].is_active = False
        rig.db.commit()
        ledger = rig.chart["housekeeping"].id
    elif bad == "income_for_payment":
        ledger = rig.chart["misc_income"].id
    else:
        ledger = rig.chart[bad].id
    with pytest.raises(HTTPException) as e:
        draft(rig, {"amount": "100", "voucher_type": "payment", "ledger_id": ledger})
    assert e.value.status_code == 422


def test_another_societys_ledger_is_rejected(rig, db):
    other = LRig(db, "eint2")
    with pytest.raises(HTTPException) as e:
        draft(rig, {"amount": "100", "voucher_type": "payment", "ledger_id": other.chart["housekeeping"].id})
    assert e.value.status_code == 422


def test_an_inactive_ledger_is_never_recommended_from_history(rig):
    rig.seed_history()
    rig.chart["housekeeping"].is_active = False
    rig.db.commit()
    out = draft(rig, {"amount": "6100", "vendor_id": rig.clean.id, "voucher_type": "payment"})
    ids = {a["ledger_id"] for a in (out.get("ledger_suggestion") or {}).get("alternatives", [])}
    assert str(rig.chart["housekeeping"].id) not in ids
    if "questions" in out:                                            # nothing else fits: the agent asks
        assert str(rig.chart["housekeeping"].id) not in {o["value"] for o in out["questions"]["questions"][0]["options"]}
    else:
        assert out["lines"][0]["account"] != "Housekeeping & Cleaning"


def test_an_invalid_vendor_chosen_by_the_person_is_refused_not_dropped(rig, db):
    other = LRig(db, "eint3")
    with pytest.raises(HTTPException) as e:
        draft(rig, {"amount": "100", "vendor_id": other.vendor("Elsewhere").id, "ledger_id": rig.chart["office_expenses"].id})
    assert e.value.status_code == 422


# ── The double-entry preview (C) ────────────────────────────────────────────────────────────────────────────────────

def test_the_preview_is_balanced_with_totals_for_a_payment(rig):
    out = draft(rig, {"amount": "15000", "ledger_id": rig.chart["lift_maintenance"].id})
    assert out["balance"] == {"debit": "15000.00", "credit": "15000.00", "balanced": True}
    assert [(l["account"], l["debit"], l["credit"]) for l in out["lines"]] == [
        (rig.chart["lift_maintenance"].name, "15000.00", "0.00"), (rig.chart["bank"].name, "0.00", "15000.00")]


def test_an_unbalanced_entry_cannot_be_previewed_or_saved(rig):
    assert entry_checks.balance([{"debit": "100", "credit": "0"}, {"debit": "0", "credit": "90"}])["balanced"] is False
    assert entry_checks.balance([])["balanced"] is False
    bad = {"entries": [{"debit": Decimal("100"), "credit": Decimal("0")}, {"debit": Decimal("0"), "credit": Decimal("90")}]}
    with pytest.raises(HTTPException) as e:
        entries._finish(rig.db, rig.sid, get_settings(rig.db, rig.sid), {}, bad, money_acc=rig.chart["bank"], text="",
                        agent_read={}, read_by=None, vendor_list=[], names={}, agent_ledger_id=None, skill_key=None,
                        interpreted_by="x")
    assert e.value.status_code == 422 and "does not balance" in e.value.detail
    with pytest.raises(HTTPException):                                  # and the accounts service refuses it too
        AccountsService(rig.db).create_manual_voucher(
            {"society_id": rig.sid, "voucher_type": "payment", "voucher_date": rig.today, "entries": [
                {"account_id": rig.chart["housekeeping"].id, "debit": Decimal("100"), "credit": Decimal("0")},
                {"account_id": rig.chart["bank"].id, "debit": Decimal("0"), "credit": Decimal("90")}]},
            rig.admin["user"], keep_pending=True)


def test_a_typo_date_is_refused_at_the_preview(rig):
    with pytest.raises(HTTPException) as e:
        draft(rig, {"amount": "100", "ledger_id": rig.chart["office_expenses"].id, "voucher_date": rig.today.replace(year=1990)})
    assert e.value.status_code == 422
    with pytest.raises(HTTPException):
        draft(rig, {"amount": "100", "ledger_id": rig.chart["office_expenses"].id, "voucher_date": rig.today.replace(year=2099)})


# ── Duplicates (D) ──────────────────────────────────────────────────────────────────────────────────────────────────

def _body(rig, **kw):
    return {"amount": "4200", "ledger_id": rig.chart["office_expenses"].id, "voucher_date": rig.today, "narration": "Printer ink refill",
            **kw}


def test_a_similar_voucher_is_shown_as_a_warning_and_a_genuine_repeat_can_still_be_saved(rig):
    first = draft(rig, _body(rig), save=True)
    pre = draft(rig, _body(rig, narration="Printer ink refill second unit"))
    assert pre["duplicates"] and pre["duplicates"][0]["voucher_number"] == first["voucher_number"]
    assert pre["duplicates"][0]["approval_status"] == "pending" and pre["duplicates"][0]["reasons"]
    again = draft(rig, _body(rig, narration="Printer ink refill second unit"), save=True)       # a warning, never a block
    assert again["saved"] is True and again["voucher_id"] != first["voucher_id"]
    assert again["duplicates"]


def test_the_same_save_sent_twice_makes_one_voucher(rig):
    before = rig.db.query(Voucher).filter(Voucher.society_id == rig.sid).count()
    a = draft(rig, _body(rig), save=True)
    b = draft(rig, _body(rig), save=True)
    assert b["voucher_id"] == a["voucher_id"] and b["already_saved"] is True
    assert rig.db.query(Voucher).filter(Voucher.society_id == rig.sid).count() == before + 1
    assert rig.db.query(AgentEntryDraft).filter(AgentEntryDraft.voucher_id == uuid.UUID(a["voucher_id"])).count() == 1


def test_different_references_or_vendors_are_two_transactions_and_a_rejected_voucher_is_not_a_match(rig):
    first = draft(rig, _body(rig, reference="INV-1"), save=True)
    assert draft(rig, _body(rig, reference="INV-2"))["duplicates"] == []
    assert draft(rig, _body(rig, reference="INV-1", narration="Different words entirely"))["duplicates"]
    v = rig.db.get(Voucher, uuid.UUID(first["voucher_id"]))
    v.approval_status = "rejected"
    rig.db.commit()
    assert draft(rig, _body(rig, reference="INV-1", narration="Different words entirely"))["duplicates"] == []


# ── GST (E) ─────────────────────────────────────────────────────────────────────────────────────────────────────────

def test_gst_is_flagged_for_review_and_never_computed(rig):
    v = rig.vendor("TaxCo")
    v.gst_number = "27ABCDE1234F1Z5"
    rig.db.commit()
    out = draft(rig, {"amount": "11800", "vendor_id": v.id, "ledger_id": rig.chart["office_expenses"].id,
                      "narration": "Printer ink, GST invoice"})
    g = out["gst"]
    assert g["needs_manual_review"] is True and g["vendor_gstin"] == "27ABCDE1234F1Z5"
    assert any("GST-registered" in f for f in g["flags"])
    assert not any(k in g for k in ("rate", "cgst", "sgst", "igst", "taxable_value", "itc_eligible"))   # nothing invented
    assert out["lines"][0]["debit"] == "11800.00"                      # the whole amount, as one expense


def test_gst_is_flagged_when_the_description_mentions_it_even_without_a_vendor_gstin(rig):
    v = rig.vendor("NoGstCo")
    out = draft(rig, {"text": "Paid 5000 to NoGstCo for lift repair with GST", "vendor_id": v.id})
    assert out["gst"] and any("No GSTIN is on file" in f for f in out["gst"]["flags"])


def test_a_malformed_vendor_gstin_is_flagged_and_gst_challans_and_plain_entries_are_not(rig):
    v = rig.vendor("BadGst")
    v.gst_number = "NOT-A-GSTIN"
    rig.db.commit()
    out = draft(rig, {"amount": "100", "vendor_id": v.id, "ledger_id": rig.chart["office_expenses"].id})
    assert any("not a valid GSTIN" in f for f in out["gst"]["flags"])
    assert draft(rig, {"amount": "100", "ledger_id": rig.chart["office_expenses"].id})["gst"] is None
    assert draft(rig, {"text": "Paid ₹9,000 GST challan on the portal"})["gst"] is None


# ── The approver's view, permissions, society isolation, approval (G, H) ────────────────────────────────────────────

def test_the_approver_sees_what_the_agent_read_recommended_warned_and_what_was_changed(client, rig, db):
    rig.seed_history()
    first = draft(rig, {"amount": "6100", "vendor_id": rig.clean.id, "narration": "Cleaning"}, save=True)
    body = {"text": "Paid 6,100 to CleanCo for cleaning by UPI", "amount": "6100", "money_account": "cash", "narration": "Cleaning again",
            "vendor_id": str(rig.clean.id), "save": True}
    s = client.post(f"{API}/entries/draft", json=body, headers=rig.admin["headers"])
    assert s.status_code == 200, s.text
    vid = s.json()["voucher_id"]
    rec = client.get(f"{API}/entries/draft-record/{vid}", headers=rig.chair["headers"]).json()["record"]
    assert rec["original_text"] == "Paid 6,100 to CleanCo for cleaning by UPI"
    assert rec["ledger_suggestion"]["ledger"] == "Housekeeping & Cleaning" and rec["ledger_suggestion"]["reason"]
    assert any(l["debit"] == "6100.00" for l in rec["lines"]) and rec["balance"]["balanced"] is True
    assert rec["duplicates"] and rec["duplicates"][0]["voucher_number"] == first["voucher_number"]
    assert "bank / cash" in {e["field"] for e in rec["changed_by_preparer"]}


def test_only_the_societys_own_managers_can_open_the_record_and_other_vouchers_have_none(client, rig, db):
    from tests.conftest import make_user
    s = draft(rig, _body(rig), save=True)
    url = f"{API}/entries/draft-record/{s['voucher_id']}"
    assert client.get(url, headers=rig.chair["headers"]).status_code == 200
    other = LRig(db, "eint4")
    assert client.get(url, headers=other.admin["headers"]).status_code == 403          # another society
    res = make_user(db, "res@eint.com", role="Resident")
    res["user"].society_id = rig.sid
    db.commit()
    assert client.get(url, headers=res["headers"]).status_code == 403                  # a resident
    plain = rig.payment(3, "office_expenses", 100)                                       # a voucher no agent drafted
    assert client.get(f"{API}/entries/draft-record/{plain.id}", headers=rig.admin["headers"]).json() == {"record": None}
    assert client.get(f"{API}/entries/draft-record/{uuid.uuid4()}", headers=rig.admin["headers"]).status_code == 404


def test_a_drafted_entry_counts_in_the_books_only_after_a_different_person_approves_it(rig):
    svc = AccountsService(rig.db)
    bank = rig.chart["bank"].id
    before = svc.balances(rig.sid).get(bank, Decimal("0"))
    s = draft(rig, _body(rig), save=True)
    assert s["approval_status"] == "pending"
    assert svc.balances(rig.sid).get(bank, Decimal("0")) == before            # nothing posted yet
    v = rig.db.get(Voucher, uuid.UUID(s["voucher_id"]))
    with pytest.raises(HTTPException) as e:                                    # the maker cannot approve it
        svc.approve_manual_voucher(v.id, rig.admin["user"])
    assert e.value.status_code == 403
    rig.db.rollback()
    svc.approve_manual_voucher(v.id, rig.chair["user"])
    assert svc.balances(rig.sid).get(bank, Decimal("0")) == before - Decimal("4200")


# ── Learning from approved entries only (§4) ────────────────────────────────────────────────────────────────────────

def test_descriptions_are_learned_from_approved_entries_and_never_from_rejected_ones(rig):
    for i in range(3):
        rig.payment(10 + i, "security_charges", 900 + i, narration="Zephyr cooler")          # approved
    for i in range(3):
        v = rig.payment(20 + i, "housekeeping", 700 + i, narration="Zephyr cooler", approved=False)
        v.approval_status = "rejected"                                                        # rejected: not an example
    rig.db.commit()
    rig.learn()
    stats = Profile(rig.db, rig.sid).get("narration_ledger", "zephyr")
    assert stats["accounts"] == {str(rig.chart["security_charges"].id): 3}
    out = draft(rig, {"text": "Paid 800 for zephyr cooler"})
    s = out["ledger_suggestion"]
    assert s["source"] == "description_history" and s["ledger"] == rig.chart["security_charges"].name
    assert "3 of 3 approved" in s["reason"]


def test_vouchers_the_app_posted_itself_and_multi_ledger_entries_do_not_teach_descriptions(rig):
    v = rig.payment(10, "security_charges", 500, narration="Quokka audit")
    v.source_type = "vendor_payment"                                                          # posted by the app, not chosen
    rig.db.commit()
    rig.learn()
    assert Profile(rig.db, rig.sid).get("narration_ledger", "quokka") is None
