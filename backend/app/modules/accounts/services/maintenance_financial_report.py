"""The society's Maintenance & Financial Report, as the committee circulates it (and as an Excel workbook).

Four sheets: an Executive Summary (collection status, wing-wise collection, expenses by month, balance), Expense Details
(what was paid, to whom, month by month), Maintenance Details (per flat) and Other Receipts (transfer fees, penalty).

Where each figure comes from — nothing is typed in:
  * Maintenance / penalty received — payments recorded in Billing that stand (not rejected, not deactivated), by the
    payment date, split by what they were for. Wing and flat come from the flat the payment was made for.
  * Flats paid / paid to the builder in advance / balance — flats with maintenance received in the period; flats whose
    maintenance advance was paid to the developer (booked in the Developer Advance module) and who have paid nothing
    here; and the rest.
  * Transfer fees — transfer applications whose fees were received in the period (transfer fee, premium and entrance
    fee; the share fee is share capital, not income, and is left out).
  * Expenses — money that left the society's cash and bank ledgers on approved, uncancelled Payment vouchers, by the
    payee (the vendor, else the ledger paid); money moved to Petty Cash is shown as Petty Cash, and what the petty cash
    then spends is not counted again.
  * Cash & bank per the books — the closing balance of the cash and bank ledgers, shown beside the report's own balance
    so a difference (opening balances, receipts not in this report, unpaid bills) is visible rather than hidden.
"""
import io
import re
from collections import defaultdict
from datetime import date
from decimal import Decimal
from typing import Dict, List, Optional
from uuid import UUID

from sqlalchemy.orm import Session, joinedload, selectinload

from app.models.flat import Flat
from app.models.society import Society
from app.models.wing import Wing
from app.modules.accounts.models.accounts import Voucher, VoucherEntry
from app.modules.accounts.services.accounts_service import money
from app.modules.accounts.services.registers import RegistersService
from app.modules.billing.models.billing import ChargeType, OnlinePaymentSubmission
from app.modules.billing.services.allocations import payment_counts
from app.modules.billing.services.bill_pdf import member_name
from app.modules.developer_advance.models.developer_advance import BOOKED_STATUSES, DeveloperAdvanceRecord
from app.modules.transfers.models.transfers import TransferApplication

ZERO = Decimal("0.00")
MAX_MONTHS = 36


def _natural(s: str):
    return [int(p) if p.isdigit() else p.lower() for p in re.split(r"(\d+)", s or "")]


def month_starts(date_from: date, date_to: date) -> List[date]:
    out, d = [], date(date_from.year, date_from.month, 1)
    while d <= date_to:
        out.append(d)
        d = date(d.year + (d.month == 12), d.month % 12 + 1, 1)
    return out


def _payee(v: Voucher) -> str:
    if v.vendor is not None:
        return v.vendor.company_name
    best, best_amount = None, ZERO
    for e in v.entries:
        if not (e.account.is_cash or e.account.is_bank) and money(e.debit) > best_amount:
            best, best_amount = e.account.name, money(e.debit)
    return best or (v.narration or "Other payments")[:60]


def _expenses(db: Session, society_id: UUID, date_from: date, date_to: date, months: List[date]) -> List[dict]:
    """[{particulars, amounts: {month: Decimal}}], largest payee first. Net of refunds / reversals."""
    vouchers = (db.query(Voucher).options(joinedload(Voucher.vendor),
                                          selectinload(Voucher.entries).joinedload(VoucherEntry.account))
                .filter(Voucher.society_id == society_id, Voucher.is_cancelled == False,  # noqa: E712
                        Voucher.approval_status == "approved", Voucher.voucher_type.in_(("payment", "contra")),
                        Voucher.voucher_date >= date_from, Voucher.voucher_date <= date_to)
                .order_by(Voucher.voucher_date).all())
    by_payee: Dict[str, Dict[date, Decimal]] = defaultdict(lambda: defaultdict(lambda: ZERO))
    for v in vouchers:
        month = date(v.voucher_date.year, v.voucher_date.month, 1)
        if v.voucher_type == "payment":
            out = ZERO
            for e in v.entries:
                a = e.account
                if (a.is_cash or a.is_bank) and a.system_key != "petty_cash":
                    out += money(e.credit) - money(e.debit)
            if out:
                by_payee[_payee(v)][month] += out
        else:                                # contra: bank / cash → Petty Cash is what the petty cash was given
            given = sum((money(e.debit) - money(e.credit) for e in v.entries if e.account.system_key == "petty_cash"), ZERO)
            if given:
                by_payee["Petty Cash"][month] += given
    rows = [{"particulars": name, "amounts": {m: amounts.get(m, ZERO) for m in months}}
            for name, amounts in by_payee.items() if any(amounts.values())]
    rows.sort(key=lambda r: (-sum(r["amounts"].values(), ZERO), r["particulars"].lower()))
    return rows


