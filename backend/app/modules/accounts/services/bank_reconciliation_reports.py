"""
The reports a treasurer tallies the bank with, built from the Bank Reconciliation itself:

  * ``brs``        the Bank Reconciliation Statement as on a date: balance as per books, add cheques not presented, less
                   deposits not credited, the bank's own entries not yet in the books, and the balance on the bank's
                   statement with the difference (nil when tallied);
  * ``uncleared``  every cheque issued not presented and deposit not credited, oldest first, with its age and what to do;
  * ``bank-only``  the bank's own entries not in the books yet (charges, interest, direct credits), to be recorded;
  * ``monthly``    month by month: receipts, payments and closing as per books, credits and debits as per bank, the
                   bank statement balance, and whether the month tallies.

Each is in the shared register shape (title, subtitle, columns, rows, totals) that ``render_register_pdf`` prints and the
app draws, and :func:`register_xlsx` turns into an Excel sheet.
"""
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from io import BytesIO
from typing import List, Optional
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.modules.accounts.models.accounts import Voucher
from app.modules.accounts.services.accounts_service import ZERO, money
from app.modules.accounts.services.bank_reconciliation import BankReconciliationService
from app.modules.billing.models.billing import BankStatementBalance, BankStatementEntry
from app.modules.billing.services.bill_pdf import _inr
from app.utils.local_time import society_today

KINDS = ("brs", "uncleared", "bank-only", "monthly")

# a cheque is valid for three months; a deposit should reach the bank within days
STALE_CHEQUE_DAYS, FOLLOW_UP_DAYS, LATE_DEPOSIT_DAYS = 90, 30, 10


def _col(key: str, label: str, width: float = 0, right: bool = False, phone: bool = False) -> dict:
    return {"key": key, "label": label, "width": width, "right": right, "phone": phone}


def _d(text: Optional[str]) -> str:
    return date.fromisoformat(text).strftime("%d-%m-%Y") if text else ""


def _rs(v) -> str:
    return _inr(v)


def _month_end(d: date) -> date:
    return (d.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)


def _fy_start(d: date) -> date:
    return date(d.year if d.month >= 4 else d.year - 1, 4, 1)


