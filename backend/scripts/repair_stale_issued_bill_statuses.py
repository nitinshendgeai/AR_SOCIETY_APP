"""
One-off repair of bills whose STATUS says "issued" although they are paid or part paid. DRY RUN unless --apply.

    python scripts/repair_stale_issued_bill_statuses.py                       # dry run: aggregate report only, writes nothing
    python scripts/repair_stale_issued_bill_statuses.py --society-code CODE   # one society
    python scripts/repair_stale_issued_bill_statuses.py --out plan.csv        # also list every bill (for the operator only)
    python scripts/repair_stale_issued_bill_statuses.py --apply --expect-paid 340 --expect-part-paid 2

Run it from backend/ against the database in DATABASE_URL. It is NOT a migration and nothing runs it automatically.
Run it ONLY after the Issue All fix (bills are locked and re-read before they are issued) is deployed: before that, a
repeated Issue All can write "issued" over the corrected statuses again.

What went wrong: overlapping "Issue All" requests each held a list of generated bills; a later one wrote "issued" over a
bill an earlier one had issued and the member's advance had settled. The money, the allocations and the books were right;
only `bill_status` was wrong. This script puts the status back, derived from the canonical records and nothing else:

    a bill is a CANDIDATE when it is active, its status is `issued`, and it has been paid something.
    paid in full  (paid_amount = total + interest)  ->  `paid`
    part paid     (0 < paid_amount < total + interest)  ->  `partially_paid`

A candidate is REPAIRED only when every one of these holds, else it is SKIPPED with the reason and left alone:
  * paid_amount equals its live receipts + live allocations + developer-advance adjustments (nothing unexplained);
  * outstanding equals total + interest - paid_amount, and the bill is not overpaid;
  * none of its receipts is reversed or inactive, none of its allocations or adjustments was released or reversed;
  * it has exactly one live accounting voucher, whose Members' Dues line is exactly total + interest (a voucher's
    own total can differ by its round-off line);
  * every live receipt, and every payment allocated to it, has exactly one live voucher of its own.
(There is no "disputed" bill status in this application; cancelled and inactive bills are never looked at.)

It changes `maintenance_bills.bill_status` and adds one audit-log row per bill (before and after). It never touches a
bill's amounts, paid_at, receipts, allocations, advances, vouchers or ledger entries. (`paid_at` is set by the application
only when a bill is paid IN FULL and is never read; part-paid bills correctly have none, so none is invented here.)
Everything runs in ONE transaction at REPEATABLE READ (PostgreSQL), with the candidate bill rows locked and the plan made
again from the locked rows before anything is updated:
after the update it re-reads the data and rolls everything back unless the amounts, vouchers and counts are exactly what
they were and the only change is the status of the repaired bills. --apply needs the counts you read in the dry run
(--expect-paid, --expect-part-paid) and refuses to run if the data now says something else. Running it again finds nothing.
"""
import argparse
import csv
import os
import sys
import uuid
from collections import Counter
from decimal import Decimal
from typing import Dict, List, Optional

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sqlalchemy import create_engine, text  # noqa: E402
from sqlalchemy.engine import Connection  # noqa: E402
from sqlalchemy.exc import DBAPIError  # noqa: E402

ZERO = Decimal("0")
ACTOR = "bill-status-repair-script"

