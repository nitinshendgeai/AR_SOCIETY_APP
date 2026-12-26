# Engineering change workflow

## 1. Triage

Classify the request:

- Bug fix: reproduce or trace the failure; identify root cause before editing.
- Feature: locate analogous existing behaviour and define acceptance criteria.
- Refactor: state the behaviour that must remain unchanged and add characterization tests where needed.
- Performance: measure or identify the bottleneck before optimizing.
- Incident/production issue: prioritize containment and evidence; do not make risky live changes without explicit authorization.

Identify whether work spans Flutter, backend, database, integrations, deployment or more than one layer.

## 2. Inspect

- Read `CLAUDE.md`, `docs/AI_DEVELOPMENT_RULES.md` and the relevant skill reference.
- Check branch, working tree, recent commits and CI workflows.
- Read the feature/module documentation and trace the complete request/data path.
- Search for existing functions, endpoints, models, providers, tests and migration history.
- Record current behaviour and compatibility constraints before changing code.

Do not overwrite unrelated or uncommitted work. Do not assume a file, function or test still exists because an earlier conversation mentioned it.

## 3. Plan and approval

For small, clearly specified fixes, state the intended minimal change and proceed within the request. Ask a direct clarification when a missing fact blocks safe implementation.

Obtain explicit approval before unrequested changes to:
- Database schema, migrations or data-retention rules.
- Authentication, authorization, RBAC, society isolation or field-edition access.
- Public API contracts or cross-client payload formats.
- Financial calculations, posting, approvals, reversals or other integrity-critical workflows.
- Dependencies, infrastructure, deployment configuration or new services.
- Destructive operations, production data or production deployments.

For broad or multi-module work, provide scope, files/layers, acceptance criteria, risks and test plan before implementation. UI/UX phases additionally follow the designer skill's approval gates.

## 4. Implement

- Make the smallest coherent change that solves the requirement.
- Reuse established abstractions and conventions.
- Keep changes localized; avoid opportunistic formatting or unrelated refactors.
- Add regression tests for the reported defect and tests for important boundary conditions.
- Update module/API/schema/operations documentation when it becomes inaccurate.
- Keep migrations, generated code and lockfiles intentional and reviewable.

## 5. Verify

Run checks appropriate to the changed layer and inspect their actual output. At minimum:
- Backend: relevant tests, security tests for access-sensitive changes, import/syntax checks, migration graph checks; disposable PostgreSQL checks when required.
- Flutter: relevant tests, analyzer and applicable web/Android build.
- Cross-layer: contract tests or integration checks for both request and response compatibility.
- Always inspect `git diff --check`, the complete diff and `git status`.

Do not claim all tests pass when only a targeted test ran. State skipped checks and why.

## 6. Review and report

Review the final diff for:
- Unintended files, secrets, debug code and generated noise.
- Authorization and tenant-scope bypasses.
- Data loss, duplicate writes, race conditions and transaction gaps.
- API compatibility, nullability and error handling.
- Missing tests or stale documentation.

Report: summary, files changed, important design decisions, exact checks/results, remaining risks and follow-ups. Separate verified facts from assumptions.

## 7. Git and delivery

- Keep work on a dedicated branch; never push directly to `main`.
- Do not commit, push, create/merge a PR or deploy unless the user explicitly asks.
- When asked to create a PR, include scope, test evidence, migration notes and risks. Never merge without explicit instruction.
- Never report a deployment based only on a successful build or merged PR.
