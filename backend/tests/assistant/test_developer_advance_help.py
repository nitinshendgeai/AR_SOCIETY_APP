"""The Help Assistant and Developer Maintenance Advance: documentation answers from the manual, live answers from the
society's own records (permission-gated, read-only, never calculated by a model), and nothing across societies."""
from datetime import date

import pytest

from app.modules.accounts.models.accounts import Voucher
from app.modules.assistant import knowledge
from app.modules.developer_advance import help_content as hc
from app.modules.developer_advance.models.developer_advance import DeveloperAdvanceAdjustment, DeveloperAdvanceRecord
from tests.conftest import make_user, place_in
from tests.developer_advance.helpers import API, Rig

ASK = "/api/v1/assistant/ask"
SECTION = "Developer maintenance advance"


def ask(client, headers, question, **kw):
    r = client.post(ASK, json={"question": question, **kw}, headers=headers)
    assert r.status_code == 200, r.text
    return r.json()


def _sources(body):
    return [s["section"] for s in body["sources"]]


# ── documentation questions: the manual ──────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("phrase", ["developer advance", "maintenance advance", "builder recovery", "flat-wise advance", "advance adjustment"])
def test_the_five_search_phrases_find_the_new_chapter(phrase):
    idx = knowledge.get_index()
    hits = idx.search(phrase, ("committee", "manager"))
    assert hits and hits[0][0].section.startswith(SECTION), [(c.section, s) for c, s in hits]


def test_every_faq_is_answered_from_the_manual(client, db):
    rig = Rig(client, db, "ast-faq")
    for item in hc.FAQ:
        body = ask(client, rig.ah, item["q"])
        assert body["status"] == "answered" and body["kind"] == "manual", item["q"]
        assert any(src.startswith(SECTION) for src in _sources(body)), (item["q"], _sources(body))


def test_the_assistant_separates_resident_advance_from_developer_recoverable(client, db):
    rig = Rig(client, db, "ast-diff")
    body = ask(client, rig.ah, "Why are resident advance balance and developer recoverable different?")
    text = body["answer"].lower()
    assert "resident advance balance" in text and "developer recoverable" in text
    assert "consume resident advance credits" in text and "owed by the developer" in text
    body = ask(client, rig.ah, "Why is there no bank receipt for the adjustment?")
    assert "original payment was made to the developer, not the society" in body["answer"]
    assert "does not represent new money received by the society" in body["answer"]


def test_how_to_questions_give_steps_and_a_screen(client, db):
    rig = Rig(client, db, "ast-how")
    body = ask(client, rig.ah, "How do I import developer advances?")
    assert body["kind"] == "manual" and len(body["steps"]) >= 2
    assert "Developer Maintenance Advance" in body["answer"] + " ".join(body["steps"])
    assert "Migration" in body["answer"] + " ".join(body["steps"])


def test_the_resident_gets_the_resident_part_of_the_manual(client, db):
    rig = Rig(client, db, "ast-res")
    resident = place_in(db, make_user(db, "r@ast-res.com", role="Resident"), rig.society)
    body = ask(client, resident["headers"], "Why does my bill show as settled when I paid nothing?")
    assert body["status"] == "answered" and "no new payment" in body["answer"].lower() or "no new payment" in " ".join(body["steps"]).lower()


# ── live questions: the society's own records ────────────────────────────────────────────────────────────────

def _society(client, db, tag):
    rig = Rig(client, db, tag)
    rig.approved_batch([rig.row("A-101", 30000, start="2026-12", end="2027-01"), rig.row("A-102", 25000, start="2026-12", end="2026-12")])
    rig.charge("5000.00")
    rig.bill_month("Dec 2026", date(2026, 12, 1), date(2026, 12, 31))
    return rig


def test_a_flats_advance_is_explained_from_the_records(client, db):
    rig = _society(client, db, "ast-live1")
    body = ask(client, rig.ah, "Why is Flat A-101 showing ₹25,000 advance remaining?")
    assert body["kind"] == "live" and body["status"] == "answered"
    text = body["answer"]
    assert "₹30,000.00" in text and "₹5,000.00" in text and "₹25,000.00" in text       # original, used, remaining — the real figures
    assert "UTR-A-101-30000" in text and "Dec 2026 to Jan 2027" in text
    assert "Why the figures can differ" in text and "maintenance adjustments consume resident advance credits" in text
    assert body["sources"][0]["document"] == "live"
    assert body["provider"]["mode"] == "disabled"                                     # no model produced any of it


def test_developer_outstanding_is_explained_apart_from_bill_adjustments(client, db):
    rig = _society(client, db, "ast-live2")
    body = ask(client, rig.ah, "Why is the developer still showing ₹55,000 outstanding?")
    assert body["kind"] == "live"
    assert "developer still owes ₹55,000.00" in body["answer"]                        # adjustments did not reduce it
    assert "do not reduce what the developer owes" in body["answer"]
    dev = client.get(f"{API}/society/{rig.sid}/developers", headers=rig.mh).json()[0]["id"]
    rec = db.query(DeveloperAdvanceRecord).filter_by(flat_id=rig.flats["A-101"].id).one()
    r = client.post(f"{API}/society/{rig.sid}/recoveries", headers=rig.th, json={
        "developer_id": dev, "received_on": "2026-12-04", "amount": "5000", "reference": "UTR-DEV-1",
        "allocations": [{"advance_id": str(rec.id), "amount": "5000"}]})
    assert r.status_code == 201, r.text
    body = ask(client, rig.ah, "Why is the developer still showing outstanding?")
    assert "developer still owes ₹50,000.00" in body["answer"] and "recoveries received from the developer ₹5,000.00" in body["answer"]
    # a bulk payment waiting to be allocated is named as such
    client.post(f"{API}/society/{rig.sid}/recoveries", headers=rig.th, json={
        "developer_id": dev, "received_on": "2026-12-05", "amount": "7000", "reference": "UTR-DEV-2", "allocations": []})
    body = ask(client, rig.ah, "How much does the developer still owe?")
    assert "₹7,000.00 was received from the developer but is not yet allocated" in body["answer"]