class BankReconciliationReports:
    def __init__(self, db: Session):
        self.db = db
        self.brs = BankReconciliationService(db)

    def build(self, kind: str, society_id: UUID, account_id: Optional[UUID] = None, as_on: Optional[date] = None,
              date_from: Optional[date] = None) -> dict:
        if kind not in KINDS:
            raise HTTPException(status_code=404, detail="No such report")
        as_on = as_on or society_today(self.db, society_id)
        account = self.brs.bank_account(society_id, account_id)
        out = {"brs": self._brs, "uncleared": self._uncleared, "bank-only": self._bank_only,
               "monthly": self._monthly}[kind](society_id, account, as_on, date_from)
        out.update(kind=kind, statuses=[], uses_period=False, uses_month=False,
                   account_id=str(account.id), as_on=as_on.isoformat())
        return out

    def _sub(self, account, as_on: date) -> str:
        bank = f" ({account.bank_name})" if account.bank_name else ""
        return f"{account.name}{bank} · as on {as_on:%d-%m-%Y}"

    # ── Bank Reconciliation Statement ─────────────────────────────────────────

    def _brs(self, society_id: UUID, account, as_on: date, _from) -> dict:
        s = self.brs.statement(society_id, account.id, as_on)
        rows: List[dict] = []

        def line(particulars: str, total: str = "", **kw):
            rows.append({"date": "", "number": "", "particulars": particulars, "amount": "", "total": total, **kw})

        def items(lst: List[dict]):
            for i in lst:
                who = i.get("party") or i.get("narration") or ""
                ref = f" · {i['reference']}" if i.get("reference") else ""
                rows.append({"date": _d(i["date"]), "number": f"{i['voucher_number']}{ref}", "particulars": who,
                             "amount": _rs(i["amount"]), "total": "", "voucher_id": i.get("voucher_id")
                             if not i.get("is_opening") else ""})

        book = Decimal(s["balance_per_books"])
        payments, deposits = Decimal(s["payments_not_cleared_total"]), Decimal(s["deposits_not_cleared_total"])
        per_bank = Decimal(s["balance_per_bank"])
        line("Balance as per books", _rs(book))
        line("Add: Cheques issued / payments not yet presented in the bank")
        items(s["payments_not_cleared"])
        line("Total not presented", f"+ {_rs(payments)}")
        line("Less: Deposits / receipts not yet credited by the bank")
        items(s["deposits_not_cleared"])
        line("Total not credited", f"- {_rs(deposits)}")
        line("Balance as per bank (worked out)", _rs(per_bank))

        credits, debits = Decimal(s["bank_only_credits"]), Decimal(s["bank_only_debits"])
        if credits or debits:
            line("Bank's own entries not yet in the books (add credits, less debits)")
            listed = ZERO
            for r in s["bank_only_rows"]:
                sign = "+ " if r["direction"] == "credit" else "- "
                listed += Decimal(r["amount"]) * (1 if r["direction"] == "credit" else -1)
                rows.append({"date": _d(r["txn_date"]), "number": r.get("reference") or "",
                             "particulars": r["description"] + (" (ignored)" if r["match_status"] == "ignored" else ""),
                             "amount": f"{sign}{_rs(r['amount'])}", "total": ""})
            rest = credits - debits - listed
            if rest:
                line(f"Bank entries recorded in the books after {as_on:%d-%m-%Y}", "", amount=_rs(rest))
            line("Balance as per bank after its own entries", _rs(per_bank + credits - debits))

        totals = [{"label": "Balance as per books", "value": f"Rs. {_rs(book)}"},
                  {"label": "Balance as per bank (worked out)", "value": f"Rs. {_rs(per_bank + credits - debits)}"}]
        if s.get("statement_balance") is not None:
            unexplained = Decimal(s["unexplained"])
            line("Balance as per bank statement", _rs(s["statement_balance"]))
            line("Difference (should be nil)", _rs(unexplained))
            totals += [{"label": "Balance as per bank statement", "value": f"Rs. {_rs(s['statement_balance'])}"},
                       {"label": "Difference", "value": f"Rs. {_rs(unexplained)}"},
                       {"label": "Status", "value": {"reconciled": "Tallied", "bank_items_to_book":
                                                     "Record the bank's own entries"}.get(s["status"], "Difference")}]
        else:
            totals.append({"label": "Bank statement balance", "value": "Not entered"})
        return {
            "title": "Bank Reconciliation Statement", "subtitle": self._sub(account, as_on),
            "columns": [_col("date", "Date", 22), _col("number", "Voucher / Cheque no.", 46),
                        _col("particulars", "Particulars", 0, phone=True), _col("amount", "Amount Rs.", 30, True, True),
                        _col("total", "Total Rs.", 32, True, True)],
            "rows": rows, "totals": totals,
        }

    # ── Uncleared items with their age ───────────────────────────────────────

    def _uncleared(self, society_id: UUID, account, as_on: date, _from) -> dict:
        s = self.brs.statement(society_id, account.id, as_on)
        rows, stale = [], 0
        for kind, lst in (("Cheque not presented", s["payments_not_cleared"]),
                          ("Deposit not credited", s["deposits_not_cleared"])):
            for i in lst:
                days = int(i["days_pending"])
                if kind.startswith("Cheque"):
                    action = ("Over 3 months: cheque may be stale, check with the payee" if days > STALE_CHEQUE_DAYS
                              else "Follow up" if days > FOLLOW_UP_DAYS else "")
                    stale += days > STALE_CHEQUE_DAYS
                else:
                    action = "Not credited yet: check with the bank" if days > LATE_DEPOSIT_DAYS else ""
                rows.append({"type": kind, "date": _d(i["date"]), "number": i["voucher_number"],
                             "reference": i.get("reference") or "", "party": i.get("party") or i.get("narration") or "",
                             "amount": _rs(i["amount"]), "days": str(days), "action": action, "_days": days,
                             "voucher_id": "" if i.get("is_opening") else i.get("voucher_id")})
        rows.sort(key=lambda r: -r.pop("_days"))
        return {
            "title": "Uncleared Items", "subtitle": self._sub(account, as_on),
            "columns": [_col("type", "Type", 34, phone=True), _col("date", "Date", 22), _col("number", "Voucher", 34),
                        _col("reference", "Cheque / UTR", 30), _col("party", "Party / narration", 0, phone=True),
                        _col("amount", "Amount Rs.", 28, True, True), _col("days", "Days", 14, True, True),
                        _col("action", "Action", 52, phone=True)],
            "rows": rows,
            "totals": [
                {"label": "Cheques not presented", "value":
                    f"{len(s['payments_not_cleared'])} · Rs. {_rs(s['payments_not_cleared_total'])}"},
                {"label": "Deposits not credited", "value":
                    f"{len(s['deposits_not_cleared'])} · Rs. {_rs(s['deposits_not_cleared_total'])}"},
                {"label": "Cheques over 3 months", "value": str(stale)},
            ],
        }

    # ── The bank's own entries not in the books ──────────────────────────────

    def _bank_only(self, society_id: UUID, account, as_on: date, _from) -> dict:
        s = self.brs.statement(society_id, account.id, as_on)
        rows, cr, dr = [], ZERO, ZERO
        for r in s["bank_only_rows"]:
            credit = r["direction"] == "credit"
            amount = Decimal(r["amount"])
            cr, dr = (cr + amount, dr) if credit else (cr, dr + amount)
            rows.append({"date": _d(r["txn_date"]), "description": r["description"], "reference": r.get("reference") or "",
                         "credit": _rs(amount) if credit else "", "debit": "" if credit else _rs(amount),
                         "action": ("Ignored: bring it back, then record it" if r["match_status"] == "ignored"
                                    else "Record as a receipt (interest / direct credit)" if credit
                                    else "Record as a payment (bank charges / direct debit)")})
        return {
            "title": "Bank Entries Not in Books", "subtitle": self._sub(account, as_on),
            "columns": [_col("date", "Date", 22, phone=True), _col("description", "Description", 0, phone=True),
                        _col("reference", "Reference", 34), _col("credit", "Credit Rs.", 28, True, True),
                        _col("debit", "Debit Rs.", 28, True, True), _col("action", "What to do", 62)],
            "rows": rows,
            "totals": [{"label": "Entries", "value": str(len(rows))}, {"label": "Credits", "value": f"Rs. {_rs(cr)}"},
                       {"label": "Debits", "value": f"Rs. {_rs(dr)}"}],
        }

    # ── Monthly bank tally ───────────────────────────────────────────────────

    def _monthly(self, society_id: UUID, account, as_on: date, date_from: Optional[date]) -> dict:
        start = (date_from or _fy_start(as_on)).replace(day=1)
        rows, tallied, months = [], 0, 0
        first = start
        while first <= as_on:
            end = min(_month_end(first), as_on)
            stored = (self.db.query(BankStatementBalance).filter(
                BankStatementBalance.bank_account_id == account.id, BankStatementBalance.as_on >= first,
                BankStatementBalance.as_on <= end).order_by(BankStatementBalance.as_on.desc()).first())
            s = self.brs.statement(society_id, account.id, stored.as_on if stored else end)
            lines = self.brs._live_lines(society_id, account.id).filter(
                Voucher.voucher_date >= first, Voucher.voucher_date <= end).all()
            book_in = sum((money(e.debit) for e in lines), ZERO)
            book_out = sum((money(e.credit) for e in lines), ZERO)
            bank = (self.db.query(BankStatementEntry).filter(
                BankStatementEntry.society_id == society_id, BankStatementEntry.is_active == True,  # noqa: E712
                BankStatementEntry.txn_date >= first, BankStatementEntry.txn_date <= end,
                self.brs._belongs_to(society_id, account)).all())
            bank_in = sum((r.amount for r in bank if r.direction == "credit"), ZERO)
            bank_out = sum((r.amount for r in bank if r.direction != "credit"), ZERO)
            months += 1
            if s.get("statement_balance") is None:
                status, diff = "Statement balance not entered", ""
            else:
                diff = _rs(s["unexplained"])
                ok = s["status"] == "reconciled"
                tallied += ok
                status = "Tallied" if ok else ("Record bank's own entries" if s["status"] == "bank_items_to_book"
                                               else "Difference")
            rows.append({"month": f"{first:%b %Y}", "book_in": _rs(book_in), "book_out": _rs(book_out),
                         "book_close": _rs(s["balance_per_books"]), "bank_in": _rs(bank_in), "bank_out": _rs(bank_out),
                         "statement": _rs(s["statement_balance"]) if s.get("statement_balance") is not None else "",
                         "per_brs": _rs(s["balance_per_bank"]), "difference": diff, "status": status})
            first = _month_end(first) + timedelta(days=1)
        return {
            "title": "Monthly Bank Tally", "subtitle": f"{account.name} · {start:%b %Y} to {as_on:%d-%m-%Y}",
            "columns": [_col("month", "Month", 20, phone=True), _col("book_in", "Receipts (books)", 27, True),
                        _col("book_out", "Payments (books)", 27, True), _col("book_close", "Closing (books)", 28, True, True),
                        _col("bank_in", "Credits (bank)", 27, True), _col("bank_out", "Debits (bank)", 27, True),
                        _col("statement", "Bank statement", 28, True, True), _col("per_brs", "As per BRS", 28, True),
                        _col("difference", "Difference", 24, True, True), _col("status", "Status", 0, phone=True)],
            "rows": rows,
            "totals": [{"label": "Months", "value": str(months)}, {"label": "Tallied", "value": str(tallied)}],
        }


