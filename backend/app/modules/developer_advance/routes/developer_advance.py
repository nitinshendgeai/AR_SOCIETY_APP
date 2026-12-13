"""Developer maintenance advance — API (under Accounts). Every route names its permission; every society-scoped path is
checked against the caller's society (another society's ids answer 404)."""
from contextlib import contextmanager
from datetime import date
from decimal import Decimal
from typing import List, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, Response, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.dependencies import get_current_user, require_permission
from app.core.tenant_scope import resolve_create_society_id
from app.db.session import get_db
from app.models.user import User
from app.modules.billing.models.billing import MaintenanceBill
from app.modules.developer_advance.models.developer_advance import (
    APPROVED, Developer, DeveloperAdvanceAdjustment, DeveloperAdvanceBatch, DeveloperAdvanceDocument, DeveloperAdvanceEvent,
    DeveloperAdvanceRecord, DeveloperRecovery, DeveloperRecoveryAllocation,
)
from app.modules.developer_advance import help_content as hc
from app.modules.developer_advance.services import guidance, importing
from app.modules.developer_advance.services.adjustment import AdjustmentEngine
from app.modules.developer_advance.services.batches import BatchService, scoped
from app.modules.developer_advance.services.common import money, flat_label
from app.modules.developer_advance.services.recovery import (
    RecoveryService, allocated_total, recoverable_outstanding, unapplied_amount,
)
from app.modules.developer_advance.services.reports import REPORT_KEYS, AdvanceReports, Filters, report_xlsx

router = APIRouter(prefix="/developer-advance", tags=["Developer maintenance advance"])

VIEW = Depends(require_permission("view_developer_advance"))
IMPORT = Depends(require_permission("import_developer_advance"))
VERIFY = Depends(require_permission("verify_developer_advance"))
APPROVE = Depends(require_permission("approve_developer_advance"))
POST = Depends(require_permission("post_developer_advance"))
VIEW_ADJ = Depends(require_permission("view_advance_adjustments"))
RECORD_REC = Depends(require_permission("record_developer_recovery"))
ALLOCATE = Depends(require_permission("allocate_developer_recovery"))
REVERSE = Depends(require_permission("reverse_developer_advance"))
MANAGER = Depends(require_permission("manager_above"))

MAX_DOC_BYTES = 5_000_000
_XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


@contextmanager
def atomic(db: Session):
    """Everything inside succeeds and is committed, or none of it is (a savepoint rolls the operation back)."""
    try:
        with db.begin_nested():
            yield
        db.commit()
    except Exception:
        raise


def _sid(user: User, society_id: UUID) -> UUID:
    scoped(user, society_id)
    return society_id


# ── schemas ───────────────────────────────────────────────────────────────────

class RowsBody(BaseModel):
    rows: List[dict] = Field(max_length=importing.MAX_ROWS)
    developer_id: Optional[UUID] = None
    developer_name: Optional[str] = None
    title: Optional[str] = None
    dry_run: bool = True


class ExplainBody(BaseModel):
    message: str = Field(max_length=1000)


class VerifyBody(BaseModel):
    record_ids: Optional[List[UUID]] = None
    note: Optional[str] = None


class SubmitBody(BaseModel):
    control_total: Decimal
    note: Optional[str] = None


class HandoverBody(BaseModel):
    accepted: bool
    reference: Optional[str] = None


class NoteBody(BaseModel):
    note: Optional[str] = None


class ReasonBody(BaseModel):
    reason: str


class PostBody(BaseModel):
    posting_date: Optional[date] = None
    activate: bool = True       # settle the flats' already-open bills from the newly active advances


class RecordUpdate(BaseModel):
    flat_id: Optional[UUID] = None
    resident_id: Optional[UUID] = None
    original_amount: Optional[Decimal] = None
    already_consumed: Optional[Decimal] = None
    payment_reference: Optional[str] = None
    supporting_document: Optional[str] = None
    notes: Optional[str] = None
    start_period: Optional[date] = None
    end_period: Optional[date] = None


class ReassignBody(BaseModel):
    resident_id: Optional[UUID] = None
    reason: str


class AllocationIn(BaseModel):
    advance_id: UUID
    amount: Decimal