def build_report(db: Session, society_id: UUID, date_from: date, date_to: date) -> dict:
    society = db.get(Society, society_id)
    months = month_starts(date_from, date_to)
    if len(months) > MAX_MONTHS:
        raise ValueError(f"The report covers at most {MAX_MONTHS} months")

    flats = (db.query(Flat).join(Wing, Wing.id == Flat.wing_id).options(joinedload(Flat.wing), selectinload(Flat.residents))
             .filter(Wing.society_id == society_id, Wing.is_active == True, Flat.is_active == True).all())  # noqa: E712
    flats_by_id = {f.id: f for f in flats}
    wings = sorted({f.wing.name for f in flats}, key=_natural)

    subs: List[OnlinePaymentSubmission] = [
        s for s in db.query(OnlinePaymentSubmission).options(selectinload(OnlinePaymentSubmission.allocations))
        .filter(OnlinePaymentSubmission.society_id == society_id, OnlinePaymentSubmission.payment_date >= date_from,
                OnlinePaymentSubmission.payment_date <= date_to).all() if payment_counts(s)]
    paid_by_flat: Dict[UUID, Decimal] = defaultdict(lambda: ZERO)
    penalty = ZERO
    for s in subs:
        if s.purpose == ChargeType.PENALTY:
            penalty += money(s.amount)
        elif s.purpose == ChargeType.MAINTENANCE and s.flat_id in flats_by_id:
            paid_by_flat[s.flat_id] += money(s.amount)
    paid_flats = {fid for fid, amt in paid_by_flat.items() if amt > 0}

    builder_flats = {fid for (fid,) in db.query(DeveloperAdvanceRecord.flat_id).filter(
        DeveloperAdvanceRecord.society_id == society_id, DeveloperAdvanceRecord.is_active == True,  # noqa: E712
        DeveloperAdvanceRecord.status.in_(BOOKED_STATUSES)).distinct()} & set(flats_by_id) - paid_flats

    per_wing = []
    for w in wings:
        ids = [fid for fid in paid_flats if flats_by_id[fid].wing.name == w]
        per_wing.append({"wing": w, "flats": len(ids), "received": sum((paid_by_flat[i] for i in ids), ZERO)})
    maintenance = sum((r["received"] for r in per_wing), ZERO)

    details = sorted(
        ({"wing": flats_by_id[fid].wing.name, "flat_no": flats_by_id[fid].flat_number,
          "owner": member_name(flats_by_id[fid]), "received": paid_by_flat[fid]} for fid in paid_flats),
        key=lambda r: (_natural(r["wing"]), _natural(r["flat_no"])))

    apps = db.query(TransferApplication).filter(
        TransferApplication.society_id == society_id, TransferApplication.fees_paid_on >= date_from,
        TransferApplication.fees_paid_on <= date_to, TransferApplication.status.notin_(("rejected", "withdrawn"))).all()
    transfer_fees = sum((money(a.transfer_fee_amount) + money(a.premium_amount) + money(a.entrance_fee_amount)
                         for a in apps), ZERO)

    expenses = _expenses(db, society_id, date_from, date_to, months)
    month_totals = {m: sum((r["amounts"][m] for r in expenses), ZERO) for m in months}
    book = RegistersService(db).cash_bank_book(society_id, None, date_to)["totals"]["closing"]

    return {
        "society": society.name if society else "", "date_from": date_from, "date_to": date_to, "months": months,
        "total_flats": len(flats), "paid_flats": len(paid_flats), "builder_flats": len(builder_flats),
        "balance_flats": max(len(flats) - len(paid_flats) - len(builder_flats), 0),
        "wings": per_wing, "maintenance": maintenance, "transfer_fees": money(transfer_fees), "penalty": penalty,
        "expenses": expenses, "month_totals": month_totals, "details": details,
        "books_cash_bank": Decimal(str(book)),
    }


