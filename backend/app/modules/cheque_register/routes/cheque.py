from datetime import date
from typing import List, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response
from sqlalchemy.orm import Session

from app.core.dependencies import get_current_user, require_admin_committee_or_accounts_entry
from app.db.session import get_db
from app.models.user import User
from app.modules.cheque_register.schemas.cheque import ActionIn, BookIn, BookOut, ChequeIn, ChequeOut, RegisterOut
from app.modules.cheque_register.services.cheque_service import ChequeService

router = APIRouter(prefix="/cheques", tags=["Cheque register"])
# The committee, and the accounts-entry person: these two registers are plain records and post nothing to the books
_deps = [Depends(require_admin_committee_or_accounts_entry)]
_DIR = "^(issued|received)$"


@router.post("", response_model=ChequeOut, status_code=201, dependencies=_deps)
def create_cheque(data: ChequeIn, request: Request, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return ChequeService(db).create(data, user, request)


@router.post("/books", response_model=BookOut, status_code=201, dependencies=_deps)
def create_book(data: BookIn, request: Request, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return ChequeService(db).create_book(data, user, request)


@router.get("/society/{society_id}/books", response_model=List[BookOut], dependencies=_deps)
def books(society_id: UUID, status: Optional[str] = Query(None, pattern="^(active|closed)$"), db: Session = Depends(get_db),
          user: User = Depends(get_current_user)):
    return ChequeService(db).books(society_id, user, status)


@router.post("/books/{book_id}/close", response_model=BookOut, dependencies=_deps)
def close_book(book_id: UUID, request: Request, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return ChequeService(db).close_book(book_id, user, request)


@router.get("/society/{society_id}", response_model=RegisterOut, dependencies=_deps)
def register(society_id: UUID, direction: str = Query("issued", pattern=_DIR),
             status: Optional[str] = Query(None, pattern="^(open|stale|ready|post_dated|issued|cleared|cancelled|stopped|held|deposited|bounced|returned)$"),
             search: Optional[str] = None, date_from: Optional[date] = None, date_to: Optional[date] = None,
             book_id: Optional[UUID] = None, as_of: Optional[date] = None, db: Session = Depends(get_db),
             user: User = Depends(get_current_user)):
    return ChequeService(db).register(society_id, user, direction, status, search, date_from, date_to, book_id, as_of)


@router.get("/society/{society_id}/pdf", dependencies=_deps)
def register_pdf(society_id: UUID, direction: str = Query("issued", pattern=_DIR), status: Optional[str] = Query(None, pattern="^(open|stale|ready|post_dated|issued|cleared|cancelled|stopped|held|deposited|bounced|returned)$"),
                 as_of: Optional[date] = None, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    pdf = ChequeService(db).pdf(society_id, user, direction, status, as_of)
    return Response(content=pdf, media_type="application/pdf", headers={"Content-Disposition": "inline; filename=cheque-register.pdf"})


@router.get("/{cheque_id}", response_model=ChequeOut, dependencies=_deps)
def get_cheque(cheque_id: UUID, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return ChequeService(db).get(cheque_id, user)


@router.put("/{cheque_id}", response_model=ChequeOut, dependencies=_deps)
def update_cheque(cheque_id: UUID, data: ChequeIn, request: Request, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return ChequeService(db).update(cheque_id, data, user, request)


@router.post("/{cheque_id}/action", response_model=ChequeOut, dependencies=_deps)
def act(cheque_id: UUID, data: ActionIn, request: Request, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return ChequeService(db).act(cheque_id, data, user, request)
