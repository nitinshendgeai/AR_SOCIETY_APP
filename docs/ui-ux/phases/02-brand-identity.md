# Phase 2 — Brand identity

**Status: Approved and merged into `main`.** The checklist (§5) was approved on 2026-12-11 and implemented the same
day (results in §9). Implementation commit `fa1873c25a408a1af8e6f8e65c5003f68cff28b5` on `ui-ux/phase-2-brand`,
merged by pull request #382 (merge commit `a9c2bafc1bb3ec7f1bf2abc64861a92075b75afc`). Phase 9 device verification
and screenshots remain pending (§8). Phase 3 has not started and requires separate user approval.

**History:** started 2026-12-11 ("start phase 2 brand identity"); direction approved in principle the same day with
decisions DD-010 to DD-014; checklist revised on the user's review (splash exception, env-file limits, logo
equivalence, contrast on actual surfaces, document cleanup, status wording).

**Constraints:** Light stays the default (DD-006, DD-011); access unchanged (DD-009); screenshots deferred to Phase 9
(DD-014), so evidence in this phase is from code, asset files and computed contrast.

**How to cite this document:** sections as §1–§9; checklist items as §5.1 item *n* (for example §5.1 item 9).

---

## §1. Current state

### §1.1 The logo

`mobile/assets/branding/duxos_logo.png` (1254 × 1254 px, 1.98 MB, fully opaque with black corners) is a round badge:
deep navy canvas (`#000C26`–`#0A123B`); a chrome "D" and an electric-blue "X" (`#0060F0`–`#1080F0`) with circuit
traces; a ring sweeping cyan → blue → violet (sampled `#1FB0FF`, `#3AF2FC`, `#416EFF`, `#5636C1`, `#734AF1`); the
wordmark "DUX OS" and the tagline "Less manual. More automatic." inside the badge.

The same badge is the web icon, favicon, Android launcher foreground, Android native splash (`launch_logo.png` on
`#000000`) and every in-app logo (`DuxLogo` at 30, 36, 40, 72, 76 and 96 px).

### §1.2 How the two looks relate to the logo

| Element | Light (default) | Command deck | Logo |
|---|---|---|---|
| Primary | `#0066FF` | `#22D3EE` | X blue `#0060F0`–`#1080F0`: Light already matches |
| Secondary | `#5856D6` (iOS indigo) | `#A78BFA` | ring violet `#5636C1`–`#734AF1`: deck is close |
| Canvas / ink | `#F2F2F7` / `#1C1C1E` (Apple greys) | navy / `#E6F1FF` | navy |
| Hero | `#0A2A6B → #0057D9 → #2F8CFF`, white discs | `#0B1326 → #1E1B4B → #0E7490` (teal) | navy badge, cyan/violet ring |
| Motif | none | starfield, horizon grid, glow | circuit traces, colour ring |

Light's blue is already the logo's blue; what makes it feel generic is the surrounding Apple greys, iOS indigo and the
absence of any DuxOS motif. The Command deck shares the logo's navy and violet but adds a teal the logo doesn't have.

## §2. Findings

| ID | Sev | Finding | Evidence |
|---|---|---|---|
| BR1 | H | The two looks share no brand element except the logo image | `app_theme.dart` palettes; `HeroBanner` in `premium.dart` |
| BR2 | H | The logo exists only as a detailed badge; at 30–40 px (phone app bar, sidebar, More sheet, favicon, launcher) its text can't be read | `DuxLogo(size: 30/36/40)`; 32 px favicon; 192 px launcher |
| BR3 | M | Three different first screens: Android native black, web loader `#0B1120`, then a bright-blue Flutter splash | `res/values/colors.xml`, `web/index.html`, `splash_screen.dart:56` |
| BR4 | M | White text on the light end of today's Light hero fails 4.5:1 (figures in §5.5) | `AppTheme.heroGradient` |
| BR5 | M | Service accents (`kAccents`) include rose, coral, amber and green, the same families as danger, warning and success | `premium.dart:20-29` |
| BR6 | M | Product name written three ways: "DUX OS", "DuxOS", "AR Society" | `env.dart:39`, `app_shell.dart:410`, `help_assistant_screen.dart`, `README.md` |
| BR7 | L | Two taglines: "Less manual. More automatic." (logo) and "Everything your society runs on, in one place." (sign-in) | `auth_page.dart:206` |
| BR8 | L | The logo PNG is 1.98 MB, loaded on every web visit and bundled in the APK | file size |
| BR9 | L | The Command deck's animated backdrop runs on every page, including modest phones. It already stops for reduced motion (`app_look.dart:104-112`); only performance remains (Phase 8) | `app_look.dart` |
| BR10 | Info | Keep: one icon family (Material Rounded, 1,598 of 1,903 uses; 286 outlined; no sharp); bundled Inter + Noto Sans Devanagari; radius tokens `10/14/18/24`; plain, calm copy | grep |

