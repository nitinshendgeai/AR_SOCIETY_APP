"""The read-only functions the model may call. This list IS the assistant's whole reach.

Rules every function obeys (and tests/accounts_agent/test_assistant_chat.py checks):
* The society and the user come from the authenticated request (ToolContext), never from the model's arguments: no
  function even has a society argument. A finding or proposal id from the model is looked up inside the caller's society
  only; another society's id is indistinguishable from one that does not exist.
* The caller's own permission is re-checked on every call (a function needing the admin/committee permission answers
  "not permitted" to a manager, whatever the conversation said earlier).
* Arguments are validated against a strict schema (unknown fields refused); results are bounded in rows and size and
  carry only what is needed to explain: no member names, flats, bank details, narrations or recipient identities.
* Nothing here writes. There is no function that approves, rejects, posts, corrects, requeues, edits settings, roles or
  vouchers, and no function takes SQL or code. Results are produced by the existing services the app's own screens use.
* The server, not the model, records which findings, proposals and approved passages an answer used (ctx.references,
  ctx.citations), so a reference shown to the user is always a real one."""
import json
import logging
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Literal, Optional
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models.user import User
from app.modules.accounts_agent.knowledge import retrieval
from app.modules.accounts_agent.knowledge.categories import CATEGORIES, INTERNAL_CATEGORIES, OPERATIONAL
from app.modules.accounts_agent.models.agent import (
    FINDING_STATUSES, PROPOSAL_STATUSES, SEVERITIES, AgentFinding, AgentProposal,
)
from app.modules.accounts_agent.services import queries, remarks

logger = logging.getLogger(__name__)

RESULT_CHARS = 6000
MANAGER, ADMIN = "manager_above", "admin_committee"
_RANK = {MANAGER: 0, ADMIN: 1}


@dataclass
class ToolContext:
    db: Session
    user: User
    society_id: UUID
    permissions: frozenset            # subset of {MANAGER, ADMIN} the user holds RIGHT NOW
    citations: List[dict] = field(default_factory=list)
    references: List[dict] = field(default_factory=list)
    called: List[str] = field(default_factory=list)
    access: str = MANAGER             # the highest permission any function used in this answer needed

    def note_ref(self, kind: str, id_: str, label: str) -> None:
        if not any(r["type"] == kind and r["id"] == id_ for r in self.references):
            self.references.append({"type": kind, "id": id_, "label": label[:140]})


class _Args(BaseModel):
    model_config = ConfigDict(extra="forbid")


class NoArgs(_Args):
    pass


class FindingsArgs(_Args):
    severity: Optional[Literal[SEVERITIES]] = None
    status: Optional[Literal[FINDING_STATUSES]] = None
    query: Optional[str] = Field(None, max_length=100)
    limit: int = Field(5, ge=1, le=10)


class FindingIdArgs(_Args):
    finding_id: UUID


class ProposalsArgs(_Args):
    status: Optional[Literal[PROPOSAL_STATUSES]] = None
    limit: int = Field(5, ge=1, le=10)


class ProposalIdArgs(_Args):
    proposal_id: UUID


class KnowledgeArgs(_Args):
    query: str = Field(..., min_length=3, max_length=300)
    categories: Optional[List[Literal[CATEGORIES]]] = Field(None, max_length=5)
    limit: int = Field(4, ge=1, le=6)


def _clip(s: Any, n: int) -> Optional[str]:
    return None if s is None else str(s)[:n]


def _remark_rows(rows: list, n: int = 15) -> list:
    return [{"at": r["created_at"], "event": r["event_type"], "by": r["source"], "text": _clip(r["text"], 500)}
            for r in rows[-n:]]


def _finding_row(d: dict) -> dict:
    return {k: d.get(k) for k in ("id", "title", "severity", "status", "category", "rule_code", "classification",
                                  "voucher_date", "transaction_ref", "created_at", "voucher_approval_status")}


def _own_finding(ctx: ToolContext, finding_id: UUID) -> Optional[AgentFinding]:
    return (ctx.db.query(AgentFinding).filter(AgentFinding.id == finding_id,
                                              AgentFinding.society_id == ctx.society_id).first())


# ── the functions ────────────────────────────────────────────────────────────────────────────────────────────────

