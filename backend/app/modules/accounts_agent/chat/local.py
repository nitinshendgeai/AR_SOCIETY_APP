"""Local-first answers: a plain question about the Accounts Agent's own records is answered here, from the app's own
read-only functions (chat/tools.py), with deterministic wording. No provider is asked, no token is spent.

How a question is classified: by fixed patterns only (no model decides whether a model is needed). It is answered locally
only when it clearly asks for a status, a count, a list, a finding or proposal by id, the automatic-correction setting,
alert delivery state or the AI usage, and does NOT ask for an explanation, a reason, a comparison, an opinion or what the
bye-laws or policies say. Anything else, and anything long or unclear, goes on to the provider path (which, as before,
retrieves approved references and local records first). A local answer is built from the same functions the provider may
call, so the permission re-check, society isolation and result bounds are the same; nothing is invented: a value the
functions did not return is not stated.

The assistant remains read-only: nothing here writes, approves, corrects or posts."""
import json
import re
from dataclasses import dataclass, field
from typing import Callable, List, Optional
from uuid import UUID

from app.modules.accounts_agent.chat import tools
from app.modules.accounts_agent.models.agent import FINDING_STATUSES, OPEN_FINDING_STATUSES, SEVERITIES

MAX_LOCAL_QUESTION_CHARS = 300

# Words that mean "think about this for me": such a question is never answered locally.
_EXPLAIN = re.compile(
    r"\b(?:explain\w*|why|how\s+(?:do|does|did|can|could|should|would|to|come)|compare\w*|comparison|differen\w*|"
    r"implication\w*|impact|mean|means|interpret\w*|advi[cs]\w*|recommend\w*|suggest\w*|should|what\s+if|"
    r"bye-?laws?|policy|policies|clause\w*|section\w*|legal\w*|statut\w*|rules?|reasons?|justif\w*|opinion|"
    r"understand|help\s+me|scenario\w*|summar\w*|analy[sz]\w*|assess\w*|risk\w*|best)\b", re.I)
_UUID = re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b", re.I)
_COUNT = re.compile(r"\b(?:how\s+many|number\s+of|count|total)\b", re.I)
_SHOW = re.compile(r"\b(?:show|list|display|see|view|give|what\s+are|which|any)\b", re.I)
_PENDING = re.compile(r"\b(?:pending|awaiting|waiting|open|unapproved|outstanding)\b", re.I)
# "proposals" as the committee says it: corrections waiting for approval are proposals; "approvals" means the same here.
_PROPOSAL = r"\b(?:proposals?|approvals?|corrections?|fixes)\b"
_FINDING = r"\b(?:findings?|alerts?\s+raised)\b"
# A list or count that is narrowed by something this router cannot apply (a vendor, a bill, a date, a topic) is not "all of
# them": it goes to the provider path, which can search.
_NARROWED = re.compile(
    r"\b(?:about|regarding|concerning|related|relating|on|with|for|from|since|before|after|between|during|by|of|"
    r"vendors?|members?|bills?|vouchers?|flats?|units?|banks?|invoices?|ledgers?|payments?|receipts?|"
    r"today|yesterday|week|month|year|last|this)\b", re.I)
# A short "how is X?" about the agent itself, and nothing more: "How is monitoring?", "Is the worker running?".
_STATUS_ASK = re.compile(
    r"^\s*(?:(?:how(?:'s|\s+is|\s+are)|is|are|what(?:'s|\s+is)|check|tell\s+me)\s+)(?:the\s+|our\s+)?"
    r"(?:accounts?\s+agent(?:'s)?\s+)?(?:monitoring|worker|agent|accounts\s+agent)"
    r"(?:\s+(?:doing|going|running|working|ok|okay|fine|healthy|alive|up|on|status|state|now|today|currently|right\s+now))*\s*[?.!]*\s*$",
    re.I)


@dataclass
class Local:
    text: str
    tools: List[str] = field(default_factory=list)


