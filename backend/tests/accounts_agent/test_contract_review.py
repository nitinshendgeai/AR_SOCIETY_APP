"""Contract / document review: a checklist read of an uploaded draft that quotes the risky wording with its page, lists
missing protections and blanks with suggested changes, and returns a marked-up PDF. Society scoped; AI only adds
extra points whose quote is really in the document."""
import io
import subprocess

import pytest

from app.modules.accounts_agent.assist import claude
from app.modules.accounts_agent.legal import contract_review as cr
from tests.accounts_agent.legal_helpers import LRig

API = "/api/v1/accounts-agent/legal/contract-reviews"

DRAFT = """SECURITY SERVICES AGREEMENT

This agreement is made between Sunrise CHS Ltd (the Society) and Alpha Guards Pvt Ltd (the Agency).

1. The Agency shall provide security guards for the society premises.

2. This agreement shall be automatically renewed for successive periods of one year unless cancelled.

3. The Society shall pay 60% in advance before the guards report for duty.

4. The Agency may revise the monthly charges at its sole discretion without prior consent of the Society.

5. Delayed payment shall carry interest at 36% per annum.

6. The Society shall be responsible for the wages and dues of the guards and workmen of the Agency.

7. Amount of security deposit: Rs ______.
"""


def _pdf_of(text: str) -> bytes:
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    y = 800
    for block in text.split("\n\n"):
        for line in block.split("\n"):
            c.drawString(50, y, line[:110])
            y -= 14
        y -= 8
        if y < 60:
            c.showPage()
            y = 800
    c.save()
    return buf.getvalue()


def _titles(findings):
    return {f["rule_id"]: f for f in findings}


def test_risky_wording_is_quoted_with_its_page_and_a_suggested_change():
    res = cr.analyse("draft.txt", DRAFT.encode())
    by = _titles(res["findings"])
    for rid in ("auto_renewal", "large_advance", "unilateral_price_rise", "society_liable_for_staff"):
        assert rid in by, rid
        assert by[rid]["kind"] == "risky" and by[rid]["quote"] and by[rid]["suggested_wording"]
    assert "automatically renewed" in by["auto_renewal"]["quote"]
    assert by["large_advance"]["severity"] == "HIGH" and "60%" in by["large_advance"]["title"]
    # a very high rate of interest is flagged, an ordinary one is not
    assert "long_penal_rate" in by
    ok = cr.analyse("d.txt", b"Delayed payment shall carry interest at 12% per annum.")
    assert "long_penal_rate" not in _titles(ok["findings"])


def test_missing_protections_and_blanks_are_listed():
    res = cr.analyse("draft.txt", DRAFT.encode())
    by = _titles(res["findings"])
    for rid in ("no_term", "no_termination", "no_dispute_resolution", "no_insurance", "no_police_verification",
                "no_authority"):
        assert by[rid]["kind"] == "missing" and by[rid]["quote"] is None, rid
    assert by["blank_placeholders"]["kind"] == "blank"
    assert "______" in by["blank_placeholders"]["quote"]
    assert [f["severity"] for f in res["findings"]][0] == "HIGH"              # worst first


def test_a_clause_that_is_present_is_not_reported_missing():
    text = DRAFT + "\n8. Either party may terminate this agreement on 30 days' written notice.\n" \
                   "9. The Agency shall maintain insurance and workmen's compensation cover.\n"
    by = _titles(cr.analyse("d.txt", text.encode())["findings"])
    assert "no_termination" not in by and "no_insurance" not in by


def test_pdf_pages_are_tracked_and_the_marked_up_pdf_is_a_real_pdf_with_the_quotes(tmp_path):
    long = "\n\n".join(f"Filler paragraph number {i} about nothing in particular." for i in range(60))
    pdf = _pdf_of(long + "\n\n" + DRAFT)
    res = cr.analyse("draft.pdf", pdf)
    assert res["page_count"] >= 2
    auto = _titles(res["findings"])["auto_renewal"]
    assert auto["page"] >= 2
    findings = cr.number(res["findings"])
    out = cr.markup_pdf("Guards", "draft.pdf", res["pages"], findings, cr.summary_of(findings))
    assert out.startswith(b"%PDF")
    f = tmp_path / "m.pdf"
    f.write_bytes(out)
    text = subprocess.run(["pdftotext", str(f), "-"], capture_output=True, text=True).stdout
    assert "automatically renewed" in text and "Suggested wording" in text and "not legal advice" in text.lower()
    assert "[1]" in text