def get_accounts_agent_status(ctx: ToolContext, a: NoArgs) -> dict:
    s = queries.status(ctx.db, ctx.society_id)
    return {"state": s["state"], "monitoring_enabled": s["monitoring_enabled"], "last_monitored_at": s["last_monitored_at"],
            "pending_events": s["pending_events"], "failed_events": s["failed_events"],
            "worker": s["worker"], "worker_last_seen_at": s["worker_last_seen_at"],
            "last_learning_at": s["last_learning_at"], "learning_confidence": s["learning_confidence"],
            "compliance_scan": {k: (s["compliance_scan"] or {}).get(k) for k in ("status", "failed_checks", "last_run_at")},
            "no_alert_recipients": s["no_alert_recipients"], "last_error": _clip(s["last_error"], 160)}


def get_monitoring_summary(ctx: ToolContext, a: NoArgs) -> dict:
    db, sid = ctx.db, ctx.society_id
    sev = dict(db.query(AgentFinding.severity, func.count(AgentFinding.id))
               .filter(AgentFinding.society_id == sid, AgentFinding.status.in_(("NEW", "UNDER_REVIEW", "APPROVED")))
               .group_by(AgentFinding.severity).all())
    sta = dict(db.query(AgentFinding.status, func.count(AgentFinding.id))
               .filter(AgentFinding.society_id == sid).group_by(AgentFinding.status).all())
    pro = dict(db.query(AgentProposal.status, func.count(AgentProposal.id))
               .filter(AgentProposal.society_id == sid).group_by(AgentProposal.status).all())
    run = queries.run_dict(queries.last_completed_run(db, sid))
    return {"open_findings_by_severity": {k: int(sev.get(k, 0)) for k in SEVERITIES},
            "findings_by_status": {k: int(v) for k, v in sta.items()},
            "proposals_by_status": {k: int(v) for k, v in pro.items()},
            "last_learning_run": None if run is None else {k: run[k] for k in (
                "finished_at", "voucher_count", "months_covered", "confidence_label", "pattern_count")},
            "state": queries.status(db, sid)["state"]}


def list_findings(ctx: ToolContext, a: FindingsArgs) -> dict:
    out = queries.list_findings(ctx.db, ctx.society_id, severity=a.severity, status=a.status, q=a.query, page=1,
                                page_size=a.limit)
    for d in out["items"]:
        ctx.note_ref("finding", d["id"], d["title"])
    return {"total": out["total"], "items": [_finding_row(d) for d in out["items"]]}


def get_finding_details(ctx: ToolContext, a: FindingIdArgs) -> dict:
    f = _own_finding(ctx, a.finding_id)
    if f is None:
        return {"error": "No such finding in this society."}
    d = queries.finding_dict(f, detail=True)
    ctx.note_ref("finding", d["id"], d["title"])
    out = {k: d.get(k) for k in ("id", "title", "severity", "status", "category", "rule_code", "classification",
                                 "finding_class", "confidence", "voucher_date", "transaction_ref", "created_at",
                                 "resolved_at", "resolution_note", "human_review_status")}
    out.update(explanation=_clip(d["explanation"], 900), expected_behaviour=_clip(d["expected_behaviour"], 500),
               actual_behaviour=_clip(d["actual_behaviour"], 500), recommended_action=_clip(d["recommended_action"], 500),
               legal_source=_clip(d.get("legal_source"), 300),
               evidence=[{"label": e.get("label"), "value": _clip(e.get("value"), 120)}
                         for e in queries.evidence_display(ctx.db, ctx.society_id, f.evidence)[:8]],
               proposals=[{"id": str(p.id), "status": p.status, "action_type": p.action_type} for p in f.proposals[:5]])
    for p in f.proposals[:5]:
        ctx.note_ref("proposal", str(p.id), p.title)
    return out


def get_finding_remarks(ctx: ToolContext, a: FindingIdArgs) -> dict:
    f = _own_finding(ctx, a.finding_id)
    if f is None:
        return {"error": "No such finding in this society."}
    ctx.note_ref("finding", str(f.id), f.title)
    return {"finding_id": str(f.id), "remarks": _remark_rows(remarks.list_for(ctx.db, ctx.society_id, finding_id=f.id))}


def _proposal_row(p: AgentProposal) -> dict:
    d = queries.proposal_dict(p)
    return {"id": d["id"], "finding_id": d["finding_id"], "title": d["title"], "action_type": d["action_type"],
            "status": d["status"], "created_at": d["created_at"], "decided_at": d["decided_at"],
            "requires_other_approver": d["requires_other_approver"], "executed_automatically": d["executed_automatically"]}


