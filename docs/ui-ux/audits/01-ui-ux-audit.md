# Phase 1 — UI/UX audit

Status: **Approved / Completed (2026-12-11)**. The user approved the audit and its mapping of findings to
Phases 2–9. Answers to the decisions below are recorded in `docs/ui-ux/DESIGN_DECISIONS.md` (DD-005 to DD-009).
Scope approved: "start phase 1 audit" (2026-12-11): read-only audit, findings and a proposal; no application changes.
Baseline: `main` at `cc1750ba`, Flutter 3.47.1 / Dart 3.13.1 (local).

## Method and limits

- Static reading of `mobile/lib` (shell, navigation, theme, shared widgets, dashboards, visitor flow) plus
  repository-wide greps and counts. Counts are grep-based and approximate unless stated.
- Contrast ratios computed with the WCAG 2.x formula from the palette hex values; Command deck translucent
  surfaces were composited over the backdrop base `#03050C`.
- `flutter analyze --no-fatal-infos` and `flutter test` run locally (results below).
- **Not done (limitation):** no rendered review of real screens on a phone, emulator or browser, and no review with a
  native Hindi/Marathi reader. Everything visual here is inferred from code. Rendering needs either a signed-in app
  against a backend (demo society logins) or new widget-test renders; both are proposed for later phases rather than
  done silently now.
- Side effect, reverted: the Flutter tools rewrote `mobile/analysis_options.yaml` and the Android
  `GeneratedPluginRegistrant.java` on the local run; both were restored with `git checkout`. Worth knowing for anyone
  running Flutter 3.47.1 locally (CI uses 3.47.5).

## Baseline re-verification

| Item | Skill baseline | Now | Note |
|---|---|---|---|
| Dart files / screen files | 469 / 182 | 469 / 182 | ✔ |
| Feature modules | 41 | **40** | earlier count included a directory entry |
| GoRoutes | ~121 | 121 | ✔ |
| Raw `Scaffold` screens | ~52 | **3** | 49 of the 52 files use `AppPage`/`AppFormPage` and only nest a `Scaffold` inside (tabs, sheets). Truly raw: `help_assistant_screen`, `splash_screen`, `society_settings_screen` |
| Tests | 159 files | 159 files, **1,076 tests, all passing** | |
| Analyzer | — | **597 infos, 0 warnings, 0 errors**; 385 are `deprecated_member_use` (302 `withOpacity`) | |

## Summary

The architecture is sound and the foundations are better than most apps at this stage: one responsive shell,
server-driven role menus, tokens with tested contrast, page abstractions used by almost every screen, designed
loading/empty/error states in many places, and a strong test suite. The gaps are about **consistency and reach**, not
structure:

1. **Localization reaches menus and core resident/gate screens only.** 148 of 182 screen files never call `tr`;
   whole modules (billing, parking, vendors, residents, staff portal) show English in Hindi/Marathi.
2. **The Command deck is a second-class look.** No screen is tested in it; hardcoded colours and `Colors.white`
   assume a light background.
3. **Visual values bypass the tokens.** ~1,640 inline `fontSize`s, ~10 different corner radii, hardcoded status
   colours that fail contrast as text on white.
4. **Some accessibility basics fall short of the standard the project set itself:** field and card borders ~1.3–1.5:1
   (WCAG asks 3:1 for component boundaries where the boundary is the only cue), approve/reject buttons 42 px tall,
   150 text styles at ≤ 11 px.
5. **Brand identity is split.** Light reads as a generic iOS-blue app; the Command deck is distinctive but optional and
   untested. The web splash is dark, matching neither consistently.

## Scorecard

| Area | Rating | One-line reason |
|---|---|---|
| Architecture and shell | Strong | One `AppShell`, clean 1024 switch, breadcrumbs, collapsible sidebar, role bottom bar, hubs, More search |
| Role and access model | Strong | Server form codes drive menu and guard; field edition isolated; well tested |
| Design tokens | Good, under-used | Palette, tones, spacing exist; type scale and radii bypassed inline |
| Component adoption | Good | `AppPage` ~150 screens, `AppFormPage` 17, `AppDataTable` 20, state widgets in ~55 files |
| Brand identity | Weak / split | Two unrelated moods; Light is generic |
| Command deck look | At risk | Good palette contrast, but untested at screen level |
| Localization | Weak outside core | 438 translated strings; most module bodies English |
| Accessibility | Mixed | Text contrast tested and good; component contrast, target sizes, tiny text not |
| Screen states | Mixed | Loading/empty/error common; permission-denied and offline rarely designed per screen |
| Tests for UI quality | Good base, gaps | 1,076 tests; deck look 1 file, Hindi 2, desktop width 9, no screenshot tests |