# one row per active, not-cancelled bill whose stored status is `issued` and that has been paid something
CANDIDATES = """
with r as (select bill_id,
                  sum(case when is_active and not is_reversed then amount else 0 end) live,
                  sum(case when is_reversed or not is_active then amount else 0 end) bad
           from payment_receipts group by bill_id),
     a as (select bill_id,
                  sum(case when released_at is null then amount else 0 end) live,
                  sum(case when released_at is not null then amount else 0 end) bad
           from payment_allocations group by bill_id),
     d as (select bill_id,
                  sum(case when reversed_at is null then amount else 0 end) live,
                  sum(case when reversed_at is not null then amount else 0 end) bad
           from developer_advance_adjustments group by bill_id),
     lv as (select source_type, source_id, count(*) n, sum(amount) amount from vouchers
            where not is_cancelled and reversed_at is null group by source_type, source_id),
     bv as (select v.source_id bill_id, count(distinct v.id) n, sum(e.debit - e.credit) amount
            from vouchers v join voucher_entries e on e.voucher_id = v.id
            join accounts ac on ac.id = e.account_id and ac.system_key = 'members_dues'
            where v.source_type = 'maintenance_bill' and not v.is_cancelled and v.reversed_at is null group by v.source_id)
select b.id, b.society_id, b.invoice_number,
       b.total_amount + b.penalty_amount demand, b.paid_amount, b.outstanding,
       coalesce(r.live, 0) receipts, coalesce(a.live, 0) allocations, coalesce(d.live, 0) adjustments,
       coalesce(r.bad, 0) + coalesce(a.bad, 0) + coalesce(d.bad, 0) reversed_or_released,
       coalesce(bv.n, 0) bill_vouchers, bv.amount bill_voucher_amount,
       (select count(*) from payment_receipts p where p.bill_id = b.id and p.is_active and not p.is_reversed
          and coalesce((select n from lv where lv.source_type = 'payment_receipt' and lv.source_id = p.id), 0) <> 1)
         receipts_without_one_voucher,
       (select count(distinct x.payment_id) from payment_allocations x where x.bill_id = b.id and x.released_at is null
          and coalesce((select n from lv where lv.source_type = 'online_payment' and lv.source_id = x.payment_id), 0) <> 1)
         payments_without_one_voucher
from maintenance_bills b
left join r on r.bill_id = b.id left join a on a.bill_id = b.id left join d on d.bill_id = b.id
left join bv on bv.bill_id = b.id
where b.is_active and cast(b.bill_status as text) = 'issued' and b.paid_amount > 0
{society}
order by b.invoice_number
{lock}
"""

# what must come out of the repair exactly as it went in
INVARIANTS = {
    "bills": "select count(*), coalesce(sum(total_amount),0), coalesce(sum(penalty_amount),0), coalesce(sum(paid_amount),0), "
             "coalesce(sum(outstanding),0), count(paid_at) from maintenance_bills",
    "receipts": "select count(*), coalesce(sum(amount),0) from payment_receipts",
    "submissions": "select count(*), coalesce(sum(amount),0) from online_payment_submissions",
    "allocations": "select count(*), coalesce(sum(amount),0), count(released_at) from payment_allocations",
    "adjustments": "select count(*), coalesce(sum(amount),0) from developer_advance_adjustments",
    "vouchers": "select count(*), coalesce(sum(amount),0), sum(case when is_cancelled then 1 else 0 end) from vouchers",
    "ledger_entries": "select count(*), coalesce(sum(debit),0), coalesce(sum(credit),0) from voucher_entries",
    "dues_tracker": "select count(*), coalesce(sum(total_billed),0), coalesce(sum(total_paid),0), coalesce(sum(outstanding),0) from due_trackers",
}
STATUS_COUNTS = "select cast(bill_status as text), count(*) from maintenance_bills group by 1"


class RepairAbort(Exception):
    """The data is not what the dry run showed, or the repair would change more than a status: nothing is written."""


def _society_filter(conn: Connection, code: Optional[str]) -> tuple:
    """`code` is a society code, or (for a society that has none) its id."""
    if not code:
        return "", {}
    if len(code) in (32, 36):                                   # a society code is at most 20 characters
        return "and cast(b.society_id as text) in (:sid, :sid_plain)", {"sid": code, "sid_plain": code.replace("-", "")}
    row = conn.execute(text("select id from societies where society_code = :c"), {"c": code}).first()
    if row is None:
        raise RepairAbort(f"No society has the code {code!r}")
    return "and b.society_id = :sid", {"sid": row[0]}


def candidates(conn: Connection, society_code: Optional[str] = None, lock: bool = False) -> List[Dict]:
    """The candidate bills. With `lock`, their bill rows are locked (FOR UPDATE) for the rest of the transaction, so a
    payment or issue cannot change them between this read and the update. PostgreSQL only."""
    clause, params = _society_filter(conn, society_code)
    sql = CANDIDATES.format(society=clause, lock="for update of b" if lock and conn.dialect.name == "postgresql" else "")
    return [dict(r._mapping) for r in conn.execute(text(sql), params)]


