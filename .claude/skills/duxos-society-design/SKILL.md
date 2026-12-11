---
name: duxos-society-design
description: Unified UI/UX design skill for the DuxOS Society Flutter app (one codebase in mobile/ serving phone, Android field APK and desktop web). Use for any UI/UX audit, brand identity, design-system change, responsive layout, phone or desktop navigation, dashboard, role-specific experience, module or screen redesign, accessibility, localization (English/Hindi/Marathi), theme (Light / Command deck) or visual QA work. Works in approval-gated phases and never moves to the next phase on its own.
---

# DuxOS Society design

One skill for the whole responsive DuxOS Society app. Phone, Android field APK and desktop web are **one Flutter
codebase** (`mobile/`, entry `mobile/lib/main.dart`) that changes layout by width, not separate apps. Design for both
layout profiles in the same change.

**The source code is authoritative.** The numbers below are the verified baseline from the audit (2026-12-11), not a
substitute for reading current code before any proposal or implementation.

## Architecture baseline (re-verify before acting)

| Area | Where | Fact |
|---|---|---|
| Entry | `mobile/lib/main.dart` | `MaterialApp.router`; swaps in `AppTheme.desktopTheme` when `isDesktopLayout(context)` |
| Routing | `mobile/lib/core/router/app_router.dart` | GoRouter, ~121 routes, one `ShellRoute` → `AppShell`; `userRoleHome()` picks the landing page |
| Shell | `mobile/lib/core/layout/app_shell.dart` | `kDesktopBreakpoint = 1024`, `kContentMaxWidth = 1600`; desktop = sidebar + top bar + breadcrumbs + user menu; phone = `_PhoneFrame` |
| Phone nav | `core/layout/phone_bottom_bar.dart`, `core/navigation/app_menu.dart`, `menu_hub_screen.dart` | Home + up to 3 role tabs; managers get Operations / Finance / People hubs |
| Access | `core/navigation/app_menu.dart`, `route_access.dart`, `core/config/edition.dart` | Menu and guard driven by server form codes (`myFormCodesProvider`); field APK = `APP_EDITION=field` |
| Theme | `core/theme/app_theme.dart`, `design_tokens.dart`, `app_look.dart` | `AppPalette.light` and `AppPalette.deck` ("Command deck"); `AppSpacing`, `AppTone`/`kToneColors` |
| Components | `mobile/lib/shared/widgets/`, `core/motion/`, `core/layout/app_sheet.dart` | `AppPage`, `AppFormPage`, `AppDataTable`, `KpiGrid`, … |
| Localization | `core/l10n/` | `context.tr('English')` / `context.trf(...)`; `kTranslations` for `hi`, `mr` |
| State | Riverpod 2 | providers per feature under `features/*/presentation/providers` |
| Tests | `mobile/test/` (~159 files) | CI: `flutter analyze`, `flutter test`, `flutter build web` |

Existing docs to read when relevant: `docs/UI_FORMS.md`, `docs/UI_MOTION.md`, `docs/mobile/MOBILE_DESIGN_SYSTEM.md`,
`docs/mobile/MOBILE_UX_GAP_ANALYSIS.md`, `docs/audit/PHASE_3_DASHBOARD_UX_AUDIT.md`,
`docs/audit/SOCIETY_MENU_ARCHITECTURE_AUDIT.md`, `docs/USERS_AND_ROLES.md`, `docs/RBAC_MATRIX.md`,
`docs/AI_DEVELOPMENT_RULES.md`. Note `docs/FLUTTER_ARCHITECTURE.md` is partly out of date.

## What this skill covers

1. Application UI/UX audit
2. DuxOS brand identity
3. Design-system improvements
4. Responsive layout redesign
5. Phone navigation and dashboards
6. Desktop navigation and dashboards
7. Role-specific experiences
8. Individual module redesign
9. Accessibility and localization
10. Visual quality assurance

## Non-negotiable rules

- **Phases and approval.** Work only inside the current approved phase. Every phase: inspect → document → propose →
  acceptance criteria → **wait for explicit approval** → implement approved scope only → test → document results.
  Never start the next phase automatically. See `references/approval-workflow.md`.
- **Existing system first.** Prefer existing shared components and tokens. A new reusable component needs a written
  justification (what gap, why no existing widget fits) and approval. No arbitrary colours: use `AppTheme.*`
  palette getters and `AppTone`. No raw `Scaffold` where `AppPage` / `AppFormPage` / `AuthPage` fits.
