"""Correction proposals and their approval.

The agent NEVER changes a financial record on its own. It can only *propose*; a person with the right permission must
approve explicitly. Approval runs through the existing AccountsService (update_manual_voucher / cancel_manual_voucher), as
the approving user, so closed-year locks, the maker–checker rule, voucher revisions and the accounting audit log all
apply unchanged. Balances are never touched directly and nothing is ever deleted.

Safety checks at approval time, in order: caller permission (route) → proposal belongs to caller's society → still
PENDING (one-shot: a second approval is refused) → the voucher is unchanged since the proposal (state fingerprint) →
existing accounting rules (inside the service) → agent re-verifies the resulting state.
"""
import logging
from datetime import datetime
from decimal import Decimal
from typing import List, Optional
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.models.audit_log import AuditAction
from app.models.user import User
from app.modules.accounts.models.accounts import Voucher
from app.modules.accounts.services.accounts_service import AccountsService
from app.modules.accounts_agent.models.agent import AgentFinding, AgentProposal
from app.modules.accounts_agent.services import audit, engine, remarks
from app.modules.accounts_agent.services.context import money, state_fingerprint

logger = logging.getLogger(__name__)
DUPLICATE_ACTIONS = ("cancel_voucher", "reverse_voucher")
DUPLICATE_RULES = ("R-DUP-01", "R-DUP-02", "R-DUP-03", "R-DUP-04")
MAPPING_RULES = ("S-MAP-01",)


def _lines(voucher: Voucher) -> List[dict]:
    return [{"account_id": str(e.account_id), "account": e.account.name if e.account else str(e.account_id),
             "debit": str(money(e.debit)), "credit": str(money(e.credit)),
             "flat_id": str(e.flat_id) if e.flat_id else None, "vendor_id": str(e.vendor_id) if e.vendor_id else None,
             "narration": e.narration} for e in voucher.entries]


def _impact(before: List[dict], after: List[dict]) -> List[dict]:
    """Per-ledger effect of the correction: what each ledger's debit/credit totals become, and the net movement."""
    names, b, a = {}, {}, {}
    for rows, acc in ((before, b), (after, a)):
        for l in rows:
            names[l["account_id"]] = l["account"]
            d, c = acc.get(l["account_id"], (Decimal("0"), Decimal("0")))
            acc[l["account_id"]] = (d + Decimal(l["debit"]), c + Decimal(l["credit"]))
    out = []
    for aid in names:
        bd, bc = b.get(aid, (Decimal("0"), Decimal("0")))
        ad, ac = a.get(aid, (Decimal("0"), Decimal("0")))
        net = (ad - ac) - (bd - bc)
        if net or bd != ad or bc != ac:
            out.append({"account_id": aid, "account": names[aid], "debit_before": str(bd), "credit_before": str(bc),
                        "debit_after": str(ad), "credit_after": str(ac),
                        "net_effect": f"{abs(net)} {'Dr' if net > 0 else 'Cr'}" if net else "0"})
    return out


def _get_finding(db: Session, society_id: UUID, finding_id: UUID) -> AgentFinding:
    f = db.query(AgentFinding).filter(AgentFinding.id == finding_id, AgentFinding.society_id == society_id).first()
    if not f:
        raise HTTPException(404, "Finding not found")
    return f


REMEDIATION_KIND = {"funds": "Fund reclassification / approval proposal", "fund_monitoring": "Fund reclassification proposal",
                    "member_ledger": "Member allocation correction proposal",
                    "maintenance_billing": "Maintenance recalculation proposal", "charges": "Maintenance recalculation proposal",
                    "vendor_audit": "Duplicate / vendor transaction review proposal",
                    "expenditure_approval": "Compliance remediation recommendation",
                    "expenditure": "Compliance remediation recommendation"}


