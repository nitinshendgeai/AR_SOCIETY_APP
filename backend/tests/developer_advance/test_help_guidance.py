"""The help content, the guided workflow and the manual: checked against what the application really does."""
import re
import subprocess
import sys
from datetime import date
from pathlib import Path

from app.modules.developer_advance import help_content as hc
from app.modules.developer_advance.services.adjustment import NOTICE as ENGINE_NOTICE
from tests.developer_advance.helpers import API, Rig

ROOT = Path(__file__).resolve().parents[3]


def _guide(client, rig, headers=None):
    r = client.get(f"{API}/society/{rig.sid}/guide", headers=headers or rig.mh)
    assert r.status_code == 200, r.text
    return r.json()


def _status(g):
    return {s["key"]: s["status"] for s in g["steps"]}


# ── the content itself ────────────────────────────────────────────────────────────────────────────────────────

def test_the_manual_has_every_chapter_with_every_part():
    assert [c["n"] for c in hc.CHAPTERS] == list(range(1, 29))
    for c in hc.CHAPTERS:
        for part in ("purpose", "prereq", "steps", "expected", "why"):
            assert c[part], (c["n"], part)
    assert [c["title"] for c in hc.CHAPTERS][:3] == ["Introduction", "Why developer advances are required", "Who should use this module"]
    assert len(hc.FAQ) >= 20 and len(hc.WIZARD_STEPS) == 12
    assert hc.NOTICE == ENGINE_NOTICE            # the notice on the bill and in the help is one sentence


def test_required_wording_is_exact():
    help_ = {k: v["text"] for k, v in hc.FIELD_HELP.items()}
    assert help_["advance_amount"] == ("Enter the amount actually paid by the resident to the developer. "
                                       "Do not enter an amount already received by the society.")
    assert help_["developer_recoverable"] == "Amount the developer still owes the society. Bill adjustments do not reduce this amount."
    assert help_["resident_advance_balance"] == "Remaining maintenance credit available to the resident after approved bill adjustments."
    assert help_["advance_start"] == "Select the first maintenance period covered by the developer payment."
    answers = {e["id"]: e["answer"] for e in hc.EXPLANATIONS}
    assert answers["no_bank_receipt"].startswith("Because the original payment was made to the developer, not the society.")
    assert "the society continues to show the amount recoverable from the developer" in answers["settled_but_outstanding"]
    assert "maintenance adjustments consume resident advance credits" in answers["advance_vs_recoverable"]


def test_the_error_guide_explains_the_messages_the_application_really_returns(client, db):
    rig = Rig(client, db, "hlp-err")
    bad = [rig.row("Z-999", 100), rig.row("A-101", -5), {**rig.row("A-102", 100), "payment_date": "nope"},
           rig.row("B-101", 100, start="2027-05", end="2027-01"), rig.row("A-103", 100), rig.row("A-103", 100)]
    out = rig.import_rows(bad, dry_run=True)
    seen = set()
    for row in out["rows"]:
        for message in row["errors"]:
            hit = hc.explain_error(message)
            assert hit, f"no guidance for the real message: {message}"
            assert hit["what"] and hit["why"] and hit["fix"] and hit["approval"]
            seen.add(hit["id"])
    assert {"flat_not_found", "invalid_amount", "invalid_period", "duplicate_reference"} <= seen
    # workflow messages from the real endpoints
    r = rig.import_rows([rig.row("A-101", 30000)])
    bid = r["batch"]["id"]
    msgs = []
    msgs.append(client.post(f"{API}/batches/{bid}/approve", json={}, headers=rig.ah).json()["detail"])
    msgs.append(client.post(f"{API}/batches/{bid}/post", json={}, headers=rig.th).json()["detail"])
    client.post(f"{API}/batches/{bid}/verify", json={}, headers=rig.mh)
    msgs.append(client.post(f"{API}/batches/{bid}/submit", json={"control_total": "1.00"}, headers=rig.mh).json()["detail"])
    client.post(f"{API}/batches/{bid}/submit", json={"control_total": "30000.00"}, headers=rig.mh)
    msgs.append(client.post(f"{API}/batches/{bid}/approve", json={}, headers=rig.ah).json()["detail"])
    msgs.append(client.post(f"{API}/batches/{bid}/handover", json={"accepted": True, "reference": ""}, headers=rig.ah).json()["detail"])
    for m in msgs:
        assert hc.explain_error(m), f"no guidance for the real message: {m}"
    assert hc.explain_error(msgs[3])["id"] == "migration_pending"
    assert hc.explain_error("Access requires permission: approve_developer_advance")["id"] == "no_permission"
    assert hc.explain_error("The books for FY 2025-26 are closed — reopen it first")["id"] == "period_closed"
    assert hc.explain_error("₹9 is more than the developer still owes for Wing A-101 (₹5)")["id"] == "over_recovery"
    assert hc.explain_error("some message nobody has written guidance for") is None
    # every situation the manual names is present
    ids = {e["id"] for e in hc.ERROR_GUIDE}
    assert {"insufficient_advance", "bill_already_settled", "payment_not_allocated", "gl_mismatch", "advance_consumed"} <= ids


def test_help_endpoints_serve_text_only(client, db):
    rig = Rig(client, db, "hlp-api")
    r = client.get(f"{API}/help", headers=rig.mh)
    assert r.status_code == 200
    body = r.json()
    assert body["notice"] == hc.NOTICE and len(body["wizard_steps"]) == 12 and "pattern" not in body["error_guide"][0]
    assert client.get(f"{API}/help").status_code in (401, 403)
    e = client.post(f"{API}/help/explain-error", json={"message": "Missing flat: No flat 9 in wing Wing Z"}, headers=rig.mh).json()
    assert e["id"] == "flat_not_found" and e["fix"]
    assert client.post(f"{API}/help/explain-error", json={"message": "x" * 2000}, headers=rig.mh).status_code == 422