## Findings

Severity: **H** high (users affected daily or a stated standard broken), **M** medium, **L** low.
Profile: P = phone, D = desktop web.

### A. Shell and navigation

| ID | Sev | Finding | Evidence | Who / where |
|---|---|---|---|---|
| A1 | M | Sign-out confirmation is implemented twice, and neither copy is translated | `core/layout/sign_out.dart:11-18` and `features/dashboard/role_dashboards.dart:157-166` (also `tooltip: 'Sign out'` at :129) | All roles, P+D |
| A2 | L | Phone dashboards put the logo and a sign-out icon in the app bar while the bottom bar's More sheet also has sign-out; two exits, and the logo competes with the page title | `_DashboardShell` `role_dashboards.dart:124-131` | All roles, P |
| A3 | L | Sheet close button tooltip not translated | `core/layout/app_sheet.dart:56` | All, P+D |
| A4 | Info | Earlier gaps now closed: More sheet has search (`searchMenu`), admin hubs exist, connection banner and GET retry exist, security has `GatePanel` | `phone_bottom_bar.dart:137`, `menu_hub_screen.dart`, `retry_interceptor.dart` | — |

### B. Brand and looks

| ID | Sev | Finding | Evidence |
|---|---|---|---|
| B1 | H | No single DuxOS identity: Light is iOS system blue `#0066FF` on `#F2F2F7` (recognisably "iOS default"); Command deck is navy/neon sci-fi. They share no accent, motif or hero language beyond the logo | `AppPalette.light` / `.deck` in `app_theme.dart` |
| B2 | M | First impression mismatches: the web loading screen is dark `#0B1120` with a white spinner, then most users land in the Light look | `mobile/web/index.html` |
| B3 | M | Light-look primary as small text on the canvas is 4.33:1 (below 4.5) — documented in `MOBILE_DESIGN_SYSTEM.md` but nothing prevents it in code | computed |
| B4 | Info | Command deck palette contrast is excellent on its composited surfaces: textPrimary 16.4, textSecondary 8.5, textTertiary 6.3, primary 10.3, error 6.9 (all on card) | computed |
| B5 | L | Deck's heavy effects (animated starfield, glow shadows) run under every page, including the field APK on modest phones. **Corrected in Phase 2:** the backdrop already stops its animation when reduced motion is requested (`app_look.dart:104-112`, `maybeDisableAnimationsOf`); the original search missed it. What remains is only the performance question on modest phones (Phase 8) | `app_look.dart` `HudBackdrop` |

### C. Design-system consistency