def _remediation(db: Session, society_id: UUID, f: AgentFinding, user: User) -> AgentProposal:
    """A compliance-scan finding gets a NON-EXECUTABLE proposal. It sets out everything a reviewer needs (existing entry,
    issue, accounting rule, legal provision, resolution, proposed correction, debit/credit impact, who is affected,
    documents, approval requirement); approving it records the decision only. Any actual correction is then made by an
    authorised person through the normal Accounts / Billing screens, under their maker-checker rules. An AI-generated
    legal conclusion never authorises a financial change."""
    v = engine.load_voucher(db, society_id, f.voucher_id) if f.voucher_id else None
    ev = f.evidence or {}
    existing = ({"voucher_number": v.voucher_number, "voucher_date": v.voucher_date.isoformat(), "amount": str(money(v.amount)),
                 "narration": v.narration, "lines": _lines(v)} if v else {"reference": f.transaction_ref, "evidence": ev})
    src = f.legal_source or {}
    kind = REMEDIATION_KIND.get(f.category, "Compliance remediation recommendation")
    before = {
        "existing_entry": existing,
        "identified_issue": f.title,
        "accounting_rule": f.expected_behaviour or None,
        "legal_provision": ({k: src.get(k) for k in ("rule_code", "version", "title", "rule_number", "act_section",
                                                      "bye_law_number", "clause", "verification_status", "legal_status")}
                            if src else None),
        "society_resolution": ev.get("resolutions"),
        "affected": {"flat_id": str(f.flat_id) if f.flat_id else None, "vendor_id": str(f.vendor_id) if f.vendor_id else None},
        "supporting_documents": (src.get("required_evidence") if src else None) or ["Voucher / bill", "Resolution", "Bye-law clause"],
        "approval_requirement": "Admin / committee review. Any correction is posted separately through Accounts or Billing "
                                "by an authorised person (maker–checker applies).",
    }
    p = AgentProposal(society_id=society_id, finding_id=f.id, voucher_id=v.id if v else None, action_type="remediation",
                      status="PENDING", voucher_fingerprint=state_fingerprint(v) if v else "-", title=f"{kind}: {f.title}"[:200],
                      explanation=f.recommended_action or "Review and decide the remediation.", before_values=before,
                      after_values={"proposed_correction": f.recommended_action, "executes_automatically": False},
                      impact=[], executable=False, created_by=user.id)
    db.add(p)
    f.status = "UNDER_REVIEW" if f.status == "NEW" else f.status
    db.flush()
    audit.record(db, society_id, "proposal_created", "proposal", p.id, user.id, {"finding": str(f.id), "action": "remediation"})
    remarks.proposal_created(db, p, f, user.id, False)
    db.commit()
    return p