class RecoveryBody(BaseModel):
    developer_id: UUID
    received_on: date
    amount: Decimal
    bank_account_id: Optional[UUID] = None
    reference: str
    notes: Optional[str] = None
    supporting_document: Optional[str] = None
    allocations: List[AllocationIn] = []
    idempotency_key: Optional[str] = None


class AllocateBody(BaseModel):
    allocations: List[AllocationIn]
    allocated_on: Optional[date] = None


class SettlementBody(BaseModel):
    developer_id: UUID
    settled_on: date
    allocations: List[AllocationIn]
    reference: str
    reason: str
    supporting_document: str
    settlement_account_id: Optional[UUID] = None
    idempotency_key: Optional[str] = None


# ── output ────────────────────────────────────────────────────────────────────

def _record_out(db: Session, r: DeveloperAdvanceRecord) -> dict:
    return {
        "id": str(r.id), "batch_id": str(r.batch_id), "developer_id": str(r.developer_id),
        "wing_id": str(r.wing_id) if r.wing_id else None, "wing": r.wing.name if r.wing else None,
        "flat_id": str(r.flat_id), "flat": r.flat.flat_number if r.flat else None, "flat_label": flat_label(r.flat),
        "resident_id": str(r.resident_id) if r.resident_id else None, "resident": r.resident.full_name if r.resident else None,
        "line_no": r.line_no, "source_record_id": r.source_record_id,
        "original_amount": str(money(r.original_amount)), "already_consumed": str(money(r.already_consumed)),
        "recognised_amount": str(money(r.recognised_amount)), "remaining_amount": str(money(r.remaining_amount)),
        "adjusted_amount": str(money(r.recognised_amount) - money(r.remaining_amount)) if r.status in ("POSTED", "PARTIALLY_ADJUSTED", "FULLY_ADJUSTED", "REVERSED") else "0.00",
        "recovered_amount": str(allocated_total_for_advance(db, r)),
        "developer_recoverable": str(recoverable_outstanding(db, r)),
        "original_payment_date": r.original_payment_date.isoformat(), "payment_reference": r.payment_reference,
        "start_period": r.start_period.isoformat(), "end_period": r.end_period.isoformat(),
        "supporting_document": r.supporting_document, "notes": r.notes,
        "verification_status": r.verification_status, "status": r.status, "needs_owner_review": r.needs_owner_review,
        "approved_at": r.approved_at.isoformat() if r.approved_at else None,
        "posted_at": r.posted_at.isoformat() if r.posted_at else None,
        "opening_voucher_id": str(r.opening_voucher_id) if r.opening_voucher_id else None,
    }


def allocated_total_for_advance(db: Session, r: DeveloperAdvanceRecord) -> Decimal:
    from app.modules.developer_advance.services.recovery import allocated_to_advance
    return allocated_to_advance(db, r.id)


def _batch_out(b: DeveloperAdvanceBatch, user: Optional[User] = None) -> dict:
    """The batch as the screens show it, with who prepared, submitted and approved it (by name). With `user`, also
    whether that person prepared or submitted it: the one who did cannot approve it while another approver exists."""
    from sqlalchemy.orm import object_session
    db = object_session(b)
    ids = {i for i in (b.created_by, b.submitted_by, b.approved_by) if i}
    names = {u.id: u.full_name for u in db.query(User).filter(User.id.in_(ids)).all()} if db and ids else {}
    out = _batch_core(b)
    out.update({
        "created_by_name": names.get(b.created_by), "submitted_by": str(b.submitted_by) if b.submitted_by else None,
        "submitted_by_name": names.get(b.submitted_by), "approved_by_name": names.get(b.approved_by),
    })
    if user is not None:
        out["you_prepared"] = user.id in (b.created_by, b.submitted_by)
    return out