def test_a_reversed_adjustment_is_reported_as_reversed(client, db):
    rig = _society(client, db, "ast-live3")
    adj = db.query(DeveloperAdvanceAdjustment).filter_by(flat_id=rig.flats["A-101"].id).one()
    assert client.post(f"{API}/adjustments/{adj.id}/reverse", json={"reason": "wrong bill"}, headers=rig.th).status_code == 200
    body = ask(client, rig.ah, "How much advance is remaining for flat A-101?")
    assert body["kind"] == "live" and "was reversed (wrong bill)" in body["answer"] and "remaining advance balance ₹30,000.00" in body["answer"]


def test_why_a_bill_was_not_adjusted_gives_the_actual_reason(client, db):
    rig = _society(client, db, "ast-live4")
    rig.bill_month("Mar 2027", date(2027, 3, 1), date(2027, 3, 31))                  # outside A-101's advance (Dec–Jan)
    body = ask(client, rig.ah, "Why was the March bill of flat A-101 not adjusted?")
    assert body["kind"] == "live"
    assert "not adjusted" in body["answer"] and "does not cover the whole bill period" in body["answer"]
    assert "Dec 2026 to Jan 2027" in body["answer"]
    body = ask(client, rig.ah, "Why was my December bill for flat A-101 not adjusted?")
    assert "it was adjusted" in body["answer"] and hc.NOTICE in body["answer"]        # the assistant does not invent a reason
    body = ask(client, rig.ah, "Why was the August bill of flat A-101 not adjusted?")
    assert "no maintenance bill for August" in body["answer"]
    body = ask(client, rig.ah, "Why was my August bill not adjusted?")
    assert "Which flat" in body["answer"]


def test_a_flat_without_an_advance_says_so(client, db):
    rig = _society(client, db, "ast-live5")
    body = ask(client, rig.ah, "Why does flat B-101 show advance remaining?")
    assert body["kind"] == "live" and "has no developer advance on record" in body["answer"]


# ── who may see figures, and whose ──────────────────────────────────────────────────────────────────────────

def test_a_resident_cannot_obtain_figures(client, db):
    rig = _society(client, db, "ast-sec1")
    resident = place_in(db, make_user(db, "r@ast-sec1.com", role="Resident"), rig.society)
    body = ask(client, resident["headers"], "Why is Flat A-101 showing ₹25,000 advance remaining?")
    assert body["status"] == "restricted" and body["kind"] == "manual"
    assert "25,000" not in body["answer"] and "30,000" not in body["answer"] and "Members' Ledger" in body["answer"]
    body = ask(client, resident["headers"], "Why is the developer still showing outstanding?")
    assert body["status"] == "restricted" and "55,000" not in body["answer"]


def test_a_manager_with_view_access_gets_live_answers(client, db):
    rig = _society(client, db, "ast-sec2")
    body = ask(client, rig.mh, "Why is Flat A-101 showing advance remaining?")
    assert body["kind"] == "live" and "₹25,000.00" in body["answer"]


def test_another_societys_figures_are_never_shown(client, db):
    a = _society(client, db, "ast-sec3")
    b = Rig(client, db, "ast-sec4")                       # the same flat names, no advances
    body = ask(client, b.ah, "Why is Flat A-101 showing advance remaining?")
    assert "has no developer advance on record" in body["answer"] and "30,000" not in body["answer"]
    body = ask(client, b.ah, "Why is the developer still showing outstanding?")
    assert "developer's advances in the books total ₹0.00" in body["answer"] and "55,000" not in body["answer"]
    # a target society is refused for anyone who is not a platform admin
    r = client.post(ASK, json={"question": "Why is the developer still showing outstanding?", "target_society_id": a.sid}, headers=b.ah)
    assert r.status_code == 403


def test_live_answers_change_nothing(client, db):
    rig = _society(client, db, "ast-ro")
    before = (db.query(Voucher).count(), db.query(DeveloperAdvanceAdjustment).count(),
              [(r.status, str(r.remaining_amount)) for r in db.query(DeveloperAdvanceRecord).all()])
    for q in ("Why is Flat A-101 showing advance remaining?", "Why is the developer still showing outstanding?",
              "Why was the March bill of flat A-101 not adjusted?"):
        ask(client, rig.ah, q)
    db.expire_all()
    after = (db.query(Voucher).count(), db.query(DeveloperAdvanceAdjustment).count(),
             [(r.status, str(r.remaining_amount)) for r in db.query(DeveloperAdvanceRecord).all()])
    assert before == after


def test_other_questions_still_take_the_old_paths(client, db):
    rig = Rig(client, db, "ast-old")
    body = ask(client, rig.ah, "How do I add a vendor and set up TDS for them?")
    assert body["kind"] == "manual" and body["status"] == "answered"
    body = ask(client, rig.ah, "Show dues of flat A-101")
    assert body["status"] == "restricted"                  # a dues lookup is still refused; only developer-advance figures are live
    body = ask(client, rig.ah, "What is the airspeed velocity of an unladen swallow on Mars?")
    assert body["status"] == "insufficient_evidence"
    body = ask(client, rig.ah, "What is a developer advance?")
    assert body["kind"] == "manual" and body["status"] == "answered"
