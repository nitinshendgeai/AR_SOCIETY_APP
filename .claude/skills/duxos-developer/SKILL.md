---
name: duxos-developer
description: Engineering skill for the DuxOS Society ERP repository. Use for backend, Flutter/mobile/web, API, database, integrations, debugging, tests, security, performance, refactoring, code review and release engineering. Read the permanent development rules and current module documentation before making changes.
---

# DuxOS Developer

Use this skill for implementation and engineering work across the existing DuxOS Society repository. It complements, and does not replace, `duxos-society-design`.

## Scope and ownership

- Backend: `backend/` — Python, FastAPI, SQLAlchemy, Pydantic, Alembic and PostgreSQL.
- Client: `mobile/` — one Flutter codebase for phone, Android field APK and desktop web.
- Integrations and operations: authentication, notifications, Firebase, scheduled jobs, Railway deployment and CI.
- Domain: multi-society ERP workflows, accounting, billing, residents, staff, gate/security, permissions and Accounts Agent.

**Do not create another repository or duplicate the existing permanent rules.** The source of truth for general AI development constraints is `docs/AI_DEVELOPMENT_RULES.md`. Read it first. Read the relevant module documentation and inspect current source before proposing or implementing work. This skill provides the engineering workflow and points to the right references.

## Mandatory first steps

1. Read `CLAUDE.md` and `docs/AI_DEVELOPMENT_RULES.md`.
2. Inspect recent commits and current branch/status; never assume a previous local state.
3. Identify the affected client, backend module, API routes, services, repositories, models, schemas, migrations, permissions, jobs and tests.
4. Read the relevant `docs/MODULES/*.md`, `docs/ARCHITECTURE.md`, `DATABASE_MAP.md`, `docs/USERS_AND_ROLES.md`, `docs/RBAC_MATRIX.md` and integration docs as applicable.
5. Search for existing implementations and tests before adding anything. Prefer extending a working pattern over introducing a parallel one.
6. Establish the requested outcome, affected files, invariants and test plan. For ambiguous or high-impact work, present a concise plan and wait for clarification/approval before editing.

The repository evolves. Architecture documents can lag behind code. Verify paths, APIs, schemas, dependency versions, CI commands and behaviour in the current branch. Never repeat an old count or architecture statement as current without checking.

## Engineering invariants

- Preserve existing business behaviour, API contracts, role access, field-edition eligibility and tenant boundaries unless the user explicitly approves a change.
- Enforce authorization on the backend. Client-side route guards and hidden menu items are not security controls.
- Apply society isolation to every tenant-scoped read and write. Determine ownership through the actual model relationships; some child records may inherit tenant scope through a parent rather than carrying their own `society_id`. Never assume a query is safe because it filters by a user-provided ID.
- Respect soft-delete conventions and existing active-record filters. Do not hard-delete business records unless the established domain workflow explicitly requires it.
- Keep HTTP handling, business logic and persistence concerns in their existing layers. Do not move business rules into route handlers or Flutter widgets.
- Preserve audit trails for material business actions and notifications where the module's rules require them.
- Treat accounting, billing, payroll, approvals, transfers and other financial/stateful workflows as integrity-critical: inspect transaction boundaries, rounding/Decimal usage, idempotency, reversal/cancellation behaviour and audit history before changing them.
- Do not log secrets, credentials, access tokens, private resident data or full sensitive payloads.
- No new package, framework, service, table, endpoint family or architectural pattern without explaining the need and obtaining approval when it changes project architecture or dependency surface.
- Never use production data or production credentials for local testing. Do not run destructive commands against shared or production databases.

## Choose the engineering reference

- Backend/API/database work: read `references/backend-engineering.md`.
- Flutter/client work: read `references/flutter-engineering.md`.
- Every change, debugging task, review or release: read `references/change-workflow.md`.
- Security, privacy, tenancy, CI and deployment-sensitive work: read `references/security-and-quality.md`.

## Collaboration and approval boundaries

- Implement only the requested scope. Record unrelated discoveries as follow-ups.
- Ask before changing database schemas/migrations, public API contracts, authentication, authorization/RBAC, tenant isolation, financial calculations, data retention, dependencies, deployment configuration or production behaviour when that change was not explicitly requested.
- A UI/UX task must also use `duxos-society-design` and its phase approval process. This developer skill does not approve design work.
- Do not commit, push, open/merge a PR, deploy, or modify production data unless the user explicitly asks for that action.
- Never push directly to `main`. Use a clearly named working branch when repository changes are requested.
- Report what changed, what was tested, exact results, remaining risks and any commands not run. Never claim a test, build, migration or deployment succeeded unless its result was observed.

## Definition of done

A change is complete only when:
1. The requested behaviour is implemented without unrelated scope expansion.
2. Existing architecture, API compatibility, tenant isolation and RBAC are preserved or the approved changes are documented.
3. Relevant automated tests pass; new edge cases and regressions have coverage.
4. Required static checks/builds/migration checks pass, or skipped checks are explicitly listed with reasons.
5. Documentation is updated where behaviour, API, schema, configuration or operational procedures changed.
6. The final report distinguishes verified facts from assumptions and outstanding work.