def _batch_core(b: DeveloperAdvanceBatch) -> dict:
    return {
        "id": str(b.id), "batch_number": b.batch_number, "title": b.title, "developer_id": str(b.developer_id),
        "developer": b.developer.name if b.developer else None, "status": b.status,
        "handover_acceptance": b.handover_acceptance, "handover_reference": b.handover_reference,
        "source_file_name": b.source_file_name, "posting_date": b.posting_date.isoformat() if b.posting_date else None,
        "total_amount": str(money(b.total_amount)), "record_count": b.record_count,
        "created_by": str(b.created_by) if b.created_by else None, "submitted_at": b.submitted_at.isoformat() if b.submitted_at else None,
        "approved_at": b.approved_at.isoformat() if b.approved_at else None, "posted_at": b.posted_at.isoformat() if b.posted_at else None,
        "opening_voucher_id": str(b.opening_voucher_id) if b.opening_voucher_id else None,
        "rejected_reason": b.rejected_reason, "created_at": b.created_at.isoformat(),
    }


def _recovery_out(db: Session, rc: DeveloperRecovery) -> dict:
    from app.modules.accounts.models.accounts import Voucher
    vno = db.query(Voucher.voucher_number).filter(Voucher.id == rc.voucher_id).scalar() if rc.voucher_id else None
    return {
        "id": str(rc.id), "recovery_number": rc.recovery_number, "kind": rc.kind, "developer_id": str(rc.developer_id),
        "developer": rc.developer.name if rc.developer else None, "received_on": rc.received_on.isoformat(),
        "amount": str(money(rc.amount)), "allocated": str(allocated_total(db, rc.id)), "unapplied": str(unapplied_amount(db, rc)),
        "bank_account_id": str(rc.bank_account_id) if rc.bank_account_id else None, "reference": rc.reference,
        "supporting_document": rc.supporting_document, "notes": rc.notes, "voucher_number": vno,
        "allocation_status": ("REVERSED" if rc.reversed_at else "SETTLEMENT" if rc.kind == "settlement" else
                              "UNAPPLIED" if allocated_total(db, rc.id) == 0 else
                              "FULLY_ALLOCATED" if unapplied_amount(db, rc) == 0 else "PARTIALLY_ALLOCATED"),
        "reversed": rc.reversed_at is not None, "reversal_reason": rc.reversal_reason,
        "allocations": [{"id": str(a.id), "advance_id": str(a.advance_id), "flat_id": str(a.flat_id), "flat": flat_label(a.flat),
                         "amount": str(money(a.amount)), "mode": a.mode, "allocated_on": a.allocated_on.isoformat(),
                         "reversed": a.reversed_at is not None} for a in rc.allocations],
    }


def _developer(db: Session, society_id: UUID, developer_id: UUID) -> Developer:
    dev = db.get(Developer, developer_id)
    if dev is None or dev.society_id != society_id:
        raise HTTPException(404, "Developer not found")
    return dev


def _alloc(items: List[AllocationIn]) -> List[dict]:
    return [{"advance_id": a.advance_id, "amount": a.amount} for a in items]


# ── dashboard, developers ─────────────────────────────────────────────────────

