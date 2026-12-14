"""Audit end-to-end scenarios against a THROWAWAY PostgreSQL 16 database (never a real society). Run with
DATABASE_URL pointing at it after `alembic upgrade head`."""
import json, sys, uuid
from datetime import date, datetime, timedelta
from decimal import Decimal as D

import app.models  # noqa
from fastapi import HTTPException
from sqlalchemy import text
from app.db.session import get_session_factory
from app.core.security import hash_password
from app.models.role import Role
from app.models.society import Society
from app.models.user import User, UserRole, UserStatus
from app.modules.accounts.services.accounts_service import AccountsService, Line
from app.modules.accounts_agent import worker
from app.modules.accounts_agent.models.agent import AgentEvent, AgentFinding, AgentProposal, AgentAuditLog
from app.modules.accounts_agent.services import proposals, queries, event_recovery
from app.modules.accounts_agent.legal import compliance

db = get_session_factory()()
OUT = {}
def rec(k, v): OUT[k] = v; print(f"{k}: {v}")

def mk_society(name):
    s = Society(name=name, city="Pune", state="Maharashtra"); db.add(s); db.commit(); return s
def mk_user(email, role, soc):
    r = db.query(Role).filter(Role.name == role).first()
    if not r:
        r = Role(name=role); db.add(r); db.flush()
    u = User(email=email, full_name=email.split("@")[0], hashed_password=hash_password("x"), status=UserStatus.ACTIVE, society_id=soc.id)
    db.add(u); db.flush(); db.add(UserRole(user_id=u.id, role_id=r.id)); db.commit(); db.refresh(u); return u

tag = uuid.uuid4().hex[:6]
A, B = mk_society(f"Audit A {tag}"), mk_society(f"Audit B {tag}")
svc = AccountsService(db)
chA, chB = svc.ensure_chart(A.id), svc.ensure_chart(B.id); db.commit()
adminA = mk_user(f"adminA{tag}@e2e.test", "Society Admin", A)
chairA = mk_user(f"chairA{tag}@e2e.test", "Committee Chairman", A)
mgrA = mk_user(f"mgrA{tag}@e2e.test", "Manager", A)
adminB = mk_user(f"adminB{tag}@e2e.test", "Society Admin", B)
from app.modules.accounts_agent.services import notify
rec("recipients_A", len(notify.recipients(db, A.id)))
rec("recipients_B", len(notify.recipients(db, B.id)))

today = date.today()
def pay(soc, ch, amount, days_ago, ref, user, approve_by=None):
    lines = [Line(ch["office_expenses"], debit=D(amount)), Line(ch["bank"], credit=D(amount))]
    v = svc.build_voucher(soc.id, "payment", today - timedelta(days=days_ago), lines, narration="Stationery", reference=ref, user=user)
    if approve_by: v.approved_by, v.approval_status = approve_by.id, "approved"
    db.commit(); return v

# S1 duplicate payment (same date, lines, reference) entered twice by the manager, approved
v1 = pay(A, chA, "4200", 2, "INV-77", mgrA, adminA)
v2 = pay(A, chA, "4200", 2, "INV-77", mgrA, adminA)
# society B: an ordinary voucher (isolation)
vb = pay(B, chB, "900", 2, "B-1", adminB, adminB)
ev = db.query(AgentEvent).filter(AgentEvent.society_id == A.id).count()
rec("S1_outbox_events_A_after_2_vouchers", ev)
t0 = datetime.utcnow()
res = worker.drain(db, "audit-worker")
rec("S1_drain_result", res)
f = db.query(AgentFinding).filter(AgentFinding.society_id == A.id, AgentFinding.rule_code.like("R-DUP%")).all()
rec("S1_dup_findings", [(x.rule_code, x.finding_class, x.severity, x.status, x.transaction_ref) for x in f])
rec("S1_events_status", dict(db.execute(text("select status,count(*) from accounts_agent_events where society_id=:s group by 1"), {"s": A.id}).all()))
rec("S1_findings_in_B", db.query(AgentFinding).filter(AgentFinding.society_id == B.id, AgentFinding.rule_code.like("R-DUP%")).count())
props = db.query(AgentProposal).filter(AgentProposal.society_id == A.id).all()
rec("S1_auto_proposals", [(p.action_type, p.status, p.executable, str(p.created_by)) for p in props])

# S2 maker-checker + cross-society + stale
p = next((p for p in props if p.executable and p.status == "PENDING"), None)
if p:
    try:
        proposals.approve_proposal(db, B.id, p.id, adminB, "x"); rec("S2_cross_society_approve", "ALLOWED (BUG)")
    except HTTPException as e: rec("S2_cross_society_approve", f"refused {e.status_code}")
    # edit the voucher after the proposal -> stale
    vv = db.get(type(v1), p.voucher_id)
    vv.narration = vv.narration + " edited"; db.commit()
    try:
        proposals.approve_proposal(db, A.id, p.id, adminA, "ok"); rec("S2_stale_approve", "APPLIED (BUG)")
    except HTTPException as e: rec("S2_stale_approve", f"refused {e.status_code}: {str(e.detail)[:70]}")
    db.refresh(p); rec("S2_proposal_status_after_stale", p.status)
