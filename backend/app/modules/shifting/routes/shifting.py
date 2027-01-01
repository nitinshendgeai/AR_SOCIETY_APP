"""Shifting charges API. Settings are the committee's; requests are the flat owner's or the office's; a decision needs
the `shifting_approve` permission. What each caller may see or do is checked in the services."""
from datetime import date
from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, UploadFile
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app.core.dependencies import require_admin_committee, require_any_member
from app.models.society import Society
from app.modules.accounts.services.accounts_service import fiscal_year_bounds
from app.modules.accounts.services.bank_reconciliation_reports import register_xlsx
from app.modules.accounts.services.more_registers import register_to_csv
from app.modules.accounts.services.registers_pdf import render_register_pdf
from app.core.tenant_scope import assert_society_access
from app.db.session import get_db
from app.models.user import User
from app.modules.accounts.models.accounts import Account
from app.modules.accounts.services.voucher_documents import MAX_BYTES
from app.modules.shifting.models.shifting import ShiftingRequest, TYPE_LABELS
from app.modules.shifting.schemas.shifting import (
    CloseBilledIn, DismissIn, LinkIn, Note, PaymentIn, Reason, RequestIn, RequestUpdate, SettingsIn,
)
from app.modules.shifting.services.billed import BilledChargeService
from app.modules.shifting.services.register import VIEWS, ShiftingRegister
from app.modules.shifting.services.register_pdf import render_shifting_register_pdf
from app.modules.shifting.services.payments import ShiftingPaymentService, posting_status, voucher_of
from app.modules.shifting.services.receipt import shifting_receipt_pdf
from app.modules.shifting.services.requests import (
    CANCEL, COLLECT, VIEW, ShiftingRequestService, can, flat_label,
)
from app.modules.shifting.services.setup import ShiftingSetupService

router = APIRouter(prefix="/shifting", tags=["Shifting charges"])


def _settings_out(db: Session, s) -> dict:
    if s is None:
        return {"configured": False}
    inward, outward = db.get(Account, s.inward_ledger_id), db.get(Account, s.outward_ledger_id)
    return {"configured": True, "inward_amount": str(s.inward_amount), "outward_amount": str(s.outward_amount),
            "inward_ledger": {"id": str(inward.id), "name": inward.name},
            "outward_ledger": {"id": str(outward.id), "name": outward.name},
            "account_group": inward.group.name, "gst_enabled": s.gst_enabled}


POSTING_LABELS = {
    "posted": "Posted to accounts", "pending_verification": "Pending verification", "rejected": "Posting rejected",
    "not_posted": "Pending posting", "cancelled": "Entry cancelled", "reversed": "Entry reversed",
}


def payment_out(db: Session, p) -> dict:
    voucher = voucher_of(db, p.id)
    status = posting_status(p, voucher)
    return {
        "id": str(p.id), "receipt_number": p.receipt_number, "payment_date": p.payment_date.isoformat(),
        "amount": str(p.amount), "payment_mode": p.mode, "transaction_ref": p.transaction_ref,
        "bank_name": p.bank_name, "cash_bank_ledger": p.cash_bank.name, "remarks": p.remarks,
        "received_by_name": p.receiver.full_name if p.receiver else None,
        # Two different things: whether the receipt stands, and how far the money has got in the books
        "receipt_status": "cancelled" if p.cancelled_at else "issued",
        "posting_status": status, "posting_status_label": POSTING_LABELS[status],
        "voucher_number": voucher.voucher_number if voucher else None,
        "cancelled_at": p.cancelled_at.isoformat() if p.cancelled_at else None, "cancel_reason": p.cancel_reason,
    }


