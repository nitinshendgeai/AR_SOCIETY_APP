# Security, privacy and quality reference

## Threat boundaries

Treat the backend as the security boundary. Flutter visibility, route guards and client-side validation improve UX but do not grant access. Re-check authorization and object ownership server-side for every protected operation.

For each tenant-scoped operation:
- Derive the acting user's allowed society/societies from the authenticated server-side context.
- Verify the target entity belongs to an allowed society, including through parent relationships where tenant ownership is inherited.
- Apply active/soft-delete constraints consistently.
- Test attempts to read or mutate another society's records.
- Do not accept a client-supplied tenant identifier as proof of access.

## Sensitive data

- Never commit credentials, environment files containing secrets, private keys, Firebase service-account JSON or production dumps.
- Never place secrets in Flutter assets, `--dart-define` values shipped to clients, logs, screenshots or issue/PR descriptions.
- Avoid logging passwords, JWTs, refresh tokens, bank details, identity documents, resident contact information or full request bodies containing personal data.
- Use synthetic demo records for screenshots and QA.
- Redact identifiers and sensitive values from diagnostic output.

## Business and financial integrity

For payments, billing, accounting, payroll, approvals, transfers and reconciliation:
- Inspect the complete lifecycle, not just the screen or endpoint being edited.
- Preserve immutable audit/history requirements and approved/rejected/cancelled/reversed semantics.
- Verify idempotency, uniqueness constraints, concurrent requests and transaction boundaries.
- Use appropriate decimal/numeric precision and explicit rounding rules for money.
- Do not silently alter historical records or recalculate posted balances without an approved migration/reconciliation plan.
- Add tests for duplicate submissions, invalid transitions, partial failure and rollback where applicable.

## Authentication and authorization

- Use existing JWT/session/device-session logic; do not invent parallel authentication.
- Use established permission dependencies and DB-driven permissions where present.
- Check role, permission, society, record ownership and active status independently as required by the endpoint.
- Verify deny paths as well as successful access.
- Do not expose internal exception traces, secrets or database connection details to clients.

## CI, deployment and operational safety

- Read the current workflow files and deployment configuration before changing CI or release behaviour.
- Keep liveness and readiness semantics intact; understand migration-on-start behaviour before touching startup.
- Never apply unreviewed migrations to production.
- Never change Railway variables, services, domains, Firebase credentials or production configuration without explicit instruction.
- A green CI run verifies the checks that ran; it is not proof of a successful production deployment.
- For any release, state the exact commit, build artifact, environment and deployment evidence observed.
