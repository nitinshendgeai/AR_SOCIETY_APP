"""Index approved Markdown Legal Library documents for retrieval, and take them out again.

The Legal Library stays the only approval authority: `sync` indexes a document ONLY while it is operative (verified and
in an operative status) and takes it out of retrieval the moment it is not (rejected, draft, un-verified, superseded,
expired). It is called from documents.verify and from the actions below; it never approves, verifies or edits a
document, a voucher, a ledger or a proposal.

Re-indexing is incremental: passages whose hash is unchanged keep their row, new passages are added, and passages that
disappeared are switched off (kept as history, never retrieved)."""
from datetime import date, datetime
from typing import Optional

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.modules.accounts_agent.knowledge import markdown
from app.modules.accounts_agent.knowledge.categories import category_of
from app.modules.accounts_agent.legal.models import (
    OPERATIVE_DOCUMENT_STATUSES, VERIFIED, KnowledgeChunk, KnowledgeDocument, KnowledgeEvent, LegalDocument,
)
from app.modules.accounts_agent.services import audit

INDEXER_VERSION = 1          # bump when the chunking rules change: every document is then re-chunked on its next sync


def is_markdown(doc: LegalDocument) -> bool:
    name = (doc.file_name or "").lower()
    return name.endswith((".md", ".markdown")) or (doc.mime_type or "") == "text/markdown"


def is_knowledge_document(doc: LegalDocument) -> bool:
    return category_of(doc.document_type) is not None and is_markdown(doc)


def is_operative(doc: LegalDocument, on: Optional[date] = None) -> bool:
    on = on or date.today()
    return (doc.status in OPERATIVE_DOCUMENT_STATUSES and doc.verification_status in VERIFIED
            and (doc.effective_until is None or doc.effective_until >= on))


def _event(db: Session, doc: LegalDocument, actor_id, action: str, details: Optional[dict] = None) -> None:
    db.add(KnowledgeEvent(document_id=doc.id, society_id=doc.society_id, actor_id=actor_id, action=action,
                          details=details))
    if doc.society_id:                                    # the per-society audit trail cannot hold a global event
        audit.record(db, doc.society_id, action, "knowledge_document", doc.id, actor_id, details)


def retire(db: Session, doc: LegalDocument, reason: str, actor_id=None) -> bool:
    """Take a document out of retrieval. History (rows, events) is kept. Returns True when something changed."""
    kd = db.query(KnowledgeDocument).filter(KnowledgeDocument.document_id == doc.id).first()
    if kd is None or kd.state == "retired":
        return False
    kd.state, kd.retired_at, kd.retired_reason = "retired", datetime.utcnow(), reason[:200]
    for c in db.query(KnowledgeChunk).filter(KnowledgeChunk.document_id == doc.id, KnowledgeChunk.active.is_(True)):
        c.active = False
    _event(db, doc, actor_id, "knowledge_retired", {"reason": reason[:200], "version": kd.doc_version})
    return True