## §3. Approved direction: "DuxOS Signal"

One identity, taken from the logo and shared by both looks. Light stays Light and the default; the Command deck stays
the Command deck. Idea: calm, trustworthy surfaces with a precise signal of technology, carried by a few owned
elements used sparingly and the same way everywhere.

### §3.1 Brand core

| Token | Value | Source | Use in Phase 2 |
|---|---|---|---|
| `brandNavy` | `#0A123B` | logo canvas | hero first stop, web loader, Flutter splash |
| `brandBlue` | `#0066FF` | logo "X" (= Light primary, unchanged) | hero shadow tint |
| `signalCyan` | `#1FB0FF` | logo ring | sweep, glow disc |
| `signalViolet` | `#7B4DFF` | logo ring | sweep, glow disc |
| Signal sweep | `signalCyan → brandBlue → signalViolet` | logo ring | 3 px line on the hero's bottom edge |

The sweep is decorative: never text, never a status, never the only cue. Navigation indicators that could use it
belong to Phase 4.

### §3.2 Light look

- Hero: navy → deep blue (exact stops in §5.1 item 1), cyan and violet glow discs at ≤ 10% opacity, sweep edge line.
- Secondary: a violet from the logo's range for brand alignment, with a wider contrast margin than today (value in
  §5.1 item 1; figures in §5.5).
- Unchanged in Phase 2: primary, canvas, surfaces, text colours, borders (Phase 3, DD-011).

### §3.3 Command deck

- Hero: last stop moves from teal to the same deep blue as Light, so both heroes share the logo's palette.
- Unchanged: primary, secondary, surfaces, text colours, backdrop.

### §3.4 Logo usage (DD-013)

| Size | Form |
|---|---|
| ≥ 72 px (Flutter splash 96, sign-in 72/76) | the existing full logo, unchanged artwork |
| ≤ 40 px (phone dashboard app bar, desktop sidebar expanded **and collapsed**, phone More sheet) | the **"DuxOS" text wordmark** only |

There is no "DX" monogram, no abbreviated "D" or "DX" text, and no cropped or redrawn logo. The collapsed desktop
sidebar (72 px rail) shows the full word "DuxOS" at a smaller size, scaled down to fit the rail if needed, never
abbreviated. Favicon, web icons and launcher icons keep today's files.

### §3.5 First screens

Web loader and Flutter splash on web become `brandNavy`. On Android the Flutter splash starts black and fades to navy.
Android 7–11 show the black `launch_background.xml` first (kept black because the logo has opaque black corners);
Android 12+ show the system splash with the launcher icon, whose background is not yet verified (§5.2).

### §3.6 Name, tagline, voice

- Product name in user-facing text: **DuxOS** (DD-012). Society names are never changed. The logo artwork keeps its
  styled "DUX OS".
- Brand line: "Less manual. More automatic." Sign-in product line stays "Everything your society runs on, in one place."
- Voice: plain, calm, specific; warm for residents, short commands at the gate, precise labels for the office.

### §3.7 Later phases (direction only, not Phase 2 work)

- Service accents (`kAccents`): brand-family hues that don't collide with status colours (Phase 3).
- Cool brand neutrals for Light canvas, surfaces and text (Phase 3, DD-011).
- Sweep on active navigation items (Phase 4).
- Line illustrations in the logo's circuit-trace style for empty states (Phase 8).
- Icons: Material Rounded is the house style; outlined only for unselected states; no sharp icons, no emoji.