def verdict(row: Dict) -> tuple:
    """(new status or None, why it is skipped)"""
    demand, paid = Decimal(row["demand"]), Decimal(row["paid_amount"])
    if paid != Decimal(row["receipts"]) + Decimal(row["allocations"]) + Decimal(row["adjustments"]):
        return None, "paid amount is not explained by its receipts, allocations and adjustments"
    if Decimal(row["outstanding"]) != demand - paid:
        return None, "outstanding does not equal billed less paid"
    if paid > demand:
        return None, "paid more than billed"
    if Decimal(row["reversed_or_released"]) != ZERO:
        return None, "it has a reversed, inactive or released payment"
    if row["bill_vouchers"] != 1 or row["bill_voucher_amount"] is None or Decimal(row["bill_voucher_amount"]) != demand:
        return None, "it does not have exactly one live voucher whose Members' Dues line equals its amount"
    if row["receipts_without_one_voucher"] or row["payments_without_one_voucher"]:
        return None, "a payment applied to it does not have exactly one live voucher"
    return ("paid" if paid == demand else "partially_paid"), None


def snapshot(conn: Connection) -> Dict:
    snap = {name: tuple(conn.execute(text(sql)).first()) for name, sql in INVARIANTS.items()}
    snap["status"] = dict(conn.execute(text(STATUS_COUNTS)).all())
    return snap


def repair(conn: Connection, *, apply: bool = False, expect_paid: Optional[int] = None,
           expect_part_paid: Optional[int] = None, society_code: Optional[str] = None, now=None) -> Dict:
    """Plan the repair and, with apply, make it inside the caller's transaction (the caller commits or rolls back).
    Returns aggregate figures only. Raises RepairAbort when anything is not as it should be."""
    if conn.dialect.name == "postgresql":
        # Must be the first statement of the transaction. One snapshot for everything below: what is planned is what is
        # updated, and a bill someone changes after the snapshot makes the update fail (and everything roll back)
        # instead of being repaired on stale figures. A dry run is also read-only, so it cannot write whatever the code does.
        conn.execute(text("set transaction isolation level repeatable read" + ("" if apply else ", read only")))
    rows = candidates(conn, society_code)
    plan, skipped = [], Counter()
    for row in rows:
        new, why = verdict(row)
        if new is None:
            skipped[why] += 1
        else:
            plan.append((row, new))
    to_paid = [r for r, new in plan if new == "paid"]
    to_part = [r for r, new in plan if new == "partially_paid"]
    report = {
        "candidates": len(rows), "to_paid": len(to_paid), "to_partially_paid": len(to_part),
        "skipped": sum(skipped.values()), "skipped_reasons": dict(skipped),
        "billed_paid_in_full": str(sum((Decimal(r["demand"]) for r in to_paid), ZERO)),
        "billed_part_paid": str(sum((Decimal(r["demand"]) for r in to_part), ZERO)),
        "paid_part_paid": str(sum((Decimal(r["paid_amount"]) for r in to_part), ZERO)),
        "outstanding_part_paid": str(sum((Decimal(r["outstanding"]) for r in to_part), ZERO)),
        "updated": 0, "applied": False, "_plan": plan,
    }
    if not apply:
        return report
    if not plan:
        return report                                                    # nothing to do: a second run changes nothing
    if expect_paid is None or expect_part_paid is None:
        raise RepairAbort("--apply needs --expect-paid and --expect-part-paid: the counts the dry run showed")
    if (len(to_paid), len(to_part)) != (expect_paid, expect_part_paid):
        raise RepairAbort(f"The data now shows {len(to_paid)} to paid and {len(to_part)} to partially_paid, not the "
                          f"{expect_paid} and {expect_part_paid} expected. Nothing was changed; run the dry run again.")
    if skipped:
        raise RepairAbort(f"{sum(skipped.values())} candidate bills cannot be repaired automatically "
                          f"({dict(skipped)}). Nothing was changed; look at them first.")

    # Lock the candidates and plan again from the locked rows: the plan must be the same, bill for bill, or nothing is done.
    locked = candidates(conn, society_code, lock=True)
    replanned = [(r["id"], verdict(r)[0]) for r in locked]
    if replanned != [(r["id"], new) for r, new in plan]:
        raise RepairAbort("A candidate bill changed after the plan was made. Nothing was changed; run the dry run again.")
    before = snapshot(conn)
    from datetime import datetime
    from app.models.audit_log import AuditAction, AuditLog
    stamp = now or datetime.utcnow()
    for row, new in plan:
        done = conn.execute(
            text("update maintenance_bills set bill_status = :new where id = :id and cast(bill_status as text) = 'issued'"),
            {"new": new, "id": row["id"]}).rowcount
        if done != 1:
            raise RepairAbort("A bill was changed by someone else while the repair ran. Nothing was changed.")
        conn.execute(AuditLog.__table__.insert().values(
            user_email=ACTOR, action=AuditAction.UPDATE, module="billing", entity_id=str(uuid.UUID(str(row["id"]))),
            entity_type="MaintenanceBill", old_values={"status": "issued"}, new_values={"status": new},
            notes="One-off status repair: the bill was settled, but an overlapping Issue All had written 'issued' over "
                  "its status. Amounts, payments and ledger entries were not touched.",
            created_at=stamp, updated_at=stamp))
    after = snapshot(conn)

    for name in INVARIANTS:
        if before[name] != after[name]:
            raise RepairAbort(f"{name} changed during the repair ({before[name]} -> {after[name]}). Nothing was changed.")
    expected = Counter(before["status"])
    expected["issued"] -= len(plan)
    expected["paid"] += len(to_paid)
    expected["partially_paid"] += len(to_part)
    if {k: v for k, v in Counter(after["status"]).items() if v} != {k: v for k, v in expected.items() if v}:
        raise RepairAbort("The bill counts by status are not what the repair should leave. Nothing was changed.")
    if candidates(conn, society_code):
        raise RepairAbort("Some candidates remain after the repair. Nothing was changed.")
    report.update(updated=len(plan), applied=True)
    return report