# ── the guided workflow follows the real states ─────────────────────────────────────────────────────────────

def test_the_guide_follows_the_real_workflow_and_cannot_be_skipped(client, db):
    rig = Rig(client, db, "hlp-wiz")
    g = _guide(client, rig)
    assert g["batch"] is None and g["current"] == "prepare" and g["progress"]["done"] == 0
    assert _status(g)["approve"] == "locked" and _status(g)["post"] == "locked"

    out = rig.import_rows([rig.row("A-101", 30000), rig.row("A-102", 20000)])
    bid, total = out["batch"]["id"], out["batch"]["total_amount"]
    s = _status(_guide(client, rig))
    assert s["import"] == s["validate"] == "done" and s["verify"] == "current" and s["handover"] == "locked" and s["post"] == "locked"

    client.post(f"{API}/batches/{bid}/verify", json={}, headers=rig.mh)
    g = _guide(client, rig)
    assert _status(g)["verify"] == "done" and g["current"] == "handover"
    assert g["batch"]["status"] == "UNDER_REVIEW"

    client.post(f"{API}/batches/{bid}/submit", json={"control_total": total}, headers=rig.mh)
    s = _status(_guide(client, rig))
    assert s["handover"] == "current" and s["approve"] == "locked"           # submitted, but the handover is not accepted
    assert client.post(f"{API}/batches/{bid}/approve", json={}, headers=rig.ah).status_code == 409   # the server agrees

    client.post(f"{API}/batches/{bid}/handover", json={"accepted": True, "reference": "Resolution 4"}, headers=rig.ah)
    g = _guide(client, rig)
    assert _status(g)["handover"] == "done" and g["current"] == "approve"
    assert client.post(f"{API}/batches/{bid}/approve", json={}, headers=rig.ah).status_code == 200
    s = _status(_guide(client, rig))
    assert s["approve"] == "done" and s["post"] == "current"                 # the optional preview does not hold up posting

    assert client.post(f"{API}/batches/{bid}/post", json={}, headers=rig.th).status_code == 200
    g = _guide(client, rig)
    s = _status(g)
    assert s["post"] == "done" and s["adjust"] == "done" and s["recover"] == "ongoing" and s["reconcile"] == "done"
    assert g["batch"]["status"] == "POSTED" and g["progress"]["total"] == 12


def test_the_guide_offers_actions_only_to_people_who_may_do_them(client, db):
    rig = Rig(client, db, "hlp-role")
    manager = {s["key"]: s["can_act"] for s in _guide(client, rig, rig.mh)["steps"]}
    admin = {s["key"]: s["can_act"] for s in _guide(client, rig, rig.ah)["steps"]}
    assert manager["import"] and manager["verify"] and not manager["approve"] and not manager["post"] and not manager["recover"]
    assert admin["approve"] and admin["post"] and admin["recover"]


def test_the_guide_is_tenant_safe(client, db):
    a, b = Rig(client, db, "hlp-t1"), Rig(client, db, "hlp-t2", layout={"B": ["201"]})
    a.approved_batch([a.row("A-101", 1000)])
    assert client.get(f"{API}/society/{a.sid}/guide", headers=b.ah).status_code in (403, 404)
    own = _guide(client, b, b.ah)
    assert own["batch"] is None


# ── the manual in the app's Help Guide ───────────────────────────────────────────────────────────────────────

def test_the_help_guide_carries_the_chapter_and_is_up_to_date():
    script = ROOT / "backend" / "scripts" / "docs" / "build_developer_advance_guide.py"
    done = subprocess.run([sys.executable, str(script), "--check"], capture_output=True, text=True)
    assert done.returncode == 0, done.stdout + done.stderr
    text = (ROOT / "docs" / "user-guide" / "DUX_OS_Help_Guide.html").read_text(encoding="utf-8")
    assert (ROOT / "mobile" / "web" / "help" / "DUX_OS_Help_Guide.html").read_bytes() == (ROOT / "docs" / "user-guide" / "DUX_OS_Help_Guide.html").read_bytes()
    for c in hc.CHAPTERS:
        assert f'id="{c["id"]}"' in text
    # the existing sections are still there
    for sec in ("start", "billing", "accounts", "vendors", "faq"):
        assert f'<section class="sec" id="{sec}"' in text
    assert hc.NOTICE in text and 'id="developer-advance-resident"' in text


def test_the_screens_and_routes_the_manual_names_exist():
    router = (ROOT / "mobile" / "lib" / "core" / "router" / "app_router.dart").read_text(encoding="utf-8")
    assert "'/accounts/developer-advance'" in router
    screen = (ROOT / "mobile" / "lib" / "features" / "accounts" / "presentation" / "screens" / "developer_advance_screen.dart").read_text(encoding="utf-8")
    for tab in ("Guide", "Dashboard", "Migration", "Flat-wise register", "Adjustments", "Recovery", "Reconciliation"):
        assert f"'{tab}'" in screen, tab
    for button in ("Download template", "Choose CSV or Excel file", "Verify", "Submit", "Handover", "Approve", "Preview", "Post",
                   "Record developer payment", "Allocate", "Reverse"):
        assert f"'{button}'" in screen or f"Text('{button}" in screen, button
    for step in hc.WIZARD_STEPS:
        assert step["tab"] in ("Migration", "Adjustments", "Recovery", "Reconciliation")