## §4. Decisions and boundaries

| # | Decision | Recorded |
|---|---|---|
| 1 | "DuxOS Signal" direction for both looks | DD-010 |
| 2 | Light stays default; only the hero and brand accents now; canvas, surface and text colours in Phase 3 | DD-011 |
| 3 | User-facing product name "DuxOS"; society/customer names never changed | DD-012 |
| 4 | Full logo where it reads well; "DuxOS" text wordmark at small sizes; no new mark without approval | DD-013 |
| 5 | Before/after screenshots deferred to Phase 9 | DD-014 |

Boundaries: Light stays default; no screen, navigation or layout redesign; no change to roles, permissions, field APK
eligibility, APIs, database or business logic; no new dependencies; text and control contrast kept; Command deck kept
and aligned; `kAccents` unchanged until Phase 3; logo artwork not modified.

## §5. Final implementation checklist

Verified against current code on 2026-12-11 and approved by the user the same day. Implemented on branch
`ui-ux/phase-2-brand`, then committed and merged into `main` after the user's approval (PR #382); results in §9.

### §5.1 Files to modify (19)

| Item | File | Change |
|---|---|---|
| 1 | `mobile/lib/core/theme/app_theme.dart` | Add `brandNavy`, `brandBlue`, `signalCyan`, `signalViolet` and a `signalSweep` gradient getter. Light `heroGradient` → `#0A123B, #0B1A4F, #0D3AB5`. Deck `heroGradient` last stop `#0E7490` → `#0D3AB5`. Light `secondary` `#5856D6` → `#6340E6` (inside the logo's violet range; the logo's exact `#7B4DFF` falls below 4.5:1 on the 12% tints in §5.5). No other token changes |
| 2 | `mobile/lib/shared/widgets/premium.dart` | `HeroBanner` only: glow discs `signalCyan`/`signalViolet` at ≤ 10% opacity; shadow tint `brandBlue` instead of hardcoded `#0057D9`; 3 px sweep line on the bottom edge. Size, padding, child and `kAccents` unchanged |
| 3 | `mobile/lib/shared/widgets/auth_page.dart` (line 194) | Brand panel gradient: `AppTheme.heroGradient` in both looks (replaces a hardcoded Light list) |
| 4 | `mobile/lib/features/resident_master/presentation/screens/my_home_screen.dart` (line 78) | Flat banner gradient: `AppTheme.heroGradient` in both looks |
| 5 | `mobile/lib/shared/widgets/dux_logo.dart` | Add `DuxWordmark`: text "DuxOS", Inter w800, theme text colour, optional compact size that scales down to fit. `DuxLogo` label → "DuxOS"; `DuxLogo` otherwise unchanged |
| 6 | `mobile/lib/core/layout/app_shell.dart` (`_Brand` only) | Expanded sidebar: `DuxLogo(36)` + "DUX OS" → `DuxWordmark` + society name. Collapsed rail: `DuxLogo(36)` → compact `DuxWordmark` ("DuxOS", full word). Sidebar width, menu and routing unchanged |
| 7 | `mobile/lib/core/layout/phone_bottom_bar.dart` (More sheet header only) | `DuxLogo(40)` → `DuxWordmark` |
| 8 | `mobile/lib/features/dashboard/role_dashboards.dart` (lines 126, 515) | App bar `DuxLogo(30)` → `DuxWordmark`; trial text "…using DUX OS." → "…using DuxOS." |
| 9 | `mobile/lib/features/splash/presentation/screens/splash_screen.dart` | Background per §5.2 via a pure function `splashBackground(t, web:)`, driven by the existing 900 ms animation. Full logo (96 px) kept; session and redirect logic untouched |
| 10 | `mobile/lib/core/config/env.dart` (line 39) | Fallback name `'DUX OS'` → `'DuxOS'` |
| 11 | `mobile/.env.example` (line 2) | `APP_NAME=DUX OS` → `APP_NAME=DuxOS` (§5.3) |
| 12 | `mobile/.env.production` (line 2) | `APP_NAME=DUX OS` → `APP_NAME=DuxOS` (§5.3) |
| 13 | `mobile/lib/features/auth/presentation/screens/biometric_lock_screen.dart` (line 35) | "Unlock DUX OS to continue" → "Unlock DuxOS to continue" |
| 14 | `mobile/lib/features/users/presentation/screens/password_reset_requests_screen.dart` (line 136) | "Your DUX OS password…" → "Your DuxOS password…" |
| 15 | `mobile/lib/features/onboarding/presentation/screens/setup_wizard_screen.dart` (lines 186, 241, 303, 642) | "DUX OS" → "DuxOS" in 4 strings |
| 16 | `mobile/web/index.html` | Title, `apple-mobile-web-app-title`, description, loader text → DuxOS; page and loader background `#0B1120` → `#0A123B` |
| 17 | `mobile/web/manifest.json` | `name`, `short_name`, `description` → DuxOS; `background_color`, `theme_color` → `#0A123B` |
| 18 | `mobile/android/app/src/main/AndroidManifest.xml` (line 15) | `android:label="DUX OS"` → `"DuxOS"`; nothing else in the manifest |
| 19 | `mobile/assets/branding/duxos_logo.png` | Same artwork resized 1254 → 512 px with macOS `sips` (§5.4) |