| ID | Sev | Finding | Evidence |
|---|---|---|---|
| C1 | H | Status colours hardcoded outside `AppTone`, and used as pill text: visitor *approved* `#0EA5E9` is 2.77:1 on white, *pending* 3.19, *checked in* 3.30 (need 4.5) | `features/visitor/domain/entities/visitor_entities.dart:69-73` → `StatusPill(v.status.label, v.status.color)` `visitor_list_screen.dart:467` |
| C2 | M | Defaulter age buckets use hardcoded amber `#F2B400` (1.86:1 on white) as text colour | `defaulters_screen.dart:32-37, 539` |
| C3 | M | Other hardcoded colours: gate panel fills (white text on them passes, 5.2–6.5, but they don't follow the look), complaint *critical* priority, accounts-agent HUD (16), contract review, BRS | 32 `Color(0x` lines in 8 feature files; 3 `Colors.<hue>` |
| C4 | M | Type scale bypassed: ~1,643 inline `fontSize:` in features, so `desktopTheme` density and any future type change don't reach them | grep |
| C5 | L | No radius scale: 4, 6, 8, 10, 12, 16, 20, 999 all used inline (6 and 8 most common) | grep `BorderRadius.circular` |
| C6 | L | 302 `withOpacity` (deprecated) — mechanical, but it's how many tints are made | analyzer |
| C7 | L | `MOBILE_DESIGN_SYSTEM.md` and `FLUTTER_ARCHITECTURE.md` out of date (deck look, desktop theme, fonts) | docs |

### D. Responsive layout

| ID | Sev | Finding | Evidence |
|---|---|---|---|
| D1 | M | Local breakpoints drift from the app's 1024: 430, 480, 520, 600, 720, 860, 900, 980 in 13 files, plus `ResponsiveBody` 840/720 | grep |
| D2 | M | Dashboards on desktop are a single padded `ListView` column with grids inside; on a 1440–1600 px window the hero, labels and lists stretch full width instead of a multi-column work layout | `_DashboardShell` `role_dashboards.dart:121-141` |
| D3 | Info | List screens follow the right pattern (cards on phone, `AppDataTable` on desktop) in ~57 files; forms reflow via `AppFormPage` | — |

### E. Role experiences

| ID | Sev | Finding | Evidence | Role |
|---|---|---|---|---|
| E1 | H | Staff portal (field APK, daily use by security/technical/gym staff) is almost untranslated: 2 `tr` keys across the staff module | grep `features/staff` | Staff, P |
| E2 | M | Resident visitor approval buttons are 42 px tall (< 48 standard), on the screen residents reach from a push alert under time pressure | `visitor_approvals_screen.dart:166, 182` | Resident, P |
| E3 | M | Gate logging uses dropdown chains (wing → flat) in `AppFormPage`; workable, but long for a guard at the gate; prior analysis (gap #20) asked for a dedicated gate home with big actions — partly met by `GatePanel` | `create_visitor_screen.dart:129-193` | Security, P |
| E4 | L | Security dashboard title reads "Security Supervisor" for anyone routed there (a custom "Security" role lands here too) | `role_dashboards.dart:733-735`, `userRoleHome` | Security, P |
| E5 | Info | Residents get a good structure (dues card, services grid, notice preview); managers get department rows. Data honesty is good: unavailable figures show as unavailable, not 0 | `role_dashboards.dart` | — |

### F. Screen states

| ID | Sev | Finding | Evidence |
|---|---|---|---|
| F1 | M | Permission-denied is rarely a designed state on screens: ~13 files mention 403/permission; most rely on the route guard and a generic error | grep |
| F2 | L | Mixed loaders: `AppLoader` in ~102 files, raw `CircularProgressIndicator` in ~70, skeletons in ~41 | grep |
| F3 | Info | `AsyncValue.when` in ~157 files; `AppEmptyState`/`AppErrorState` in ~55 each — a good base to standardise on | grep |

### G. Localization

| ID | Sev | Finding | Evidence |
|---|---|---|---|
| G1 | H | 148 of 182 screen files have no `tr`/`trf` call. `AppPage`/`AppFormPage` translate titles, so headers may translate while bodies stay English | grep; `app_form.dart:131, 222, 231` |
| G2 | H | Whole modules untranslated: billing (online payments), parking, vendors, residents/tenants, onboarding/registration, payroll, levy, FD, cheques, dues recovery, shops, stores, assets, AGM, transfers, structural audit, society settings, platform, automation, manager checklist | per-module grep |
| G3 | M | ~1,560 `Text('Literal…')` without `tr` (rough grep; includes some non-user text) | grep |
| G4 | M | 438 translated strings in a single 64 KB Dart map; the file itself asks for native-reader review that isn't tracked anywhere | `core/l10n/translations.dart:1-4` |
| G5 | Info | Field-APK modules are partly translated (visitor 22 keys, notices 23, amenities 27, gate extras 22, gym 22, complaint 18, bills 19, dashboard 14, lights 7, governance 9, certificates 9) | grep |

### H. Accessibility

| ID | Sev | Finding | Evidence |
|---|---|---|---|
| H1 | M | Field borders 1.37:1 (`fieldBorder`), hairline 1.52:1, card border 1.28:1 on white; deck field border 1.52:1. Fields are also filled (`inputFill`), which helps, but outlined desktop controls rely on the hairline alone (WCAG 1.4.11 asks 3:1) | computed |
| H2 | M | ~150 text styles at ≤ 11 px (133 × 11, 17 × 10, 1 × 9) | grep |
| H3 | M | Tap targets shrunk in places: `MaterialTapTargetSize.shrinkWrap` / compact density in staff attendance and approvals and in shared widgets (20 occurrences) | grep |
| H4 | L | Icon buttons: 183 `IconButton`s, 154 `tooltip`s — most labelled, some tooltips untranslated (A1, A3) | grep |
| H5 | Info | Text contrast of both palettes is locked by `design_tokens_test.dart`; bottom-bar text scale cap avoids broken labels; Devanagari font bundled | — |

### I. Tests relevant to UI quality

| ID | Sev | Finding | Evidence |
|---|---|---|---|
| I1 | M | Command deck rendered in 1 test file only (`app_look_test.dart`), no screen | grep `AppLook.deck` |
| I2 | M | Desktop width (≥ 1024) in 9 test files vs phone widths in 33; Hindi in 2, Marathi in 5; text scaling in 6 | grep |
| I3 | L | No visual/screenshot regression tests (golden tests deliberately absent) | — |

## Status of earlier gap analysis (`docs/mobile/MOBILE_UX_GAP_ANALYSIS.md`)

Closed or largely closed: More search (#2), menu hubs for admins (#1 partly), state widgets and `AppSpacing` (#10),
connection banner and GET retry (#6 partly), `textTertiary` contrast (#11 partly), gate panel (#20 partly), dark look
exists (#9, as the Command deck).
Still open and relevant to design: localization of module bodies (#8), table-heavy screens on phone (#5),
accessibility pass (#11), admin-on-phone product decision (#3), stale docs (#16), `withOpacity` (#18).

## Proposal: what the next phases should address

Mapped to the approved phase order. Each item becomes part of that phase's own proposal, with its own approval.

| Phase | Address | From findings |
|---|---|---|
| 2 Brand identity | One DuxOS identity across both looks: an owned accent and hero language shared by Light and Command deck; decide the default look per audience; align the web splash; motion budget for the deck on phones | B1, B2, B5 |
| 3 Design system | Move status colours into `AppTone` (visitor, defaulters, priority); add a type-role and radius scale and start replacing inline sizes in shared widgets first; component-contrast fix for borders/outlines; minimum text size rule (≥ 12); tap-target rule enforced in shared widgets; standard loader and permission-denied widget; update the design-system doc | C1–C7, H1–H3, F1–F2, B3 |
| 4 Responsive navigation | Single sign-out flow, translated; phone dashboard app-bar cleanup; consolidate local breakpoints onto agreed component thresholds | A1–A3, D1 |
| 5 Dashboards | Desktop multi-column dashboard layout; role titles; designed denied/empty states per tile | D2, E4, E5, F1 |
| 6 Visitor management | Gate flow speed (fewer steps, bigger targets), 48 px approve/reject, tone-based visitor statuses, full Marathi/Hindi pass, deck and phone/desktop tests | E2, E3, C1, G5, I1 |
| 7 Remaining modules | Module-by-module localization starting with field-APK modules (staff portal first), then resident-facing, then office modules; states and tests per module | E1, G1–G3 |
| 8 Visual polish | Radii, `withOpacity` sweep, remaining hardcoded colours, raw loaders | C5, C6, F2 |
| 9 QA and demo | Rendered review per role on demo society, phone and desktop, both looks, three languages; native-reader translation review | Method limits, G4, I1–I3 |

## Acceptance criteria for this phase (Phase 1)

- [x] Baseline re-verified and corrected (modules 40; raw `Scaffold` 3, not 52).
- [x] Findings cover shell/navigation, brand/looks, design system, responsive, roles, states, localization,
      accessibility and tests, each with file evidence and severity.
- [x] Contrast computed for both palettes and for hardcoded status colours.
- [x] `flutter analyze` and `flutter test` baseline recorded (597 infos; 1,076 tests pass).
- [x] No application files changed (two tool-generated changes reverted).
- [x] Proposal maps every High finding to a later phase.
- [x] User approval of this audit and the proposed mapping (2026-12-11).

## Decisions needed from you

1. **Rendered review:** may a later phase (2 or 9) sign in to the demo society on a local web build (and an Android
   emulator if available) to take screenshots per role? This calls the backend you point it at.
2. **Default look:** keep Light as default for everyone, or consider Command deck as default for some audiences (e.g.
   desktop office use)? Phase 2 will propose; this is just to know if it's open.
3. **Localization priority:** confirm field-APK modules first (staff portal, then resident, then gate), office modules
   later.
4. **Translation review:** who can review Hindi and Marathi strings natively?
5. **Admin on phone** (open from the earlier gap analysis): stays web-only for now?

## Follow-ups (out of scope, noted)

- Local Flutter 3.47.1 regenerates `analysis_options.yaml` excludes and the Android plugin registrant order; consider
  pinning local Flutter to CI's 3.47.5 or committing the regenerated forms.
- `docs/FLUTTER_ARCHITECTURE.md` refresh.