def _call(ctx: tools.ToolContext, name: str, **args) -> dict:
    """Run one read-only function exactly as the provider path would (permission re-checked, arguments validated)."""
    out = json.loads(tools.run(ctx, name, json.dumps(args)))
    return out if isinstance(out, dict) else {"error": "That information is unavailable right now."}


def _problem(out: dict) -> Optional[str]:
    if out.get("error"):
        return out["error"]
    if "truncated_text" in out:
        return "The result is too long to show here. Please open the Accounts Agent screen for the full list."
    return None


def _n(value) -> str:
    return "unknown" if value is None else str(value)


def _when(value) -> str:
    return "never" if not value else str(value).replace("T", " ")[:16]


def _pairs(d: dict) -> str:
    return ", ".join(f"{k.replace('_', ' ').lower()}: {v}" for k, v in sorted((d or {}).items())) or "none"


# ── one formatter per intent: (ctx, question, conversation) -> text ──────────────────────────────────────────────

def _status(ctx, content, conv) -> str:
    o = _call(ctx, "get_accounts_agent_status")
    if (p := _problem(o)):
        return p
    scan = o.get("compliance_scan") or {}
    lines = [f"Monitoring status: {_n(o.get('state'))}. Monitoring is {'on' if o.get('monitoring_enabled') else 'off'}.",
             f"Worker: {_n(o.get('worker'))} (last seen {_when(o.get('worker_last_seen_at'))}).",
             f"Last monitored: {_when(o.get('last_monitored_at'))}. Pending events: {_n(o.get('pending_events'))}; "
             f"failed events: {_n(o.get('failed_events'))}.",
             f"Compliance scan: {_n(scan.get('status'))}, last run {_when(scan.get('last_run_at'))}"
             + (f"; checks that failed: {', '.join(map(str, scan['failed_checks']))}." if scan.get("failed_checks") else "."),
             f"Last learning: {_when(o.get('last_learning_at'))}, confidence {_n(o.get('learning_confidence'))}."]
    if o.get("no_alert_recipients"):
        lines.append("Note: nobody is set up to receive alerts for this society.")
    if o.get("last_error"):
        lines.append(f"Last error: {o['last_error']}")
    return "\n".join(lines)


def _counts(ctx, content, conv) -> str:
    o = _call(ctx, "get_monitoring_summary")
    if (p := _problem(o)):
        return p
    sev = o.get("open_findings_by_severity") or {}
    lines = []
    asks_proposals = re.search(_PROPOSAL, content, re.I) is not None
    if re.search(_FINDING, content, re.I) or not asks_proposals:
        lines.append(f"Open findings: {sum(int(v) for v in sev.values())} ({_pairs(sev)}).")
        lines.append(f"Findings by status: {_pairs(o.get('findings_by_status'))}.")
    if asks_proposals:
        pro = o.get("proposals_by_status") or {}
        lines.append(f"Proposals: {sum(int(v) for v in pro.values())} in all ({_pairs(pro)}).")
    return "\n".join(lines)


def _findings(ctx, content, conv) -> str:
    args = {"limit": 10}
    for sv in SEVERITIES:
        if re.search(rf"\b{sv}\b", content, re.I):
            args["severity"] = sv
    for st in FINDING_STATUSES:
        if re.search(rf"\b{st.replace('_', '[ _]')}\b", content, re.I):
            args["status"] = st
    if "status" not in args and re.search(r"\b(?:open|outstanding|unresolved|pending)\b", content, re.I):
        # "open" is three statuses: ask for each (the same read-only function) and merge, newest first.
        parts = [_call(ctx, "list_findings", status=st, **args) for st in OPEN_FINDING_STATUSES]
        if (p := next((_problem(x) for x in parts if _problem(x)), None)):
            return p
        o = {"total": sum(int(x.get("total") or 0) for x in parts),
             "items": [d for x in parts for d in x.get("items") or []][: args["limit"]]}
    else:
        o = _call(ctx, "list_findings", **args)
    if (p := _problem(o)):
        return p
    if not o.get("items"):
        return "No findings match."
    shown = len(o["items"])
    rows = [f"- [{_n(d.get('severity'))}] {_n(d.get('title'))} — {_n(d.get('status'))}"
            + (f", {d['transaction_ref']}" if d.get("transaction_ref") else "") + f" (id {d.get('id')})" for d in o["items"]]
    return (f"{o.get('total', shown)} finding(s) match" + (f"; the latest {shown}:" if o.get("total", shown) > shown else ":")
            + "\n" + "\n".join(rows))


