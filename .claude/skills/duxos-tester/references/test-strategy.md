# DuxOS test strategy

## Test design

Start from user-visible acceptance criteria and domain invariants. Build a compact risk matrix before running tests:

| Dimension | Questions |
|---|---|
| Actor | Which roles, permissions and authentication states apply? |
| Tenant | Which society owns the record? Can another society reach it? |
| Lifecycle | Which valid, invalid, repeated and concurrent transitions exist? |
| Data | Which required, optional, boundary, malformed and duplicate inputs matter? |
| Failure | What happens on timeout, provider failure, rollback or partial completion? |
| Client | Which platforms, editions, screen states and navigation paths are affected? |
| Regression | Which adjacent modules, reports, exports and integrations consume this data? |

Use equivalence classes and boundary-value analysis. Prioritize tests by likelihood and impact, especially tenant isolation, authorization, financial correctness and irreversible operations.

## Backend and API

- Follow existing pytest fixtures and test database conventions.
- Exercise route → service → repository integration where the change crosses layers.
- Assert status code, response schema, persisted state, side effects and audit records—not only that no exception occurred.
- Cover validation errors, missing records, unauthorized records, forbidden roles, duplicate requests and transaction rollback.
- Verify pagination, filtering, sorting and exports do not leak cross-tenant data.
- Keep tests isolated and deterministic; avoid dependence on execution order or real external services unless a live integration test is explicitly intended.

## Database and migrations

- Inspect migration revision and down-revision against the current chain.
- Use a disposable test database for migration checks.
- Verify upgrade from the supported prior schema and downgrade only when the project supports and expects it.
- Validate constraints, indexes, defaults, nullability, foreign keys, data backfills and tenant ownership.
- Never test migrations on production or shared databases. Never run destructive reset/drop commands unless the target is positively confirmed disposable and the user authorized it.

## Flutter

- Use the project's established Flutter test conventions, fakes and mocks.
- Test widget rendering and interactions, provider/state transitions, validation and navigation.
- Assert loading, empty, success and failure states.
- Check role-based visibility as a UX behaviour while separately testing server authorization.
- Verify accessibility semantics and touch targets when the change affects them.
- Avoid brittle tests tied to implementation details or arbitrary delays.

## End-to-end and visual verification

- Use an existing supported E2E/browser/device harness if present; inspect its setup first.
- Use synthetic accounts and records with explicitly defined role/society combinations.
- Record platform, viewport/device, build variant, backend environment and evidence.
- Visual QA requires actual rendered output. Source inspection or widget unit tests alone do not prove visual correctness.
- Never claim Android, iOS, desktop or web coverage unless that platform was actually exercised.

## Test data

- Prefer factories/fixtures already maintained by the repository.
- Use clearly synthetic identities and values.
- Make society ownership explicit in fixture names and assertions.
- Clean up only records created by the test and only within the disposable test environment.
- Do not copy production personal data into local fixtures, logs or screenshots.