def sync(db: Session, doc: LegalDocument, actor_id=None, *, force: bool = False, why: str = "approval") -> Optional[dict]:
    """Make the index agree with the document's current approval state. Idempotent."""
    if not is_knowledge_document(doc):
        return None
    if not is_operative(doc):
        reason = ("superseded" if doc.status == "SUPERSEDED" else "rejected" if doc.status == "REJECTED"
                  else "expired" if doc.status in OPERATIVE_DOCUMENT_STATUSES and doc.verification_status in VERIFIED
                  else "not approved")
        return {"state": "retired" if retire(db, doc, reason, actor_id) else "not_indexed", "reason": reason}
    category = category_of(doc.document_type)
    parsed = markdown.parse(markdown.decode(doc.data), fallback_title=doc.title)
    kd = db.query(KnowledgeDocument).filter(KnowledgeDocument.document_id == doc.id).first()
    if kd is not None and kd.state == "active" and kd.content_hash == parsed.content_hash \
            and kd.indexer_version == INDEXER_VERSION and not force:
        return {"state": "unchanged", "version": kd.doc_version, "chunks": kd.chunk_count}
    first = kd is None
    if first or kd.state == "retired":
        same_scope = (KnowledgeDocument.society_id == doc.society_id) if doc.society_id else KnowledgeDocument.society_id.is_(None)
        twin = (db.query(KnowledgeDocument).filter(KnowledgeDocument.content_hash == parsed.content_hash,
                                                   KnowledgeDocument.state == "active",
                                                   KnowledgeDocument.document_id != doc.id, same_scope).first())
        if twin is not None:                         # the same text is already searchable: index it once only
            _event(db, doc, actor_id, "knowledge_duplicate_skipped", {"duplicate_of": str(twin.document_id)})
            return {"state": "duplicate", "duplicate_of": str(twin.document_id)}
    if first:
        kd = KnowledgeDocument(document_id=doc.id, society_id=doc.society_id, jurisdiction=doc.jurisdiction,
                               category=category, doc_version=1, content_hash=parsed.content_hash,
                               indexer_version=INDEXER_VERSION)
        db.add(kd)
        db.flush()
    elif kd.content_hash != parsed.content_hash:
        kd.doc_version += 1
    reactivated = kd.state == "retired"
    kd.state, kd.retired_at, kd.retired_reason = "active", None, None
    kd.society_id, kd.jurisdiction, kd.category = doc.society_id, doc.jurisdiction, category
    kd.content_hash, kd.indexer_version, kd.indexed_at, kd.indexed_by = (parsed.content_hash, INDEXER_VERSION,
                                                                          datetime.utcnow(), actor_id)
    existing: dict = {}
    for c in db.query(KnowledgeChunk).filter(KnowledgeChunk.document_id == doc.id).order_by(KnowledgeChunk.ordinal):
        existing.setdefault(c.chunk_hash, []).append(c)
    added = kept = 0
    seen = set()
    for ch in parsed.chunks:
        pool = existing.get(ch.chunk_hash) or []
        row = pool.pop(0) if pool else None
        if row is None:
            row = KnowledgeChunk(document_id=doc.id, chunk_hash=ch.chunk_hash)
            db.add(row)
            added += 1
        else:
            kept += 1
        row.society_id, row.jurisdiction, row.category, row.doc_version = (doc.society_id, doc.jurisdiction, category,
                                                                           kd.doc_version)
        row.ordinal, row.heading, row.heading_path, row.clause_ref = ch.ordinal, ch.heading, ch.heading_path, ch.clause_ref
        row.start_line, row.end_line, row.text, row.suspicious = ch.start_line, ch.end_line, ch.text, ch.suspicious
        row.active = True
        seen.add(id(row))
    removed = 0
    for pool in existing.values():
        for c in pool:
            if id(c) not in seen and c.active:
                c.active = False
                removed += 1
    kd.chunk_count = len(parsed.chunks)
    kd.quarantined_count = sum(1 for c in parsed.chunks if c.suspicious)
    action = ("knowledge_indexed" if first else "knowledge_reactivated" if reactivated else "knowledge_reindexed")
    details = {"version": kd.doc_version, "chunks": kd.chunk_count, "added": added, "kept": kept, "removed": removed,
               "quarantined": kd.quarantined_count, "content_hash": parsed.content_hash[:16], "why": why}
    if parsed.issues:
        details["issues"] = parsed.issues[:5]
    _event(db, doc, actor_id, action, details)
    db.flush()
    return {"state": "active", "version": kd.doc_version, "chunks": kd.chunk_count, "added": added, "kept": kept,
            "removed": removed, "quarantined": kd.quarantined_count, "issues": parsed.issues}


def supersede(db: Session, old: LegalDocument, new: LegalDocument, actor_id, *, note: str = "") -> dict:
    """The approved `new` document replaces `old`: old leaves retrieval for good, new is version old+1. Both stay in the
    Legal Library. The replacement must itself already be approved through the library's own verification."""
    if old.id == new.id:
        raise HTTPException(422, "A document cannot replace itself")
    if old.society_id != new.society_id or old.jurisdiction != new.jurisdiction:
        raise HTTPException(422, "A replacement must belong to the same society (or both be global) and jurisdiction")
    if not (is_knowledge_document(old) and is_knowledge_document(new)) or \
            category_of(old.document_type) != category_of(new.document_type):
        raise HTTPException(422, "Both must be Markdown knowledge documents of the same category")
    if old.status == "SUPERSEDED":
        raise HTTPException(409, "That document has already been superseded")
    if not is_operative(new):
        raise HTTPException(422, "The replacement must be approved (verified) in the Legal Library first")
    old_kd = db.query(KnowledgeDocument).filter(KnowledgeDocument.document_id == old.id).first()
    new_kd = db.query(KnowledgeDocument).filter(KnowledgeDocument.document_id == new.id).first()
    old.status, old.superseded_by_id = "SUPERSEDED", new.id
    old.effective_until = new.effective_from or date.today()
    retire(db, old, "superseded", actor_id)
    if new_kd is None:
        sync(db, new, actor_id, why="replacement")
        new_kd = db.query(KnowledgeDocument).filter(KnowledgeDocument.document_id == new.id).first()
    new_kd.replaces_document_id = old.id
    if old_kd is not None:
        new_kd.doc_version = old_kd.doc_version + 1
        for c in db.query(KnowledgeChunk).filter(KnowledgeChunk.document_id == new.id):
            c.doc_version = new_kd.doc_version
    _event(db, new, actor_id, "knowledge_superseded",
           {"replaced": str(old.id), "version": new_kd.doc_version, "note": (note or "")[:200]})
    db.flush()
    return {"replaced": str(old.id), "replacement": str(new.id), "version": new_kd.doc_version}


def index_dict(kd: Optional[KnowledgeDocument]) -> Optional[dict]:
    if kd is None:
        return None
    return {"state": kd.state, "category": kd.category, "version": kd.doc_version, "chunks": kd.chunk_count,
            "quarantined": kd.quarantined_count, "content_hash": kd.content_hash,
            "indexed_at": kd.indexed_at.isoformat() if kd.indexed_at else None,
            "retired_at": kd.retired_at.isoformat() if kd.retired_at else None, "retired_reason": kd.retired_reason,
            "replaces_document_id": str(kd.replaces_document_id) if kd.replaces_document_id else None}