def list_proposals(ctx: ToolContext, a: ProposalsArgs) -> dict:
    q = ctx.db.query(AgentProposal).filter(AgentProposal.society_id == ctx.society_id)
    if a.status:
        q = q.filter(AgentProposal.status == a.status)
    total = q.count()
    rows = q.order_by(AgentProposal.created_at.desc()).limit(a.limit).all()
    for p in rows:
        ctx.note_ref("proposal", str(p.id), p.title)
    return {"total": total, "items": [_proposal_row(p) for p in rows]}


def get_proposal_details(ctx: ToolContext, a: ProposalIdArgs) -> dict:
    p = (ctx.db.query(AgentProposal).filter(AgentProposal.id == a.proposal_id,
                                            AgentProposal.society_id == ctx.society_id).first())
    if p is None:
        return {"error": "No such proposal in this society."}
    d = queries.proposal_dict(p)
    ctx.note_ref("proposal", d["id"], d["title"])
    res = d.get("result") or {}
    out = _proposal_row(p)
    out.update(explanation=_clip(d["explanation"], 700), impact=_clip(json.dumps(d["impact"], default=str), 500),
               decision_note=_clip(d["decision_note"], 300),
               before=_clip(json.dumps(d["before"], default=str), 600), after=_clip(json.dumps(d["after"], default=str), 600),
               automatic_correction=d["automatic_correction"],
               execution={"executed": bool(res.get("executed")), "automatic": bool(res.get("automatic")),
                          "verification": (res.get("verification") or {}).get("state")},
               remarks=_remark_rows(remarks.list_for(ctx.db, ctx.society_id, proposal_id=p.id)))
    ctx.note_ref("finding", d["finding_id"], "Finding for this proposal")
    return out


def get_auto_correction_status(ctx: ToolContext, a: NoArgs) -> dict:
    from app.modules.accounts_agent.services import auto_correction
    o = auto_correction.overview(ctx.db, ctx.society_id, limit=10)
    return {"effective": o["effective"], "platform_switch_on": o["platform_switch_on"],
            "society_enabled": o["society_enabled"], "society_entitled": o["society_entitled"],
            "allowlist": o["allowlist"], "manual_only": o["manual_only"],
            "recent_corrections": [{k: c[k] for k in ("proposal_id", "finding_id", "action_type", "status", "automatic",
                                                      "blocked_reason", "execution", "verification", "decided_at")}
                                   for c in o["corrections"][:10]]}


def get_notification_status(ctx: ToolContext, a: NoArgs) -> dict:
    """Admin/committee only (as the app's own notification-jobs screen). State and counts only: never an alert's text or
    who received it."""
    from app.modules.accounts_agent.services import event_recovery, notify_outbox
    jobs = notify_outbox.list_jobs(ctx.db, ctx.society_id, None)[:10]
    return {"counts": notify_outbox.counts(ctx.db, ctx.society_id),
            "events": event_recovery.counts(ctx.db, ctx.society_id),
            "max_requeues": notify_outbox.MAX_REQUEUES,
            "failed_or_dead_jobs": [{k: j[k] for k in ("id", "kind", "category", "priority", "status", "attempts",
                                                       "last_error", "created_at", "dead_at", "escalated",
                                                       "requeue_count", "requeues_left", "recipients")} for j in jobs]}


def search_approved_knowledge(ctx: ToolContext, a: KnowledgeArgs) -> dict:
    wanted = tuple(a.categories) if a.categories else None
    if wanted and any(c in INTERNAL_CATEGORIES for c in wanted) and ADMIN not in ctx.permissions:
        return {"error": "Internal Accounts Agent documentation is not available to this user."}
    res = retrieval.search(ctx.db, society_id=ctx.society_id, query=a.query, categories=wanted,
                           allow_internal=ADMIN in ctx.permissions, limit=a.limit, actor_id=ctx.user.id)
    items = []
    for r in res["results"]:
        marker = f"K{len(ctx.citations) + 1}"
        cit = {"marker": marker, "citation": r["citation"], "document_id": r["document_id"],
               "document_title": r["document_title"], "category": r["category"], "category_label": r["category_label"],
               "document_version": r["document_version"], "section": r["section"], "clause_ref": r["clause_ref"],
               "source_ref": r["source_ref"], "scope": r["scope"], "is_statute": r["is_statute"],
               "excerpt": r["excerpt"], "cited": False}
        ctx.citations.append(cit)
        items.append({k: cit[k] for k in ("marker", "citation", "category_label", "scope", "is_statute", "excerpt")})
        items[-1]["citation"] = r["citation"]
        if r["category"] == OPERATIONAL:
            ctx.access = ADMIN
    return {"supported": res["supported"], "message": res["message"], "passages": items}