def create_proposal(db: Session, society_id: UUID, finding_id: UUID, user: Optional[User], *,
                    auto: bool = False) -> AgentProposal:
    """Prepare the correction for a finding. `user` is the person who asked for it; with `auto` the agent prepared it
    itself (no person: any administrator or committee member may approve it, and the approvers are told by the caller)."""
    uid = user.id if user is not None else None
    f = _get_finding(db, society_id, finding_id)
    if (f.dedupe_key or "").startswith("SCAN:"):
        if db.query(AgentProposal.id).filter(AgentProposal.finding_id == f.id, AgentProposal.status == "PENDING").first():
            raise HTTPException(409, "This finding already has a proposal waiting for approval")
        return _remediation(db, society_id, f, user)
    v = engine.load_voucher(db, society_id, f.voucher_id) if f.voucher_id else None
    if v is None:
        raise HTTPException(409, "The voucher this finding refers to no longer exists")
    if v.is_cancelled:
        raise HTTPException(409, "The voucher is already cancelled; nothing to correct")
    if db.query(AgentProposal.id).filter(AgentProposal.finding_id == f.id, AgentProposal.status == "PENDING").first():
        raise HTTPException(409, "This finding already has a proposal waiting for approval")
    svc = AccountsService(db)
    before_lines = _lines(v)
    before = {"voucher_number": v.voucher_number, "voucher_date": v.voucher_date.isoformat(), "amount": str(money(v.amount)),
              "narration": v.narration, "reference": v.reference, "is_cancelled": False, "lines": before_lines}

    if v.source_type:
        action, executable, after, impact = "source_review", False, None, []
        title = f"Review the source of {v.voucher_number}"
        text = (f"{v.voucher_number} was posted automatically from '{v.source_type}'. Editing a generated voucher would only be "
                f"overwritten or lose the link to its source. The underlying {v.source_type} (or the posting/ledger mapping that "
                "produced it) should be corrected, then re-posted. Approving records that the review is done; it changes no books.")
    elif f.rule_code in DUPLICATE_RULES and svc.is_closed(v.society_id, v.voucher_date):
        # P1-09: a closed year is never edited. The way out the books already have (AccountsService.reverse) is a mirror
        # voucher in the open year; the original stays in its year. Approved like any other correction.
        svc._assert_manual(v, "reverse")
        if v.reversed_at:
            raise HTTPException(409, "This voucher has already been reversed; nothing to correct")
        action, executable = "reverse_voucher", True
        after = {**before, "reversed_in_open_year": True}
        impact = _impact(before_lines, [])
        title = f"Reverse duplicate {v.voucher_number} (closed year)"
        text = (f"{v.voucher_number} duplicates another voucher but its financial year ({v.fiscal_year}) is closed, so it cannot be "
                "cancelled. Approving posts its exact mirror image as a journal in the open year; the original stays in "
                "the closed year's books.")
    elif f.rule_code in DUPLICATE_RULES:
        svc._assert_manual(v, "cancel")
        action, executable = "cancel_voucher", True
        after = {**before, "is_cancelled": True}
        impact = _impact(before_lines, [])
        title = f"Cancel duplicate {v.voucher_number}"
        text = (f"Cancel {v.voucher_number}, which duplicates another voucher. Cancelling keeps the voucher on record (struck out) and "
                "removes its effect from every ledger; it is not deleted.")
    elif f.rule_code in MAPPING_RULES:
        svc._assert_manual(v, "edit")
        ev = f.evidence or {}
        wrong, right = ev.get("actual_ledger_id"), ev.get("usual_ledger_id")
        if not wrong or not right or not any(l["account_id"] == wrong for l in before_lines):
            raise HTTPException(409, "The flagged line is no longer on the voucher")
        right_acc = svc.get_account(UUID(right))
        if right_acc.society_id != society_id or not right_acc.is_active:
            raise HTTPException(409, "The usual ledger is not available")
        after_lines = [{**l, "account_id": right, "account": right_acc.name} if l["account_id"] == wrong else dict(l)
                       for l in before_lines]
        action, executable = "edit_voucher", True
        after = {**before, "lines": after_lines}
        impact = _impact(before_lines, after_lines)
        title = f"Re-map {v.voucher_number} to '{right_acc.name}'"
        text = (f"Move the flagged line from '{ev.get('actual_ledger')}' to '{right_acc.name}', the ledger this vendor's expenses normally go to. "
                "The amount and the other lines are unchanged. Editing a payment/journal puts it back for approval as usual.")
    else:
        raise HTTPException(422, "No correction can be derived automatically for this finding. Review it and mark it "
                                 "resolved or ignored, or correct the voucher manually in Accounts.")
    if auto:
        text = "The agent found this and prepared the correction for you to approve. " + text
    p = AgentProposal(society_id=society_id, finding_id=f.id, voucher_id=v.id, action_type=action,
                      status="PENDING", voucher_fingerprint=state_fingerprint(v), title=title, explanation=text,
                      before_values=before, after_values=after, impact=impact, executable=executable, created_by=uid)
    db.add(p)
    f.status = "UNDER_REVIEW" if f.status == "NEW" else f.status
    db.flush()
    audit.record(db, society_id, "proposal_created", "proposal", p.id, uid,
                 {"finding": str(f.id), "action": action, **({"prepared_by_agent": True} if auto else {})})
    remarks.proposal_created(db, p, f, uid, auto)
    db.flush()
    # The approvers' alert is a durable job in the SAME transaction as the proposal: both exist or neither does. An automatic
    # proposal is announced together with its finding (one alert, "correction ready").
    from app.modules.accounts_agent.services import notify
    try:
        if auto:
            notify.notify_correction_prepared(db, society_id, f, p, commit=False)
        else:
            notify.notify_proposal_needs_approval(db, society_id, p, commit=False)
    except Exception:  # noqa: BLE001
        logger.exception("[accounts-agent] could not record the approval alert society=%s", society_id)
    db.commit()
    notify.deliver_pending(db)
    return p