def test_an_unreadable_file_is_refused_with_a_reason(client, db):
    rig = LRig(db, "cr1")
    r = client.post(API, headers=rig.admin["headers"], files={"file": ("empty.txt", b"   ", "text/plain")})
    assert r.status_code == 422
    r = client.post(API, headers=rig.admin["headers"], files={"file": ("x.exe", b"abc", "application/octet-stream")})
    assert r.status_code == 422


def test_upload_list_detail_pdf_and_delete_through_the_api(client, db):
    rig = LRig(db, "cr2")
    r = client.post(API, headers=rig.admin["headers"], data={"title": "Guards draft"},
                    files={"file": ("draft.txt", DRAFT.encode(), "text/plain")})
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["title"] == "Guards draft" and body["summary"]["total"] >= 8 and body["ai_used"] is False
    assert body["findings"][0]["no"] == 1 and "locations" not in body["findings"][0]
    rid = body["id"]
    assert [x["id"] for x in client.get(API, headers=rig.admin["headers"]).json()] == [rid]
    assert client.get(f"{API}/{rid}", headers=rig.admin["headers"]).json()["findings"]
    pdf = client.get(f"{API}/{rid}/pdf", headers=rig.admin["headers"])
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
    assert "attachment" in pdf.headers["content-disposition"]
    assert client.delete(f"{API}/{rid}", headers=rig.admin["headers"]).status_code == 204
    assert client.get(f"{API}/{rid}", headers=rig.admin["headers"]).status_code == 404


def test_another_society_cannot_see_or_download_a_review(client, db):
    a, b = LRig(db, "cr3"), LRig(db, "cr4")
    rid = client.post(API, headers=a.admin["headers"], files={"file": ("d.txt", DRAFT.encode(), "text/plain")}).json()["id"]
    assert client.get(f"{API}/{rid}", headers=b.admin["headers"]).status_code == 404
    assert client.get(f"{API}/{rid}/pdf", headers=b.admin["headers"]).status_code == 404
    assert client.get(API, headers=b.admin["headers"]).json() == []


def test_the_file_size_limit_applies(client, db, monkeypatch):
    from app.modules.accounts_agent.legal import documents
    monkeypatch.setattr(documents, "MAX_BYTES", 100)
    rig = LRig(db, "cr5")
    r = client.post(API, headers=rig.admin["headers"], files={"file": ("big.txt", b"a" * 500, "text/plain")})
    assert r.status_code == 413


def test_ai_adds_only_points_whose_quote_is_in_the_document(client, db, monkeypatch):
    rig = LRig(db, "cr6")
    monkeypatch.setattr(claude, "enabled", lambda s: True)
    good = claude.ContractPoint(title="Vague duty", severity="MEDIUM", quote="The Agency shall provide security guards",
                                issue="No numbers of guards.", suggestion="State the numbers.",
                                suggested_wording="The Agency shall deploy [__] guards.")
    invented = claude.ContractPoint(title="Invented", severity="HIGH", quote="The Agency may keep all deposits forever",
                                    issue="x", suggestion="y", suggested_wording="z")
    monkeypatch.setattr(claude, "review_contract", lambda text, known: claude.ContractReading(points=[good, invented]))
    from app.modules.accounts_agent.assist import token_guard
    monkeypatch.setattr(token_guard, "check", lambda *a, **k: (True, None, None))
    r = client.post(API, headers=rig.admin["headers"], files={"file": ("d.txt", DRAFT.encode(), "text/plain")}).json()
    ai = [f for f in r["findings"] if f["source"] == "ai"]
    assert [f["title"] for f in ai] == ["Vague duty"] and ai[0]["page"] == 1
    assert r["ai_used"] is True and "added 1 point" in r["ai_note"]


def test_no_ai_call_when_the_ai_is_off(client, db, monkeypatch):
    rig = LRig(db, "cr7")
    monkeypatch.setattr(claude, "enabled", lambda s: False)
    called = []
    monkeypatch.setattr(claude, "review_contract", lambda *a, **k: called.append(1))
    r = client.post(API, headers=rig.admin["headers"], files={"file": ("d.txt", DRAFT.encode(), "text/plain")}).json()
    assert not called and r["ai_used"] is False
