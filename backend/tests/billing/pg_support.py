"""Shared by the PostgreSQL billing tests (the fixtures `pg` and `setup`, and a wait for a blocked session).
Skipped unless AGENT_TEST_PG_URL points at a THROWAWAY PostgreSQL database; the schema is created and dropped by the run."""
import os
import sys
import threading
import time

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.main import app

PG = os.environ.get("AGENT_TEST_PG_URL")
pytestmark = pytest.mark.skipif(not PG, reason="AGENT_TEST_PG_URL not set")


@pytest.fixture(scope="module")
def pg():
    import app.models  # noqa: F401
    from app.core.rbac_seed import seed_form_definitions, seed_permission_definitions
    from app.db.base import Base
    engine_ = create_engine(PG)
    Base.metadata.drop_all(engine_)
    Base.metadata.create_all(engine_)
    with engine_.begin() as conn:
        seed_permission_definitions(conn)
        seed_form_definitions(conn)
    yield engine_
    Base.metadata.drop_all(engine_)
    engine_.dispose()


@pytest.fixture
def setup(pg):
    """A session for the arrangement, and a client whose requests use it."""
    session = Session(pg)

    def override():
        yield session

    app.dependency_overrides[get_db] = override
    client = TestClient(app, raise_server_exceptions=False)
    yield client, session
    app.dependency_overrides.pop(get_db, None)
    session.close()


def _wait_until_blocked(pg, waiting=1, timeout=30.0):
    """Wait until `waiting` other sessions are blocked on a row lock, as PostgreSQL itself reports it. Polls a condition up
    to a deadline; it never assumes how long anything takes. If the deadline passes, the failure carries a read-only
    snapshot of what was going on (see `_blocked_wait_diagnostics`); the condition, interval and timeout are unchanged."""
    caller = sys._getframe(1)                  # the test: its `out` dict (what each thread returned) is reported on timeout
    deadline = time.monotonic() + timeout
    # AUTOCOMMIT: each poll is its own statement. In one open transaction PostgreSQL keeps showing the pg_stat_activity
    # snapshot of the first poll, so a session that began waiting afterwards would never be seen.
    with pg.connect().execution_options(isolation_level="AUTOCOMMIT") as mon:
        while time.monotonic() < deadline:
            n = mon.execute(text("select count(*) from pg_stat_activity where datname = current_database() "
                                 "and pid <> pg_backend_pid() and wait_event_type = 'Lock'")).scalar()
            if n >= waiting:
                return
            time.sleep(0.02)
    raise AssertionError(f"no session was seen waiting on a row lock within {timeout}s\n"
                         + _blocked_wait_diagnostics(pg, caller))


def _blocked_wait_diagnostics(pg, caller) -> str:
    """What the test, its threads and PostgreSQL looked like when `_wait_until_blocked` gave up. Read-only (SELECTs on
    pg_stat_activity and pg_locks only), on its own connection, and it can never raise: a problem here is reported as text
    so the original failure is the one that surfaces. No connection string or credential is printed, and statement text
    is cut short."""
    lines = ["--- diagnostics (read-only, taken when the wait gave up) ---"]
    try:
        out = caller.f_locals.get("out")
        lines.append("test `out` (what each thread returned so far): " + (repr(out)[:4000] if out is not None else "not found"))
    except Exception as exc:  # noqa: BLE001
        lines.append(f"test `out` unavailable: {type(exc).__name__}")
    try:
        others = [t for t in threading.enumerate() if t is not threading.main_thread()]
        lines.append("alive threads other than the main thread: " + ("; ".join(
            f"{t.name} (daemon={t.daemon}, ident={t.ident})" for t in others) if others else "none"))
    except Exception as exc:  # noqa: BLE001
        lines.append(f"threads unavailable: {type(exc).__name__}")
    try:
        with pg.connect() as conn:
            conn.execute(text("set transaction read only"))
            conn.execute(text("set local statement_timeout = '3s'"))
            lines.append("pg_stat_activity (this database, other sessions): "
                         "pid | application_name | state | wait_event_type | wait_event | blocked_by | query")
            for r in conn.execute(text(
                    "select pid, application_name, state, wait_event_type, wait_event, pg_blocking_pids(pid), "
                    "left(regexp_replace(query, '\\s+', ' ', 'g'), 200) from pg_stat_activity "
                    "where datname = current_database() and pid <> pg_backend_pid() order by pid limit 50")):
                lines.append("  " + " | ".join(str(c) for c in r))
            lines.append("pg_locks (this database; relation, mode, granted): pid | locktype | mode | granted | relation | transactionid")
            for r in conn.execute(text(
                    "select l.pid, l.locktype, l.mode, l.granted, l.relation::regclass, l.transactionid from pg_locks l "
                    "join pg_stat_activity a on a.pid = l.pid where a.datname = current_database() "
                    "and l.pid <> pg_backend_pid() and l.locktype <> 'virtualxid' order by l.pid, l.locktype limit 100")):
                lines.append("  " + " | ".join(str(c) for c in r))
    except Exception as exc:  # noqa: BLE001
        lines.append(f"PostgreSQL diagnostics unavailable: {type(exc).__name__}")
    return "\n".join(lines)