# ── Corrections the agent prepares by itself ────────────────────────────────────────────────────────────────────
#
# When the agent is CERTAIN an entry is wrong (a finding the accounting rules confirm: an exact duplicate), it prepares
# the correction itself instead of waiting to be asked. It still changes nothing: the proposal waits for one authorised
# person to approve it, and the usual checks run at approval (the voucher unchanged since, closed years, audit log).
# A suspicion (a statistical outlier, a possible duplicate) is never turned into a correction on its own.

AUTO_PREPARE_CLASS = "confirmed_validation_failure"


def auto_preparable(db: Session, f: AgentFinding) -> bool:
    """A certain finding, still new, on a voucher of this society, that has never had a proposal (a rejected or stale one
    is the person's answer and is not asked again)."""
    return (f.finding_class == AUTO_PREPARE_CLASS and f.status == "NEW" and f.voucher_id is not None
            and not (f.dedupe_key or "").startswith("SCAN:")
            and not db.query(AgentProposal.id).filter(AgentProposal.finding_id == f.id).first())


def auto_prepare(db: Session, society_id: UUID, findings: List[AgentFinding]) -> List[AgentProposal]:
    """Prepare the correction for each certain finding that has one, and tell the approvers once (the finding and the fix
    together). A finding with no automatic correction is left to the person. Never raises: this runs beside monitoring."""
    from app.modules.accounts_agent.services import notify
    from app.modules.accounts_agent.services.engine import get_settings
    out: List[AgentProposal] = []
    if get_settings(db, society_id).auto_prepare_corrections is False:      # the society turned it off
        return out
    for f in findings:
        try:
            if not auto_preparable(db, f):
                continue
            p = create_proposal(db, society_id, f.id, None, auto=True)
        except HTTPException:                     # no correction can be derived (or the voucher is gone): leave it
            db.rollback()
            continue
        except Exception:  # noqa: BLE001
            db.rollback()
            logger.exception("[accounts-agent] could not prepare a correction society=%s", society_id)
            continue
        out.append(p)                              # its "correction ready" alert was recorded with it (create_proposal)
    return out


def auto_prepare_backlog(db: Session, limit: int = 50) -> int:
    """Findings raised before this existed (or while it could not prepare) get their correction too. Idempotent."""
    rows = (db.query(AgentFinding).filter(AgentFinding.status == "NEW", AgentFinding.finding_class == AUTO_PREPARE_CLASS,
                                          AgentFinding.voucher_id.isnot(None))
            .order_by(AgentFinding.created_at).limit(limit * 4).all())
    by_society: dict = {}
    for f in rows:
        if auto_preparable(db, f):
            by_society.setdefault(f.society_id, []).append(f)
    n = 0
    for sid, fs in by_society.items():
        n += len(auto_prepare(db, sid, fs[:limit]))
    return n


def _get_proposal(db: Session, society_id: UUID, proposal_id: UUID, lock: bool = False) -> AgentProposal:
    q = db.query(AgentProposal).filter(AgentProposal.id == proposal_id, AgentProposal.society_id == society_id)
    if lock and db.get_bind().dialect.name == "postgresql":
        q = q.with_for_update()
    p = q.first()
    if not p:
        raise HTTPException(404, "Proposal not found")
    return p


