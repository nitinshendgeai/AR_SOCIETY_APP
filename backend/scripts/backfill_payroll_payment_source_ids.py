"""
Gives old payroll-payment vouchers a source the Accounts Agent can check (audit item P5-01). DRY RUN unless --apply.

    python scripts/backfill_payroll_payment_source_ids.py <SOCIETY_CODE>                  # report only, writes the CSV
    python scripts/backfill_payroll_payment_source_ids.py <SOCIETY_CODE> --out plan.csv
    python scripts/backfill_payroll_payment_source_ids.py <SOCIETY_CODE> --apply          # rewrites source_id, after you read the plan

Run it from backend/ against the database in DATABASE_URL. It is NOT a migration and nothing runs it automatically.

Before the Phase 5 change a payroll payment voucher carried, as `source_id`, a hash (uuid5) of the payslip ids paid together,
which is not a row the agent can look up. New ones carry the smallest payslip id of the batch. This script finds each old
voucher's batch and, with --apply, replaces ONLY that one column. Amounts, dates, lines, status and the voucher number are
never touched. The CSV lists old and new id for every change so it can be reversed by hand.

A batch is the payslips of one run paid in the same call: same run, paid_on, mode and reference. A voucher is matched only
when the hash of exactly such a group equals its source_id AND the group's net total equals the voucher's amount. Anything
else (no match, two groups with the same hash, a new id already used by another live voucher) is listed as `skipped` with the
reason and left alone: it is never guessed.
"""
import argparse
import csv
import os
import sys
import uuid
from collections import defaultdict
from decimal import Decimal
from typing import Dict, List

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sqlalchemy.orm import Session  # noqa: E402

COLUMNS = ["voucher_number", "voucher_date", "amount", "old_source_id", "new_source_id", "outcome", "reason"]


def legacy_id(payslips) -> uuid.UUID:
    """The id the old code stored: uuid5 of the sorted payslip ids (the same expression as postings.post_payroll_payment)."""
    return uuid.uuid5(uuid.NAMESPACE_OID, "payroll-payment:" + ",".join(sorted(str(p.id) for p in payslips)))


def plan(db: Session, society_id) -> List[Dict[str, str]]:
    from app.modules.accounts.models.accounts import Voucher
    from app.modules.payroll.models.payroll import Payslip

    paid = db.query(Payslip).filter(Payslip.society_id == society_id, Payslip.paid_on.isnot(None)).all()
    groups = defaultdict(list)
    for p in paid:
        groups[(p.run_id, p.paid_on, p.pay_mode, p.pay_reference)].append(p)
    by_hash = defaultdict(list)
    for g in groups.values():
        by_hash[legacy_id(g)].append(g)
    payslip_ids = {p.id for p in paid}

    vouchers = (db.query(Voucher).filter(Voucher.society_id == society_id, Voucher.source_type == "payroll_payment")
                .order_by(Voucher.voucher_date, Voucher.voucher_number).all())
    in_use = {v.source_id for v in vouchers if v.source_id in payslip_ids}
    rows: List[Dict[str, str]] = []
    claimed = set()
    for v in vouchers:
        base = {"voucher_number": str(v.voucher_number), "voucher_date": str(v.voucher_date), "amount": str(v.amount),
                "old_source_id": str(v.source_id), "new_source_id": ""}
        if v.source_id in payslip_ids:
            rows.append({**base, "outcome": "already-done", "reason": "source_id is already a payslip id"})
            continue
        matches = by_hash.get(v.source_id, [])
        if not matches:
            rows.append({**base, "outcome": "skipped", "reason": "no group of paid payslips hashes to this id "
                         "(payslips edited, or paid in a way the current data cannot reproduce)"})
            continue
        if len(matches) > 1:
            rows.append({**base, "outcome": "skipped", "reason": "more than one group hashes to this id"})
            continue
        group = matches[0]
        total = sum((Decimal(str(p.net)) for p in group), Decimal("0"))
        if total != Decimal(str(v.amount)):
            rows.append({**base, "outcome": "skipped", "reason": f"batch net {total} differs from the voucher amount"})
            continue
        new = min((p.id for p in group), key=str)
        if new in in_use or new in claimed:
            rows.append({**base, "new_source_id": str(new), "outcome": "skipped",
                         "reason": "that payslip id is already the source of another payroll payment voucher"})
            continue
        claimed.add(new)
        rows.append({**base, "new_source_id": str(new), "outcome": "will-change", "reason": ""})
    return rows


def apply(db: Session, society_id, rows: List[Dict[str, str]]) -> int:
    """Rewrite source_id for the rows planned `will-change`. Only that column; commits once at the end."""
    from app.modules.accounts.models.accounts import Voucher
    n = 0
    for r in rows:
        if r["outcome"] != "will-change":
            continue
        v = (db.query(Voucher).filter(Voucher.society_id == society_id, Voucher.source_type == "payroll_payment",
                                      Voucher.source_id == uuid.UUID(r["old_source_id"]),
                                      Voucher.voucher_number == r["voucher_number"]).one())
        v.source_id = uuid.UUID(r["new_source_id"])
        n += 1
    db.commit()
    return n


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[1])
    ap.add_argument("society_code")
    ap.add_argument("--out", default="payroll_source_backfill.csv")
    ap.add_argument("--apply", action="store_true", help="rewrite source_id (default: report only)")
    a = ap.parse_args()
    from app.db.session import get_session_factory
    from app.services.society_purge import find_society
    db = get_session_factory()()
    try:
        soc = find_society(db, a.society_code)
        if not soc:
            sys.exit(f"No society with code {a.society_code}")
        rows = plan(db, soc.id)
        with open(a.out, "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=COLUMNS)
            w.writeheader()
            w.writerows(rows)
        counts = defaultdict(int)
        for r in rows:
            counts[r["outcome"]] += 1
        print(f"{len(rows)} payroll payment vouchers: {dict(counts)}. Plan written to {a.out}.")
        if a.apply:
            print(f"Changed {apply(db, soc.id, rows)} vouchers (source_id only).")
        else:
            print("Dry run: nothing changed. Re-run with --apply after reading the plan.")
    finally:
        db.close()


if __name__ == "__main__":
    main()