Not changed, on purpose: `android/app/src/main/res/values/colors.xml`, `res/drawable/launch_background.xml`,
`launch_logo.png`, launcher mipmaps, `web/icons/*`, `web/favicon.png`; the help guide HTML/PDF; `pubspec.yaml`, the
package name, code comments; society names; `kAccents`; canvas, surface, text and border tokens; navigation
indicators; the Command deck backdrop.

### §5.2 Splash: intentional platform-specific exception

Supported targets are Android and web only (no `ios/` or desktop platform folders; CI builds APK, app bundle and web).

| Platform | Native launch screen | Today | After §5.1 item 9 |
|---|---|---|---|
| Android 7–11 (API 24–30) | `launch_background.xml` via `LaunchTheme`: `#000000` with `launch_logo.png` (unchanged) | black → bright-blue Flutter splash | black → Flutter splash starts black and fades to navy over the existing 900 ms logo fade-in |
| Android 12+ (API 31+; the app targets API 36) | the Android system splash: the launcher icon, centred; it does not use `launch_background.xml`. No `windowSplashScreenBackground` is set, so its background is **not yet verified** | system splash → bright-blue Flutter splash | system splash → Flutter splash starts black and fades to navy |
| Web | `index.html` loader | `#0B1120` loader → bright-blue Flutter splash | navy `#0A123B` loader → navy Flutter splash from the first frame |

The Android native resources stay black because `launch_logo.png` and the launcher foreground are fully opaque with
black corners (0 transparent pixels), so navy would show a black square around the badge. The artwork and the native
splash resources are not modified. On Android 7–11 the first Flutter frame is the same black as the native launch
screen, so there is no cut; the change to navy is one fade alongside the logo's existing fade-in. Web starts navy to
avoid a navy → black → navy flash.

**Real-device visual verification: pending, Phase 9.** No Android device or emulator is available here. Phase 2
verifies only the `splashBackground` rule, with unit tests (§5.6). Phase 9 must check on real devices: the Android 7–11
black → Flutter hand-over, and on Android 12+ the system splash's background and the launcher-icon → Flutter splash
transition.

### §5.3 Environment files

- The only tracked env files are `mobile/.env.example` and `mobile/.env.production`. Each has three lines
  (`API_BASE_URL`, `APP_NAME`, `APP_ENV`) and no secrets.
- The change is the value on line 2 only. Variable names, URLs, `APP_ENV`, deployment files (`Dockerfile`,
  `railway.json`, `nixpacks.toml`, CI workflows) and the untracked local `mobile/.env` are untouched.