def reject_proposal(db: Session, society_id: UUID, proposal_id: UUID, user: User, reason: str) -> AgentProposal:
    p = _get_proposal(db, society_id, proposal_id, lock=True)
    if p.status != "PENDING":
        raise HTTPException(409, f"Proposal is already {p.status.lower()}")
    p.status, p.decided_by, p.decided_at, p.decision_note = "REJECTED", user.id, datetime.utcnow(), reason
    audit.record(db, society_id, "proposal_rejected", "proposal", p.id, user.id, {"reason": reason[:200]})
    remarks.proposal_decided(db, p, user, "rejected", reason)
    from app.modules.accounts_agent.services import notify
    notify.notify_proposal_decided(db, society_id, p, "rejected", user.id, commit=False)      # same transaction as the decision
    db.commit()
    notify.deliver_pending(db)
    return p


EXECUTABLE_ACTIONS = ("cancel_voucher", "reverse_voucher", "edit_voucher")


def other_approvers(db: Session, society_id: UUID, proposer_id) -> List[UUID]:
    """Active administrators / committee members of THIS society other than the proposer."""
    from app.modules.accounts_agent.services import notify
    return [u for u in notify.recipients(db, society_id) if u != proposer_id]


def _assert_not_voucher_maker(db: Session, society_id: UUID, p: AgentProposal, user: User) -> None:
    """AA-09 / P1-10: for a correction the agent prepared (no human proposer), or one another person proposed, the person who made, submitted, approved or last
    edited the voucher must not be the one who approves its correction. Refused and audited; nothing is changed."""
    v = engine.load_voucher(db, society_id, p.voucher_id) if p.voucher_id else None
    if v is None:
        return
    if user.id not in {v.created_by, v.submitted_by, v.approved_by, v.edited_by}:
        return
    others = [u for u in other_approvers(db, society_id, user.id)]
    audit.record(db, society_id, "proposal_self_approval_refused", "proposal", p.id, user.id,
                 {"action": p.action_type, "reason": "approver_is_voucher_maker", "other_approvers": len(others)})
    remarks.approval_refused(db, p, user, "approver_is_voucher_maker",
                             "Maker-checker: the approver made or approved the voucher, so another authorised person must approve its correction.")
    db.commit()
    if not others:
        raise HTTPException(403, "Maker–checker: you made or approved this voucher, so someone else must approve its "
                                 "correction, and this society has no other active administrator or committee member who "
                                 "can. Add one (Administration › Users & roles). Nothing was changed.")
    raise HTTPException(403, "Maker–checker: you made or approved this voucher, so another administrator or committee "
                             "member must approve its correction. Nothing was changed.")


def assert_maker_checker(db: Session, society_id: UUID, p: AgentProposal, user: User) -> None:
    """Maker–checker (D-09 of the functional audit): a correction that changes the books must be approved by a
    different authorised person than the one who proposed it. There is no single-user bypass; a society with no
    second authorised person is told so plainly. The refusal is audited and nothing is changed."""
    if p.action_type not in EXECUTABLE_ACTIONS:
        return
    if p.created_by is None:
        _assert_not_voucher_maker(db, society_id, p, user)      # agent-prepared: the voucher's own maker cannot approve
        return
    if p.created_by != user.id:
        _assert_not_voucher_maker(db, society_id, p, user)      # P1-10: a human-proposed correction is checked the same way
        return
    others = other_approvers(db, society_id, p.created_by)
    audit.record(db, society_id, "proposal_self_approval_refused", "proposal", p.id, user.id,
                 {"action": p.action_type, "proposed_by": str(p.created_by), "other_approvers": len(others)})
    remarks.approval_refused(db, p, user, "approver_is_proposer",
                             "Maker-checker: the person who proposed a correction cannot approve it; another authorised person must.")
    db.commit()
    if not others:
        raise HTTPException(403, "Maker–checker: you proposed this correction, so someone else must approve it, and this "
                                 "society has no other active administrator or committee member who can. Add one "
                                 "(Administration › Users & roles) and ask them to review it. Nothing was changed.")
    raise HTTPException(403, "Maker–checker: you proposed this correction, so another administrator or committee member "
                             "must approve it. Nothing was changed.")


