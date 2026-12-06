"""Reading and checking the sheet of developer advance records: the template, the upload, row validation and the
error export. Nothing here writes to the books; a clean file becomes a batch of IMPORTED (provisional) records."""
import csv
import re
import io
from collections import defaultdict
from datetime import date
from decimal import Decimal
from typing import Dict, List, Optional
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.models.flat import Flat
from app.models.resident import Resident
from app.modules.developer_advance.models.developer_advance import DeveloperAdvanceRecord, REJECTED
from app.modules.developer_advance.services.common import (
    ZERO, last_of_month, parse_amount, parse_date, parse_month,
)
from app.services.flat_lookup import FlatLookup, clean
from app.utils.local_time import society_today

MAX_ROWS = 2000
MAX_PERIOD_MONTHS = 60

COLUMNS = ["Wing", "Flat Number", "Resident Name", "Original Advance Amount", "Payment Date", "Payment Reference",
           "Advance Start Period", "Advance End Period", "Already Consumed Amount", "Supporting Document",
           "Source Record ID", "Notes"]

# header (normalised) → field
ALIASES = {
    "wing": "wing", "wing name": "wing", "block": "wing", "building": "wing",
    "flat": "flat_number", "flat number": "flat_number", "flat no": "flat_number", "flat no.": "flat_number", "unit": "flat_number",
    "resident": "resident_name", "resident name": "resident_name", "member": "resident_name", "member name": "resident_name",
    "owner": "resident_name", "name": "resident_name",
    "amount": "amount", "original advance amount": "amount", "advance amount": "amount", "original amount": "amount",
    "payment date": "payment_date", "date": "payment_date", "original payment date": "payment_date", "paid on": "payment_date",
    "payment reference": "payment_reference", "reference": "payment_reference", "utr": "payment_reference",
    "cheque no": "payment_reference", "receipt no": "payment_reference", "payment ref": "payment_reference",
    "advance start period": "start_period", "start period": "start_period", "from": "start_period", "from month": "start_period",
    "advance end period": "end_period", "end period": "end_period", "to": "end_period", "to month": "end_period",
    "already consumed amount": "already_consumed", "consumed": "already_consumed", "already consumed": "already_consumed",
    "supporting document": "supporting_document", "document": "supporting_document", "document reference": "supporting_document",
    "source record id": "source_record_id", "source id": "source_record_id", "source record": "source_record_id",
    "notes": "notes", "remarks": "notes",
}


def template_csv() -> str:
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(COLUMNS)
    w.writerow(["Wing A", "101", "Rahul Nair", "30000", "2026-03-10", "UTR123456789", "2026-04", "2026-09", "0",
                "Receipt-0101.pdf", "DEV-0001", "Six months advance"])
    w.writerow(["Wing A", "102", "", "25000", "2026-03-12", "CHQ004512", "2026-04", "2026-08", "0", "", "DEV-0002", ""])
    return out.getvalue()


def template_xlsx() -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Font
    wb = Workbook()
    ws = wb.active
    ws.title = "Developer advances"
    ws.append(COLUMNS)
    for c in ws[1]:
        c.font = Font(bold=True)
    for row in list(csv.reader(io.StringIO(template_csv())))[1:]:
        ws.append(row)
    for i, name in enumerate(COLUMNS, 1):
        ws.column_dimensions[ws.cell(1, i).column_letter].width = max(14, len(name) + 2)
    notes = wb.create_sheet("Notes")
    for line in ("One row per payment the resident made to the developer — a flat can have several rows.",
                 "Periods are months (2026-04). The advance covers the first day of the start month to the last day of the end month.",
                 "Already consumed: the part the developer already used for maintenance before handover (not recognised by the society).",
                 "Imported rows stay provisional until the batch is approved and posted: nothing reaches the books before that."):
        notes.append([line])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


_TITLES = {"mr", "mrs", "ms", "miss", "dr", "shri", "shree", "smt", "sri", "late", "er", "adv", "prof", "col", "capt"}


def _name_tokens(text) -> frozenset:
    """A person's name as the words that identify them: 'Mr.Sanjay  Talwatkar' -> {sanjay, talwatkar}."""
    words = re.sub(r"[^a-z0-9]+", " ", str(text or "").lower()).split()
    return frozenset(w for w in words if w not in _TITLES)


def _people_in(text) -> List[frozenset]:
    """The people a sheet cell names: 'Mr. A Kori & Lalitha Kori' is two people."""
    parts = re.split(r"\s*(?:&|\band\b|/|,|;|\+)\s*", str(text or ""), flags=re.I)
    return [t for t in (_name_tokens(p) for p in parts) if t]