def _proposals(ctx, content, conv) -> str:
    args = {"limit": 10}
    if _PENDING.search(content):
        args["status"] = "PENDING"
    o = _call(ctx, "list_proposals", **args)
    if (p := _problem(o)):
        return p
    if not o.get("items"):
        return "No proposals match."
    shown = len(o["items"])
    rows = [f"- {_n(d.get('title'))} — {_n(d.get('status'))}, {_n(d.get('action_type'))} (id {d.get('id')})"
            + (", needs a different approver" if d.get("requires_other_approver") else "") for d in o["items"]]
    return (f"{o.get('total', shown)} proposal(s) match" + (f"; the latest {shown}:" if o.get("total", shown) > shown else ":")
            + "\n" + "\n".join(rows))


def _finding_details(ctx, content, conv) -> str:
    o = _call(ctx, "get_finding_details", finding_id=str(UUID(_UUID.search(content).group(0))))
    if (p := _problem(o)):
        return p
    lines = [f"Finding: {_n(o.get('title'))}", f"Severity {_n(o.get('severity'))}, status {_n(o.get('status'))}, "
             f"rule {_n(o.get('rule_code'))}, raised {_when(o.get('created_at'))}."]
    for key, label in (("explanation", "What the agent found"), ("expected_behaviour", "Expected"),
                       ("actual_behaviour", "Actual"), ("recommended_action", "Recommended action")):
        if o.get(key):
            lines.append(f"{label}: {o[key]}")
    if o.get("resolution_note"):
        lines.append(f"Resolution: {o['resolution_note']}")
    for pr in o.get("proposals") or []:
        lines.append(f"Proposal {pr.get('id')}: {_n(pr.get('status'))} ({_n(pr.get('action_type'))})")
    if not o.get("proposals"):
        lines.append("No correction proposal has been made for it.")
    return "\n".join(lines)


def _proposal_details(ctx, content, conv) -> str:
    o = _call(ctx, "get_proposal_details", proposal_id=str(UUID(_UUID.search(content).group(0))))
    if (p := _problem(o)):
        return p
    ex = o.get("execution") or {}
    lines = [f"Proposal: {_n(o.get('title'))}", f"Status {_n(o.get('status'))}, action {_n(o.get('action_type'))}"
             + (", needs a different approver (maker–checker)." if o.get("requires_other_approver") else "."),
             f"Executed: {'yes' if ex.get('executed') else 'no'}" + (" (automatically)" if ex.get("automatic") else "")
             + (f"; verification: {ex['verification']}" if ex.get("verification") else "") + "."]
    if o.get("decision_note"):
        lines.append(f"Decision note: {o['decision_note']}")
    return "\n".join(lines)


def _auto_correction(ctx, content, conv) -> str:
    o = _call(ctx, "get_auto_correction_status")
    if (p := _problem(o)):
        return p
    yn = lambda v: "on" if v else "off"            # noqa: E731
    rec = o.get("recent_corrections") or []
    return "\n".join([
        f"Automatic correction is effectively {yn(o.get('effective'))} for this society "
        f"(platform switch {yn(o.get('platform_switch_on'))}, society setting {yn(o.get('society_enabled'))}, "
        f"{'entitled' if o.get('society_entitled') else 'not entitled'}).",
        f"Only these corrections may run without a person: {', '.join(o.get('allowlist') or []) or 'none'}. "
        "Everything else needs a proposal and a different person's approval.",
        f"Recent automatic or blocked corrections: {len(rec)}."
        + "".join(f"\n- {_n(c.get('action_type'))}: {_n(c.get('status'))}" for c in rec[:5])])


