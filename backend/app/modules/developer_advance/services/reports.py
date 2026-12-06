"""Flat-wise reports, the dashboard and the reconciliation of the developer advance.

Official balances come from the database: the flat-wise movement sub-ledger (DeveloperAdvanceMovement) and the General
Ledger (voucher entries) — never from a formula in the app. `reconciliation()` compares the two, and the allocation and
adjustment tables with both, and only reports; it corrects nothing."""
import io
from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Dict, List, Optional
from uuid import UUID

from sqlalchemy import Date as SaDate, case, cast, func
from sqlalchemy.orm import Session, aliased

from app.models.flat import Flat
from app.models.resident import Resident
from app.models.wing import Wing
from app.modules.accounts.models.accounts import Account, Voucher, VoucherEntry
from app.modules.accounts.services.accounts_service import AccountsService, fiscal_year_bounds
from app.modules.billing.models.billing import BillStatus, MaintenanceBill
from app.modules.developer_advance.models.developer_advance import (
    ACTIVE_STATUSES, APPROVED, BOOKED_STATUSES, FULLY_ADJUSTED, IMPORTED, MV_ADJUSTMENT, MV_ADJUSTMENT_REVERSAL,
    MV_RECOVERY, MV_RECOVERY_REVERSAL, MV_SETTLEMENT, MV_SETTLEMENT_REVERSAL, PENDING_ACCEPTANCE, POSTED, REJECTED,
    UNDER_REVIEW, Developer, DeveloperAdvanceAdjustment, DeveloperAdvanceBatch, DeveloperAdvanceMovement,
    DeveloperAdvanceRecord, DeveloperRecovery, DeveloperRecoveryAllocation,
)
from app.modules.developer_advance.services.adjustment import bill_period
from app.modules.developer_advance.services.common import ZERO, flat_label, money
from app.modules.developer_advance.services.ledger import KEY_LIABILITY, KEY_RECOVERABLE, KEY_UNAPPLIED, SOURCES
from app.modules.developer_advance.services.recovery import unapplied_amount

REPORT_KEYS = {
    "original_register": "Original Developer Advance Register",
    "adjustment_register": "Resident Advance Adjustment Register",
    "resident_balance": "Resident Advance Balance Register",
    "developer_recoverable": "Developer Recoverable Register",
    "recovery_allocation": "Developer Recovery Allocation Register",
    "recovery_outstanding": "Developer Recovery Outstanding Report",
    "flat_reconciliation": "Flat-wise Reconciliation Report",
    "summary": "Consolidated Developer Advance Summary",
    "resident_statement": "Resident-wise Advance Statement",
    "gl_reconciliation": "Subledger-to-General-Ledger Reconciliation",
}


@dataclass
class Filters:
    society_id: UUID
    fiscal_year: Optional[str] = None
    wing_id: Optional[UUID] = None
    flat_id: Optional[UUID] = None
    resident_id: Optional[UUID] = None
    developer_id: Optional[UUID] = None
    period_from: Optional[date] = None      # the advance period overlaps [period_from, period_to]
    period_to: Optional[date] = None
    date_from: Optional[date] = None        # transaction date
    date_to: Optional[date] = None
    status: Optional[str] = None            # the advance record's status

    def window(self):
        """(from, to) of the transaction window: explicit dates, else the financial year, else open."""
        lo, hi = self.date_from, self.date_to
        if self.fiscal_year:
            fy_lo, fy_hi = fiscal_year_bounds(self.fiscal_year)
            lo, hi = lo or fy_lo, hi or fy_hi
        return lo, hi


def _col(key, label, kind="text"):
    return {"key": key, "label": label, "type": kind}


def _rec_filters(q, f: Filters, R=DeveloperAdvanceRecord):
    q = q.filter(R.society_id == f.society_id)
    if f.wing_id:
        q = q.filter(R.wing_id == f.wing_id)
    if f.flat_id:
        q = q.filter(R.flat_id == f.flat_id)
    if f.resident_id:
        q = q.filter(R.resident_id == f.resident_id)
    if f.developer_id:
        q = q.filter(R.developer_id == f.developer_id)
    if f.status:
        q = q.filter(R.status == f.status)
    if f.period_from:
        q = q.filter(R.end_period >= f.period_from)
    if f.period_to:
        q = q.filter(R.start_period <= f.period_to)
    return q


def _label_maps(db: Session, society_id: UUID):
    flats = {f.id: f for f in db.query(Flat).join(Wing, Wing.id == Flat.wing_id).filter(Wing.society_id == society_id)}
    wings = {w.id: w.name for w in db.query(Wing).filter(Wing.society_id == society_id)}
    return flats, wings