# ── Excel ─────────────────────────────────────────────────────────────────────

def report_xlsx(r: dict) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side

    money_fmt = '#,##0.00;[Red]-#,##0.00'
    head_fill = PatternFill("solid", fgColor="1F4E78")
    band = PatternFill("solid", fgColor="DDEBF7")
    bold = Font(bold=True)
    thin = Side(style="thin", color="BFBFBF")

    def header(ws, row, labels):
        for i, label in enumerate(labels, 1):
            c = ws.cell(row, i, label)
            c.font, c.fill = Font(bold=True, color="FFFFFF"), head_fill
            c.alignment = Alignment(wrap_text=True, vertical="center", horizontal="left" if i == 1 else "center")

    def section(ws, row, text, width=3):
        for i in range(1, width + 1):
            ws.cell(row, i).fill = band
        ws.cell(row, 1, text).font = bold

    def fm(d: date) -> str:
        return d.strftime("%d-%m-%Y")

    wb = Workbook()
    ws = wb.active
    ws.title = "Executive Summary"
    ws.column_dimensions["A"].width = 52
    ws.column_dimensions["B"].width = 26
    ws.column_dimensions["C"].width = 26
    ws["A1"] = f"{r['society'].upper()} – MAINTENANCE & FINANCIAL REPORT"
    ws["A1"].font = Font(bold=True, size=14)
    ws.merge_cells("A1:C1")
    ws["A2"] = f"Period: {fm(r['date_from'])} to {fm(r['date_to'])}"
    ws["A2"].font = Font(italic=True, color="595959")

    row = 4
    section(ws, row, "A. Maintenance Collection Status")
    for label, value in (("Total flats as per Records", r["total_flats"]),
                         ("Maintenance paid flats (as per Records)", r["paid_flats"]),
                         ("Paid to builder in advance (as per Records)", r["builder_flats"]),
                         ("Balance flats (as per Records)", r["balance_flats"])):
        row += 1
        ws.cell(row, 1, label)
        ws.cell(row, 2, value).number_format = "0"
    first = row + 1
    for w in r["wings"]:
        row += 1
        ws.cell(row, 1, f"Maintenance received – Wing {w['wing']}")
        ws.cell(row, 2, float(w["received"])).number_format = money_fmt
    last = row
    row += 1
    ws.cell(row, 1, "Total maintenance received").font = bold
    c = ws.cell(row, 2, f"=SUM(B{first}:B{last})" if r["wings"] else 0)
    c.font, c.number_format = bold, money_fmt
    maint_row = row
    row += 1
    ws.cell(row, 1, "Transfer fees received")
    ws.cell(row, 2, float(r["transfer_fees"])).number_format = money_fmt
    tf_row = row
    row += 1
    ws.cell(row, 1, "Penalty received")
    ws.cell(row, 2, float(r["penalty"])).number_format = money_fmt
    row += 1
    ws.cell(row, 1, "Total amount received in bank account").font = bold
    c = ws.cell(row, 2, f"=B{maint_row}+B{tf_row}+B{tf_row + 1}")
    c.font, c.number_format = bold, money_fmt
    total_row = row

    row += 2
    section(ws, row, "B. Wing-wise Maintenance Collection")
    row += 1
    header(ws, row, ["Wing", "Flat entries (unique flats)", "Maintenance received (₹)"])
    for w in r["wings"]:
        row += 1
        ws.cell(row, 1, w["wing"])
        ws.cell(row, 2, w["flats"])
        ws.cell(row, 3, float(w["received"])).number_format = money_fmt

    row += 2
    section(ws, row, f"C. Expenses Summary ({r['months'][0].strftime('%B %Y')} – {r['months'][-1].strftime('%B %Y')})")
    row += 1
    header(ws, row, ["Month", "Expenses (₹)"])
    first = row + 1
    for m in r["months"]:
        row += 1
        ws.cell(row, 1, m.strftime("%B %Y"))
        ws.cell(row, 2, float(r["month_totals"][m])).number_format = money_fmt
    ws.cell(row + 1, 1, "Total").font = bold
    c = ws.cell(row + 1, 2, f"=SUM(B{first}:B{row})")
    c.font, c.number_format = bold, money_fmt
    row += 1
    exp_row = row

    row += 2
    section(ws, row, f"D. Total Balance As On {fm(r['date_to'])}")
    row += 1
    ws.cell(row, 1, "Total Collection In Bank Accounts")
    ws.cell(row, 2, f"=B{total_row}").number_format = money_fmt
    row += 1
    ws.cell(row, 1, "Total Expenses")
    ws.cell(row, 2, f"=B{exp_row}").number_format = money_fmt
    row += 2
    ws.cell(row, 1, "Balance").font = bold
    c = ws.cell(row, 2, f"=B{row - 3}-B{row - 2}")
    c.font, c.number_format = bold, money_fmt
    c.border = Border(top=thin, bottom=Side(style="double", color="000000"))
    row += 2
    ws.cell(row, 1, "Cash & bank balance per accounting books").font = Font(italic=True)
    c = ws.cell(row, 2, float(r["books_cash_bank"]))
    c.number_format = money_fmt
    ws.cell(row + 1, 1, "Differs from the balance above by opening balances, receipts outside this report and unpaid bills.") \
        .font = Font(italic=True, color="7F7F7F", size=9)
    ws.freeze_panes = "A4"

    # Expense Details
    ex = wb.create_sheet("Expense Details")
    labels = ["Expense Particulars"] + [f"{m.strftime('%B %Y')} (₹)" for m in r["months"]] + ["Total (₹)"]
    header(ex, 1, labels)
    for i, item in enumerate(r["expenses"], 2):
        ex.cell(i, 1, item["particulars"])
        for j, m in enumerate(r["months"], 2):
            ex.cell(i, j, float(item["amounts"][m])).number_format = money_fmt
        t = ex.cell(i, len(r["months"]) + 2, f"=SUM(B{i}:{ex.cell(i, len(r['months']) + 1).column_letter}{i})")
        t.number_format = money_fmt
    tot = len(r["expenses"]) + 2
    ex.cell(tot, 1, "TOTAL").font = bold
    for j in range(2, len(r["months"]) + 3):
        letter = ex.cell(1, j).column_letter
        c = ex.cell(tot, j, f"=SUM({letter}2:{letter}{tot - 1})" if r["expenses"] else 0)
        c.font, c.number_format = bold, money_fmt
        ex.column_dimensions[letter].width = 20
    ex.column_dimensions["A"].width = 52
    ex.freeze_panes = "B2"

    # Maintenance Details
    md = wb.create_sheet("Maintenance Details")
    header(md, 1, ["Wing", "Flat No", "Owner Name", "Maintenance Received (₹)"])
    for i, d in enumerate(r["details"], 2):
        md.cell(i, 1, d["wing"])
        md.cell(i, 2, d["flat_no"])
        md.cell(i, 3, d["owner"])
        md.cell(i, 4, float(d["received"])).number_format = money_fmt
    n = len(r["details"]) + 2
    md.cell(n, 3, "Total").font = bold
    c = md.cell(n, 4, f"=SUM(D2:D{n - 1})" if r["details"] else 0)
    c.font, c.number_format = bold, money_fmt
    for col, w in zip("ABCD", (10, 12, 38, 26)):
        md.column_dimensions[col].width = w
    md.freeze_panes = "A2"

    # Other Receipts
    orc = wb.create_sheet("Other Receipts")
    header(orc, 1, ["Receipt Type", "Amount (₹)"])
    orc["A2"], orc["B2"] = "Transfer Fees", float(r["transfer_fees"])
    orc["A3"], orc["B3"] = "Penalty", float(r["penalty"])
    orc["A4"], orc["B4"] = "Total Other Receipts", "=SUM(B2:B3)"
    orc["A4"].font = orc["B4"].font = bold
    for i in (2, 3, 4):
        orc.cell(i, 2).number_format = money_fmt
    orc.column_dimensions["A"].width = 30
    orc.column_dimensions["B"].width = 20

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