# ── registry ─────────────────────────────────────────────────────────────────────────────────────────────────────

@dataclass
class Tool:
    name: str
    description: str
    args: type
    fn: Callable
    needs: str = MANAGER


def _schema(model: type) -> dict:
    s = model.model_json_schema()
    s.pop("title", None)
    for p in s.get("properties", {}).values():
        p.pop("title", None)
    s["additionalProperties"] = False
    return s


TOOLS: Dict[str, Tool] = {t.name: t for t in (
    Tool("get_accounts_agent_status", "Is monitoring running and healthy? Worker heartbeat, backlog, last learning run.",
         NoArgs, get_accounts_agent_status),
    Tool("get_monitoring_summary", "Counts of open findings by severity, findings and proposals by status, last learning run.",
         NoArgs, get_monitoring_summary),
    Tool("list_findings", "List this society's findings (newest/most severe first). Optional filters.",
         FindingsArgs, list_findings),
    Tool("get_finding_details", "One finding: the rule, why it was raised, expected vs actual, evidence, its proposals.",
         FindingIdArgs, get_finding_details),
    Tool("get_finding_remarks", "The recorded remarks (history) of one finding and its proposals, oldest first.",
         FindingIdArgs, get_finding_remarks),
    Tool("list_proposals", "List correction proposals, optionally by status (PENDING = awaiting approval).",
         ProposalsArgs, list_proposals),
    Tool("get_proposal_details", "One proposal: what it asks for, status, who must approve, execution and verification, remarks.",
         ProposalIdArgs, get_proposal_details),
    Tool("get_auto_correction_status", "Whether automatic correction is effectively on, what is on the allowlist and recent automatic or blocked corrections.",
         NoArgs, get_auto_correction_status),
    Tool("get_notification_status", "Alert delivery state: waiting, failed and dead notification jobs and dead monitoring events (counts and state only).",
         NoArgs, get_notification_status, needs=ADMIN),
    Tool("search_approved_knowledge", "Search approved bye-laws, society policies, accounting guidance and compliance references. Returns citable passages marked K1, K2…",
         KnowledgeArgs, search_approved_knowledge),
)}


def specs(permissions: frozenset) -> List[dict]:
    """The function definitions offered to the model: only those this user may use."""
    return [{"type": "function", "name": t.name, "description": t.description, "parameters": _schema(t.args),
             "strict": False} for t in TOOLS.values() if t.needs in permissions]


def dump(obj: Any, limit: int = RESULT_CHARS) -> str:
    s = json.dumps(obj, default=str, ensure_ascii=False)
    if len(s) <= limit:
        return s
    if isinstance(obj, dict):
        for key in ("items", "passages", "failed_or_dead_jobs", "remarks", "recent_corrections"):
            while isinstance(obj.get(key), list) and obj[key] and len(s) > limit:
                obj[key].pop()
                obj["truncated"] = True
                s = json.dumps(obj, default=str, ensure_ascii=False)
    return s if len(s) <= limit else json.dumps({"truncated_text": s[:limit - 40]}, ensure_ascii=False)


def run(ctx: ToolContext, name: str, arguments: str) -> str:
    """Execute one function the model asked for, as the signed-in user. Never raises; every failure is a short result."""
    tool = TOOLS.get(name)
    if tool is None:
        return dump({"error": "Unknown function."})
    if tool.needs not in ctx.permissions:                      # re-checked per call, from the CURRENT roles
        return dump({"error": "This user is not permitted to use that function."})
    if len(arguments or "") > 2000:
        return dump({"error": "Arguments too long."})
    try:
        args = tool.args.model_validate(json.loads(arguments or "{}"))
    except (ValueError, ValidationError):
        return dump({"error": "Invalid arguments for this function."})
    ctx.called.append(name)
    if _RANK[tool.needs] > _RANK[ctx.access]:
        ctx.access = tool.needs
    try:
        return dump(tool.fn(ctx, args))
    except Exception:  # noqa: BLE001 — never leak a database or provider message to the model
        logger.exception("[accounts-agent] assistant function failed: %s", name)
        ctx.db.rollback()
        return dump({"error": "That information is unavailable right now."})
