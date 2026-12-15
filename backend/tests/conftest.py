"""
Pytest configuration — shared fixtures for all tests.

Uses SQLite with JSON column type substitution for JSONB fields.
No external database required for unit/integration tests.
"""
import os
import sys
import pytest
from typing import Generator

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# Under pytest-xdist every worker is its own process and needs its own throw-away database file (gw0, gw1, …): one
# shared SQLite file would have the workers create, seed and drop each other's tables.
_WORKER = os.environ.get("PYTEST_XDIST_WORKER")
_DB_FILE = f"./test_ar_society_{_WORKER}.db" if _WORKER else "./test_ar_society.db"
if _WORKER:
    os.environ["DATABASE_URL"] = f"sqlite:///{_DB_FILE}"      # the app's own engine too, not only the tests'
else:
    os.environ.setdefault("DATABASE_URL", f"sqlite:///{_DB_FILE}")
os.environ.setdefault("SECRET_KEY",   "test-secret-key-for-pytest-only")
os.environ.setdefault("APP_ENV",      "test")
os.environ.setdefault("SCHEDULER_ENABLED", "false")

# Patch JSONB → JSON for SQLite compatibility BEFORE any model imports
from sqlalchemy.dialects.postgresql import JSONB as PG_JSONB
from sqlalchemy import JSON as SA_JSON
import sqlalchemy.dialects.postgresql as pg_dialect

# Override JSONB to use plain JSON in test environment
class _JSONBCompat(SA_JSON):
    """Drop-in JSONB replacement that works with SQLite."""
    pass

pg_dialect.JSONB = _JSONBCompat
pg_dialect.base.JSONB = _JSONBCompat

import sqlalchemy.dialects.postgresql.base as pg_base
pg_base.JSONB = _JSONBCompat


from sqlalchemy import create_engine, event
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.dialects.postgresql import UUID as PG_UUID


@compiles(PG_UUID, "sqlite")
def _uuid_as_text_on_sqlite(type_, compiler, **kw):
    """SQLite gives a column declared "UUID" numeric affinity, so a random id made only of digits (or digits and a
    single "e") was stored as a number and read back as a float/int: an occasional, unreproducible 500. CHAR(32) has
    text affinity and holds the same 32-hex-digit string SQLAlchemy already writes. Test database only."""
    return "CHAR(32)"

from sqlalchemy.orm import sessionmaker, Session
from fastapi.testclient import TestClient

# Now safe to import app (models use JSONB which is now patched)
from app.db.base import Base
from app.db.session import get_db
from app.main import app

TEST_DB_URL = f"sqlite:///{_DB_FILE}"

engine = create_engine(TEST_DB_URL, connect_args={"check_same_thread": False})

@event.listens_for(engine, "connect")
def set_sqlite_pragma(dbapi_connection, connection_record):
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.close()

TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


# Test modules keep `TODAY = date.today()` as a constant, evaluated when pytest imports them. A run that starts before UTC
# midnight and is still going after it would then compare against yesterday. Before each test, move every such constant
# (a date, or an ISO date string) by however many days the clock has advanced since collection, and do the same for the
# modules that imported it with `from … import TODAY`. A no-op on every run that does not cross midnight.
from datetime import date as _date, timedelta as _timedelta

_COLLECTED_ON = _date.today()
_TODAY_AT_COLLECTION: dict = {}      # (module name, "TODAY") -> the value it had when first seen


def _shift_today_constants(days: int) -> None:
    for name, mod in list(sys.modules.items()):
        if not name.startswith("tests.") or mod is None:
            continue
        cur = getattr(mod, "TODAY", None)
        key = (name, "TODAY")
        if key not in _TODAY_AT_COLLECTION:
            if isinstance(cur, _date):
                _TODAY_AT_COLLECTION[key] = cur
            elif isinstance(cur, str) and len(cur) == 10 and cur[4] == "-":
                try:
                    _TODAY_AT_COLLECTION[key] = _date.fromisoformat(cur)
                except ValueError:
                    continue
            else:
                continue
        base = _TODAY_AT_COLLECTION[key]
        moved = base + _timedelta(days=days)
        mod.TODAY = moved.isoformat() if isinstance(cur, str) else moved


