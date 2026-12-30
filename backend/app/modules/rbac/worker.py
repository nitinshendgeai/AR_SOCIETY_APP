"""RBAC restoration worker — a separate process (R11 remediation, Revision 18, Increment 4).

    python -m app.modules.rbac.worker            # run forever
    python -m app.modules.rbac.worker --once     # drain what is due, then exit (cron / tests)

Sweeps for RestorationObligation rows whose emergency override activation has cleared, and purges the grant through
rbac_purge_emergency_grant (see app/modules/rbac/restoration.py for the full reasoning). Nothing created by
Increment 1-3 writes an obligation yet — that is Increment 6's emergency-override activation API — so until then
this process finds nothing to do on every pass, which is the correct, safe behaviour for infrastructure built ahead
of the feature that uses it, same as the SECURITY DEFINER procedures before anything called them.

Needs a real PostgreSQL connection: the purge procedure is raw SQL in a migration, not something SQLite can run.
Intended to run with APP_DATABASE_URL set to the rbac_worker_runtime role from Increment 2, not the application's
ordinary superuser connection — see docs/RAILWAY_SETUP.md.
"""
import argparse
import logging
import signal
import time

logger = logging.getLogger("rbac.worker")

POLL_SECONDS = 30
MAX_DRAIN_PASSES = 1000


def drain(db, limit: int = 200, max_passes: int = MAX_DRAIN_PASSES) -> dict:
    """Sweep until a pass purges/converges/blocks nothing new, or max_passes is hit (a hard stop for --once)."""
    from app.modules.rbac.restoration import sweep_once
    total = {"purged": 0, "converged": 0, "blocked": 0, "errors": 0, "passes": 0}
    for _ in range(max_passes):
        counts = sweep_once(db, limit)
        total["passes"] += 1
        for k in ("purged", "converged", "blocked", "errors"):
            total[k] += counts[k]
        if not any(counts[k] for k in ("purged", "converged", "errors")):
            break  # nothing resolved this pass — only "blocked" obligations remain, and they won't change until
            # some other activation clears, so looping again now would just repeat the same result
    return total


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="RBAC restoration-obligation worker")
    ap.add_argument("--once", action="store_true", help="sweep everything due now, then exit")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    import app.models  # noqa: F401 — register every model
    from app.db.session import get_session_factory
    from app.modules.rbac.restoration import sweep_once

    stop = {"flag": False}
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: stop.update(flag=True))

    if args.once:
        db = get_session_factory()()
        try:
            logger.info("[rbac-worker] drained: %s", drain(db))
        finally:
            db.close()
        return 0

    logger.info("[rbac-worker] started")
    while not stop["flag"]:
        db = get_session_factory()()
        try:
            counts = sweep_once(db)
            if any(counts.values()):
                logger.info("[rbac-worker] pass: %s", counts)
        except Exception:  # noqa: BLE001 — the loop itself must survive a database blip
            logger.exception("[rbac-worker] pass failed")
        finally:
            db.close()
        time.sleep(POLL_SECONDS)
    logger.info("[rbac-worker] stopped")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
