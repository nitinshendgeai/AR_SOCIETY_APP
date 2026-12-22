"""Accounts Agent — contract and document review.

Upload a draft contract (or any document): the checklist in legal/contract_review.py lists risky wording, missing
protections and blanks, each with a quoted passage, a page, a suggested change and suggested clause wording; a marked-up
PDF shows the document with the flagged passages highlighted. Society scoped; the original file is kept with its hash.
Nothing here changes an accounting record, and nothing here is legal advice.
"""
from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Response, UploadFile
from sqlalchemy.orm import Session

from app.core.dependencies import require_admin_committee
from app.db.session import get_db
from app.models.user import User
from app.modules.accounts_agent.assist import bylaws, claude, token_guard
from app.modules.accounts_agent.legal import contract_review as cr, documents
from app.modules.accounts_agent.legal.models import ContractReview
from app.modules.accounts_agent.routes.legal import _read, _sid
from app.modules.accounts_agent.services.engine import get_settings

router = APIRouter(prefix="/accounts-agent", tags=["Accounts Agent — Contract review"])

FEATURE = "contract_review"
BYLAW_QUERY = "committee power to enter into contract expenditure limit general body approval tender quotations"
ALLOWED_EXT = (".pdf", ".docx", ".doc", ".txt", ".png", ".jpg", ".jpeg")


def _public(r: ContractReview, detail: bool = False) -> dict:
    out = {"id": str(r.id), "title": r.title, "contract_kind": r.contract_kind,
           "contract_kind_label": cr.CONTRACT_KINDS.get(r.contract_kind or "", None),
           "file_name": r.file_name, "size_bytes": r.size_bytes, "page_count": r.page_count,
           "extraction_quality": r.extraction_quality, "extraction_issues": r.extraction_issues or [],
           "summary": r.summary or cr.summary_of([]), "ai_used": r.ai_used, "ai_note": r.ai_note,
           "created_at": r.created_at.isoformat() if r.created_at else None, "disclaimer": cr.DISCLAIMER}
    if detail:
        out["findings"] = [{k: v for k, v in f.items() if k != "locations"} for f in (r.findings or [])]
    return out


def _bylaw_refs(db: Session, sid: UUID) -> list:
    try:
        found = bylaws.search(db, sid, BYLAW_QUERY, k=3)
    except Exception:  # noqa: BLE001 — a missing library must never stop the review
        return []
    return [{"clause_ref": c["clause_ref"], "heading": c["heading"], "source": c["source"], "page": c["page"],
             "text": (c["text"] or "")[:500]} for c in found]


