# Flutter engineering standards (for approved implementation only)

Read this when implementing a change that has been approved under `approval-workflow.md`. Also follow
`docs/AI_DEVELOPMENT_RULES.md` (inspect before writing, don't duplicate).

## Before editing

- `git status` and `git log --oneline -5`; work on a branch, not `main`, when the user asks for commits.
- Read the screen, its providers, its widgets and its tests in full. Note every place that reads `extra`, a provider
  family argument, or a form code.
- Confirm the screen brief (`role-aware-design.md`) is in the approved phase document.

## Code conventions (match what exists)

- Package imports: `package:ar_society_app/...`.
- Feature layout: `features/<module>/{data,domain?,presentation/{providers,screens,widgets}}`. Screen-private widgets
  stay in the screen file (`_Private`) or the feature's `widgets/`; only genuinely shared, approved widgets go in
  `shared/widgets/`.
- State: Riverpod 2 as already used in the feature (`ConsumerWidget` / `ConsumerStatefulWidget`, `FutureProvider`,
  `StateNotifier`, `Notifier`). Don't introduce a new state pattern or code generation for a redesign.
- **UI-only changes:** keep controllers, validation, provider calls, repositories and API calls exactly as they were
  (the rule in `docs/UI_FORMS.md`). Business logic changes are out of scope unless approved.
- Pages: `AppPage` / `AppFormPage` / `AuthPage`; migrating a raw `Scaffold` is in scope when that screen is being
  redesigned.
- Responsive switch: `isDesktopLayout(context)` from `core/layout/app_shell.dart`.
- Colours: `AppTheme.*` getters and `kToneColors[...]`, read inside `build` (looks switch at runtime). No `Color(0x`
  or `Colors.<hue>` in features. Opacity tweaks of palette colours are fine where existing code does them.
- Text: `context.tr` / `context.trf`; text styles from `Theme.of(context).textTheme`.
- Navigation: `context.go/push` with `AppRoutes.*` constants; don't add routes or change redirects (needs approval).
- Platform specifics: `kIsWeb` only where unavoidable; for web/IO splits use the existing conditional-import pattern
  (`file_saver.dart`, `web_ring.dart`, `help_launcher.dart`).
- Don't touch `core/router/`, `core/navigation/route_access.dart`, `core/config/edition.dart`, `core/api/`, backend or
  `pubspec.yaml` without explicit approval.

## Tests

Location: `mobile/test/`, flat, `<topic>_test.dart`. Prefer extending the existing file for a screen or widget over a
new one. Never delete or weaken an existing assertion without approval.

### Patterns already in use

```dart
// Screen size (phone_bar_layout_test.dart, marathi_screens_test.dart)
t.view.physicalSize = const Size(390, 844);   // phone; desktop: Size(1440, 900)
t.view.devicePixelRatio = 1;
addTearDown(t.view.reset);

// Look (app_look_test.dart)
AppTheme.look = AppLook.deck;
addTearDown(() => AppTheme.look = AppLook.light);

// Language (marathi_screens_test.dart)
MaterialApp(locale: const Locale('mr'), supportedLocales: kSupportedLocales,
            localizationsDelegates: [GlobalMaterialLocalizations.delegate, ...], home: ...)

// Role and grants
ProviderScope(overrides: [
  currentUserProvider.overrideWithValue(user),
  myFormCodesProvider.overrideWith((ref) async => {'visitors', 'notices'}.toList()),
  // repositories/providers overridden with fakes; no network
])
```

### What to cover for a redesigned screen (where appropriate)

- Phone (~390) and desktop (~1440): the right layout renders (cards vs `AppDataTable`), primary action present, no
  overflow exceptions.
- Both looks: renders without exceptions; key text uses palette colours.
- Marathi: renders without overflow; a key label is translated.
- Role access: a role without the form code doesn't see the entry / action; the denied state renders.
- States: loading, empty, error (and denied/offline where applicable) render the designed widgets.

Parameterise over sizes/looks/languages in one test file rather than copying tests. No golden tests exist today;
adding them needs approval (font and platform differences make them brittle in CI).

### Verification commands (run from `mobile/`)

```bash
flutter analyze --no-fatal-infos
flutter test                       # or a single file: flutter test test/<file>_test.dart
flutter build web --release        # what CI also does
```

Report real output. If something fails, say so with the failure, don't paper over it.

## Done means

- Acceptance criteria in the phase document each marked met, with evidence (test name, screenshot, or command output).
- `analyze` clean of new warnings; tests green.
- Phase document, `docs/ui-ux/PROJECT_STATUS.md` and `docs/ui-ux/DESIGN_DECISIONS.md` updated.
- No commit or push unless the user asked.
