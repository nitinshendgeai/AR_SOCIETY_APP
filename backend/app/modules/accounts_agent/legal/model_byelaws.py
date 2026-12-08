"""The standard model bye-laws, kept with the app so every society has them to read.

When neither the society's own registered bye-laws nor any model bye-laws are in the Legal Library, the bye-laws assistant
loads this copy (the Commissioner for Co-operation's 2014 Model Bye-laws of a Co-operative Housing Society, as supplied by
the platform owner) as the jurisdiction-wide model document. It is stored UNVERIFIED like any upload: answers drawn from it
say that it is the model text, that it applies to a society only if its registered bye-laws adopted it, and that the
clause text has not been checked against the original. A platform administrator can verify it, or replace it with a newer
model, in the Legal Library; a society's own registered bye-laws always outrank it.

The generic clause extractor misses about a quarter of this document (the bye-law number sits beside a margin heading),
so the 170 numbered bye-laws are cut here by following the numbering 1, 2, 3 … in order.
"""
import logging
import re
from pathlib import Path
from types import SimpleNamespace
from typing import List, Optional

from sqlalchemy.orm import Session

from app.modules.accounts_agent.legal import documents
from app.modules.accounts_agent.legal.models import LegalClause, LegalDocument

log = logging.getLogger(__name__)

PDF_PATH = Path(__file__).parent / "data" / "model_byelaws_2014.pdf"
FILE_NAME = "Model_Bye_Laws_of_Coop_Housing_Society_2014.pdf"
TITLE = "Model Bye-laws of Co-operative Housing Society, 2014 (Commissioner for Co-operation, Maharashtra)"
LAST_BYELAW = 170
MAX_CLAUSE_CHARS = 8000
_NUMBER = re.compile(r"(?:^\s*|\s{3,})(\d{1,3})\s?\.(?=\s|$)")


def segment(pages: List[dict]) -> List[dict]:
    """Bye-laws 1..170 in order, then the forms that follow them, one clause per page. Only the NEXT number (or one or two
    ahead, for a bye-law whose number the layout lost) starts a bye-law, so a figure inside a sentence never does."""
    out: List[dict] = []
    cur: Optional[dict] = None
    expected = 1
    for p in pages:
        if (p.get("page") or 0) < 3:                       # the cover and the subject index
            continue
        for line in (p["text"] or "").splitlines():
            hit = None
            if expected <= LAST_BYELAW:
                for m in _NUMBER.finditer(line):
                    if int(m.group(1)) in (expected, expected + 1, expected + 2):
                        hit = m
                        break
            if hit:
                if cur:
                    out.append(cur)
                n = int(hit.group(1))
                cur = {"n": n, "page": p["page"], "text": line[hit.start(1):].strip()}
                expected = n + 1
            elif cur and line.strip() and len(cur["text"]) < MAX_CLAUSE_CHARS and cur["n"] <= LAST_BYELAW:
                cur["text"] += "\n" + line.strip()
    if cur:
        out.append(cur)
    rows = []
    for c in out:
        body = c["text"]
        words = body.split("\n", 1)[0]
        rows.append({"clause_ref": str(c["n"]), "heading": re.sub(r"^\d+\s?\.\s*", "", words)[:300],
                     "page_number": c["page"], "language": "en", "text": body[:MAX_CLAUSE_CHARS]})
    # The forms after bye-law 170 (nomination, transfer, undertakings …), one clause for each English page.
    last_page = rows[-1]["page_number"] if rows else 0
    for p in pages:
        t = (p["text"] or "").strip()
        letters = sum(ch.isascii() and ch.isalpha() for ch in t)
        if (p.get("page") or 0) > last_page and len(t) > 200 and letters / max(len(t), 1) > 0.55:
            first = next((l.strip() for l in t.splitlines() if l.strip()), "Form")
            rows.append({"clause_ref": f"Forms p.{p['page']}", "heading": first[:300], "page_number": p["page"],
                         "language": "en", "text": t[:MAX_CLAUSE_CHARS]})
    return rows


def installed(db: Session) -> bool:
    return (db.query(LegalDocument.id)
            .filter(LegalDocument.document_type == "MODEL_BYELAWS", LegalDocument.society_id.is_(None),
                    LegalDocument.status.notin_(("REJECTED", "SUPERSEDED"))).first() is not None)


def ensure(db: Session) -> Optional[LegalDocument]:
    """Put the bundled model bye-laws in the Legal Library if no model bye-laws are there. Never raises: if it cannot, the
    assistant simply says the library is empty, as before."""
    try:
        if installed(db) or not PDF_PATH.exists():
            return None
        with db.begin_nested():
            doc = documents.upload(
                db, society_id=None, user=SimpleNamespace(id=None), file_name=FILE_NAME, data=PDF_PATH.read_bytes(),
                mime_type="application/pdf", document_type="MODEL_BYELAWS", title=TITLE,
                source_authority="Commissioner for Co-operation and Registrar, Co-operative Societies, Maharashtra State")
            db.query(LegalClause).filter(LegalClause.document_id == doc.id).delete()      # replace the generic cut
            for c in segment(doc.pages or []):
                db.add(LegalClause(document_id=doc.id, society_id=None, needs_verification=True, **c))
            db.flush()
        log.info("[accounts-agent] bundled model bye-laws loaded into the Legal Library")
        return doc
    except Exception:  # noqa: BLE001
        log.exception("[accounts-agent] could not load the bundled model bye-laws")
        return None