@router.get("/society/{society_id}/dashboard", dependencies=[VIEW])
def dashboard(society_id: UUID, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    sid = _sid(user, society_id)
    rep = AdvanceReports(db)
    out = rep.dashboard(sid)
    out["developers"] = rep.developer_position(sid)
    return out


@router.get("/help")
def help_content_route(user: User = Depends(get_current_user)):
    """The words the screens show: field hints, panels, the error guide. Static text, no figures."""
    return hc.public()


@router.post("/help/explain-error")
def explain_error_route(body: ExplainBody, user: User = Depends(get_current_user)):
    return hc.explain_error(body.message) or {"id": None, "title": None, "what": body.message[:300], "why": None, "fix": None,
                                              "approval": None}


@router.get("/society/{society_id}/guide", dependencies=[VIEW])
def guide(society_id: UUID, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return guidance.workflow_state(db, _sid(user, society_id), user)


@router.get("/society/{society_id}/developers", dependencies=[VIEW])
def developers(society_id: UUID, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    sid = _sid(user, society_id)
    return [{"id": str(d.id), "name": d.name, "contact_person": d.contact_person, "phone": d.phone, "email": d.email}
            for d in db.query(Developer).filter(Developer.society_id == sid).order_by(Developer.name)]


# ── import ────────────────────────────────────────────────────────────────────

@router.get("/import/template", dependencies=[VIEW])
def template(format: str = Query("csv", pattern="^(csv|xlsx)$")):
    if format == "xlsx":
        return Response(importing.template_xlsx(), media_type=_XLSX,
                        headers={"Content-Disposition": "attachment; filename=developer_advance_template.xlsx"})
    return Response(importing.template_csv(), media_type="text/csv",
                    headers={"Content-Disposition": "attachment; filename=developer_advance_template.csv"})


def _import(db: Session, user: User, society_id: UUID, rows: List[dict], developer_id, developer_name, title, dry_run,
            filename, request):
    sid = _sid(user, society_id)
    results = importing.validate_rows(db, sid, rows)
    summary = importing.summary(results)
    if dry_run:
        return {"dry_run": True, "summary": summary, "rows": importing.public(results)}
    with atomic(db):
        svc = BatchService(db)
        dev = svc.developer(sid, developer_id, developer_name, user)
        batch = svc.create_batch(sid, dev, results, user, title=title, source_file_name=filename, request=request)
    return {"dry_run": False, "summary": summary, "batch": _batch_out(batch), "rows": importing.public(results)}


@router.post("/society/{society_id}/import", dependencies=[IMPORT])
def import_rows(society_id: UUID, body: RowsBody, request: Request, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Check (dry_run, the default) or import rows already read from a sheet. A file with any error imports nothing."""
    return _import(db, user, society_id, body.rows, body.developer_id, body.developer_name, body.title, body.dry_run, None, request)


@router.post("/society/{society_id}/import-file", dependencies=[IMPORT])
def import_file(society_id: UUID, request: Request, file: UploadFile = File(...), developer_id: Optional[UUID] = Form(None),
                developer_name: Optional[str] = Form(None), title: Optional[str] = Form(None), dry_run: bool = Form(True),
                db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    content = file.file.read()
    if len(content) > 8_000_000:
        raise HTTPException(422, "The file is too large")
    rows = importing.rows_from_file(file.filename or "", content)
    return _import(db, user, society_id, rows, developer_id, developer_name, title, dry_run, file.filename, request)


@router.post("/society/{society_id}/import/errors", dependencies=[IMPORT])
def import_errors(society_id: UUID, body: RowsBody, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """The validation errors and warnings of these rows as a CSV the sender can fix and upload again."""
    sid = _sid(user, society_id)
    csv_text = importing.errors_csv(importing.validate_rows(db, sid, body.rows))
    return Response(csv_text, media_type="text/csv", headers={"Content-Disposition": "attachment; filename=developer_advance_errors.csv"})


# ── batches ───────────────────────────────────────────────────────────────────

@router.get("/society/{society_id}/batches", dependencies=[VIEW])
def batches(society_id: UUID, status: Optional[str] = None, skip: int = 0, limit: int = Query(50, le=200),
            db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    sid = _sid(user, society_id)
    q = db.query(DeveloperAdvanceBatch).filter(DeveloperAdvanceBatch.society_id == sid)
    if status:
        q = q.filter(DeveloperAdvanceBatch.status == status)
    return [_batch_out(b, user) for b in q.order_by(DeveloperAdvanceBatch.created_at.desc()).offset(skip).limit(limit)]


@router.get("/batches/{batch_id}", dependencies=[VIEW])
def batch_detail(batch_id: UUID, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    svc = BatchService(db)
    b = svc.get_batch(batch_id, user)
    out = _batch_out(b, user)
    out["records"] = [_record_out(db, r) for r in svc._records(b)]
    out["history"] = _history(db, b.society_id, "batch", b.id)
    return out


def _history(db: Session, society_id: UUID, entity_type: str, entity_id: UUID) -> List[dict]:
    from app.models.user import User as U
    rows = (db.query(DeveloperAdvanceEvent, U.full_name).outerjoin(U, U.id == DeveloperAdvanceEvent.user_id)
            .filter(DeveloperAdvanceEvent.society_id == society_id, DeveloperAdvanceEvent.entity_type == entity_type,
                    DeveloperAdvanceEvent.entity_id == entity_id).order_by(DeveloperAdvanceEvent.created_at).all())
    return [{"at": e.created_at.isoformat(), "action": e.action, "from": e.from_status, "to": e.to_status, "note": e.note,
             "by": name} for e, name in rows]


@router.post("/batches/{batch_id}/verify", dependencies=[VERIFY])
def verify(batch_id: UUID, body: VerifyBody, request: Request, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    with atomic(db):
        b = BatchService(db).verify(batch_id, user, body.record_ids, body.note, request)
    return _batch_out(b)


@router.post("/batches/{batch_id}/submit", dependencies=[IMPORT])
def submit(batch_id: UUID, body: SubmitBody, request: Request, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    with atomic(db):
        b = BatchService(db).submit(batch_id, body.control_total, user, body.note, request)
    return _batch_out(b)


@router.post("/batches/{batch_id}/handover", dependencies=[APPROVE])
def handover(batch_id: UUID, body: HandoverBody, request: Request, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    with atomic(db):
        b = BatchService(db).record_handover_acceptance(batch_id, body.accepted, body.reference, user, request)
    return _batch_out(b)


@router.post("/batches/{batch_id}/approve", dependencies=[APPROVE])
def approve(batch_id: UUID, body: NoteBody, request: Request, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    with atomic(db):
        b = BatchService(db).approve(batch_id, user, body.note, request)
    return _batch_out(b)


@router.post("/batches/{batch_id}/reject", dependencies=[APPROVE])
def reject(batch_id: UUID, body: ReasonBody, request: Request, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    with atomic(db):
        b = BatchService(db).reject(batch_id, body.reason, user, request)
    return _batch_out(b)


@router.get("/batches/{batch_id}/preview", dependencies=[VIEW])
def preview(batch_id: UUID, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return BatchService(db).preview(batch_id, user)


@router.post("/batches/{batch_id}/post", dependencies=[POST])
def post_batch(batch_id: UUID, body: PostBody, request: Request, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Post the opening vouchers (all or nothing), then — `activate` — settle the flats' open bills from the new advances."""
    activation = None
    with atomic(db):
        svc = BatchService(db)
        b = svc.post(batch_id, user, body.posting_date, request)
        flat_ids = {r.flat_id for r in svc._records(b)}
    if body.activate:
        with atomic(db):
            activation = AdjustmentEngine(db).adjust_open_bills(b.society_id, user, flat_ids, request)
    return {"batch": _batch_out(b), "activation": activation}


class ApprovePostBody(PostBody):
    note: Optional[str] = None


@router.post("/batches/{batch_id}/approve-and-post", dependencies=[APPROVE, POST])
def approve_and_post(batch_id: UUID, body: ApprovePostBody, request: Request, db: Session = Depends(get_db),
                     user: User = Depends(get_current_user)):
    """Approve and post in one step, for the person who has seen the preview. Same rules as doing them one by one: the
    batch must be submitted with the handover accepted, someone other than the preparer approves it while another
    approver exists, and approval plus posting are one transaction - if the posting fails nothing is approved.
    A batch already approved (but not yet posted) is simply posted."""
    activation = None
    with atomic(db):
        svc = BatchService(db)
        if svc.get_batch(batch_id, user).status != APPROVED:
            svc.approve(batch_id, user, body.note, request)
        b = svc.post(batch_id, user, body.posting_date, request)
        flat_ids = {r.flat_id for r in svc._records(b)}
    if body.activate:
        with atomic(db):
            activation = AdjustmentEngine(db).adjust_open_bills(b.society_id, user, flat_ids, request)
    return {"batch": _batch_out(b), "activation": activation}


# ── advance records ───────────────────────────────────────────────────────────

@router.get("/society/{society_id}/records", dependencies=[VIEW])
def records(society_id: UUID, wing_id: Optional[UUID] = None, flat_id: Optional[UUID] = None, resident_id: Optional[UUID] = None,
            developer_id: Optional[UUID] = None, status: Optional[str] = None, batch_id: Optional[UUID] = None,
            period_from: Optional[date] = None, period_to: Optional[date] = None, skip: int = 0,
            limit: int = Query(100, le=500), db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    sid = _sid(user, society_id)
    from app.modules.developer_advance.services.reports import _rec_filters
    f = Filters(society_id=sid, wing_id=wing_id, flat_id=flat_id, resident_id=resident_id, developer_id=developer_id,
                status=status, period_from=period_from, period_to=period_to)
    q = _rec_filters(db.query(DeveloperAdvanceRecord), f)
    if batch_id:
        q = q.filter(DeveloperAdvanceRecord.batch_id == batch_id)
    total = q.count()
    rows = q.order_by(DeveloperAdvanceRecord.wing_id, DeveloperAdvanceRecord.flat_id, DeveloperAdvanceRecord.original_payment_date,
                      DeveloperAdvanceRecord.line_no).offset(skip).limit(limit).all()
    return {"total": total, "items": [_record_out(db, r) for r in rows]}


@router.get("/records/{record_id}", dependencies=[VIEW])
def record_detail(record_id: UUID, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    r = BatchService(db).get_record(record_id, user)
    out = _record_out(db, r)
    out["history"] = _history(db, r.society_id, "record", r.id)
    out["documents"] = [{"id": str(d.id), "file_name": d.file_name, "mime_type": d.mime_type, "size_bytes": d.size_bytes}
                        for d in db.query(DeveloperAdvanceDocument).filter(DeveloperAdvanceDocument.owner_type == "record",
                                                                           DeveloperAdvanceDocument.owner_id == r.id)]
    return out


@router.patch("/records/{record_id}", dependencies=[IMPORT])
def update_record(record_id: UUID, body: RecordUpdate, request: Request, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    with atomic(db):
        r = BatchService(db).update_record(record_id, body.model_dump(exclude_unset=True), user, request)
    return _record_out(db, r)


@router.post("/records/{record_id}/reject", dependencies=[VERIFY])
def reject_record(record_id: UUID, body: ReasonBody, request: Request, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    with atomic(db):
        r = BatchService(db).reject_record(record_id, body.reason, user, request)
    return _record_out(db, r)


@router.post("/records/{record_id}/reverse", dependencies=[REVERSE])
def reverse_record(record_id: UUID, body: ReasonBody, request: Request, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    with atomic(db):
        r = BatchService(db).reverse_record(record_id, body.reason, user, request)
    return _record_out(db, r)


@router.post("/records/{record_id}/reassign-resident", dependencies=[REVERSE])
def reassign_resident(record_id: UUID, body: ReassignBody, request: Request, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    with atomic(db):
        r = BatchService(db).reassign_resident(record_id, body.resident_id, body.reason, user, request)
    return _record_out(db, r)


def _owner(db: Session, user: User, owner_type: str, owner_id: UUID) -> UUID:
    model = {"record": DeveloperAdvanceRecord, "batch": DeveloperAdvanceBatch, "recovery": DeveloperRecovery}.get(owner_type)
    if model is None:
        raise HTTPException(422, "owner_type must be record, batch or recovery")
    obj = db.get(model, owner_id)
    if obj is None:
        raise HTTPException(404, "Not found")
    scoped(user, obj.society_id)
    return obj.society_id


@router.post("/documents/{owner_type}/{owner_id}", dependencies=[IMPORT])
def upload_document(owner_type: str, owner_id: UUID, file: UploadFile = File(...), db: Session = Depends(get_db),
                    user: User = Depends(get_current_user)):
    sid = _owner(db, user, owner_type, owner_id)
    data = file.file.read()
    if not data or len(data) > MAX_DOC_BYTES:
        raise HTTPException(422, f"The file must be between 1 byte and {MAX_DOC_BYTES // 1_000_000} MB")
    with atomic(db):
        d = DeveloperAdvanceDocument(society_id=sid, owner_type=owner_type, owner_id=owner_id, file_name=file.filename or "document",
                                     mime_type=file.content_type or "application/octet-stream", size_bytes=len(data), data=data,
                                     uploaded_by=user.id)
        db.add(d)
        db.flush()
    return {"id": str(d.id), "file_name": d.file_name, "size_bytes": d.size_bytes}


@router.get("/documents/file/{document_id}", dependencies=[VIEW])
def download_document(document_id: UUID, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    d = db.get(DeveloperAdvanceDocument, document_id)
    if d is None:
        raise HTTPException(404, "Document not found")
    scoped(user, d.society_id)
    return Response(d.data, media_type=d.mime_type, headers={"Content-Disposition": f'inline; filename="{d.file_name}"'})


# ── adjustments ───────────────────────────────────────────────────────────────

@router.get("/society/{society_id}/adjustments", dependencies=[VIEW_ADJ])
def adjustments(society_id: UUID, flat_id: Optional[UUID] = None, date_from: Optional[date] = None, date_to: Optional[date] = None,
                db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    sid = _sid(user, society_id)
    return AdvanceReports(db).run("adjustment_register", Filters(society_id=sid, flat_id=flat_id, date_from=date_from, date_to=date_to))


@router.get("/bills/{bill_id}/settlement", dependencies=[Depends(require_permission("any_member"))])
def bill_settlement(bill_id: UUID, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    from app.modules.billing.routes.billing import _get_viewable_bill
    return AdjustmentEngine(db).bill_settlement(_get_viewable_bill(db, user, bill_id))


@router.post("/bills/{bill_id}/adjust", dependencies=[MANAGER])
def adjust_bill(bill_id: UUID, request: Request, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Settle this bill from its flat's advances now (what billing does when it issues a bill). Safe to repeat."""
    bill = db.get(MaintenanceBill, bill_id)
    if bill is None:
        raise HTTPException(404, "Bill not found")
    scoped(user, bill.society_id)
    with atomic(db):
        engine = AdjustmentEngine(db)
        made = engine.adjust_bill(bill, user, request)
    return {"adjustments": len(made), "settlement": engine.bill_settlement(bill)}


@router.post("/society/{society_id}/adjust-open-bills", dependencies=[POST])
def adjust_open_bills(society_id: UUID, request: Request, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    sid = _sid(user, society_id)
    with atomic(db):
        return AdjustmentEngine(db).adjust_open_bills(sid, user, None, request)


@router.post("/adjustments/{adjustment_id}/reverse", dependencies=[REVERSE])
def reverse_adjustment(adjustment_id: UUID, body: ReasonBody, request: Request, db: Session = Depends(get_db),
                       user: User = Depends(get_current_user)):
    adj = db.get(DeveloperAdvanceAdjustment, adjustment_id)
    if adj is None:
        raise HTTPException(404, "Adjustment not found")
    scoped(user, adj.society_id)
    with atomic(db):
        AdjustmentEngine(db).reverse_adjustment(adj, body.reason, user, request)
    return {"id": str(adj.id), "reversed": True}


# ── recoveries ────────────────────────────────────────────────────────────────

@router.get("/society/{society_id}/recoveries", dependencies=[VIEW])
def recoveries(society_id: UUID, developer_id: Optional[UUID] = None, kind: Optional[str] = None, skip: int = 0,
               limit: int = Query(100, le=500), db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    sid = _sid(user, society_id)
    q = db.query(DeveloperRecovery).filter(DeveloperRecovery.society_id == sid)
    if developer_id:
        q = q.filter(DeveloperRecovery.developer_id == developer_id)
    if kind:
        q = q.filter(DeveloperRecovery.kind == kind)
    return [_recovery_out(db, rc) for rc in q.order_by(DeveloperRecovery.received_on.desc(), DeveloperRecovery.created_at.desc()).offset(skip).limit(limit)]


@router.post("/society/{society_id}/recoveries", dependencies=[RECORD_REC], status_code=201)
def record_recovery(society_id: UUID, body: RecoveryBody, request: Request, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Money the developer paid the society: Dr Bank, Cr Developer Recoverable for the flats named, the rest to the
    unapplied clearing ledger until it is allocated."""
    sid = _sid(user, society_id)
    if body.allocations and not _can(user, "allocate_developer_recovery"):
        raise HTTPException(403, "Access requires permission: allocate_developer_recovery")
    with atomic(db):
        dev = _developer(db, sid, body.developer_id)
        rc = RecoveryService(db).record(sid, dev, body.received_on, body.amount, user, bank_account_id=body.bank_account_id,
                                        reference=body.reference, notes=body.notes, supporting_document=body.supporting_document,
                                        allocations=_alloc(body.allocations), idempotency_key=body.idempotency_key, request=request)
    return _recovery_out(db, rc)


def _can(user: User, code: str) -> bool:
    from app.core.dependencies import _user_has_permission
    return _user_has_permission(user, code)


@router.post("/recoveries/{recovery_id}/allocate", dependencies=[ALLOCATE])
def allocate(recovery_id: UUID, body: AllocateBody, request: Request, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    with atomic(db):
        rc = RecoveryService(db).allocate(recovery_id, _alloc(body.allocations), user, body.allocated_on, request)
    return _recovery_out(db, rc)


@router.post("/allocations/{allocation_id}/reverse", dependencies=[REVERSE])
def reverse_allocation(allocation_id: UUID, body: ReasonBody, request: Request, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    with atomic(db):
        al = RecoveryService(db).reverse_allocation(allocation_id, body.reason, user, request)
    return {"id": str(al.id), "reversed": True}


@router.post("/recoveries/{recovery_id}/reverse", dependencies=[REVERSE])
def reverse_recovery(recovery_id: UUID, body: ReasonBody, request: Request, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    with atomic(db):
        rc = RecoveryService(db).reverse(recovery_id, body.reason, user, request)
    return _recovery_out(db, rc)


@router.post("/society/{society_id}/settlements", dependencies=[APPROVE], status_code=201)
def settle(society_id: UUID, body: SettlementBody, request: Request, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """An authorised, documented settlement or write-off of what the developer owes: no bank receipt."""
    sid = _sid(user, society_id)
    with atomic(db):
        dev = _developer(db, sid, body.developer_id)
        rc = RecoveryService(db).settle(sid, dev, body.settled_on, user, allocations=_alloc(body.allocations), reference=body.reference,
                                        reason=body.reason, supporting_document=body.supporting_document,
                                        settlement_account_id=body.settlement_account_id, idempotency_key=body.idempotency_key,
                                        request=request)
    return _recovery_out(db, rc)


# ── reports, reconciliation, drill-down ───────────────────────────────────────

@router.get("/reports", dependencies=[VIEW])
def report_list():
    return [{"key": k, "title": t} for k, t in REPORT_KEYS.items()]


@router.get("/society/{society_id}/reports/{key}", dependencies=[VIEW])
def report(society_id: UUID, key: str, fiscal_year: Optional[str] = None, wing_id: Optional[UUID] = None,
           flat_id: Optional[UUID] = None, resident_id: Optional[UUID] = None, developer_id: Optional[UUID] = None,
           period_from: Optional[date] = None, period_to: Optional[date] = None, date_from: Optional[date] = None,
           date_to: Optional[date] = None, status: Optional[str] = None, format: str = Query("json", pattern="^(json|xlsx)$"),
           db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    sid = _sid(user, society_id)
    if key not in REPORT_KEYS:
        raise HTTPException(404, "Unknown report")
    f = Filters(society_id=sid, fiscal_year=fiscal_year, wing_id=wing_id, flat_id=flat_id, resident_id=resident_id,
                developer_id=developer_id, period_from=period_from, period_to=period_to, date_from=date_from, date_to=date_to,
                status=status)
    out = AdvanceReports(db).run(key, f)
    if format == "xlsx":
        from app.models.society import Society
        soc = db.get(Society, sid)
        return Response(report_xlsx(out, soc.name if soc else ""), media_type=_XLSX,
                        headers={"Content-Disposition": f"attachment; filename={key}.xlsx"})
    return out


@router.get("/society/{society_id}/reconciliation", dependencies=[VIEW])
def reconciliation(society_id: UUID, as_of: Optional[date] = None, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return AdvanceReports(db).reconciliation(_sid(user, society_id), as_of)


@router.get("/society/{society_id}/drilldown/{control}", dependencies=[VIEW])
def drilldown(society_id: UUID, control: str, fiscal_year: Optional[str] = None, as_of: Optional[date] = None,
              db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    key = {"recoverable": "developer_advance_recoverable", "liability": "resident_advance_liability",
           "unapplied": "developer_recovery_unapplied"}.get(control)
    if key is None:
        raise HTTPException(404, "control must be recoverable, liability or unapplied")
    return AdvanceReports(db).drilldown(_sid(user, society_id), key, fiscal_year, as_of)