# S3 fresh duplicate -> auto proposal -> approve by chair (checker) executes & verifies
v3 = pay(A, chA, "5300", 1, "INV-88", mgrA, adminA)
v4 = pay(A, chA, "5300", 1, "INV-88", mgrA, adminA)
worker.drain(db, "audit-worker")
p3 = (db.query(AgentProposal).filter(AgentProposal.society_id == A.id, AgentProposal.status == "PENDING", AgentProposal.executable == True).first())
if p3:
    rec("S3_proposal", (p3.action_type, str(p3.voucher_id) in (str(v3.id), str(v4.id)), p3.created_by))
    try:
        proposals.approve_proposal(db, A.id, p3.id, chairA, "checked"); 
        db.refresh(p3); rec("S3_after_approval", (p3.status, p3.result))
        fnd = db.get(AgentFinding, p3.finding_id); rec("S3_finding_after", (fnd.status, fnd.resolution_note))
        rec("S3_audit_rows", [a.action for a in db.query(AgentAuditLog).filter(AgentAuditLog.entity_id == str(p3.id)).order_by(AgentAuditLog.created_at).all()])
    except HTTPException as e: rec("S3_approve_error", f"{e.status_code} {e.detail}")
    # a second approval is refused
    try:
        proposals.approve_proposal(db, A.id, p3.id, chairA, "again"); rec("S3_double_approve", "ALLOWED (BUG)")
    except HTTPException as e: rec("S3_double_approve", f"refused {e.status_code}")

# S4 dead letter: a real failure inside processing (simulated by making process_event raise)
real = worker.process_event
def boom(db_, e): raise RuntimeError("simulated analysis failure")
worker.process_event = boom
vx = pay(A, chA, "777", 1, "DEAD-1", mgrA, adminA)
from app.models.notification import Notification
n_before = db.query(Notification).count()
for i in range(10):
    worker.run_once(db, "audit-worker")
    pend = db.query(AgentEvent).filter(AgentEvent.society_id == A.id, AgentEvent.status.in_(("failed", "pending"))).all()
    for e in pend: e.next_attempt_at = datetime.utcnow() - timedelta(seconds=1)
    db.commit()
worker.process_event = real
dead = db.query(AgentEvent).filter(AgentEvent.society_id == A.id, AgentEvent.status == "dead").all()
rec("S4_dead_events", [(e.status, e.attempts, (e.last_error or "")[:40]) for e in dead])
rec("S4_status_with_dead", queries.status(db, A.id)["state"])
rec("S4_admins_notified_of_dead", db.query(Notification).count() - n_before)
if dead:
    ev0 = dead[0]
    try:
        event_recovery.requeue(db, A.id, ev0.id, adminA); rec("S4_requeue", "ok")
        worker.drain(db, "audit-worker"); db.refresh(ev0); rec("S4_after_requeue_drain", ev0.status)
    except Exception as e: rec("S4_requeue_error", repr(e)[:120])
    for e in db.query(AgentEvent).filter(AgentEvent.society_id == A.id, AgentEvent.status == "dead").all():
        event_recovery.acknowledge(db, A.id, e.id, adminA, "audit: synthetic")
    rec("S4_status_after_ack", queries.status(db, A.id)["state"])
rec("S4_worker_status_B_unaffected", queries.status(db, B.id)["state"])
# S5 compliance scan twice, isolation
r1 = compliance.run_scan(db, A.id, adminA.id); r1.pop("_created", None); db.commit()
n1 = db.query(AgentFinding).filter(AgentFinding.society_id == A.id).count()
r2 = compliance.run_scan(db, A.id, adminA.id); r2.pop("_created", None); db.commit()
n2 = db.query(AgentFinding).filter(AgentFinding.society_id == A.id).count()
rec("S5_scan_rules_checked", {k: v for k, v in r1.items() if not isinstance(v, (list, dict))})
rec("S5_findings_after_scan1_scan2", (n1, n2))
rb = compliance.run_scan(db, B.id, adminB.id); rb.pop("_created", None); db.commit()
rec("S5_B_findings_ids_disjoint", not (set(x for (x,) in db.query(AgentFinding.id).filter(AgentFinding.society_id == A.id)) & set(x for (x,) in db.query(AgentFinding.id).filter(AgentFinding.society_id == B.id))))
rec("S5_dashboard_A_open", queries.dashboard(db, A.id)["findings_open"])
# S6 maker of the voucher approves the agent's own (auto-prepared) correction of it
w1 = pay(A, chA, "6100", 1, "SELF-1", adminA, adminA)
w2 = pay(A, chA, "6100", 1, "SELF-1", adminA, adminA)
worker.drain(db, "audit-worker")
p6 = (db.query(AgentProposal).filter(AgentProposal.society_id == A.id, AgentProposal.status == "PENDING", AgentProposal.executable == True,
                                     AgentProposal.voucher_id.in_([w1.id, w2.id])).first())
if p6:
    rec("S6_proposal_created_by", str(p6.created_by))
    try:
        proposals.approve_proposal(db, A.id, p6.id, adminA, "self")
        db.refresh(p6); rec("S6_voucher_maker_approved_own_correction", p6.status)
    except HTTPException as e: rec("S6_voucher_maker_approved_own_correction", f"refused {e.status_code}")
else:
    rec("S6_no_proposal", [(x.rule_code, x.status) for x in db.query(AgentFinding).filter(AgentFinding.voucher_id.in_([w1.id, w2.id])).all()])
json.dump(OUT, open(sys.argv[1], "w"), default=str, indent=1)
print("DONE")