- `APP_NAME` feeds `Env.appName`, which only sets display text (app/browser title, splash text, sign-in title and
  subtitle). `.env.production` is bundled but not loaded by code; production web builds create an empty `.env`, so
  production shows the `env.dart` fallback (§5.1 item 10). No runtime behaviour changes.

### §5.4 Logo optimisation evidence

Trial run on a copy in the session scratchpad; the app's file is untouched.

| Check | Original | 512 px trial |
|---|---|---|
| File size | 1,982,286 bytes | 333,725 bytes (−83%) |
| Size / aspect | 1254 × 1254 (1:1) | 512 × 512 (1:1) |
| Format | RGBA 8-bit | RGBA 8-bit |
| Pixels with alpha < 255 | 0 | 0 |

Rendered difference (mean / max per channel, out of 255): 96 px 0.21 / 2; 152 px 0.30 / 6; 192 px 0.35 / 5; 288 px
0.61 / 10; 384 px 0.88 / 27 (fine edge detail only). Every in-app use goes through `DuxLogo` with the same asset path,
`ClipOval` and `BoxFit.cover` in a square box. After Phase 2 the largest use is 96 px; 512 px covers it up to 5.3×
density.

### §5.5 Contrast on actual surfaces

This is the single authoritative set of contrast figures for Phase 2. Scope: every use found by search on
2026-12-11. It is not a claim of universal compliance; a new use on a new surface needs its own check.

**Light `secondary`** (`#5856D6` → `#6340E6`). Each row is a use confirmed in source on 2026-12-11, with the
opacity the code applies and the surface it is drawn on (tints composited over the white card, 8-bit). The Command
deck secondary `#A78BFA` is not changed (6.87 on the deck card, 6.13 on the deck BRS fill `#1C1A3A`).

| Use (file) | Element | Surface | Today | Proposed | Needs |
|---|---|---|---|---|---|
| Complaint "Assign" button (`complaint_detail_screen.dart` `_ActionChip`); complaint list note (`complaint_list_screen.dart:146`); BRS bank amounts (`bank_reconciliation_statement_screen.dart`) | text | white card | 5.65 | 6.16 | 4.5 |
| Voucher type under a voucher number (`ledger_statement_screen.dart:104`, `cash_bank_book_screen.dart:176`) | 11.5 px text | table row on hover, `#F4F8FF` (`primarySoft` at 50%) | 5.30 | 5.79 | 4.5 |
| Setup wizard "Add Wings" step when selected (`society_structure/.../setup_wizard_screen.dart:290`) | 12 px text, icon | own 6% tint | 5.21 | 5.66 | 4.5 |
| Complaint progress panel, status "Assigned" (`complaint_progress.dart`) | 13 px text | own 7% tint | 5.12 | 5.57 | 4.5 |
| `VoucherTypeChip` "Contra"; parking slot "Occupied" chip; user role chip (`accounts_widgets.dart:207`, `parking_management_screen.dart:443`, `user_list_screen.dart:511`) | 10–12 px text | own 10% tint | 4.91 | 5.31 | 4.5 |
| `StatusPill` "Custom" (`chart_of_accounts_screen.dart:160`); complaint status badge "Assigned"; resident type "Co-owner"; attendance "Leave"; floor number (`floor_list_screen.dart:113`) | 11–16 px text | own 12% tint | 4.79 | 5.14 | 4.5 |
| `StatusPill` inside an `AppDataTable` row on hover | 12 px text | own 12% tint over `#F4F8FF` | 4.52 | 4.86 | 4.5 |
| BRS bank panel and side banner (`bank_reconciliation_statement_screen.dart:667`, `:895`) | 14 px text, icon | `#EFEEFB` | 4.92 | 5.37 | 4.5 |
| `KpiCard` icon (stores, accounts, assets, platform console); voucher avatar icon (`accounts_screen.dart:44`) | icon | own 12% tint | 4.79 | 5.14 | 3.0 |
| Tenant list icon (`tenant_list_screen.dart:477`) | icon | own 10% tint | 4.91 | 5.31 | 3.0 |
| Tenant detail avatar icon (`tenant_detail_screen.dart:341`) | icon | own 16% circle over the card's 14% tint | 3.77 | 3.99 | 3.0 |