def _number(text: str):
    """A money cell as a number for Excel ("+ 1,234.00" -> 1234.0, "- 5.00" -> -5.0); anything else as it is."""
    t = (text or "").replace(",", "").replace("Rs.", "").strip()
    sign = -1 if t.startswith("-") else 1
    t = t.lstrip("+- ").strip()
    try:
        return float(Decimal(t)) * sign if t else ""
    except InvalidOperation:
        return text


def register_xlsx(reg: dict, society_name: str = "") -> bytes:
    """Any register in the shared shape as one Excel sheet: the society, title and subtitle, the column headings, the
    rows (money columns as numbers) and the totals."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    wb = Workbook()
    ws = wb.active
    ws.title = reg["title"][:31]
    cols = reg["columns"]
    row = 1
    for text, size in ((society_name, 13), (reg["title"], 12), (reg.get("subtitle", ""), 10)):
        if text:
            ws.cell(row, 1, text).font = Font(bold=size > 10, size=size)
            row += 1
    row += 1
    for i, c in enumerate(cols, 1):
        cell = ws.cell(row, i, c["label"])
        cell.font, cell.fill = Font(bold=True, color="FFFFFF"), PatternFill("solid", fgColor="1F4E78")
        cell.alignment = Alignment(horizontal="right" if c["right"] else "left", wrap_text=True)
        ws.column_dimensions[get_column_letter(i)].width = max(12, (c["width"] or 40) * 0.55)
    for r in reg["rows"]:
        row += 1
        for i, c in enumerate(cols, 1):
            value = r.get(c["key"], "") or ""
            cell = ws.cell(row, i, _number(value) if c["right"] else value)
            if c["right"]:
                cell.number_format = "#,##0.00" if c["key"] != "days" else "0"
                cell.alignment = Alignment(horizontal="right")
    row += 1
    for t in reg["totals"]:
        row += 1
        ws.cell(row, 1, t["label"]).font = Font(bold=True)
        ws.cell(row, 2, t["value"])
    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()