def request_out(svc: ShiftingRequestService, r: ShiftingRequest, user: User) -> dict:
    return {
        "id": str(r.id), "society_id": str(r.society_id), "request_number": r.request_number,
        "request_date": r.created_at.isoformat(), "shifting_type": r.shifting_type,
        "shifting_type_label": TYPE_LABELS[r.shifting_type], "status": r.status,
        "flat_id": str(r.flat_id), "flat": flat_label(r.flat),
        "wing": r.flat.wing.name if r.flat and r.flat.wing else None,
        "flat_number": r.flat.flat_number if r.flat else None,
        "owner_name": r.owner_name, "tenant_id": str(r.tenant_id) if r.tenant_id else None,
        "tenant_name": r.tenant_name, "contact_number": r.contact_number,
        "expected_date": r.expected_date.isoformat(), "remarks": r.remarks, "amount": str(r.amount),
        "created_by_name": r.creator.full_name if r.creator else None,
        "decided_by_name": r.decider.full_name if r.decider else None,
        "decided_at": r.decided_at.isoformat() if r.decided_at else None, "decision_note": r.decision_note,
        "can_decide": r.status == "submitted" and svc.may_decide(r, user),
        "can_collect": r.status == "approved" and can(user, COLLECT),
        "can_cancel_receipt": r.live_payment is not None and can(user, CANCEL),
        **svc.actions(r, user),
        "payments": [payment_out(svc.db, p) for p in r.payments],
        "documents": [{"id": str(d.id), "file_name": d.file_name, "mime_type": d.mime_type,
                       "size_bytes": d.size_bytes} for d in r.documents],
    }


@router.get("/settings/{society_id}")
def get_settings(society_id: UUID, db: Session = Depends(get_db), user: User = Depends(require_any_member)):
    assert_society_access(user, society_id)
    return _settings_out(db, ShiftingSetupService(db).get(society_id))


@router.put("/settings/{society_id}")
def save_settings(society_id: UUID, data: SettingsIn, request: Request, db: Session = Depends(get_db),
                  user: User = Depends(require_admin_committee)):
    assert_society_access(user, society_id)
    return _settings_out(db, ShiftingSetupService(db).save(society_id, data.model_dump(), user, request))


@router.get("/me")
def my_capabilities(db: Session = Depends(get_db), user: User = Depends(require_any_member)):
    """What this person may do, the amounts, and the flats they may raise a request for. For the screens; every action
    is still checked where it is done."""
    if user.society_id is None:
        raise HTTPException(422, "Sign in to a society")
    return ShiftingRequestService(db).capabilities(user)


@router.get("/flats/{flat_id}/people")
def flat_people(flat_id: UUID, db: Session = Depends(get_db), user: User = Depends(require_any_member)):
    """The owner and the tenants a request for this flat can name."""
    return ShiftingRequestService(db).people(flat_id, user)


@router.post("/requests", status_code=201)
def create_request(data: RequestIn, request: Request, db: Session = Depends(get_db),
                   user: User = Depends(require_any_member)):
    svc = ShiftingRequestService(db)
    return request_out(svc, svc.create(data.model_dump(), user, request), user)


@router.get("/requests/society/{society_id}")
def list_requests(society_id: UUID, status: Optional[str] = None,
                  shifting_type: Optional[str] = Query(None, pattern="^(inward|outward)$"),
                  flat_id: Optional[UUID] = None, skip: int = Query(0, ge=0), limit: int = Query(100, ge=1, le=500),
                  db: Session = Depends(get_db), user: User = Depends(require_any_member)):
    svc = ShiftingRequestService(db)
    return [request_out(svc, r, user)
            for r in svc.list(society_id, user, status, shifting_type, flat_id, skip, limit)]


@router.get("/requests/{request_id}")
def get_request(request_id: UUID, db: Session = Depends(get_db), user: User = Depends(require_any_member)):
    svc = ShiftingRequestService(db)
    return request_out(svc, svc.get(request_id, user), user)


@router.patch("/requests/{request_id}")
def update_request(request_id: UUID, data: RequestUpdate, request: Request, db: Session = Depends(get_db),
                   user: User = Depends(require_any_member)):
    svc = ShiftingRequestService(db)
    return request_out(svc, svc.update(request_id, data.model_dump(exclude_unset=True), user, request), user)


@router.post("/requests/{request_id}/approve")
def approve_request(request_id: UUID, data: Note, request: Request, db: Session = Depends(get_db),
                    user: User = Depends(require_any_member)):
    svc = ShiftingRequestService(db)
    return request_out(svc, svc.decide(request_id, user, True, data.note, request), user)