class AdvanceReports:

    def __init__(self, db: Session):
        self.db = db
        self.accounts = AccountsService(db)

    # ── building blocks ───────────────────────────────────────────────────────

    def _flat_name(self, flats, wings, flat_id) -> str:
        f = flats.get(flat_id)
        return f"{wings.get(f.wing_id, '')}-{f.flat_number}".lstrip("-") if f else ""

    def _balances(self, f: Filters, until: Optional[date], before: Optional[date] = None, group=DeveloperAdvanceMovement.advance_id):
        """{group: dict of sub-ledger sums} for movements dated up to `until` (or before `before`)."""
        M = DeveloperAdvanceMovement

        def s(cond, col):
            return func.coalesce(func.sum(case((cond, col), else_=0)), 0)
        q = (self.db.query(group,
                           s(M.txn_type == "OPENING", M.resident_liability),
                           s(M.txn_type == "OPENING_REVERSAL", M.resident_liability),
                           s(M.txn_type.in_((MV_ADJUSTMENT, MV_ADJUSTMENT_REVERSAL)), M.resident_liability),
                           s(M.txn_type.in_((MV_RECOVERY, MV_RECOVERY_REVERSAL)), M.developer_recoverable),
                           s(M.txn_type.in_((MV_SETTLEMENT, MV_SETTLEMENT_REVERSAL)), M.developer_recoverable),
                           func.coalesce(func.sum(M.resident_liability), 0),
                           func.coalesce(func.sum(M.developer_recoverable), 0))
             .join(DeveloperAdvanceRecord, DeveloperAdvanceRecord.id == M.advance_id)
             .filter(M.society_id == f.society_id))
        q = _rec_filters(q, f)
        if until:
            q = q.filter(M.txn_date <= until)
        if before:
            q = q.filter(M.txn_date < before)
        out = {}
        for key, op, oprev, adj, rec, setl, liab, recv in q.group_by(group).all():
            out[key] = {
                "original": money(op) + money(oprev), "adjusted": -money(adj), "recovered": -money(rec),
                "settled": -money(setl), "resident_balance": money(liab), "developer_balance": money(recv)}
        return out

    def _records(self, f: Filters):
        q = (self.db.query(DeveloperAdvanceRecord)
             .filter(DeveloperAdvanceRecord.status != REJECTED if not f.status else True))
        q = _rec_filters(q, f)
        return q.order_by(DeveloperAdvanceRecord.wing_id, DeveloperAdvanceRecord.flat_id,
                          DeveloperAdvanceRecord.original_payment_date, DeveloperAdvanceRecord.line_no).all()

    # ── the reports ───────────────────────────────────────────────────────────

    def run(self, key: str, f: Filters) -> dict:
        if key not in REPORT_KEYS:
            raise KeyError(key)
        out = getattr(self, f"_r_{key}")(f)
        out.update(key=key, title=REPORT_KEYS[key])
        return out

    def _r_original_register(self, f: Filters) -> dict:
        flats, wings = _label_maps(self.db, f.society_id)
        devs = {d.id: d.name for d in self.db.query(Developer).filter(Developer.society_id == f.society_id)}
        batches = {b.id: b for b in self.db.query(DeveloperAdvanceBatch).filter(DeveloperAdvanceBatch.society_id == f.society_id)}
        residents = {r.id: r.full_name for r in self.db.query(Resident).join(Flat, Flat.id == Resident.flat_id).join(
            Wing, Wing.id == Flat.wing_id).filter(Wing.society_id == f.society_id)}
        rows, total = [], ZERO
        for r in self._records(f):
            lo, hi = f.window()
            if (lo and r.original_payment_date < lo) or (hi and r.original_payment_date > hi):
                continue
            b = batches.get(r.batch_id)
            total += money(r.original_amount)
            rows.append({
                "wing": wings.get(r.wing_id, ""), "flat": flats[r.flat_id].flat_number if r.flat_id in flats else "",
                "resident": residents.get(r.resident_id, ""), "developer": devs.get(r.developer_id, ""),
                "original_amount": str(money(r.original_amount)), "already_consumed": str(money(r.already_consumed)),
                "recognised_amount": str(money(r.recognised_amount)), "payment_date": r.original_payment_date.isoformat(),
                "payment_reference": r.payment_reference or "", "start_period": r.start_period.strftime("%b %Y"),
                "end_period": r.end_period.strftime("%b %Y"), "batch": b.batch_number if b else "",
                "supporting_document": r.supporting_document or "", "verification": r.verification_status,
                "status": r.status, "approved_at": r.approved_at.date().isoformat() if r.approved_at else ""})
        cols = [_col("wing", "Wing"), _col("flat", "Flat"), _col("resident", "Resident"), _col("developer", "Developer"),
                _col("original_amount", "Original advance", "money"), _col("already_consumed", "Already consumed", "money"),
                _col("recognised_amount", "Recognised", "money"), _col("payment_date", "Payment date", "date"),
                _col("payment_reference", "Payment reference"), _col("start_period", "From"), _col("end_period", "To"),
                _col("batch", "Batch"), _col("supporting_document", "Document"), _col("verification", "Verification"),
                _col("status", "Status"), _col("approved_at", "Approved on", "date")]
        return {"columns": cols, "rows": rows, "totals": {"original_amount": str(total)}}

    def _r_adjustment_register(self, f: Filters) -> dict:
        flats, wings = _label_maps(self.db, f.society_id)
        A, R = DeveloperAdvanceAdjustment, DeveloperAdvanceRecord
        q = (self.db.query(A, R, MaintenanceBill, Voucher.voucher_number)
             .join(R, R.id == A.advance_id).join(MaintenanceBill, MaintenanceBill.id == A.bill_id)
             .outerjoin(Voucher, Voucher.id == A.voucher_id).filter(A.society_id == f.society_id))
        q = _rec_filters(q, f, R)
        lo, hi = f.window()
        if lo:
            q = q.filter(A.adjusted_on >= lo)
        if hi:
            q = q.filter(A.adjusted_on <= hi)
        rows, total = [], ZERO
        names = {r.id: r.full_name for r in self.db.query(Resident).join(Flat, Flat.id == Resident.flat_id).join(
            Wing, Wing.id == Flat.wing_id).filter(Wing.society_id == f.society_id)}
        for a, r, bill, vno in q.order_by(A.adjusted_on, A.created_at).all():
            ps, pe = bill_period(bill)
            if a.reversed_at is None:
                total += money(a.amount)
            rows.append({
                "id": str(a.id), "flat": self._flat_name(flats, wings, a.flat_id), "resident": names.get(a.resident_id, ""),
                "bill_number": bill.invoice_number, "bill_period": f"{ps:%d %b %Y} – {pe:%d %b %Y}",
                "bill_amount": str(money(bill.total_amount) + money(bill.penalty_amount)), "adjusted_amount": str(money(a.amount)),
                "remaining_bill": str(money(bill.outstanding)), "advance_reference": r.payment_reference or "",
                "voucher_number": vno or "", "adjusted_on": a.adjusted_on.isoformat(),
                "reversed": "Yes" if a.reversed_at else "", "reversal_reason": a.reversal_reason or ""})
        cols = [_col("flat", "Flat"), _col("resident", "Resident"), _col("bill_number", "Bill"), _col("bill_period", "Bill period"),
                _col("bill_amount", "Original bill", "money"), _col("adjusted_amount", "Adjusted", "money"),
                _col("remaining_bill", "Remaining bill", "money"), _col("advance_reference", "Advance reference"),
                _col("voucher_number", "Voucher"), _col("adjusted_on", "Adjustment date", "date"),
                _col("reversed", "Reversed"), _col("reversal_reason", "Reason")]
        return {"columns": cols, "rows": rows, "totals": {"adjusted_amount": str(total)}}

    def _balance_report(self, f: Filters, which: str) -> dict:
        """Opening, movement and closing per advance for the financial year / dates given (all dates when none)."""
        flats, wings = _label_maps(self.db, f.society_id)
        lo, hi = f.window()
        closing = self._balances(f, hi)
        opening = self._balances(f, None, before=lo) if lo else {}
        residents = {r.id: r.full_name for r in self.db.query(Resident).join(Flat, Flat.id == Resident.flat_id).join(
            Wing, Wing.id == Flat.wing_id).filter(Wing.society_id == f.society_id)}
        rows, tot = [], defaultdict(lambda: ZERO)
        for r in self._records(f):
            c = closing.get(r.id)
            if c is None:
                continue
            o = opening.get(r.id, {"resident_balance": ZERO, "developer_balance": ZERO})
            if which == "resident":
                row = {"wing": wings.get(r.wing_id, ""), "flat": flats[r.flat_id].flat_number, "resident": residents.get(r.resident_id, ""),
                       "reference": r.payment_reference or "", "period": f"{r.start_period:%b %Y} – {r.end_period:%b %Y}",
                       "opening": str(o["resident_balance"]), "original": str(c["original"]), "adjusted": str(c["adjusted"]),
                       "closing": str(c["resident_balance"]), "status": r.status}
                keys = ("opening", "original", "adjusted", "closing")
            else:
                row = {"wing": wings.get(r.wing_id, ""), "flat": flats[r.flat_id].flat_number, "resident": residents.get(r.resident_id, ""),
                       "reference": r.payment_reference or "", "opening": str(o["developer_balance"]),
                       "original": str(c["original"]), "recovered": str(c["recovered"]), "settled": str(c["settled"]),
                       "closing": str(c["developer_balance"]), "status": r.status}
                keys = ("opening", "original", "recovered", "settled", "closing")
            for k in keys:
                tot[k] += money(row[k])
            rows.append(row)
        base = [_col("wing", "Wing"), _col("flat", "Flat"), _col("resident", "Resident"), _col("reference", "Advance reference")]
        if which == "resident":
            cols = base + [_col("period", "Period"), _col("opening", "Opening", "money"), _col("original", "Original advance", "money"),
                           _col("adjusted", "Adjusted", "money"), _col("closing", "Resident advance remaining", "money"), _col("status", "Status")]
        else:
            cols = base + [_col("opening", "Opening", "money"), _col("original", "Original recoverable", "money"),
                           _col("recovered", "Actual recovery", "money"), _col("settled", "Settled / written off", "money"),
                           _col("closing", "Developer recoverable", "money"), _col("status", "Status")]
        return {"columns": cols, "rows": rows, "totals": {k: str(v) for k, v in tot.items()}}

    def _r_resident_balance(self, f: Filters) -> dict:
        return self._balance_report(f, "resident")

    def _r_developer_recoverable(self, f: Filters) -> dict:
        return self._balance_report(f, "developer")

    def _r_recovery_allocation(self, f: Filters) -> dict:
        flats, wings = _label_maps(self.db, f.society_id)
        L, C, R = DeveloperRecoveryAllocation, DeveloperRecovery, DeveloperAdvanceRecord
        q = (self.db.query(L, C, R, Voucher.voucher_number, Developer.name)
             .join(C, C.id == L.recovery_id).join(R, R.id == L.advance_id).join(Developer, Developer.id == C.developer_id)
             .outerjoin(Voucher, Voucher.id == L.voucher_id).filter(L.society_id == f.society_id))
        q = _rec_filters(q, f, R)
        lo, hi = f.window()
        if lo:
            q = q.filter(L.allocated_on >= lo)
        if hi:
            q = q.filter(L.allocated_on <= hi)
        rows, total = [], ZERO
        for al, rc, r, vno, dname in q.order_by(L.allocated_on, L.created_at).all():
            if al.reversed_at is None:
                total += money(al.amount)
            rows.append({
                "recovery_number": rc.recovery_number, "kind": rc.kind, "developer": dname, "flat": self._flat_name(flats, wings, al.flat_id),
                "advance_reference": r.payment_reference or "", "amount": str(money(al.amount)), "mode": al.mode,
                "allocated_on": al.allocated_on.isoformat(), "bank_reference": rc.reference or "", "voucher_number": vno or "",
                "reversed": "Yes" if al.reversed_at else ""})
        cols = [_col("recovery_number", "Recovery"), _col("kind", "Kind"), _col("developer", "Developer"), _col("flat", "Flat"),
                _col("advance_reference", "Advance"), _col("amount", "Allocated", "money"), _col("mode", "How"),
                _col("allocated_on", "Date", "date"), _col("bank_reference", "UTR / reference"), _col("voucher_number", "Voucher"),
                _col("reversed", "Reversed")]
        return {"columns": cols, "rows": rows, "totals": {"amount": str(total)}}

    def developer_position(self, society_id: UUID, developer_id: Optional[UUID] = None) -> List[dict]:
        """Per developer: recognised, recovered (allocated), settled, outstanding, and received but unapplied."""
        out = []
        q = self.db.query(Developer).filter(Developer.society_id == society_id)
        if developer_id:
            q = q.filter(Developer.id == developer_id)
        for dev in q.order_by(Developer.name).all():
            f = Filters(society_id=society_id, developer_id=dev.id)
            bal = self._balances(f, None)
            recognised = sum((b["original"] for b in bal.values()), ZERO)
            recovered = sum((b["recovered"] for b in bal.values()), ZERO)
            settled = sum((b["settled"] for b in bal.values()), ZERO)
            outstanding = sum((b["developer_balance"] for b in bal.values()), ZERO)
            received, unapplied = ZERO, ZERO
            for rc in self.db.query(DeveloperRecovery).filter(
                    DeveloperRecovery.society_id == society_id, DeveloperRecovery.developer_id == dev.id,
                    DeveloperRecovery.kind == "recovery", DeveloperRecovery.reversed_at.is_(None)):
                received += money(rc.amount)
                unapplied += unapplied_amount(self.db, rc)
            out.append({"developer_id": str(dev.id), "developer": dev.name, "opening_recoverable": str(recognised),
                        "actual_recovery": str(recovered), "settled": str(settled), "remaining_recoverable": str(outstanding),
                        "total_received": str(received), "unapplied": str(unapplied)})
        return out

    def _r_recovery_outstanding(self, f: Filters) -> dict:
        rows = self.developer_position(f.society_id, f.developer_id)
        cols = [_col("developer", "Developer"), _col("opening_recoverable", "Opening recoverable", "money"),
                _col("actual_recovery", "Actual recovery", "money"), _col("settled", "Settled / written off", "money"),
                _col("remaining_recoverable", "Remaining recoverable", "money"), _col("total_received", "Total received", "money"),
                _col("unapplied", "Unapplied (bulk)", "money")]
        tot = {k: str(sum((Decimal(r[k]) for r in rows), ZERO)) for k in ("opening_recoverable", "actual_recovery", "settled",
                                                                       "remaining_recoverable", "total_received", "unapplied")}
        return {"columns": cols, "rows": rows, "totals": tot}

    def flat_rows(self, f: Filters) -> List[dict]:
        """One row per flat: sub-ledger balances and the General Ledger balances of the same flat, with the difference."""
        flats, wings = _label_maps(self.db, f.society_id)
        lo, hi = f.window()
        bal = self._balances(f, hi, group=DeveloperAdvanceMovement.flat_id)
        rec_acc = self.accounts.system_account(f.society_id, KEY_RECOVERABLE)
        liab_acc = self.accounts.system_account(f.society_id, KEY_LIABILITY)
        gl_rec = self.accounts._movements(f.society_id, upto=hi, group_by=VoucherEntry.flat_id, account_id=rec_acc.id)
        gl_liab = self.accounts._movements(f.society_id, upto=hi, group_by=VoucherEntry.flat_id, account_id=liab_acc.id)
        names = {}
        for rid, fid, name, is_primary in self.db.query(Resident.id, Resident.flat_id, Resident.full_name, Resident.is_primary).filter(
                Resident.is_active == True).order_by(Resident.is_primary):  # noqa: E712
            names[fid] = name
        rows = []
        for fid in sorted(set(bal) | set(gl_rec) | set(gl_liab), key=lambda x: self._flat_name(flats, wings, x)):
            if fid is None or fid not in flats:
                continue
            fl = flats[fid]
            if f.wing_id and fl.wing_id != f.wing_id:
                continue
            if f.flat_id and fid != f.flat_id:
                continue
            b = bal.get(fid, {"original": ZERO, "adjusted": ZERO, "recovered": ZERO, "settled": ZERO,
                              "resident_balance": ZERO, "developer_balance": ZERO})
            g_rec, g_liab = money(gl_rec.get(fid, ZERO)), -money(gl_liab.get(fid, ZERO))
            rows.append({
                "wing": wings.get(fl.wing_id, ""), "flat": fl.flat_number, "resident": names.get(fid, ""),
                "original": str(b["original"]), "adjusted": str(b["adjusted"]),
                "resident_balance": str(b["resident_balance"]), "recovered": str(b["recovered"]), "settled": str(b["settled"]),
                "developer_balance": str(b["developer_balance"]), "gl_resident_balance": str(g_liab), "gl_developer_balance": str(g_rec),
                "difference": str((b["resident_balance"] - g_liab) + (b["developer_balance"] - g_rec)),
                "ok": b["resident_balance"] == g_liab and b["developer_balance"] == g_rec})
        return rows

    def _r_flat_reconciliation(self, f: Filters) -> dict:
        rows = self.flat_rows(f)
        cols = [_col("wing", "Wing"), _col("flat", "Flat"), _col("resident", "Resident"), _col("original", "Original advance", "money"),
                _col("adjusted", "Adjusted", "money"), _col("resident_balance", "Resident advance remaining", "money"),
                _col("recovered", "Developer recovery", "money"), _col("settled", "Settled", "money"),
                _col("developer_balance", "Developer recoverable", "money"), _col("gl_resident_balance", "GL resident advance", "money"),
                _col("gl_developer_balance", "GL developer recoverable", "money"), _col("difference", "Difference", "money")]
        keys = ("original", "adjusted", "resident_balance", "recovered", "settled", "developer_balance", "gl_resident_balance",
                "gl_developer_balance", "difference")
        return {"columns": cols, "rows": rows, "totals": {k: str(sum((Decimal(r[k]) for r in rows), ZERO)) for k in keys}}

    def _r_summary(self, f: Filters) -> dict:
        d = self.dashboard(f.society_id)
        rows = [{"item": k, "amount": v} for k, v in d["amounts"].items()]
        return {"columns": [_col("item", "Item"), _col("amount", "Amount", "money")], "rows": rows,
                "totals": {}, "developers": self.developer_position(f.society_id, f.developer_id)}

    def _r_resident_statement(self, f: Filters) -> dict:
        flats, wings = _label_maps(self.db, f.society_id)
        M, R = DeveloperAdvanceMovement, DeveloperAdvanceRecord
        q = (self.db.query(M, R, Voucher.voucher_number, MaintenanceBill.invoice_number)
             .join(R, R.id == M.advance_id).outerjoin(Voucher, Voucher.id == M.voucher_id)
             .outerjoin(MaintenanceBill, MaintenanceBill.id == M.bill_id).filter(M.society_id == f.society_id))
        q = _rec_filters(q, f, R)
        lo, hi = f.window()
        run_l = run_r = ZERO
        if lo:
            before = self._balances(f, None, before=lo)
            run_l = sum((b["resident_balance"] for b in before.values()), ZERO)
            run_r = sum((b["developer_balance"] for b in before.values()), ZERO)
            q = q.filter(M.txn_date >= lo)
        if hi:
            q = q.filter(M.txn_date <= hi)
        rows = []
        for m, r, vno, bno in q.order_by(M.txn_date, M.created_at).all():
            run_l += money(m.resident_liability)
            run_r += money(m.developer_recoverable)
            rows.append({"date": m.txn_date.isoformat(), "flat": self._flat_name(flats, wings, m.flat_id), "type": m.txn_type,
                         "reference": m.reference or "", "bill": bno or "", "voucher": vno or "",
                         "advance_credit": str(money(m.resident_liability)) if m.resident_liability > 0 else "0.00",
                         "advance_used": str(-money(m.resident_liability)) if m.resident_liability < 0 else "0.00",
                         "resident_balance": str(run_l), "developer_movement": str(money(m.developer_recoverable)),
                         "developer_balance": str(run_r)})
        cols = [_col("date", "Date", "date"), _col("flat", "Flat"), _col("type", "Transaction"), _col("reference", "Reference"),
                _col("bill", "Bill"), _col("voucher", "Voucher"), _col("advance_credit", "Advance credited", "money"),
                _col("advance_used", "Advance used", "money"), _col("resident_balance", "Resident balance", "money"),
                _col("developer_movement", "Developer recoverable movement", "money"), _col("developer_balance", "Developer balance", "money")]
        return {"columns": cols, "rows": rows, "totals": {}}

    def _r_gl_reconciliation(self, f: Filters) -> dict:
        rec = self.reconciliation(f.society_id, f.window()[1])
        rows = [{"control": c["code"], "check": c["title"], "status": "OK" if c["ok"] else "MISMATCH",
                 "subledger": c.get("subledger", ""), "ledger": c.get("ledger", ""), "difference": c.get("difference", ""),
                 "exceptions": len(c["exceptions"])} for c in rec["controls"]]
        cols = [_col("control", "Control"), _col("check", "Check"), _col("status", "Status"), _col("subledger", "Sub-ledger", "money"),
                _col("ledger", "General Ledger / other side", "money"), _col("difference", "Difference", "money"),
                _col("exceptions", "Exceptions")]
        return {"columns": cols, "rows": rows, "totals": {}, "controls": rec["controls"]}

    # ── dashboard ─────────────────────────────────────────────────────────────

    def dashboard(self, society_id: UUID) -> dict:
        R = DeveloperAdvanceRecord
        f = Filters(society_id=society_id)
        flats = self.db.query(func.count(func.distinct(R.flat_id))).filter(R.society_id == society_id, R.status != REJECTED).scalar() or 0

        def amount(*statuses):
            return money(self.db.query(func.coalesce(func.sum(R.recognised_amount), 0)).filter(
                R.society_id == society_id, R.status.in_(statuses)).scalar())
        pending_verification = money(self.db.query(func.coalesce(func.sum(R.recognised_amount), 0)).filter(
            R.society_id == society_id, R.verification_status == "pending", R.status.in_((IMPORTED, UNDER_REVIEW))).scalar())
        bal = self._balances(f, None)
        recovered = sum((b["recovered"] for b in bal.values()), ZERO)
        settled = sum((b["settled"] for b in bal.values()), ZERO)
        adjusted = sum((b["adjusted"] for b in bal.values()), ZERO)
        resident = sum((b["resident_balance"] for b in bal.values()), ZERO)
        outstanding = sum((b["developer_balance"] for b in bal.values()), ZERO)
        unapplied = sum((unapplied_amount(self.db, rc) for rc in self.db.query(DeveloperRecovery).filter(
            DeveloperRecovery.society_id == society_id, DeveloperRecovery.kind == "recovery",
            DeveloperRecovery.reversed_at.is_(None))), ZERO)
        original = money(self.db.query(func.coalesce(func.sum(R.original_amount), 0)).filter(
            R.society_id == society_id, R.status != REJECTED).scalar())
        return {
            "imported_flats": flats,
            "amounts": {
                "Total original developer advances": str(original),
                "Pending verification": str(pending_verification),
                "Pending handover acceptance": str(amount(PENDING_ACCEPTANCE)),
                "Approved amount": str(amount(APPROVED) + amount(*BOOKED_STATUSES)),
                "Posted amount": str(amount(*BOOKED_STATUSES)),
                "Total adjusted": str(adjusted),
                "Resident advance balance": str(resident),
                "Actual developer recovery": str(recovered),
                "Settled / written off": str(settled),
                "Developer outstanding": str(outstanding),
                "Unapplied bulk recoveries": str(unapplied)},
            "pending_batches": self.db.query(func.count(DeveloperAdvanceBatch.id)).filter(
                DeveloperAdvanceBatch.society_id == society_id,
                DeveloperAdvanceBatch.status.in_((IMPORTED, UNDER_REVIEW, PENDING_ACCEPTANCE, APPROVED))).scalar() or 0,
        }

    # ── Trial Balance drill-down (General Ledger side) ────────────────────────

    def drilldown(self, society_id: UUID, key: str, fiscal_year: Optional[str] = None, as_of: Optional[date] = None) -> dict:
        """The consolidated balance of a control ledger broken up by flat: opening, debit and credit movement, closing —
        straight from the voucher entries, so it adds up to the Trial Balance line exactly."""
        acc = self.accounts.system_account(society_id, key)
        lo = hi = None
        if fiscal_year:
            lo, hi = fiscal_year_bounds(fiscal_year)
        hi = as_of or hi
        V, E = Voucher, VoucherEntry

        def s(cond, col):
            return func.coalesce(func.sum(case((cond, col), else_=0)), 0)
        before = (E.voucher_id == V.id) & (V.voucher_date < lo) if lo else None
        q = (self.db.query(E.flat_id,
                           s(V.voucher_date < lo, E.debit - E.credit) if lo else func.coalesce(func.sum(0 * E.debit), 0),
                           s(V.voucher_date >= lo, E.debit) if lo else func.coalesce(func.sum(E.debit), 0),
                           s(V.voucher_date >= lo, E.credit) if lo else func.coalesce(func.sum(E.credit), 0))
             .join(V, V.id == E.voucher_id)
             .filter(V.society_id == society_id, V.is_cancelled == False, V.approval_status == "approved",  # noqa: E712
                     E.account_id == acc.id))
        if hi:
            q = q.filter(V.voucher_date <= hi)
        flats, wings = _label_maps(self.db, society_id)
        names = {}
        for fid, name in self.db.query(Resident.flat_id, Resident.full_name).filter(Resident.is_active == True).order_by(Resident.is_primary):  # noqa: E712
            names[fid] = name
        rows, t = [], defaultdict(lambda: ZERO)
        for fid, opening, dr, cr in q.group_by(E.flat_id).all():
            fl = flats.get(fid)
            opening, dr, cr = money(opening), money(dr), money(cr)
            row = {"wing": wings.get(fl.wing_id, "") if fl else "", "flat": fl.flat_number if fl else "(no flat)",
                   "resident": names.get(fid, ""), "opening": str(opening), "debit": str(dr), "credit": str(cr),
                   "closing": str(opening + dr - cr)}
            for k in ("opening", "debit", "credit", "closing"):
                t[k] += Decimal(row[k])
            rows.append(row)
        rows.sort(key=lambda r: (r["wing"], r["flat"]))
        opening_gl = money(acc.opening_balance) * (1 if acc.opening_type == "dr" else -1)
        return {"account_id": str(acc.id), "account": acc.name, "system_key": key,
                "rows": rows, "totals": {k: str(v) for k, v in t.items()},
                "ledger_opening_balance": str(opening_gl), "consolidated_closing": str(t["closing"] + opening_gl)}

    # ── reconciliation ────────────────────────────────────────────────────────

    def reconciliation(self, society_id: UUID, as_of: Optional[date] = None) -> dict:
        """The controls. Every one lists its exceptions; none is corrected here."""
        f = Filters(society_id=society_id)
        flats, wings = _label_maps(self.db, society_id)
        sub = self._balances(f, as_of)
        rec_acc = self.accounts.system_account(society_id, KEY_RECOVERABLE)
        liab_acc = self.accounts.system_account(society_id, KEY_LIABILITY)
        unap_acc = self.accounts.system_account(society_id, KEY_UNAPPLIED)
        gl = self.accounts.balances(society_id, as_of)
        sub_rec = sum((b["developer_balance"] for b in sub.values()), ZERO)
        sub_liab = sum((b["resident_balance"] for b in sub.values()), ZERO)
        gl_rec, gl_liab, gl_unap = money(gl[rec_acc.id]), -money(gl[liab_acc.id]), -money(gl[unap_acc.id])
        controls = []

        def control(code, title, sub_v, ledger_v, exceptions, note=None):
            ok = not exceptions and (sub_v is None or money(sub_v) == money(ledger_v))
            controls.append({"code": code, "title": title, "ok": ok, "subledger": str(money(sub_v)) if sub_v is not None else "",
                             "ledger": str(money(ledger_v)) if ledger_v is not None else "",
                             "difference": str(money(sub_v) - money(ledger_v)) if sub_v is not None else "",
                             "exceptions": exceptions, "note": note})

        flat_rows = {r["flat"] + r["wing"]: r for r in self.flat_rows(Filters(society_id=society_id, date_to=as_of))}
        rec_ex = [{"flat": f"{r['wing']}-{r['flat']}", "subledger": r["developer_balance"], "ledger": r["gl_developer_balance"]}
                  for r in flat_rows.values() if r["developer_balance"] != r["gl_developer_balance"]]
        liab_ex = [{"flat": f"{r['wing']}-{r['flat']}", "subledger": r["resident_balance"], "ledger": r["gl_resident_balance"]}
                   for r in flat_rows.values() if r["resident_balance"] != r["gl_resident_balance"]]
        control("C1", "Flat-wise Developer Recoverable = GL control account", sub_rec, gl_rec, rec_ex,
                "The ledger's own opening balance is included in the GL figure; a society should keep it at nil.")
        control("C2", "Flat-wise Resident Advance Liability = GL control account", sub_liab, gl_liab, liab_ex)

        A, R, L, C = DeveloperAdvanceAdjustment, DeveloperAdvanceRecord, DeveloperRecoveryAllocation, DeveloperRecovery
        adj_by = {k: money(v) for k, v in self.db.query(A.advance_id, func.coalesce(func.sum(A.amount), 0)).filter(
            A.society_id == society_id, A.reversed_at.is_(None)).group_by(A.advance_id)}
        al_by = {k: money(v) for k, v in self.db.query(L.advance_id, func.coalesce(func.sum(L.amount), 0)).filter(
            L.society_id == society_id, L.reversed_at.is_(None)).group_by(L.advance_id)}
        ex3, ex4 = [], []
        for r in self.db.query(R).filter(R.society_id == society_id, R.status.in_(BOOKED_STATUSES)):
            expect_liab = money(r.recognised_amount) - adj_by.get(r.id, ZERO)
            have_liab = sub.get(r.id, {}).get("resident_balance", ZERO)
            if expect_liab != have_liab or money(r.remaining_amount) != expect_liab:
                ex3.append({"advance": str(r.id), "flat": self._flat_name(flats, wings, r.flat_id), "reference": r.payment_reference,
                            "expected": str(expect_liab), "subledger": str(have_liab), "record_remaining": str(money(r.remaining_amount))})
            expect_rec = money(r.recognised_amount) - al_by.get(r.id, ZERO)
            have_rec = sub.get(r.id, {}).get("developer_balance", ZERO)
            if expect_rec != have_rec:
                ex4.append({"advance": str(r.id), "flat": self._flat_name(flats, wings, r.flat_id), "reference": r.payment_reference,
                            "expected": str(expect_rec), "subledger": str(have_rec)})
        control("C3", "Resident advance = approved liability less adjustments (incl. reversals)", None, None, ex3)
        control("C4", "Developer recoverable = posted recoverable less allocated recoveries and settlements", None, None, ex4)

        unapplied = sum((unapplied_amount(self.db, rc) for rc in self.db.query(C).filter(
            C.society_id == society_id, C.kind == "recovery", C.reversed_at.is_(None))), ZERO)
        control("C5", "Unallocated bulk receipts = Unapplied clearing ledger", unapplied, gl_unap, [])

        ex6 = []
        for a in self.db.query(A).filter(A.society_id == society_id, A.reversed_at.is_(None)):
            bill = self.db.get(MaintenanceBill, a.bill_id)
            rec = self.db.get(R, a.advance_id)
            v = self.db.get(Voucher, a.voucher_id) if a.voucher_id else None
            problems = []
            if bill is None or bill.bill_status == BillStatus.CANCELLED:
                problems.append("the bill is cancelled or missing")
            else:
                billv = self.db.query(Voucher.id).filter(Voucher.source_type == "maintenance_bill", Voucher.source_id == bill.id,
                                                         Voucher.is_cancelled == False).first()  # noqa: E712
                if billv is None:
                    problems.append("the bill has no posted voucher")
            if rec is None or rec.status not in BOOKED_STATUSES:
                problems.append("the advance is not approved and posted")
            if v is None or v.is_cancelled:
                problems.append("no standing adjustment voucher")
            if problems:
                ex6.append({"adjustment": str(a.id), "bill": bill.invoice_number if bill else None, "problems": problems})
        control("C6", "Every adjustment refers to a posted bill and an approved advance", None, None, ex6)

        ex7, ex8 = [], []
        bank_ids = {x for (x,) in self.db.query(Account.id).filter(Account.society_id == society_id,
                                                                   (Account.is_bank == True) | (Account.is_cash == True))}  # noqa: E712
        for a in self.db.query(A).filter(A.society_id == society_id, A.voucher_id.isnot(None)):
            entries = self.db.query(VoucherEntry).filter(VoucherEntry.voucher_id == a.voucher_id).all()
            dr = sum((money(e.debit) for e in entries), ZERO)
            cr = sum((money(e.credit) for e in entries), ZERO)
            if dr != cr or not entries:
                ex7.append({"adjustment": str(a.id), "debit": str(dr), "credit": str(cr)})
            if any(e.account_id in bank_ids for e in entries):
                ex8.append({"adjustment": str(a.id), "voucher": str(a.voucher_id)})
        control("C7", "Every adjustment has balanced entries", None, None, ex7)
        control("C8", "No adjustment creates a bank or cash receipt", None, None, ex8)

        received = sum((money(rc.amount) for rc in self.db.query(C).filter(C.society_id == society_id, C.kind == "recovery",
                                                                             C.reversed_at.is_(None))), ZERO)
        allocated = sum((money(x.amount) for x in self.db.query(L).join(C, C.id == L.recovery_id).filter(
            L.society_id == society_id, L.reversed_at.is_(None), C.kind == "recovery")), ZERO)
        control("C9", "Bank recoveries = allocations + unapplied", received, allocated + unapplied, [])
        return {"as_of": as_of.isoformat() if as_of else None, "ok": all(c["ok"] for c in controls), "controls": controls,
                "control_totals": {"developer_recoverable_subledger": str(sub_rec), "developer_recoverable_gl": str(gl_rec),
                                   "resident_liability_subledger": str(sub_liab), "resident_liability_gl": str(gl_liab),
                                   "unapplied_gl": str(gl_unap)}}