def approve_proposal(db: Session, society_id: UUID, proposal_id: UUID, user: User, note: Optional[str]) -> AgentProposal:
    p = _get_proposal(db, society_id, proposal_id, lock=True)
    if p.status != "PENDING":
        raise HTTPException(409, f"Proposal is already {p.status.lower()} and cannot be approved again")
    if p.action_type == "requeue_event":          # internal, non-financial: approved by a person when the agent could not apply it
        from app.modules.accounts_agent.services import auto_correction
        return auto_correction.approve_manually(db, society_id, p, user, note)
    assert_maker_checker(db, society_id, p, user)
    finding = db.get(AgentFinding, p.finding_id)
    if p.action_type == "remediation":            # a recommendation: recorded, never executed
        p.status, p.decided_by, p.decided_at, p.decision_note = "ACKNOWLEDGED", user.id, datetime.utcnow(), note
        p.result = {"executed": False, "note": "Remediation accepted for action; no books were changed by the agent."}
        audit.record(db, society_id, "proposal_acknowledged", "proposal", p.id, user.id)
        remarks.proposal_decided(db, p, user, "acknowledged", note)
        if finding:
            finding.status, finding.reviewed_by, finding.reviewed_at = "APPROVED", user.id, datetime.utcnow()
        db.commit()
        return p
    # Lock the voucher itself, so it cannot be edited between the stale-state check and the correction.
    v = engine.load_voucher(db, society_id, p.voucher_id, lock=True) if p.voucher_id else None
    if v is None or state_fingerprint(v) != p.voucher_fingerprint:
        p.status, p.decided_by, p.decided_at = "STALE", user.id, datetime.utcnow()
        p.decision_note = "The voucher changed after this proposal was made; it was not applied."
        audit.record(db, society_id, "proposal_stale", "proposal", p.id, user.id)
        remarks.proposal_stale(db, p, "the voucher changed after this proposal was made, so it was not applied.", actor_id=user.id)
        db.commit()
        raise HTTPException(409, "The voucher has changed since this proposal was made. Nothing was applied — ask the "
                                 "agent to re-check it.")
    if p.action_type in DUPLICATE_ACTIONS and finding is not None:
        holds = _duplicate_still_holds(db, v, finding)
        if holds is None:                          # the re-check could not run: decide NOTHING (P1-02)
            _refuse_unverified(db, society_id, p, finding, user)
    if p.action_type in DUPLICATE_ACTIONS and finding is not None and holds is False:
        p.status, p.decided_by, p.decided_at = "STALE", user.id, datetime.utcnow()
        p.decision_note = "The other copy is no longer live (already cancelled), so this voucher is not a duplicate; it was not cancelled."
        finding.status, finding.resolved_at = "RESOLVED", datetime.utcnow()
        finding.resolution_note = "No longer a duplicate: the other copy was cancelled"
        audit.record(db, society_id, "proposal_stale", "proposal", p.id, user.id, {"reason": "duplicate no longer holds"})
        remarks.proposal_stale(db, p, "the other copy is no longer live, so this voucher is no longer a duplicate and was not cancelled.",
                               duplicate=True, actor_id=user.id)
        db.commit()
        raise HTTPException(409, "This voucher is no longer a duplicate (its other copy was already cancelled). Nothing was "
                                 "applied, so the remaining voucher stays in the books.")
    p.decided_by, p.decided_at, p.decision_note = user.id, datetime.utcnow(), note
    svc = AccountsService(db)
    try:
        if p.action_type == "source_review":
            p.status, p.result = "ACKNOWLEDGED", {"executed": False, "note": "Source review acknowledged; no books were changed."}
            audit.record(db, society_id, "proposal_acknowledged", "proposal", p.id, user.id)
            remarks.proposal_decided(db, p, user, "acknowledged", note)
            if finding:
                finding.status, finding.reviewed_by, finding.reviewed_at = "APPROVED", user.id, datetime.utcnow()
            db.commit()
            return p
        reason = f"Accounts Agent correction approved by reviewer: {p.title}"[:300]
        p.status = "EXECUTED"                         # committed together with the accounting change by the service
        audit.record(db, society_id, "proposal_approved", "proposal", p.id, user.id,
                     {"action": p.action_type, "proposed_by": str(p.created_by) if p.created_by else None,
                      "approved_by": str(user.id), "decided_at": p.decided_at.isoformat(),
                      "voucher": v.voucher_number})
        # Remarks are added in this same transaction: the accounting service commits them with the change, and a failure
        # rolls them back (the failure path below then writes the failure remarks instead).
        remarks.proposal_decided(db, p, user, "approved", note)
        if p.action_type == "cancel_voucher":
            remarks.correction_executed(db, p, v.voucher_number, user)
            svc.cancel_manual_voucher(v.id, reason, user)
        elif p.action_type == "reverse_voucher":
            svc._assert_manual(v, "reverse")
            if v.reversed_at or not svc.is_closed(v.society_id, v.voucher_date):
                raise HTTPException(409, "The voucher is no longer in a closed year, or was already reversed. Ask the agent to "
                                         "re-check it.")
            reversal = svc.reverse(v, reason, user)
            remarks.correction_executed(db, p, v.voucher_number, user, reversal.voucher_number)
            svc._audit(AuditAction.UPDATE, v, user, None,
                       new_values={"reversed": True, "reason": reason, "number": v.voucher_number,
                                   "reversal": reversal.voucher_number})
            db.commit()
        elif p.action_type == "edit_voucher":
            lines = p.after_values["lines"]
            remarks.correction_executed(db, p, v.voucher_number, user)
            svc.update_manual_voucher(v.id, {
                "voucher_date": v.voucher_date, "narration": v.narration, "reference": v.reference, "vendor_id": v.vendor_id,
                "entries": [{"account_id": UUID(l["account_id"]), "debit": Decimal(l["debit"]), "credit": Decimal(l["credit"]),
                             "flat_id": UUID(l["flat_id"]) if l["flat_id"] else None,
                             "vendor_id": UUID(l["vendor_id"]) if l["vendor_id"] else None, "narration": l["narration"]}
                            for l in lines],
                "reason": reason}, user)
        else:  # pragma: no cover — defensive: unknown action types are never executed
            raise HTTPException(422, "Unknown proposal action")
    except HTTPException as exc:
        db.rollback()
        p = _get_proposal(db, society_id, proposal_id)
        p.status, p.decided_by, p.decided_at = "FAILED", user.id, datetime.utcnow()
        p.result = {"executed": False, "error": str(exc.detail)[:300]}
        audit.record(db, society_id, "proposal_failed", "proposal", p.id, user.id, {"error": str(exc.detail)[:200]})
        remarks.proposal_decided(db, p, user, "approved", note)
        remarks.correction_failed(db, p, user, str(exc.detail)[:300])
        from app.modules.accounts_agent.services import notify
        notify.notify_correction_failed(db, society_id, p, str(exc.detail), commit=False)      # same transaction as the failure
        db.commit()
        notify.deliver_pending(db)
        raise
    except Exception:
        db.rollback()
        raise
    _verify(db, society_id, p, finding, user)
    return p


