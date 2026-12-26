# Flutter engineering reference

## One app, multiple profiles

The client is one Flutter codebase under `mobile/`. It serves phone layouts, the Android field APK (`APP_EDITION=field`) and desktop web. Do not treat these as separate applications or fork the same feature for each profile without an approved architectural reason.

Re-verify current source before relying on this map:

- Entry point and app initialization: `mobile/lib/main.dart`.
- Routing and route access: `mobile/lib/core/router/`, `mobile/lib/core/navigation/`.
- Shell and responsive layout: `mobile/lib/core/layout/`.
- API client, auth and token storage: `mobile/lib/core/api/`, `mobile/lib/core/auth/`.
- Feature modules: `mobile/lib/features/<module>/`.
- Shared components: `mobile/lib/shared/widgets/`.
- State: Riverpod providers/notifiers, generally under each feature's `presentation/providers/`.
- Localization: `mobile/lib/core/l10n/`.
- Tests: `mobile/test/`.
- Dependencies and SDK constraints: `mobile/pubspec.yaml`.

Current dependency versions and file patterns must be read from the checked-out branch, not copied from this guide or an old architecture document.

## Implementation conventions

- Follow the feature's existing data/domain/presentation or other established folder pattern. Do not impose a new architecture on an existing module without approval.
- Reuse existing Riverpod providers, repositories, data sources, entities, models and shared widgets. Search before adding duplicates.
- Keep API payloads aligned with backend Pydantic schemas. Inspect both sides when changing a contract.
- Use the shared Dio API client and its interceptors; do not create ad-hoc clients that bypass authentication, retry, error parsing or environment configuration unless the task requires an isolated client.
- Keep business logic out of widgets. Use providers/notifiers and domain/service abstractions already used by the feature.
- Handle loading, empty, error, success, permission-denied and offline states where applicable.
- Preserve session expiry, token refresh, device sign-out and account/society switching behaviour.
- Respect `APP_EDITION` and server-provided permissions/form codes. Hiding a button or route is not authorization; the backend remains authoritative.
- Avoid hardcoded user-facing strings; use the repository's localization helpers and maintain English, Hindi and Marathi coverage where applicable.
- UI changes must also follow `duxos-society-design`, including its responsive, accessibility, theme and approval rules.

## Testing and builds

Inspect existing test patterns first and extend them rather than creating duplicate suites. Cover provider/notifier logic, API parsing, navigation/role access and widget states as relevant.

Typical Flutter checks, from `mobile/`:

- `flutter analyze --no-fatal-infos`
- `flutter test`
- `flutter build web --release`

For Android output, inspect the current workflow/build scripts and edition configuration before selecting the APK command. Do not claim web or Android readiness based only on unit tests. Check `git status` after Flutter commands because tooling can rewrite generated or tracked configuration files; revert only changes known to be incidental and never discard user changes.

## Responsive and role-aware correctness

For a feature that changes UI, validate the applicable phone and desktop profiles, both Light and Command deck looks, translations and role access. Use widget tests for measurable constraints; use a safe demo/staging environment for running-app visual checks when available. Never point screenshot or test sessions at production data.
