"""The guided workflow: where the society stands in the migration, read from the real batch, record and ledger states.

It only reads. It never decides whether a step is allowed (the routes and services still do); it tells the screen which
step is next, which are done, and which are locked behind an earlier one, so the order of the mandatory steps (verify →
submit → handover → approval → post) cannot be skipped from the guide.
"""
from typing import List, Optional
from uuid import UUID

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.dependencies import _user_has_permission
from app.models.user import User
from app.modules.developer_advance import help_content as hc
from app.modules.developer_advance.models.developer_advance import (
    APPROVED, BOOKED_STATUSES, IMPORTED, PENDING_ACCEPTANCE, POSTED, REJECTED, REVERSED, UNDER_REVIEW,
    DeveloperAdvanceAdjustment, DeveloperAdvanceBatch, DeveloperAdvanceRecord, DeveloperRecovery,
)

PERMISSIONS = ("view_developer_advance", "import_developer_advance", "verify_developer_advance", "approve_developer_advance",
               "post_developer_advance", "view_advance_adjustments", "record_developer_recovery", "allocate_developer_recovery",
               "reverse_developer_advance")
IN_PROGRESS = (IMPORTED, UNDER_REVIEW, PENDING_ACCEPTANCE, APPROVED)
_ORDER = {s["key"]: i for i, s in enumerate(hc.WIZARD_STEPS)}


def _pick_batch(db: Session, society_id: UUID) -> Optional[DeveloperAdvanceBatch]:
    """The batch being worked on, else the latest posted one, else nothing."""
    q = db.query(DeveloperAdvanceBatch).filter(DeveloperAdvanceBatch.society_id == society_id)
    work = q.filter(DeveloperAdvanceBatch.status.in_(IN_PROGRESS)).order_by(DeveloperAdvanceBatch.created_at.desc()).first()
    return work or q.filter(DeveloperAdvanceBatch.status == POSTED).order_by(DeveloperAdvanceBatch.created_at.desc()).first()


def workflow_state(db: Session, society_id: UUID, user: Optional[User] = None) -> dict:
    batch = _pick_batch(db, society_id)
    status = batch.status if batch else None
    unverified = 0
    if batch is not None:
        unverified = (db.query(func.count(DeveloperAdvanceRecord.id))
                      .filter(DeveloperAdvanceRecord.batch_id == batch.id, DeveloperAdvanceRecord.status != REJECTED,
                              DeveloperAdvanceRecord.verification_status != "verified").scalar() or 0)
    submitted = status in (PENDING_ACCEPTANCE, APPROVED, POSTED)
    accepted = bool(batch and batch.handover_acceptance == "accepted")
    posted = status == POSTED
    adjustments = (db.query(func.count(DeveloperAdvanceAdjustment.id)).filter(
        DeveloperAdvanceAdjustment.society_id == society_id, DeveloperAdvanceAdjustment.reversed_at.is_(None)).scalar() or 0) if posted else 0
    recoveries = (db.query(func.count(DeveloperRecovery.id)).filter(
        DeveloperRecovery.society_id == society_id, DeveloperRecovery.reversed_at.is_(None)).scalar() or 0) if posted else 0
    reconciled = None
    if posted:
        from app.modules.developer_advance.services.reports import AdvanceReports
        reconciled = bool(AdvanceReports(db).reconciliation(society_id)["ok"])

    done = {
        "prepare": batch is not None, "template": batch is not None, "import": batch is not None, "validate": batch is not None,
        "verify": batch is not None and status != IMPORTED and unverified == 0,
        "handover": submitted and accepted,
        "approve": status in (APPROVED, POSTED),
        "preview": posted,
        "post": posted,
        "adjust": posted,
        "recover": posted and recoveries > 0,
        "reconcile": bool(reconciled),
    }
    detail = {
        "verify": (f"{unverified} record(s) still to verify" if batch is not None and unverified else None),
        "handover": ("Handover accepted" if accepted else "Handover not yet accepted") if batch is not None else None,
        "adjust": (f"{adjustments} bill adjustment(s) made so far" if posted else None),
        "recover": (f"{recoveries} developer payment(s) recorded" if posted else None),
        "reconcile": (("All controls reconcile" if reconciled else "Differences found: see Reconciliation") if posted else None),
    }
    steps: List[dict] = []
    blocked = False
    for s in hc.WIZARD_STEPS:
        key = s["key"]
        if key in ("adjust", "recover", "reconcile") and posted:
            st = "done" if done[key] else "ongoing"          # after posting these are monitored, not waited for
        elif done[key]:
            st = "done"
        elif blocked:
            st = "locked"
        else:
            st = "current"
            blocked = True
        steps.append({**s, "status": st, "detail": detail.get(key),
                      "can_act": bool(user is not None and _user_has_permission(user, s["needs"]))})
    # The optional preview never holds up posting.
    if status == APPROVED:
        for st in steps:
            if st["key"] == "post":
                st["status"] = "current"
            elif st["key"] == "preview":
                st["status"] = "optional"
    total = len(steps)
    permissions = {code: bool(user is not None and _user_has_permission(user, code)) for code in PERMISSIONS}
    return {
        "permissions": permissions,
        "batch": ({"id": str(batch.id), "batch_number": batch.batch_number, "status": batch.status,
                   "handover_acceptance": batch.handover_acceptance, "unverified": unverified,
                   "record_count": batch.record_count} if batch else None),
        "steps": steps,
        "progress": {"done": sum(1 for s in steps if s["status"] == "done"), "total": total},
        "current": next((s["key"] for s in steps if s["status"] == "current"), None),
    }