def match_resident(people: List[Resident], name: str) -> Optional[Resident]:
    """The flat's resident the sheet means: the same name ignoring titles, spacing and punctuation, else a resident whose
    name words are all in the sheet's (or the sheet's all in theirs). With several people in the cell, the first that
    matches. None when nobody does."""
    wanted = _people_in(name)
    for exact in (True, False):
        for tokens in wanted:
            for r in people:
                have = _name_tokens(r.full_name)
                if have and ((have == tokens) if exact else (have <= tokens or tokens <= have)):
                    return r
    return None


def _header_key(h) -> str:
    return " ".join(str(h or "").replace("_", " ").replace("*", "").lower().split())


def rows_from_file(filename: str, content: bytes) -> List[dict]:
    """The sheet's rows as dicts of field → text, headers matched through ALIASES (so the society's own column names
    work). CSV and XLSX."""
    name = (filename or "").lower()
    if name.endswith(".xlsx") or name.endswith(".xlsm"):
        from openpyxl import load_workbook
        wb = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
        data = [list(r) for r in wb.worksheets[0].iter_rows(values_only=True)]
    elif name.endswith(".csv") or name.endswith(".txt"):
        text = content.decode("utf-8-sig", errors="replace")
        data = list(csv.reader(io.StringIO(text)))
    else:
        raise HTTPException(422, "Upload a .csv or .xlsx file")
    data = [r for r in data if any(str(c).strip() for c in r if c is not None)]
    if not data:
        raise HTTPException(422, "The file has no rows")
    headers = [ALIASES.get(_header_key(h)) for h in data[0]]
    labels = {"flat_number": "Flat Number", "amount": "Original Advance Amount", "payment_date": "Payment Date",
              "start_period": "Advance Start Period", "end_period": "Advance End Period"}
    missing = [label for field, label in labels.items() if field not in headers]
    if missing:
        unknown = [str(h).strip() for h, f in zip(data[0], headers) if f is None and h is not None and str(h).strip()]
        raise HTTPException(422, "The first row must be the column headings. Not found: " + ", ".join(missing) + "."
                            + (f" These headings were not recognised: {', '.join(unknown)}." if unknown else "")
                            + " Download the template to see the headings.")
    rows = []
    for i, raw in enumerate(data[1:], start=2):
        row = {"line": i}
        for field, cell in zip(headers, raw):
            if field and cell is not None and str(cell).strip() != "":
                row[field] = cell if isinstance(cell, (date,)) else str(cell).strip()
        rows.append(row)
    if len(rows) > MAX_ROWS:
        raise HTTPException(422, f"At most {MAX_ROWS} rows at a time")
    return rows


def _import_key(flat_id, ref, paid_on: date, amount: Decimal, start: date, end: date) -> str:
    return f"{flat_id}|{(ref or '').strip().lower()}|{paid_on.isoformat()}|{amount}|{start.isoformat()}|{end.isoformat()}"


