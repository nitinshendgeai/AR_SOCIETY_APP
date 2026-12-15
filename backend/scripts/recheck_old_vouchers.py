"""
Asks the Accounts Agent to look again at vouchers it checked before the Phase 2-5 fixes (audit item P2-03). DRY RUN unless --apply.

    python scripts/recheck_old_vouchers.py <SOCIETY_CODE> --from 2026-04-01 --to 2026-12-31            # counts only
    python scripts/recheck_old_vouchers.py <SOCIETY_CODE> --from 2026-04-01 --to 2026-12-31 --apply    # queue the re-checks
    python scripts/recheck_old_vouchers.py <SOCIETY_CODE> --from ... --to ... --limit 200 --apply

Run it from backend/ against the database in DATABASE_URL. It is NOT a migration and nothing runs it automatically.

What it does: for each live (approved, not cancelled, not reversed) voucher dated in the window it adds ONE `voucher.created`
event to the agent's queue, tagged with a re-check token. The worker then analyses the voucher with today's rules, exactly as
it does for a new voucher. What it never does: change, cancel, reverse or approve a voucher, change a finding's status, or
run a proposal. The agent only adds findings (a finding already open for the same problem is not duplicated) and the usual
alerts; every proposed correction still needs a person, and a second person to approve it.

Safe to repeat: the same token on the same voucher never queues twice. Use --token to run a new round deliberately. --limit
(default 500) caps one run so the queue is not flooded; run again with the same token to continue where it stopped.
"""
import argparse
import os
import sys
from datetime import date, datetime
from typing import Dict

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sqlalchemy.orm import Session  # noqa: E402

DEFAULT_TOKEN = "recheck-p2-03"


def queue_rechecks(db: Session, society_id, date_from: date, date_to: date, token: str = DEFAULT_TOKEN, limit: int = 500,
                   apply: bool = False) -> Dict[str, int]:
    """Count (and with apply=True queue) re-check events. Returns {"in_window", "already_queued", "to_queue", "queued"}."""
    from app.modules.accounts.models.accounts import Voucher
    from app.modules.accounts.services.accounts_service import live_posting
    from app.modules.accounts_agent.models.agent import AgentEvent
    from app.modules.accounts_agent.services.outbox import event_key

    vouchers = (db.query(Voucher).filter(Voucher.society_id == society_id, live_posting(), Voucher.voucher_date >= date_from,
                                         Voucher.voucher_date <= date_to).order_by(Voucher.voucher_date, Voucher.voucher_number)
                .all())
    keys = {v.id: event_key(v.id, "voucher.created", token) for v in vouchers}
    existing = {k for (k,) in db.query(AgentEvent.idempotency_key).filter(AgentEvent.society_id == society_id,
                                                                          AgentEvent.idempotency_key.in_(list(keys.values())))} \
        if keys else set()
    todo = [v for v in vouchers if keys[v.id] not in existing]
    batch = todo[:max(limit, 0)]
    out = {"in_window": len(vouchers), "already_queued": len(vouchers) - len(todo), "to_queue": len(batch), "queued": 0}
    if apply:
        now = datetime.utcnow()
        for v in batch:
            db.add(AgentEvent(society_id=society_id, voucher_id=v.id, event_type="voucher.created",
                              idempotency_key=keys[v.id], status="pending", attempts=0, next_attempt_at=now))
        db.commit()
        out["queued"] = len(batch)
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[1])
    ap.add_argument("society_code")
    ap.add_argument("--from", dest="date_from", type=date.fromisoformat, required=True)
    ap.add_argument("--to", dest="date_to", type=date.fromisoformat, required=True)
    ap.add_argument("--token", default=DEFAULT_TOKEN)
    ap.add_argument("--limit", type=int, default=500)
    ap.add_argument("--apply", action="store_true", help="queue the events (default: count only)")
    a = ap.parse_args(argv)
    from app.db.session import get_session_factory
    from app.services.society_purge import find_society
    db = get_session_factory()()
    try:
        soc = find_society(db, a.society_code)
        if not soc:
            print(f"No society with code {a.society_code!r}.", file=sys.stderr)
            return 1
        r = queue_rechecks(db, soc.id, a.date_from, a.date_to, a.token, a.limit, a.apply)
    finally:
        db.close()
    print(f"{r['in_window']} live vouchers in the window; {r['already_queued']} already queued under '{a.token}'; "
          f"{r['to_queue']} to queue this run.")
    print(f"Queued {r['queued']} re-checks." if a.apply else "Dry run: nothing queued. Re-run with --apply to queue them.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