def _ai_pass(db: Session, sid: UUID, settings, result: dict) -> tuple:
    """(used, note). The deterministic findings stand on their own; AI only adds quoted extra points."""
    if not claude.enabled(settings):
        return False, None
    full = "\n".join(p["text"] for p in result["pages"])
    known = [f["title"] for f in result["findings"]]
    estimate = token_guard.estimate_tokens(claude.CONTRACT_SYSTEM, claude.contract_prompt(full, known),
                                           reply=claude.CONTRACT_MAX_TOKENS // 2)
    sent, reading, why, message = token_guard.reserved_call(
        db, sid, settings, FEATURE, estimate, lambda: claude.review_contract(full, known), claude.take_usage,
        submitted_of=claude.was_submitted, hold=estimate + claude.CONTRACT_MAX_TOKENS // 2)               # others see the most this request can use
    if not sent:
        token_guard.note(db, sid, FEATURE, why)
        return False, message
    if reading is None:
        return False, "The AI reading was not available, so only the checklist was applied."
    added = cr.merge_ai(result["findings"], reading.points, result["pages"])
    return True, (f"The AI reading added {added} point{'s' if added != 1 else ''}; each one quotes the document."
                  if added else "The AI reading found nothing further that quotes the document.")


@router.post("/legal/contract-reviews", status_code=201)
async def create_review(file: UploadFile = File(...), title: Optional[str] = Form(None, max_length=300),
                        contract_kind: Optional[str] = Form(None), society_id: Optional[UUID] = None,
                        db: Session = Depends(get_db), user: User = Depends(require_admin_committee)):
    sid = _sid(user, society_id)
    name = file.filename or "document"
    if not name.lower().endswith(ALLOWED_EXT):
        raise HTTPException(422, "Upload a PDF, Word (.docx / .doc), text or image file.")
    if contract_kind and contract_kind not in cr.CONTRACT_KINDS:
        raise HTTPException(422, "Unknown contract type.")
    data = await _read(file)
    if not data:
        raise HTTPException(422, "The file is empty.")
    result = cr.analyse(name, data, contract_kind or None)
    if not result["readable"]:
        raise HTTPException(422, " ".join(result["extraction_issues"]) or "No text could be read from this file.")
    settings = get_settings(db, sid)
    used, note = _ai_pass(db, sid, settings, result)
    refs = _bylaw_refs(db, sid)
    findings = cr.number(cr._sorted(result["findings"]))
    for f in findings:
        if f["rule_id"] in ("no_authority", "large_advance", "unilateral_price_rise") and refs:
            f["bylaw_refs"] = refs
    summary = cr.summary_of(findings)
    row = ContractReview(society_id=sid, created_by=user.id, title=(title or "").strip() or name.rsplit(".", 1)[0],
                         contract_kind=result["contract_kind"], file_name=name[:300], mime_type=file.content_type,
                         size_bytes=len(data), sha256=cr.sha256(data), data=data, page_count=result["page_count"],
                         extraction_quality=result["extraction_quality"],
                         extraction_issues=result["extraction_issues"], language=result["language"],
                         pages=result["pages"], findings=findings, summary=summary, ai_used=used, ai_note=note)
    db.add(row)
    db.commit()
    db.refresh(row)
    return _public(row, detail=True)


def _get(db: Session, sid: UUID, review_id: UUID) -> ContractReview:
    r = db.query(ContractReview).filter(ContractReview.id == review_id, ContractReview.society_id == sid,
                                        ContractReview.is_active.is_(True)).first()
    if not r:
        raise HTTPException(404, "Review not found.")
    return r


@router.get("/legal/contract-reviews")
def list_reviews(society_id: Optional[UUID] = None, limit: int = Query(50, ge=1, le=200),
                 db: Session = Depends(get_db), user: User = Depends(require_admin_committee)):
    sid = _sid(user, society_id)
    rows = (db.query(ContractReview).filter(ContractReview.society_id == sid, ContractReview.is_active.is_(True))
            .order_by(ContractReview.created_at.desc()).limit(limit).all())
    return [_public(r) for r in rows]


@router.get("/legal/contract-reviews/{review_id}")
def get_review(review_id: UUID, society_id: Optional[UUID] = None, db: Session = Depends(get_db),
               user: User = Depends(require_admin_committee)):
    return _public(_get(db, _sid(user, society_id), review_id), detail=True)


@router.get("/legal/contract-reviews/{review_id}/pdf")
def review_pdf(review_id: UUID, society_id: Optional[UUID] = None, db: Session = Depends(get_db),
               user: User = Depends(require_admin_committee)):
    r = _get(db, _sid(user, society_id), review_id)
    pdf = cr.markup_pdf(r.title, r.file_name, r.pages or [], r.findings or [], r.summary or cr.summary_of([]), r.ai_note)
    safe = "".join(ch if ch.isalnum() or ch in "-_ " else "_" for ch in r.title)[:60].strip() or "contract"
    return Response(pdf, media_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="review-{safe}.pdf"'})


@router.delete("/legal/contract-reviews/{review_id}", status_code=204)
def delete_review(review_id: UUID, society_id: Optional[UUID] = None, db: Session = Depends(get_db),
                  user: User = Depends(require_admin_committee)):
    r = _get(db, _sid(user, society_id), review_id)
    r.is_active = False
    r.data = None
    db.commit()
    return Response(status_code=204)
