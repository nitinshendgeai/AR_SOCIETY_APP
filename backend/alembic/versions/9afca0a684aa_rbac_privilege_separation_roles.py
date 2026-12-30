"""R11 remediation (Revision 18, Increment 2): privilege-separation database roles.

Today the entire application — ordinary request handling, the accounts_agent
worker, and migrations — connects to Postgres as whatever single user
DATABASE_URL names (on Railway, this is the managed Postgres plugin's own
superuser). A superuser bypasses every GRANT/REVOKE check that exists on
paper, so no privilege-separation design has any real effect until something
stops using that identity for ordinary traffic.

This migration creates four roles with no special bit (not SUPERUSER, not
CREATEROLE, not CREATEDB, not BYPASSRLS) and grants two of them (app_runtime,
worker_runtime) ordinary DML across every current and future table in the
public schema — no DDL rights, so they cannot create, alter or drop tables:

  - rbac_app_runtime        — for FastAPI's ordinary request-handling pool.
  - rbac_worker_runtime     — for background workers (accounts_agent_worker
                               today; the future rbac_worker later).
  - rbac_platform_admin_action — reserved, dormant. No grants yet; the
                               emergency-override feature (a later increment)
                               will give it its own narrow, elevated grants.
  - rbac_migration_deployer — reserved, dormant. Given CREATE on the schema
                               so it COULD run migrations in a later
                               increment, but Alembic does not use it yet.

None of these roles has a password set by this migration (CREATE ROLE ...
with no PASSWORD clause leaves the role unable to log in). Setting a real
password is a deploy-time operation on the actual database, done once outside
of version control; see docs/RAILWAY_SETUP.md.

This migration is additive and reversible. It changes no table, no row, and
no application behaviour: app/db/session.py only switches off the existing
DATABASE_URL identity when the new, optional APP_DATABASE_URL setting is
explicitly configured, which this migration does not do. Until that is set
per Railway service, the application keeps connecting exactly as before.

D18 (independent ledger physical location and backup-lifecycle decoupling)
is unresolved by this migration and remains open, tracked separately.

Revision ID: 9afca0a684aa
Revises: 6fb9b7b8d7c2
Create Date: 2026-12-30
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.exc import DatabaseError

revision = "9afca0a684aa"
down_revision = "6fb9b7b8d7c2"
branch_labels = None
depends_on = None

_ROLES = [
    "rbac_app_runtime",
    "rbac_worker_runtime",
    "rbac_platform_admin_action",
    "rbac_migration_deployer",
]


def _role_exists(bind, name: str) -> bool:
    return bind.execute(
        sa.text("SELECT 1 FROM pg_roles WHERE rolname = :name"), {"name": name}
    ).first() is not None


def _try_drop_role(bind, role: str) -> None:
    """Best-effort DROP ROLE. Postgres roles are cluster-wide, not per-database: a test harness (or any setup) that
    runs this migration against several databases sharing one Postgres server can leave the role with live grants in
    a sibling database even after every grant this migration made *in the current database* has been revoked above.
    DROP ROLE then fails with a dependency error that has nothing to do with this database's own state, so it is
    swallowed here via a savepoint rather than failing the migration."""
    savepoint = bind.begin_nested()
    try:
        bind.execute(sa.text(f"DROP ROLE {role}"))
        savepoint.commit()
    except DatabaseError:
        savepoint.rollback()


def upgrade() -> None:
    bind = op.get_bind()

    for role in _ROLES:
        if not _role_exists(bind, role):
            # LOGIN, no password: unusable until a password is set outside
            # version control. No SUPERUSER/CREATEROLE/CREATEDB/BYPASSRLS.
            op.execute(sa.text(f"CREATE ROLE {role} WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS"))

    # app_runtime / worker_runtime: ordinary DML on every current table, no DDL.
    for role in ("rbac_app_runtime", "rbac_worker_runtime"):
        op.execute(sa.text(f"GRANT CONNECT ON DATABASE {bind.engine.url.database} TO {role}"))
        op.execute(sa.text(f"GRANT USAGE ON SCHEMA public TO {role}"))
        op.execute(sa.text(f"GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO {role}"))
        op.execute(sa.text(f"GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO {role}"))
        # Tables created by future migrations (still run as the existing
        # DATABASE_URL identity) get the same grant automatically.
        op.execute(sa.text(
            f"ALTER DEFAULT PRIVILEGES IN SCHEMA public "
            f"GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO {role}"
        ))
        op.execute(sa.text(
            f"ALTER DEFAULT PRIVILEGES IN SCHEMA public "
            f"GRANT USAGE, SELECT ON SEQUENCES TO {role}"
        ))

    # migration_deployer: reserved for a later increment; dormant for now
    # beyond the ability to connect and eventually take over DDL.
    op.execute(sa.text(f"GRANT CONNECT ON DATABASE {bind.engine.url.database} TO rbac_migration_deployer"))
    op.execute(sa.text("GRANT USAGE, CREATE ON SCHEMA public TO rbac_migration_deployer"))

    # platform_admin_action: reserved for the emergency-override increment.
    op.execute(sa.text(f"GRANT CONNECT ON DATABASE {bind.engine.url.database} TO rbac_platform_admin_action"))


def downgrade() -> None:
    bind = op.get_bind()

    op.execute(sa.text("REVOKE ALL PRIVILEGES ON SCHEMA public FROM rbac_migration_deployer"))
    op.execute(sa.text(f"REVOKE CONNECT ON DATABASE {bind.engine.url.database} FROM rbac_migration_deployer"))
    op.execute(sa.text(f"REVOKE CONNECT ON DATABASE {bind.engine.url.database} FROM rbac_platform_admin_action"))

    for role in ("rbac_app_runtime", "rbac_worker_runtime"):
        op.execute(sa.text(
            f"ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE SELECT, INSERT, UPDATE, DELETE ON TABLES FROM {role}"
        ))
        op.execute(sa.text(
            f"ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE USAGE, SELECT ON SEQUENCES FROM {role}"
        ))
        op.execute(sa.text(f"REVOKE ALL PRIVILEGES ON ALL SEQUENCES IN SCHEMA public FROM {role}"))
        op.execute(sa.text(f"REVOKE ALL PRIVILEGES ON ALL TABLES IN SCHEMA public FROM {role}"))
        op.execute(sa.text(f"REVOKE USAGE ON SCHEMA public FROM {role}"))
        op.execute(sa.text(f"REVOKE CONNECT ON DATABASE {bind.engine.url.database} FROM {role}"))

    for role in _ROLES:
        if _role_exists(bind, role):
            _try_drop_role(bind, role)