Every confirmed use **passes today and after the change**. The change to `#6340E6` is brand alignment (DD-010)
with a wider margin; it does not fix a current failure. Not counted: borders at 18–50% opacity and the 6 px timeline
bullet in `tenant_detail_screen.dart:270` (decorative; the text beside them carries the meaning).
`_ModuleCard` in `staff_home_screen.dart` accepts `color: AppTheme.secondary` but does not draw it (it uses
`AccentBadge` with `accentFor(label)`), so the staff home is unaffected.

**Known exception, not fixed in Phase 2:** a tappable `KpiCard` shows a chevron in its colour at 60% opacity
(`shared/widgets/app_widgets.dart`, `KpiCard`). In secondary it is 2.57:1 today and 2.79:1 with `#6340E6` on the white
card, below the 3:1 non-text standard if the chevron counts as a meaningful cue (the whole card is the control and the
label names the destination). It affects every `KpiCard` colour, not only secondary, so it is recorded for Phase 3
(design system) rather than changed here; the Phase 2 tests do not cover it.

**Hero gradients** (white text as actually used: 100, 92, 90, 88, 80 and 70% opacity, and white text in an 18% white
chip). Uses: greeting hero (`role_dashboards.dart`), staff portal hero (`staff_home_screen.dart`),
sign-in hero and brand panel (`auth_page.dart`), resident home banner (`my_home_screen.dart`). "Today" is
`HeroBanner` at its lightest stop, without today's white discs. "Proposed" is the minimum over 42 points along each gradient, with and
without a 10% cyan or violet glow disc overlapping, and is the same for both looks (shared last stop `#0D3AB5`):

| Text | Today Light | Today deck | Proposed | Needs |
|---|---|---|---|---|
| White 100% | 3.32 ✗ | 5.36 | 8.01 | 4.5 |
| White 92% | 3.05 ✗ | 4.81 | 7.02 | 4.5 |
| White 90% | 2.99 ✗ | 4.67 | 6.77 | 4.5 |
| White 88% | 2.91 ✗ | 4.53 | 6.57 | 4.5 |
| White 80% | 2.66 ✗ | 4.04 ✗ | 5.71 | 4.5 |
| White 70% (staff portal hero subtitle) | 2.37 ✗ | 3.47 ✗ | 4.76 | 4.5 |
| White in an 18% white chip | 2.65 ✗ | 3.80 ✗ | 5.31 | 4.5 |

Out of scope: the setup wizard's progress banner (`society_structure/.../setup_wizard_screen.dart:159`) uses
`primary → primaryDark`, not `heroGradient`, and is not changed in Phase 2; it is not covered by these figures.

An earlier candidate last stop, `#1146D9`, was rejected because white 70% fell to 3.97 under a glow disc. Glow discs
are capped at 10% opacity; a higher value needs a new check.

### §5.6 Test plan

**Existing tests updated** (what they check stays the same; nothing removed or weakened):

| File | Change |
|---|---|
| `mobile/test/menu_architecture_test.dart` | 3 tests on the real `AppShell` sidebar. Expanded: one `DuxWordmark`, "DuxOS", no `DuxLogo`, the current society's name and not the other one. **Actual collapsed sidebar:** one `DuxWordmark`, "DuxOS", no `DuxLogo`, no "Society ERP" subtitle, wordmark font size ≥ 12 px and width ≤ 72 px. Long menu: "DuxOS" and Collapse stay visible |
| `mobile/test/phone_bottom_bar_test.dart` (line 182) | More sheet header: one `DuxWordmark`, no `DuxLogo` |

**New tests:**