def _duplicate_still_holds(db: Session, v: Voucher, finding: AgentFinding) -> Optional[bool]:
    """Re-run the checks on the voucher now: is the duplicate this proposal would remove still detected? Guards against
    the worker not yet having processed the twin's cancellation. True / False when the check ran completely; **None**
    when a rule could not run — "unknown" is never turned into "no longer a duplicate" (P1-02)."""
    result = engine.analyse(db, v, "voucher.edited")
    if not result.complete:
        return None
    return finding.dedupe_key in {d.dedupe_key(v.id) for d in result}


def _refuse_unverified(db: Session, society_id: UUID, p: AgentProposal, finding: AgentFinding, user: User) -> None:
    """The agent could not re-verify before a correction. The proposal stays PENDING and the finding stays open; the
    attempt is audited; nothing is applied. The approver is told to try again."""
    audit.record(db, society_id, "verification_failed", "proposal", p.id, user.id,
                 {"stage": "before_approval", "finding": str(finding.id), "action": p.action_type})
    remarks.verification_unavailable(db, p, user)
    db.commit()
    raise HTTPException(503, "The agent could not re-check this voucher just now (one of its checks failed), so nothing was "
                             "applied and the proposal is still waiting. Please try again in a few minutes; if it keeps "
                             "happening, ask an administrator to check the monitoring status.")