@router.post("/requests/{request_id}/reject")
def reject_request(request_id: UUID, data: Reason, request: Request, db: Session = Depends(get_db),
                   user: User = Depends(require_any_member)):
    svc = ShiftingRequestService(db)
    return request_out(svc, svc.decide(request_id, user, False, data.reason, request), user)


@router.post("/requests/{request_id}/withdraw")
def withdraw_request(request_id: UUID, data: Reason, request: Request, db: Session = Depends(get_db),
                     user: User = Depends(require_any_member)):
    svc = ShiftingRequestService(db)
    return request_out(svc, svc.withdraw(request_id, data.reason, user, request), user)


@router.post("/requests/{request_id}/documents", status_code=201)
def add_document(request_id: UUID, request: Request, file: UploadFile = File(...), db: Session = Depends(get_db),
                 user: User = Depends(require_any_member)):
    doc = ShiftingRequestService(db).add_document(
        request_id, file.filename, file.content_type, file.file.read(MAX_BYTES + 1), user, request)
    return {"id": str(doc.id), "file_name": doc.file_name, "mime_type": doc.mime_type, "size_bytes": doc.size_bytes}


@router.get("/documents/{document_id}")
def get_document(document_id: UUID, db: Session = Depends(get_db), user: User = Depends(require_any_member)):
    doc = ShiftingRequestService(db).document(document_id, user)
    return Response(content=doc.data, media_type=doc.mime_type,
                    headers={"Content-Disposition": f"inline; filename=document-{doc.id}",
                             "X-Content-Type-Options": "nosniff"})


@router.post("/requests/{request_id}/payment", status_code=201)
def collect_payment(request_id: UUID, data: PaymentIn, request: Request, db: Session = Depends(get_db),
                    user: User = Depends(require_any_member)):
    done = ShiftingPaymentService(db).collect(request_id, data.model_dump(), user, request)
    return request_out(ShiftingRequestService(db), done, user)


@router.post("/payments/{payment_id}/cancel")
def cancel_payment(payment_id: UUID, data: Reason, request: Request, db: Session = Depends(get_db),
                   user: User = Depends(require_any_member)):
    done = ShiftingPaymentService(db).cancel(payment_id, data.reason, user, request)
    return request_out(ShiftingRequestService(db), done, user)


def receipt_response(db: Session, payment) -> Response:
    return Response(content=shifting_receipt_pdf(db, payment), media_type="application/pdf",
                    headers={"Content-Disposition": f"inline; filename=Receipt-{payment.receipt_number}.pdf"})


@router.get("/payments/{payment_id}/receipt.pdf")
def payment_receipt_pdf(payment_id: UUID, db: Session = Depends(get_db), user: User = Depends(require_any_member)):
    return receipt_response(db, ShiftingPaymentService(db).by_id(payment_id, user))


# ── Charges already billed on maintenance bills ──────────────────────────────

def _billed(db: Session, req, user: User) -> dict:
    return {"request": request_out(ShiftingRequestService(db), req, user), **BilledChargeService(db).review(req)}


@router.get("/requests/{request_id}/billed")
def billed_charges(request_id: UUID, db: Session = Depends(get_db), user: User = Depends(require_any_member)):
    return _billed(db, ShiftingRequestService(db).get(request_id, user), user)


@router.post("/requests/{request_id}/billed/link")
def link_billed(request_id: UUID, data: LinkIn, request: Request, db: Session = Depends(get_db),
                user: User = Depends(require_any_member)):
    return _billed(db, BilledChargeService(db).link(request_id, data.line_item_id, data.note, user, request), user)


@router.post("/requests/{request_id}/billed/dismiss")
def dismiss_billed(request_id: UUID, data: DismissIn, request: Request, db: Session = Depends(get_db),
                   user: User = Depends(require_any_member)):
    done = BilledChargeService(db).dismiss(request_id, data.line_item_id, data.flat_charge_id, data.reason, user,
                                           request)
    return _billed(db, done, user)