| File | Tests |
|---|---|
| `mobile/test/design_tokens_test.dart` (extend) | Light secondary meets the "Needs" value on every surface in the §5.5 secondary table. Both hero gradients: every text case in the §5.5 hero table ≥ 4.5:1 at 42 sampled points, with and without a 10% cyan or violet disc |
| `mobile/test/app_look_test.dart` (extend) | Light is the default when nothing is saved (existing assertion kept); both hero gradients end in `#0D3AB5`; deck primary and secondary unchanged |
| `mobile/test/brand_identity_test.dart` (new) | `splashBackground` (`web: false`, i.e. Android): first frame `#000000` (= `AppTheme.nativeSplashBlack`), half-way between the two, final frame `#0A123B`; `web: true`: `#0A123B` at every point. `DuxWordmark` reads "DuxOS" in both looks, in `textPrimary`, w800. **Isolated 72 px rail** (same padding and size as `_Brand`, bundled Inter loaded): at default text size drawn at ≥ 12 px, unscaled, ≤ 56 px wide; at 1.6× text it fits ≤ 56 px and stays ≥ 12 px effective; sizes below 12 px are refused. `DuxLogo` draws `assets/branding/duxos_logo.png` with label "DuxOS"; the PNG is square and ≥ 384 px |

**Then:** `flutter analyze --no-fatal-infos` (no new issues over the 597-info baseline); `flutter test` (all pass;
baseline 1,076 plus new); `flutter build web --release`; `git status`, restoring any file the Flutter tools rewrite on
their own.

### §5.7 Documentation updated after implementation

`docs/mobile/MOBILE_DESIGN_SYSTEM.md`; `.claude/skills/duxos-society-design/references/brand-principles.md` and
`design-system.md`; this document (results); `docs/ui-ux/PROJECT_STATUS.md`.

### §5.8 Implementation order

1. Create branch `ui-ux/phase-2-brand` from `main`. No commit, push or merge unless the user asks.
2. §5.1 items 1–4 with the contrast tests.
3. §5.1 items 5–8 with the two test updates and the wordmark tests.
4. §5.1 item 9 with the splash test.
5. §5.1 items 10–18.
6. §5.1 item 19, repeating the §5.4 comparison on the real file.
7. Analyze, test, build web, `git status`.
8. §5.7 documentation and results.

## §6. Acceptance criteria

1. Light remains the default; the default logic in `app_look.dart` is unchanged.
2. `git diff --stat` against `main` lists only files from §5.1, §5.6 and §5.7.
3. No change in `core/router/`, `core/navigation/`, `core/config/edition.dart`, `core/api/`, `backend/`,
   `pubspec.yaml`, `pubspec.lock`, `Dockerfile`, Railway or CI files.
4. `mobile/.env.example` and `mobile/.env.production` each differ by exactly one line (`APP_NAME`).
5. Every contrast case in §5.5 passes its test; results state compliance only for those surfaces.
6. No canvas, surface, text, border or `kAccents` value changed.
7. The sweep appears only as a non-text line in `HeroBanner`; glow discs ≤ 10% opacity.
8. Hardcoded `Color(0x` lines in `lib/features` do not increase (baseline 32).
9. No user-facing "DUX OS" remains in `lib/`, `web/index.html`, `web/manifest.json` or `AndroidManifest.xml`
   (help guide excepted, see §8); no society name changed.
10. The "DuxOS" text wordmark is used at every size ≤ 40 px, including the collapsed sidebar; no monogram or
    abbreviation exists anywhere.
11. Android native splash resources (`launch_background.xml`, `ic_launcher_background`) are still `#000000`; web
    loader and Flutter splash on web are navy; the `splashBackground` tests pass; real-device checks of the Android
    7–11 hand-over and of the Android 12+ system splash (background and launcher-icon → Flutter transition) are
    recorded as pending for Phase 9.
12. Logo: 512 × 512, RGBA, 0 transparent pixels, mean rendered difference at 96 px ≤ 2/255; all `DuxLogo` uses
    unchanged.
13. `flutter analyze` shows no new issues; `flutter test` all pass; `flutter build web --release` succeeds.
14. Screenshots are stated as deferred to Phase 9 (DD-014).

## §7. Competitors

No competitor products were studied. The direction comes only from DuxOS's own logo, values and code.

## §8. Follow-ups (outside Phase 2)

- Phase 9: real-device check of the Android 7–11 hand-over (black `launch_background.xml` → Flutter splash fading to
  navy).
- Phase 9: real-device check on Android 12+ of the system splash's background (not set by the app; not yet verified)
  and of the launcher-icon → Flutter splash transition.