def validate_rows(db: Session, society_id: UUID, rows: List[dict]) -> List[dict]:
    """One result per row: status ready | error, the parsed values when ready, and every problem found (errors stop the
    import; warnings do not). Checks the flat and resident exist, dates, amounts, periods, and duplicates inside the file
    and against what is already imported."""
    flats = FlatLookup(db, society_id)
    today = society_today(db, society_id)
    existing_keys = {k for (k,) in db.query(DeveloperAdvanceRecord.import_key).filter(
        DeveloperAdvanceRecord.society_id == society_id, DeveloperAdvanceRecord.status != REJECTED)}
    existing_refs: Dict[str, set] = defaultdict(set)
    for ref, fid in db.query(DeveloperAdvanceRecord.payment_reference, DeveloperAdvanceRecord.flat_id).filter(
            DeveloperAdvanceRecord.society_id == society_id, DeveloperAdvanceRecord.status != REJECTED,
            DeveloperAdvanceRecord.payment_reference.isnot(None)):
        existing_refs[ref.strip().lower()].add(fid)
    seen_keys: Dict[str, int] = {}
    file_refs: Dict[str, set] = defaultdict(set)
    residents_cache: Dict[UUID, List[Resident]] = {}

    results = []
    for n, row in enumerate(rows, start=1):
        line = row.get("line") or n
        errors, warnings, ok = [], [], {}
        flat = None
        try:
            flat = flats.find(row.get("wing") or "", row.get("flat_number") or "")
            ok.update(flat_id=flat.id, wing_id=flat.wing_id)
        except ValueError as e:
            errors.append(f"Missing flat: {e}")

        resident = None
        if flat is not None:
            if flat.id not in residents_cache:
                residents_cache[flat.id] = list(db.query(Resident).filter(
                    Resident.flat_id == flat.id, Resident.is_active == True).order_by(  # noqa: E712
                        Resident.is_primary.desc(), Resident.created_at))
            people = residents_cache[flat.id]
            name = clean(row.get("resident_name"))
            if name:
                resident = match_resident(people, name)
                if resident is None:
                    on_record = ", ".join(r.full_name for r in people) or "nobody"
                    errors.append(f"Missing resident: no resident named '{name}' in this flat (on record: {on_record}) "
                                  "- write the name as it is on the resident record, or leave the cell empty to use the primary resident")
            elif people:
                resident = people[0]
                warnings.append(f"No resident named in the file; {resident.full_name} (primary) used")
            else:
                errors.append("Missing resident: the flat has no active resident on record")
            if resident is not None:
                ok["resident_id"] = resident.id

        amount = consumed = None
        try:
            amount = parse_amount(row.get("amount"))
            ok["original_amount"] = amount
        except ValueError as e:
            errors.append(f"Invalid amount: {e}" + (" (negative amounts are not allowed)" if str(row.get("amount", "")).strip().startswith("-") else ""))
        try:
            consumed = parse_amount(row.get("already_consumed"), allow_zero=True) if row.get("already_consumed") else ZERO
            if amount is not None and consumed > amount:
                errors.append("Already consumed amount is more than the advance")
            ok["already_consumed"] = consumed
        except ValueError as e:
            errors.append(f"Invalid consumed amount: {e}")

        paid_on = None
        try:
            paid_on = parse_date(row.get("payment_date"))
            if paid_on > today:
                errors.append("Payment date is in the future")
            ok["original_payment_date"] = paid_on
        except ValueError as e:
            errors.append(f"Invalid date: {e}")

        start = end = None
        try:
            start = parse_month(row.get("start_period"))
            end_month = parse_month(row.get("end_period"))
            end = last_of_month(end_month)
            if end < start:
                errors.append("Invalid advance period: it ends before it starts")
            elif (end.year - start.year) * 12 + end.month - start.month + 1 > MAX_PERIOD_MONTHS:
                errors.append(f"Invalid advance period: longer than {MAX_PERIOD_MONTHS} months")
            ok.update(start_period=start, end_period=end)
        except ValueError as e:
            errors.append(f"Invalid advance period: {e}")

        ref = clean(row.get("payment_reference")) or None
        if not ref:
            warnings.append("No payment reference")
        ok.update(payment_reference=ref, supporting_document=clean(row.get("supporting_document")) or None,
                  source_record_id=clean(row.get("source_record_id")) or None, notes=clean(row.get("notes")) or None)

        if flat is not None and amount is not None and paid_on and start and end:
            key = _import_key(flat.id, ref, paid_on, amount, start, end)
            ok["import_key"] = key
            if key in existing_keys:
                errors.append("Duplicate: this advance is already imported")
            elif key in seen_keys:
                errors.append(f"Duplicate of row {seen_keys[key]} in this file")
            else:
                seen_keys[key] = line
        if ref and flat is not None:
            r = ref.lower()
            if flat.id in existing_refs.get(r, set()) or (flat.id in file_refs.get(r, set())):
                errors.append(f"Duplicate payment reference '{ref}' for this flat")
            elif existing_refs.get(r) or file_refs.get(r):
                warnings.append(f"Payment reference '{ref}' is also used for another flat")
            file_refs[r].add(flat.id)

        results.append({
            "line": line, "wing": clean(row.get("wing")), "flat_number": clean(row.get("flat_number")),
            "status": "error" if errors else "ready", "errors": errors, "warnings": warnings,
            "amount": str(amount) if amount is not None else None,
            "flat_label": f"{flat.wing.name}-{flat.flat_number}" if flat is not None else None,
            "resident_name": resident.full_name if resident is not None else None,
            "_ok": ok if not errors else None,
        })
    return results


def public(results: List[dict]) -> List[dict]:
    return [{k: v for k, v in r.items() if k != "_ok"} for r in results]


def summary(results: List[dict]) -> dict:
    ready = [r for r in results if r["status"] == "ready"]
    return {
        "rows": len(results), "ready": len(ready), "errors": len(results) - len(ready),
        "warnings": sum(len(r["warnings"]) for r in results),
        "total_amount": str(sum((Decimal(r["amount"]) for r in ready if r["amount"]), ZERO)),
    }


def errors_csv(results: List[dict]) -> str:
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["Line", "Wing", "Flat Number", "Status", "Errors", "Warnings"])
    for r in results:
        if r["status"] == "error" or r["warnings"]:
            w.writerow([r["line"], r["wing"], r["flat_number"], r["status"], "; ".join(r["errors"]), "; ".join(r["warnings"])])
    return out.getvalue()
