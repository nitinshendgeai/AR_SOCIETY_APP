# Test execution and reporting

## Discover the real commands

Before running checks:
1. Inspect workflow YAML, Makefile, pyproject/pytest config, requirements files, Flutter package configuration and existing test scripts.
2. Confirm dependencies and environment variables required by the target test.
3. Prefer the narrowest relevant test first, then broaden to regression suites and CI-equivalent checks.
4. Record exact commands and their exit status.

Common project checks documented in the repository include Flutter `flutter analyze --no-fatal-infos` and `flutter test`, but verify the current working directory, scripts and CI workflow before execution. Backend test commands must be discovered from current project configuration; do not assume a particular invocation.

## Failure handling

For each failure:
- Preserve the original failing output.
- Determine whether it is a product defect, test defect, environment/setup issue, dependency issue or flaky behaviour.
- Re-run only when a rerun helps distinguish flakiness from a deterministic failure; report both outcomes.
- Do not repeatedly rerun until a failure disappears.
- Do not modify assertions, skip tests or change application code merely to silence a failure.
- If blocked by missing secrets, services, devices or fixtures, mark the check blocked and explain what evidence is still needed.

## Defect report template

### [Severity] Short, specific title
- **Environment:** commit, platform, build variant and test environment.
- **Preconditions:** role, society and synthetic record state.
- **Steps:** numbered, deterministic reproduction.
- **Expected:** behaviour from approved requirement/domain rule.
- **Actual:** observed behaviour and evidence.
- **Impact:** users, roles, societies, data and workflows affected.
- **Frequency:** always, intermittent or not yet established.

Do not include credentials, tokens, private resident data or production identifiers in reports.

## Release-readiness summary

Use a compact table:

| Area | Result | Evidence / gap |
|---|---|---|
| Acceptance criteria | Pass / Fail / Partial | Test references |
| Backend/API | Pass / Fail / Skipped / Blocked | Commands and counts |
| Flutter/client | Pass / Fail / Skipped / Blocked | Commands and platforms |
| Security/RBAC/tenant | Pass / Fail / Not tested | Scenarios |
| Financial/workflow | Pass / Fail / Not applicable | Scenarios |
| Build/CI/migrations | Pass / Fail / Skipped / Blocked | Run/commit references |
| Known defects | Count by severity | Defect references |

Conclude with one of:
- **Ready for tested scope:** relevant checks passed; list untested scope.
- **Ready with known risks:** no release-blocking failures in tested scope; list accepted risks explicitly.
- **Not ready:** critical/high defect, relevant failing gate or material unverified risk remains.

This is a QA recommendation, not authorization to deploy. Deployment requires explicit user instruction and the project's release process.