- Phase 3: `KpiCard` chevron at 60% opacity is below 3:1 in several colours (§5.5 known exception).
- Phase 9: before/after screenshots in both looks (needs a demo/staging backend).
- Help guide (`web/help/DUX_OS_Help_Guide.html` and `.pdf`, `docs/user-guide/`) still says "DUX OS"; rename when the
  PDF can be regenerated.
- A transparent-corner logo would allow a navy Android native splash; needs a new asset and approval.
- Android notification icon and Play Store graphics: revisit with the approved logo usage.

## §9. Implementation results (2026-12-11)

Branch `ui-ux/phase-2-brand` from `main` at `cc1750ba`. Committed as `fa1873c25a408a1af8e6f8e65c5003f68cff28b5`
(38 files) and merged into `main` by pull request #382 (merge commit `a9c2bafc1bb3ec7f1bf2abc64861a92075b75afc`).

**Scope check.** `git diff main` lists exactly the 19 files of §5.1 and the 5 test files of §5.6, plus the §5.7 docs.
Nothing else changed; files the Flutter tools rewrote on their own (`analysis_options.yaml`,
`GeneratedPluginRegistrant.java`) were restored. No change in routing, navigation, edition, API, backend, pubspec,
Dockerfile, Railway or CI files. `Color(0x` lines in `lib/features`: 32 before, 32 after.

**Choices made inside the approved items**

- Item 1: also added `AppTheme.nativeSplashBlack` (`#000000`), so the splash's black lives in the theme rather than as
  a new hardcoded colour in a feature file (acceptance criterion 8).
- Item 2: glow discs are cyan 10%, violet 8%, cyan 6%; the cap is `HeroBanner.maxGlowOpacity` (0.10).
- Items 5–8: wordmark sizes are 17 px (expanded sidebar, More sheet), 16 px (phone dashboard app bar) and 13 px in the
  collapsed 72 px rail. `DuxWordmark` refuses sizes below 12 px. In the rail it is drawn at 13 px (45 px wide in Inter)
  and, with enlarged system text, scaled to fit the rail: measured 15.9–16.4 px effective at 1.3×–2.5× text, never
  below 12 px.
- Item 9: the splash background follows the existing logo fade curve.

**Tests.** `flutter analyze --no-fatal-infos`: 597 infos, 0 warnings, 0 errors (same as baseline). `flutter test`:
1,092 passed (1,076 before + 16 new). `flutter build web --release`: built.

Test placement (what each file actually checks):

- `brand_identity_test.dart`: an **isolated 72 px rail** built with the same padding and wordmark settings as `_Brand`,
  with the bundled Inter font loaded (as `phone_bar_layout_test.dart` does; the default test font is far wider than
  Inter). It checks wordmark sizing: ≥ 12 px and unscaled at default text size, fits at 1.6× text and stays ≥ 12 px
  effective. It also holds the logo asset-path check, moved here because the sidebar no longer shows the logo.
- `menu_architecture_test.dart`: the **actual collapsed sidebar** in `AppShell`: the wordmark is present, `DuxLogo`
  is absent, the subtitle is gone, and the wordmark's requested size is ≥ 12 px and its width ≤ 72 px. It runs with
  the default test font, so it checks the configuration and bounds, not Inter's real rendered width.

**Logo (item 19)** against the original (SHA-256 `d9431107…4b231e`): 512 × 512, RGBA 8-bit, 0 pixels with alpha < 255
(corners opaque, as before), 333,725 bytes (was 1,982,286). Rendered difference, mean / max per channel out of 255: 96 px
0.08 / 2; 152 px 0.12 / 6; 192 px 0.15 / 5; 288 px 0.31 / 10; 384 px 0.51 / 27. The maxima match the §5.4 trial; the
means are lower because this run averages over all channels.

**Still pending:** real-device checks of the Android 7–11 splash hand-over and of the Android 12+ system splash
(background and launcher-icon → Flutter transition), and before/after screenshots (Phase 9); `KpiCard`
chevron (Phase 3, §5.5).
