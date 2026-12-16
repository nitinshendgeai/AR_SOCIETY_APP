"""Shared by the PostgreSQL billing tests (the fixtures `pg` and `setup`, and a wait for a blocked session).
Skipped unless AGENT_TEST_PG_URL points at a THROWAWAY PostgreSQL database; the schema is created and dropped by the run."""
import os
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
    to a deadline; it never assumes how long anything takes."""
    deadline = time.monotonic() + timeout
    with pg.connect() as mon:
        while time.monotonic() < deadline:
            n = mon.execute(text("select count(*) from pg_stat_activity where datname = current_database() "
                                 "and pid <> pg_backend_pid() and wait_event_type = 'Lock'")).scalar()
            if n >= waiting:
                return
            time.sleep(0.02)
    raise AssertionError(f"no session was seen waiting on a row lock within {timeout}s")
