# Backend engineering reference

## Stack and authoritative locations

The backend is under `backend/`. Current source and lock/requirements files are authoritative for versions and exact structure. The repository uses FastAPI, SQLAlchemy, Pydantic v2, PostgreSQL and Alembic.

Inspect these before changing backend behaviour:

- App and router registration: `backend/app/main.py`, `backend/app/api/__init__.py`.
- Configuration and security: `backend/app/core/`.
- DB base/session: `backend/app/db/base.py`, `backend/app/db/session.py`.
- Shared services: `backend/app/services/`.
- Feature modules: `backend/app/modules/<module>/`.
- Models registration: `backend/app/models/__init__.py`.
- Migrations: `backend/alembic/`.
- Tests and commands: `backend/tests/`, `backend/Makefile`.
- Domain references: `docs/MODULES/`, `docs/ARCHITECTURE.md`, `DATABASE_MAP.md`, `docs/USERS_AND_ROLES.md`, `docs/RBAC_MATRIX.md`.

Do not assume every module has identical subfolders. Inspect a neighbouring module with similar responsibilities and follow its current pattern. The common separation is HTTP routes → services/business rules → repositories/persistence, but verify actual module conventions.

## API and domain rules

- Route handlers should parse/validate HTTP input, apply dependencies and call domain/service logic; avoid embedding workflows in routes.
- Use existing Pydantic request/response schemas and response conventions. Preserve backwards compatibility unless an API change is approved.
- Put business validations and state transitions in services. For finite-state workflows, inspect existing transition dictionaries/constants and reject invalid transitions consistently.
- Use repository methods for persistence where that module follows the repository pattern. Do not introduce a second persistence abstraction.
- Reuse shared audit, notification, authentication and permission services rather than bypassing them.
- Make write operations safe against duplicate requests where the domain requires idempotency. Inspect uniqueness constraints and transaction boundaries.
- Use database constraints as well as application validation for invariants that must survive concurrent requests.
- For monetary values, inspect existing numeric types, precision, rounding and serialization. Avoid binary floating-point for money.
- For dates/times, follow the existing UTC and serialization conventions. Do not silently reinterpret local dates as UTC timestamps.
- Avoid N+1 queries and unbounded list endpoints; inspect pagination, eager loading and indexes before optimizing.

## Database and migrations

- Read `DATABASE_MAP.md` and the actual SQLAlchemy models before designing schema changes; the map may be regenerated and can be newer than narrative architecture docs.
- Follow `docs/AI_DEVELOPMENT_RULES.md` migration policy. The existing project rules require manually reviewed migration contents; do not run Alembic autogenerate as a shortcut or apply migrations to production.
- Verify migration parent revision, upgrade and downgrade behaviour, indexes, unique constraints, foreign keys, nullability, defaults and data backfills.
- Preserve tenant ownership and soft-delete semantics. A child row may inherit society ownership through a parent; inspect joins and relationship paths before writing filters.
- Before a migration is considered complete, verify the migration graph has the expected single head using the repository's current CI/check command. Use a disposable PostgreSQL database for database-backed migration tests.
- Never run a destructive migration, bulk update or data cleanup on a shared/production database without explicit approval and a verified backup/rollback plan.

## Security and access control

- Use the established authentication dependencies and permission system. Inspect `backend/app/core/dependencies.py` and current RBAC seed/data model rather than relying on old examples.
- Enforce authorization on every protected backend endpoint, including object-level ownership and society scope.
- Do not trust `society_id`, `user_id`, role names, ownership IDs or permissions supplied by the client.
- Test both allowed and denied roles, cross-society access, inactive records/users and edge cases relevant to the endpoint.
- Keep secrets in environment/secret storage. Never commit service-account files, tokens, passwords or production connection strings.

## Tests and commands

Read `backend/Makefile` and CI workflows before choosing commands; they define the current supported checks. Typical targets include:

- `make test`
- `make test-security`
- `make lint`
- `make check-migrations`

Use the repository's documented disposable PostgreSQL workflow for database-backed migration checks. Do not assume SQLite covers PostgreSQL-specific constraints or behaviour. Report exactly which checks ran and their result.