# ── Excel export ──────────────────────────────────────────────────────────────

def report_xlsx(report: dict, society_name: str = "") -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    wb = Workbook()
    ws = wb.active
    ws.title = report["title"][:31]
    ws.append([society_name]) if society_name else None
    ws.append([report["title"]])
    ws["A1"].font = Font(bold=True, size=13)
    ws.append([])
    ws.append([c["label"] for c in report["columns"]])
    head = ws.max_row
    for c in ws[head]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor="1F4E78")
        c.alignment = Alignment(wrap_text=True, vertical="center")
    for row in report["rows"]:
        out = []
        for c in report["columns"]:
            v = row.get(c["key"], "")
            if c["type"] == "money" and v not in ("", None):
                try:
                    v = float(v)
                except ValueError:
                    pass
            out.append(v)
        ws.append(out)
    totals = report.get("totals") or {}
    if totals:
        ws.append([totals.get(c["key"], "Total" if i == 0 else "") for i, c in enumerate(report["columns"])])
        for c in ws[ws.max_row]:
            c.font = Font(bold=True)
    for i, c in enumerate(report["columns"], 1):
        ws.column_dimensions[ws.cell(head, i).column_letter].width = max(12, min(40, len(c["label"]) + 4))
        if c["type"] == "money":
            for r in range(head + 1, ws.max_row + 1):
                ws.cell(r, i).number_format = "#,##0.00"
    ws.freeze_panes = ws.cell(head + 1, 1)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