def pytest_collection_finish(session):
    """Every test module is imported by now: remember the TODAY each one was collected with."""
    _shift_today_constants(0)


@pytest.fixture(autouse=True)
def _keep_today_constants_current():
    _shift_today_constants((_date.today() - _COLLECTED_ON).days)
    yield


@pytest.fixture(scope="session", autouse=True)
def create_tables():
    import app.models  # noqa — register all models
    Base.metadata.create_all(bind=engine)

    # The dynamic-RBAC permission tiers (see app.core.rbac_seed) are normally
    # seeded by an Alembic migration in real deployments — this test DB is
    # built straight from the models instead, so seed them here. Without
    # this, every require_admin/require_any_member/etc. guard would 403
    # everyone: the Role.after_insert auto-grant listener looks these rows
    # up by code and silently no-ops if the permissions table is empty.
    from app.core.rbac_seed import seed_permission_definitions, seed_form_definitions
    with engine.connect() as conn:
        seed_permission_definitions(conn)
        seed_form_definitions(conn)
        conn.commit()

    yield
    Base.metadata.drop_all(bind=engine)
    try: os.remove(_DB_FILE)
    except FileNotFoundError: pass


@pytest.fixture(scope="function")
def db() -> Generator[Session, None, None]:
    connection  = engine.connect()
    transaction = connection.begin()
    session     = TestingSessionLocal(bind=connection)
    yield session
    session.close()
    transaction.rollback()
    connection.close()


@pytest.fixture(scope="function")
def client(db: Session) -> TestClient:
    def override_get_db():
        try:
            yield db
        finally:
            pass
    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app, raise_server_exceptions=False) as c:
        yield c
    app.dependency_overrides.clear()


# ── Seed helpers ──────────────────────────────────────────────────────────────

def make_user(db: Session, email: str, password: str = "Test@1234",
              full_name: str = "Test User", role: str = "Resident"):
    from app.models.user import User, UserRole, UserStatus
    from app.models.role import Role
    from app.core.security import hash_password, create_access_token

    r = db.query(Role).filter(Role.name == role).first()
    if not r:
        r = Role(name=role); db.add(r); db.flush()

    user = User(
        email=email, phone=None, full_name=full_name,
        hashed_password=hash_password(password),
        status=UserStatus.ACTIVE,
    )
    db.add(user); db.flush()
    db.add(UserRole(user_id=user.id, role_id=r.id))
    db.commit(); db.refresh(user)

    token = create_access_token(str(user.id), {"roles": [role]})
    return {"user": user, "token": token, "headers": {"Authorization": f"Bearer {token}"}}


def place_in(db: Session, login: dict, society) -> dict:
    """Make `login` a member of `society`. Every real resident and tenant belongs to a society; a Resident or Tenant
    with none is refused everywhere except their own sign-in (see app.core.society_gate.no_society_block_reason)."""
    login["user"].society_id = society.id
    db.commit()
    return login


def make_society(db: Session, name: str = "Test Society"):
    from app.models.society import Society
    s = Society(name=name, city="Mumbai", state="Maharashtra")
    db.add(s); db.commit(); db.refresh(s)
    return s


def make_wing(db: Session, society_id, name: str = "Wing A"):
    from app.models.wing import Wing
    w = Wing(society_id=society_id, name=name, code="A")
    db.add(w); db.commit(); db.refresh(w)
    return w


def make_flat(db: Session, wing_id, flat_number: str = "101"):
    from app.models.flat import Flat
    f = Flat(wing_id=wing_id, flat_number=flat_number)
    db.add(f); db.commit(); db.refresh(f)
    return f


def link_staff_login(db, staff_id, login):
    """Make `login` the account of the staff record, as it is in real use."""
    from uuid import UUID
    from app.modules.staff.models.staff import Staff
    staff = db.query(Staff).filter(Staff.id == UUID(str(staff_id))).one()
    staff.user_id = login["user"].id
    db.commit()

