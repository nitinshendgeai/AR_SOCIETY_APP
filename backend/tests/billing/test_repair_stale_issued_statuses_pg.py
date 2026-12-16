"""The status-repair script on a real PostgreSQL: isolation level, read-only dry run, row locks, and a bill changed by
someone else while the repair waits. Skipped unless AGENT_TEST_PG_URL points at a THROWAWAY PostgreSQL database."""
import threading

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.models.audit_log import AuditLog
from app.modules.billing.models.billing import MaintenanceBill
from tests.billing.pg_support import PG, _wait_until_blocked, pg, setup  # noqa: F401  (fixtures)

pytestmark = pytest.mark.skipif(not PG, reason="AGENT_TEST_PG_URL not set")


def test_pg_the_status_repair_script_dry_run_and_apply_on_postgresql(pg, setup):
    """The repair's SQL on PostgreSQL itself (UUID, enum, numeric types, isolation level, row locks), not only on SQLite."""
    from tests.billing.test_repair_stale_issued_statuses import _scenario, _status, fix
    client, session = setup
    s, ids = _scenario(client, session, "pgc4")
    code = str(session.get(MaintenanceBill, ids[0]).society_id)       # this test's society only
    before = fix.snapshot(session.connection())
    session.rollback()                                     # repair() must be the first statement of its transaction
    dry = fix.repair(session.connection(), society_code=code)
    assert (dry["candidates"], dry["to_paid"], dry["to_partially_paid"], dry["skipped"], dry["updated"]) == (2, 1, 1, 0, 0)
    assert session.connection().execute(text("show transaction_read_only")).scalar() == "on"      # a dry run cannot write
    assert session.connection().execute(text("show transaction_isolation")).scalar() == "repeatable read"
    session.rollback()
    assert _status(session, ids) == ["issued", "issued", "issued", "paid", "partially_paid"]
    assert fix.snapshot(session.connection()) == before
    session.rollback()
    done = fix.repair(session.connection(), apply=True, expect_paid=1, expect_part_paid=1, society_code=code)
    session.commit()
    assert (done["updated"], done["applied"], done["skipped"]) == (2, True, 0)
    assert _status(session, ids) == ["paid", "partially_paid", "issued", "paid", "partially_paid"]
    session.rollback()
    again = fix.repair(session.connection(), apply=True, society_code=code)
    assert (again["candidates"], again["updated"]) == (0, 0)
    session.rollback()


def test_pg_a_bill_changed_by_someone_else_while_the_repair_waits_stops_it_and_changes_nothing(pg, setup):
    """The repair locks its candidates. A payment that lands on one of them in the meantime (it holds the row, changes
    it and commits) must stop the repair: it may not repair on figures that are no longer true."""
    from tests.billing.test_repair_stale_issued_statuses import _scenario, _status, fix
    client, session = setup
    s, ids = _scenario(client, session, "pgc5")
    code = str(session.get(MaintenanceBill, ids[0]).society_id)
    session.commit()
    other = Session(pg)
    other.execute(text("select 1 from maintenance_bills where id = :i for update"), {"i": ids[1]})   # a payment has the row
    out = {}

    def run():
        with pg.connect() as conn:
            try:
                out["report"] = fix.repair(conn, apply=True, expect_paid=1, expect_part_paid=1, society_code=code)
                conn.commit()
            except Exception as exc:  # noqa: BLE001
                conn.rollback()
                out["error"] = exc

    t = threading.Thread(target=run)
    t.start()
    _wait_until_blocked(pg)                                # the repair has planned and waits for the locked row
    assert t.is_alive() and not out
    other.execute(text("update maintenance_bills set paid_amount = paid_amount + 100, outstanding = outstanding - 100 "
                       "where id = :i"), {"i": ids[1]})
    other.commit()
    t.join(30)
    other.close()
    assert "report" not in out and isinstance(out["error"], (fix.RepairAbort, DBAPIError)), out
    assert _status(session, ids) == ["issued", "issued", "issued", "paid", "partially_paid"]       # nothing was repaired
    assert session.query(AuditLog).filter(AuditLog.user_email == fix.ACTOR,
                                          AuditLog.entity_id.in_([str(i) for i in ids])).count() == 0


def test_pg_the_repair_locks_its_candidate_rows_while_it_applies(pg, setup):
    """Row locking is part of the safeguard: while the repair holds its transaction, no one else can take a candidate bill."""
    from tests.billing.test_repair_stale_issued_statuses import _scenario, fix
    client, session = setup
    s, ids = _scenario(client, session, "pgc7")
    code = str(session.get(MaintenanceBill, ids[0]).society_id)
    session.commit()
    with pg.connect() as conn:
        report = fix.repair(conn, apply=True, expect_paid=1, expect_part_paid=1, society_code=code)    # not committed yet
        assert report["updated"] == 2
        assert conn.execute(text("show transaction_isolation")).scalar() == "repeatable read"
        with Session(pg) as other:
            for bill_id in ids[:2]:
                with pytest.raises(DBAPIError):                # NOWAIT: the row is locked by the repair's transaction
                    other.execute(text("select 1 from maintenance_bills where id = :i for update nowait"), {"i": bill_id})
                other.rollback()
            other.execute(text("select 1 from maintenance_bills where id = :i for update nowait"), {"i": ids[2]})   # not a candidate
            other.rollback()
        conn.rollback()                                        # leave the data as it was
    assert session.query(MaintenanceBill).filter(MaintenanceBill.id.in_(ids[:2])).count() == 2
    session.rollback()


def test_pg_the_command_line_is_a_dry_run_unless_asked_and_stops_on_wrong_counts(pg, setup, monkeypatch, capsys):
    """`main()` as an operator runs it, against the throwaway database: no --apply writes nothing; --apply with counts that
    are not the dry run's stops with exit code 3 and writes nothing."""
    from tests.billing.test_repair_stale_issued_statuses import _scenario, _status, fix
    client, session = setup
    s, ids = _scenario(client, session, "pgc9")
    code = str(session.get(MaintenanceBill, ids[0]).society_id)
    session.commit()
    monkeypatch.setenv("DATABASE_URL", PG)
    stale = ["issued", "issued", "issued", "paid", "partially_paid"]

    assert fix.main(["--society-code", code]) == 0                          # no flags: a dry run
    assert "DRY RUN" in capsys.readouterr().out and _status(session, ids) == stale
    assert fix.main(["--society-code", code, "--apply"]) == 3               # --apply without the dry run's counts
    assert fix.main(["--society-code", code, "--apply", "--expect-paid", "5", "--expect-part-paid", "1"]) == 3
    assert "STOPPED" in capsys.readouterr().err and _status(session, ids) == stale
    assert session.query(AuditLog).filter(AuditLog.user_email == fix.ACTOR,
                                          AuditLog.entity_id.in_([str(i) for i in ids])).count() == 0