def print_report(report: Dict, applied: bool) -> None:
    print(("APPLIED" if applied else "DRY RUN - nothing was written") + " (aggregate figures only)")
    print(f"  issued bills with a payment recorded : {report['candidates']}")
    print(f"  to 'paid' (settled in full)          : {report['to_paid']}   billed and paid {report['billed_paid_in_full']}")
    print(f"  to 'partially_paid'                  : {report['to_partially_paid']}   billed {report['billed_part_paid']}, "
          f"paid {report['paid_part_paid']}, still owed {report['outstanding_part_paid']}")
    print(f"  skipped (left as they are)           : {report['skipped']}")
    for why, n in report["skipped_reasons"].items():
        print(f"      {n} x {why}")
    print(f"  updated                              : {report['updated']}")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--apply", action="store_true", help="make the change (default: dry run, writes nothing)")
    parser.add_argument("--expect-paid", type=int, help="bills the dry run said would become 'paid'")
    parser.add_argument("--expect-part-paid", type=int, help="bills the dry run said would become 'partially_paid'")
    parser.add_argument("--society-code", help="only this society (its code, or its id)")
    parser.add_argument("--out", help="also write one row per bill (invoice number, before, after) to this CSV")
    args = parser.parse_args(argv)
    url = os.environ.get("DATABASE_URL")
    if not url:
        print("DATABASE_URL is not set", file=sys.stderr)
        return 2
    engine = create_engine(url)
    with engine.connect() as conn:
        try:
            report = repair(conn, apply=args.apply, expect_paid=args.expect_paid, expect_part_paid=args.expect_part_paid,
                            society_code=args.society_code)
        except RepairAbort as exc:
            conn.rollback()
            print(f"STOPPED: {exc}", file=sys.stderr)
            return 3
        except DBAPIError as exc:       # for example a serialization failure: a bill was changed by someone else
            conn.rollback()
            print(f"STOPPED: the database refused the repair ({type(exc.orig).__name__}); nothing was changed. "
                  f"Run the dry run again.", file=sys.stderr)
            return 3
        if report["applied"]:
            conn.commit()
        else:
            conn.rollback()
        if args.out:
            with open(args.out, "w", newline="") as fh:
                w = csv.writer(fh)
                w.writerow(["invoice_number", "status_before", "status_after", "billed", "paid", "outstanding"])
                for row, new in report["_plan"]:
                    w.writerow([row["invoice_number"], "issued", new, row["demand"], row["paid_amount"], row["outstanding"]])
        print_report(report, report["applied"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
