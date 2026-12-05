from typing import List, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response
from sqlalchemy.orm import Session

from app.core.dependencies import get_current_user, require_admin_committee
from app.db.session import get_db
from app.models.user import User
from app.modules.payroll.schemas.payroll import (
    AdjustIn, AdvanceClose, AdvanceIn, AdvanceOut, Applicability, PayIn, Register, RunCreate, RunOut, RunRow, SettingsIn,
    SettingsOut,
)
from app.modules.payroll.services.payroll_run_service import PayrollRunService

router = APIRouter(prefix="/payroll", tags=["Payroll"])
_deps = [Depends(require_admin_committee)]


@router.get("/settings/{society_id}", response_model=SettingsOut, dependencies=_deps)
def get_settings(society_id: UUID, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return PayrollRunService(db).settings(society_id, user)


@router.put("/settings", response_model=SettingsOut, dependencies=_deps)
def put_settings(data: SettingsIn, request: Request, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return PayrollRunService(db).put_settings(data, user, request)


@router.get("/applicability/{staff_id}", response_model=Applicability, dependencies=_deps)
def applicability(staff_id: UUID, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Whether PF and ESI apply to this staff member's current salary structure, and why."""
    return PayrollRunService(db).applicability(staff_id, user)


@router.post("/advances", response_model=AdvanceOut, status_code=201, dependencies=_deps)
def add_advance(data: AdvanceIn, request: Request, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return PayrollRunService(db).add_advance(data, user, request)


@router.get("/advances/society/{society_id}", response_model=List[AdvanceOut], dependencies=_deps)
def list_advances(society_id: UUID, staff_id: Optional[UUID] = None,
                  status: Optional[str] = Query(None, pattern="^(open|closed|waived)$"),
                  db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return PayrollRunService(db).list_advances(society_id, user, staff_id, status)


@router.post("/advances/{advance_id}/waive", response_model=AdvanceOut, dependencies=_deps)
def waive_advance(advance_id: UUID, data: AdvanceClose, request: Request, db: Session = Depends(get_db),
                  user: User = Depends(get_current_user)):
    """Stop recovering an advance (written off or settled otherwise)."""
    return PayrollRunService(db).close_advance(advance_id, data, user, request)


@router.post("/runs", response_model=RunOut, status_code=201, dependencies=_deps)
def create_run(data: RunCreate, request: Request, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Calculate the month's pay for every staff member with a salary structure (a draft until finalized)."""
    return PayrollRunService(db).create_run(data, user, request)


@router.get("/runs/society/{society_id}", response_model=List[RunRow], dependencies=_deps)
def list_runs(society_id: UUID, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return PayrollRunService(db).list_runs(society_id, user)


@router.get("/runs/{run_id}", response_model=RunOut, dependencies=_deps)
def get_run(run_id: UUID, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return PayrollRunService(db).get_run(run_id, user)


@router.get("/runs/{run_id}/payslips/{payslip_id}/pdf", dependencies=_deps)
def payslip_pdf(run_id: UUID, payslip_id: UUID, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """One payslip on the society's letterhead; only once the run is finalized."""
    pdf, name = PayrollRunService(db).payslip_pdf(run_id, payslip_id, user)
    return Response(content=pdf, media_type="application/pdf", headers={"Content-Disposition": f"inline; filename={name}.pdf"})


@router.post("/runs/{run_id}/recalculate", response_model=RunOut, dependencies=_deps)
def recalculate(run_id: UUID, request: Request, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return PayrollRunService(db).recompute(run_id, user, request)


@router.post("/runs/{run_id}/payslips/{payslip_id}/adjust", response_model=RunOut, dependencies=_deps)
def adjust(run_id: UUID, payslip_id: UUID, data: AdjustIn, request: Request, db: Session = Depends(get_db),
           user: User = Depends(get_current_user)):
    """Add a bonus or a one-off deduction to one payslip of a draft run."""
    return PayrollRunService(db).adjust(run_id, payslip_id, data, user, request)


@router.post("/runs/{run_id}/finalize", response_model=RunOut, dependencies=_deps)
def finalize(run_id: UUID, request: Request, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Lock the run: advances are recovered, the month's attendance is locked, and payslips stop changing."""
    return PayrollRunService(db).finalize(run_id, user, request)


@router.post("/runs/{run_id}/pay", response_model=RunOut, dependencies=_deps)
def pay(run_id: UUID, data: PayIn, request: Request, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return PayrollRunService(db).pay(run_id, data, user, request)


@router.get("/register/{society_id}", response_model=Register, dependencies=_deps)
def register(society_id: UUID, year: Optional[int] = None, month: Optional[int] = Query(None, ge=1, le=12),
             staff_id: Optional[UUID] = None, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """The salary payment register."""
    return PayrollRunService(db).register(society_id, user, year, month, staff_id)