- **Breakpoints.** The app breakpoint is `kDesktopBreakpoint` (1024). No new breakpoints without architectural
  approval; prefer `isDesktopLayout(context)`.
- **Both looks, three languages.** Every screen works in Light and Command deck, and in English, Hindi and Marathi.
  No hardcoded user-facing text: wrap in `context.tr` / `context.trf`.
- **Contrast.** Keep the 4.5:1 text standard locked by `mobile/test/design_tokens_test.dart`. Bright
  success/warning/error are for icons and fills, never small text.
- **Access is not a design decision.** Never bypass backend authorization, the route guard (`route_access.dart`),
  the form-code menu, or the field-edition limits. Redesigns don't change who can open a screen.
- **Brand.** DuxOS has its own identity. Competitors may be studied for function and usability only; never copy
  their branding, layouts, colours, icons or illustrations. Do not replace Light or Command deck wholesale: audit and
  recommend.
- **Scope safety.** Don't change APIs, database schemas, routing or permissions, and don't add dependencies, unless
  the approved phase explicitly includes it. Don't commit or push unless the user asks.

## Before touching any screen: the screen brief

Fill this in (in the phase document or the proposal) before designing. Details: `references/role-aware-design.md`.

| Question | How to find it |
|---|---|
| Route and file | `app_router.dart` (`AppRoutes.*`), the screen under `features/<module>/presentation/screens/` |
| Roles that reach it | `userRoleHome`, `appMenuCategories` form code, `docs/USERS_AND_ROLES.md`, backend `rbac_seed.py` |
| Controlling form code(s) | `AppMenuItem` form code, `_prefixToForm` in `route_access.dart` |
| Menu group / phone hub / tab | `appMenuCategories`, `MenuHub.groups`, `_tabPreference` |
| In the field APK? | `AppEdition.fieldFormCodes`, `AppEdition.fieldRoles` |
| Primary profile | Phone-first (gate, resident, staff) or desktop-first (accounts, admin, registers) |
| Current pattern | `AppPage`? raw `Scaffold`? `AppDataTable` on desktop + cards on phone? local `LayoutBuilder` widths? |
| States present | loading / empty / error / denied / success / offline |
| Existing tests | `grep -l <ScreenName> mobile/test/` |

## Layout profiles

Full rules: `references/responsive-guidelines.md`.

- **Phone (< 1024 px):** touch-first, 48 px minimum targets (`AppSpacing.minTouch`), 16 px gutter, existing bottom bar
  and hub conventions, primary action in thumb reach (full-width at the bottom of forms), cards not tables, portrait
  on native builds.
- **Desktop web (≥ 1024 px):** `AppShell` sidebar (collapsible) + top bar + breadcrumbs, `desktopTheme` density,
  `AppDataTable` for lists, visible hover and keyboard-focus states, shortcuts where `AppFormPage` already offers them,
  two-column `FormSection`s where useful, content max 1600 px.

## Required states and tests

Every redesigned screen designs loading (skeleton), empty, error, permission denied, success, and offline where it
applies. Add or update widget tests where appropriate for phone (~390 wide), desktop (~1440 wide), both looks, Marathi,
and role access, extending existing test files rather than duplicating. See
`references/flutter-engineering-standards.md` and `references/localization-accessibility.md`.

## Reference files (read the one the task needs)

| File | Read when |
|---|---|
| `references/approval-workflow.md` | Starting or finishing any phase; the 9 phases and their gates |
| `references/brand-principles.md` | Brand identity, visual direction, look audits, anything "how should DuxOS feel" |
| `references/design-system.md` | Tokens, colours, type, components, adding or changing a shared widget |
| `references/responsive-guidelines.md` | Any layout, shell, navigation or dashboard work |
| `references/role-aware-design.md` | Any screen or dashboard work; role, form code, hub and edition mapping |
| `references/localization-accessibility.md` | Any text, any screen QA, contrast, touch targets, screen readers |
| `references/flutter-engineering-standards.md` | Implementing an approved change; code and test conventions |

## Project tracking

- `docs/ui-ux/PROJECT_STATUS.md`: current phase, what is approved, what is done. Update at the end of every phase step.
- `docs/ui-ux/DESIGN_DECISIONS.md`: one entry per approved design decision (what, why, alternatives, approver, date).
  Check it before proposing anything that might contradict an earlier decision.