def _notifications(ctx, content, conv) -> str:
    o = _call(ctx, "get_notification_status")
    if (p := _problem(o)):
        return "Alert delivery details are available to admin and committee members only." if "not permitted" in p else p
    bad = o.get("failed_or_dead_jobs") or []
    return "\n".join([f"Alert jobs: {_pairs(o.get('counts'))}.", f"Monitoring events: {_pairs(o.get('events'))}.",
                      f"Failed or parked alerts: {len(bad)}."
                      + "".join(f"\n- {_n(j.get('kind'))} ({_n(j.get('priority'))}): {_n(j.get('status'))}, "
                                f"{_n(j.get('attempts'))} attempt(s)" for j in bad[:5])])


def _usage(ctx, content, conv) -> str:
    from app.modules.accounts_agent.chat import limits
    u = limits.usage_payload(ctx.db, ctx.society_id, conv)
    ctx.called.append("get_ai_usage")
    m, c = u["monthly"], u["conversation"]
    lines = [f"AI allowance this period: {m['spent']:,} of {m['budget']:,} tokens used ({m['used_pct']}%), "
             f"{m['remaining']:,} remaining."]
    if c is not None:
        lines.append(f"This conversation: {c['tokens']:,} of {c['token_limit']:,} tokens, {c['questions']} of "
                     f"{c['question_limit']} questions ({c['local_answers']} answered from your records, "
                     f"{c['ai_answers']} with AI help).")
    lines.append("Answers from your own records use no AI tokens.")
    return "\n".join(lines)


# ── classification ───────────────────────────────────────────────────────────────────────────────────────────────

def _is(rx: str, text: str) -> bool:
    return re.search(rx, text, re.I) is not None


def classify(content: str) -> List[Callable]:
    """The formatters that answer this question, or [] when it needs more than local retrieval (then the provider path
    decides). Pure text rules; nothing is looked up and no model is asked."""
    t = (content or "").strip()
    if not t or len(t) > MAX_LOCAL_QUESTION_CHARS or _EXPLAIN.search(t):
        return []
    if _UUID.search(t):
        if _is(r"\bproposals?\b", t):
            return [_proposal_details]
        return [_finding_details] if _is(r"\b(?:findings?|issues?|alerts?)\b", t) else []
    out: List[Callable] = []
    if _is(r"\b(?:ai|assistant|tokens?)\b", t) and _is(r"\b(?:usage|used|budget|allowance|consum\w*|remaining|left|spent)\b", t):
        out.append(_usage)
    if _is(r"auto(?:matic(?:ally)?)?[\s-]*correct", t) and _is(
            r"\b(?:enabled?|on|off|active|status|allowed|switched|allowlist|working|turned|running)\b", t):
        out.append(_auto_correction)
    if _is(r"\b(?:notifications?|alerts?)\b", t) and _is(
            r"\b(?:status|deliver\w*|fail\w*|pending|waiting|dead|stuck|sent|queue\w*|undelivered)\b", t):
        out.append(_notifications)
    if not out and (_STATUS_ASK.search(t) or (_is(r"\b(?:monitoring|worker|accounts\s+agent)\b", t) and _is(
            r"\b(?:status|running|working|operational|state|heartbeat|last\s+(?:run|checked|monitored))\b", t))):
        out.append(_status)
    if not out and not _NARROWED.search(t):
        if _COUNT.search(t) and _is(_FINDING + "|" + _PROPOSAL, t):
            out.append(_counts)
        elif (_SHOW.search(t) or _PENDING.search(t)) and _is(_PROPOSAL, t):
            out.append(_proposals)
        elif _SHOW.search(t) and _is(_FINDING, t):
            out.append(_findings)
    return out


def answer(ctx: tools.ToolContext, content: str, conv=None) -> Optional[Local]:
    """The local answer for [content], or None when the provider path must decide. Runs only read-only functions."""
    formatters = classify(content)
    if not formatters:
        return None
    before = len(ctx.called)
    text = "\n\n".join(f(ctx, content, conv) for f in formatters)
    return Local(text=text, tools=ctx.called[before:])