@router.post("/requests/{request_id}/billed/close")
def close_billed(request_id: UUID, data: CloseBilledIn, request: Request, db: Session = Depends(get_db),
                 user: User = Depends(require_any_member)):
    return _billed(db, BilledChargeService(db).close(request_id, data.note, data.charge_paid, user, request), user)


@router.post("/requests/{request_id}/billed/reopen")
def reopen_billed(request_id: UUID, data: Reason, request: Request, db: Session = Depends(get_db),
                  user: User = Depends(require_any_member)):
    return _billed(db, BilledChargeService(db).reopen(request_id, data.reason, user, request), user)


@router.get("/flats/{flat_id}/unpaid")
def unpaid_for_flat(flat_id: UUID, db: Session = Depends(get_db), user: User = Depends(require_any_member)):
    """For a warning on the flat and move-in / move-out screens. It blocks nothing."""
    svc = ShiftingRequestService(db)
    if user.society_id is None:
        raise HTTPException(422, "Sign in to a society")
    rows = [r for r in svc.list(user.society_id, user, flat_id=flat_id, limit=500)
            if r.status in ("submitted", "approved")]
    return {"count": len(rows), "amount": str(sum((r.amount for r in rows), 0)),
            "requests": [{"id": str(r.id), "request_number": r.request_number, "shifting_type": r.shifting_type,
                          "status": r.status, "amount": str(r.amount)} for r in rows]}


# ── Registers ────────────────────────────────────────────────────────────────

def _viewer(society_id: UUID, user: User) -> None:
    assert_society_access(user, society_id)
    if not can(user, VIEW):
        raise HTTPException(403, "You can't see the shifting reports")


def _printed(db: Session, society_id: UUID, reg: dict, format: str):
    if format == "json":
        return reg
    society = db.get(Society, society_id)
    name = reg["title"].replace(" ", "-")
    if format == "csv":
        content, media = register_to_csv(reg), "text/csv"
    elif format == "xlsx":
        content = register_xlsx(reg, society.name if society else "")
        media = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    else:
        content = (render_shifting_register_pdf(reg, society) if reg["kind"] == "shifting"
                   else render_register_pdf(reg, society))
        media = "application/pdf"
    return Response(content=content, media_type=media,
                    headers={"Content-Disposition": f"attachment; filename={name}.{format}"})


_FORMATS = "^(json|pdf|csv|xlsx)$"


@router.get("/register/{society_id}")
def shifting_register(
        society_id: UUID, view: str = Query("date", pattern=f"^({'|'.join(VIEWS)})$"), fy: Optional[str] = None,
        date_from: Optional[date] = None, date_to: Optional[date] = None, wing_id: Optional[UUID] = None,
        flat_id: Optional[UUID] = None, owner: Optional[str] = None, tenant: Optional[str] = None,
        shifting_type: Optional[str] = Query(None, pattern="^(inward|outward)$"), ledger_id: Optional[UUID] = None,
        receipt_number: Optional[str] = None, status: Optional[str] = None,
        format: str = Query("json", pattern=_FORMATS), db: Session = Depends(get_db),
        user: User = Depends(require_any_member)):
    _viewer(society_id, user)
    if fy:
        start, end = fiscal_year_bounds(fy)
        date_from, date_to = max(date_from or start, start), min(date_to or end, end)
    reg = ShiftingRegister(db).register(
        society_id, view=view, date_from=date_from, date_to=date_to, wing_id=wing_id, flat_id=flat_id, owner=owner,
        tenant=tenant, shifting_type=shifting_type, ledger_id=ledger_id, receipt_number=receipt_number, status=status)
    return _printed(db, society_id, reg, format)


@router.get("/billed/{society_id}")
def billed_register(society_id: UUID, format: str = Query("json", pattern=_FORMATS), db: Session = Depends(get_db),
                    user: User = Depends(require_any_member)):
    _viewer(society_id, user)
    return _printed(db, society_id, ShiftingRegister(db).billed_history(society_id), format)