def _verify(db: Session, society_id: UUID, p: AgentProposal, finding: Optional[AgentFinding], user: User) -> None:
    """The agent re-reads the resulting state and re-runs its checks. Never fails the (already committed) correction."""
    try:
        p = _get_proposal(db, society_id, p.id)
        v = engine.load_voucher(db, society_id, p.voucher_id)
        if v is None:
            return
        result = [] if (v.is_cancelled or v.reversed_at) else engine.analyse(db, v, "voucher.edited")
        incomplete = not getattr(result, "complete", True)            # a rule could not run: no verdict (P1-02)
        drafts = result
        remaining = sorted({d.rule_code for d in drafts})
        fixed = (finding is not None and not incomplete
                 and finding.dedupe_key not in {d.dedupe_key(v.id) for d in drafts})
        verification = {"finding_cleared": fixed, "remaining_rules": remaining,
                        "note": ("Re-checked: the issue is no longer detected." if fixed
                                 else "Re-checked: the issue is still detected; review it.")}
        if incomplete:
            verification = {"finding_cleared": None, "verification_incomplete": True, "failed_checks": list(result.failed),
                            "remaining_rules": remaining,
                            "note": "The correction was applied, but the agent could not complete its re-check; the finding "
                                    "is left open for review."}
        p.result = {"executed": True, "voucher_cancelled": bool(v.is_cancelled), "voucher_reversed": bool(v.reversed_at), "approval_status": v.approval_status,
                    "verification": verification}
        if finding is not None:
            f = db.get(AgentFinding, finding.id)
            if fixed:
                f.status, f.resolved_at, f.reviewed_by, f.reviewed_at = "RESOLVED", datetime.utcnow(), user.id, datetime.utcnow()
                f.resolution_note = f"Corrected through approved proposal: {p.title}"
            else:
                f.status = "APPROVED"
        audit.record(db, society_id, "proposal_verification_incomplete" if incomplete else "proposal_verified", "proposal", p.id,
                     None, p.result["verification"])
        remarks.correction_verified(db, p, p.result["verification"])
        from app.modules.accounts_agent.services import notify
        if fixed:                                  # the alert is recorded with the verification result, in one transaction
            notify.notify_correction_verified(db, society_id, p, user.id, commit=False)
        else:
            notify.notify_verification_failed(db, society_id, p, incomplete=incomplete, commit=False)
        db.commit()
        notify.deliver_pending(db)
    except Exception:  # noqa: BLE001
        db.rollback()
        logger.exception("[accounts-agent] post-correction verification failed society=%s", society_id)


FINDING_TARGETS = ("UNDER_REVIEW", "APPROVED", "REJECTED", "RESOLVED", "IGNORED")


def review_finding(db: Session, society_id: UUID, finding_id: UUID, user: User, status: str, note: Optional[str]) -> AgentFinding:
    if status not in FINDING_TARGETS:
        raise HTTPException(422, f"Status must be one of: {', '.join(FINDING_TARGETS)}")
    if status in ("REJECTED", "IGNORED", "RESOLVED") and not (note or "").strip():
        raise HTTPException(422, "Please give a short reason")
    f = _get_finding(db, society_id, finding_id)
    old = f.status
    f.status, f.reviewed_by, f.reviewed_at, f.resolution_note = status, user.id, datetime.utcnow(), note or f.resolution_note
    if status == "RESOLVED":
        f.resolved_at = datetime.utcnow()
    audit.record(db, society_id, "finding_reviewed", "finding", f.id, user.id, {"from": old, "to": status, "note": (note or "")[:200]})
    remarks.finding_reviewed(db, f, user, old, status, note)
    db.commit()
    return f
