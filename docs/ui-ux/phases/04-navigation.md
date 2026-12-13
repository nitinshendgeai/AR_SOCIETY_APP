# Phase 4 — Responsive navigation

**Status (2026-12-13): implementation complete, integrated with the latest `main`, ready for pull-request review.**
Committed locally: the proposal (`cea768d3`), the implementation as a WIP commit (`6fb54dbb`), the follow-up `7fd24542`, the merge of
`origin/main` at `13442778` (`50f0cc25`), the integration results (`14c53a8d`), the populated-checklist test (`bcd6a23e`), a second merge of
`origin/main` at `ef253535` (`df55cfed`) and a documentation commit with these figures. Not pushed, no pull request, not merged into GitHub
`main`, not deployed. Results: §11.
Design direction = decisions 1–10, approved 2026-12-12; the §10 checklist was approved separately on 2026-12-13, and the narrow-label
exception (decision 11, DD-032) the same day. §2, §3 and §7 describe the code and the plan as they stood before implementation (baseline
below). R-1 (§9.3) is still not approved. Phase 3 is merged (PR #386, merge commit `4dfeb4abd0a573fef40b589b53580b04f9593c2d`).

**Baseline inspected:** `main` at `4dfeb4ab`, clean working tree, 2026-12-12. This is the single final version of the proposal; it
incorporates the user's approved design direction (decisions 1–10) and supersedes the earlier open-question draft.

**Builds on:** DD-001 (one skill, two profiles), DD-002 (existing system is the foundation), DD-004 and DD-009 (access, form
codes, field edition and Admin/Committee/Manager web-only unchanged), DD-006 (Light stays the default), DD-007/DD-008
(translations prepared; uncertain strings flagged, no reviewer assumed), DD-013 (small-size wordmark principle, no new mark),
DD-014 (running-app screenshots deferred to Phase 9; Phase 3's DD-020 exception does not apply), DD-015 (`primaryText`), DD-018
(service accents never use status hues), DD-022 (label weights 600/500).

**How to cite:** sections §1–§11; findings by ID (A1, A1b, A2, A3, D1, T1, T2, L1, I1, I2); proposed changes P1–P11; acceptance
criteria AC-1 to AC-24; approved decisions 1–11 (§9.1); no open confirmations (§9.2); recommendation R-1 (§9.3); decisions in the log DD-026 to DD-032.

**Reading convention.** **[FACT]** = read in the code or tests on `main` at `4dfeb4ab` (file and line); **[REC]** =
recommendation; **[OPEN]** = unresolved. Contrast figures are design-time calculations from palette hex values, not test evidence.
Screenshots stay deferred to Phase 9: no Phase 4 screenshot is taken, so every visual claim below is a computed value or a widget-test
assertion, not a rendered review.

---

## §1. Scope and summary

**Scope:** A1 one translated sign-out flow for every entry point; A2 phone dashboard header cleanup; A3 translated sheet close
tooltip; D1 responsive threshold audit and a six-site consolidation (the broader policy is a recommendation only, R-1); bottom-bar typography and contrast (T1); the
navigation-owned contrast exceptions Phase 3 assigned here (E2) and the More-sheet part of E7; Menu Hub translations (L1).
**Preserved without change:** Home plus up to three role tabs and More, the Operations/Finance/People hubs, server-driven menu
visibility and form-code checks, route matching, breadcrumbs and active sidebar selection, sidebar collapse, DD-009 access, field APK
eligibility, routes and permissions, Light default and Command deck, English/Hindi/Marathi.

**What the inspection found beyond your first brief (all now decided in §9):**
1. Three duplicate sign-out confirmation-dialog implementations besides the shared helper (`_confirmLogout` in the role dashboards, `_logout` in
   Staff Home, `_signOut` in the Platform Console), and a shared helper that translates none of its four strings (A1, A1b).
2. Phase 3 handed Phase 4 two exceptions: navigation text in `primary` on tints (E2) and the More-sheet accent tiles (E7) (I1, I2).
3. Four untranslated Menu Hub strings (L1).
4. The breakpoint drift is larger than the audit counted: 16 files carry literal thresholds, and eight places recompute the profile
   test instead of calling `isDesktopLayout` (D1).

---

## §2. Findings (confirmed code facts)

### A1 — Sign-out: one shared helper, not translated

| # | [FACT] | Evidence |
|---|---|---|
| 1 | `confirmSignOut(context, ref)` shows an `AlertDialog` ("Sign out?", "You will be returned to the login screen.", Cancel, Sign out) and on confirm calls `ref.read(authProvider.notifier).logout()` | `core/layout/sign_out.dart:7-24` |
| 2 | Desktop account menu uses it | `core/layout/app_shell.dart:573` (item `logout`, `:631-638`) |
| 3 | Phone More sheet uses it | `core/layout/phone_bottom_bar.dart:272-278` |
| 4 | Phone dashboards have a **separate** `_confirmLogout()` with the same four strings and the same `logout()` call; the destructive button is an `ElevatedButton`, not a `FilledButton`; the header icon's tooltip is the literal `'Sign out'` | `features/dashboard/role_dashboards.dart:128-132, 154-173` |
| 5 | The helper never calls `tr`: title, body, `Cancel` and `Sign out` are `const Text('…')` | `core/layout/sign_out.dart:11, 12, 14, 18` |
| 6 | `translations.dart` has `Cancel` (hi रद्द करें / mr रद्द करा) and `Sign out` (hi/mr साइन आउट), but **no** entry for `Sign out?` or `You will be returned to the login screen.` | `core/l10n/translations.dart:224, 232` |
| 7 | No test exercises the dialog, the header icon or the header wordmark (searched `test/` for `logout_rounded`, `Sign out?`, `confirmSignOut`, tooltip `Sign out`). The More sheet's "Sign out" row is asserted only as the last item (`phone_bottom_bar_test.dart:185-187`) and as a member of the account-action set (`role_menu_visibility_test.dart:31`) | `test/` |

**Deliberately different sign-outs, out of scope** [FACT]: unconfirmed forced exits in `change_password_screen.dart:100`,
`biometric_lock_screen.dart:68` and the session-expiry action `app_router.dart:1321` (`onSignInAgain`); per-device sign-outs in
`active_devices_screen.dart` (they end other sessions). They are session and authentication flows; session handling is not touched.

### A1b — Two more duplicate sign-out flows

| [FACT] | Evidence |
|---|---|
| Staff Portal (`StaffHomeScreen`, the field staff home) shows a phone-only header sign-out icon (tooltip literal `'Sign out'`) and its own `_logout()` dialog (`ElevatedButton`; pops first, then calls `logout()`) | `features/staff/presentation/screens/staff_home_screen.dart:65-73, 275-296` |
| The platform console shows `_PlatformAccountMenu` on phones only (`!isDesktopLayout`) with its own `_signOut()` (same strings, `FilledButton`). Its other menu strings (`Account`, `Language`, `Appearance`, `Signed-in devices`, `Sign out`) are literals too | `features/platform/presentation/screens/platform_console_screen.dart:46-47, 194-214, 218-269` |
| A platform admin gets **no** bottom bar (`!user.isPlatformAdmin && showsPhoneBar`), so the More sheet does not exist for them; this account menu is their only phone sign-out | `core/layout/app_shell.dart:211` |
| `userRoleHome` sends a platform admin to the console and never to a `_DashboardShell` dashboard | `core/router/app_router.dart` (`userRoleHome`) |

### A2 — Phone dashboard header

| # | [FACT] | Evidence |
|---|---|---|
| 1 | `_DashboardShell` wraps seven dashboards (Admin 605, Committee 657, Security 724, Resident 836, Office 1023, Manager 1289, Supervisor 1496). On phone widths (`!isDesktopLayout`) its `AppPage.actions` hold a 16 px `DuxWordmark` and a sign-out `IconButton`; on desktop widths the list is empty (sidebar and account menu are the navigation) | `role_dashboards.dart:107-135` |
| 2 | The More sheet already has the 17 px wordmark (first row) and the Sign out row | `phone_bottom_bar.dart:147, 272-278` |
| 3 | **Safety fact:** the Home tab's route is `userRoleHome(user)` for every user, so `showsPhoneBar` is true on every role's dashboard (a platform admin never lands on a `_DashboardShell`). Every phone dashboard therefore has the bar and, through More, Sign out | `app_menu.dart` `phoneTabsFor` (first tab), `phone_bottom_bar.dart` `showsPhoneBar`, `app_shell.dart:208-213` |
| 4 | Phase 2 put the wordmark in this header deliberately: §3.4 (Logo usage, DD-013) lists "phone dashboard app bar" among the ≤ 40 px places that take the text wordmark; §5.1 item 8 and §9 record the 16 px wordmark. DD-013 itself requires the text wordmark at small sizes and forbids an invented mark; it does not require a dashboard-header wordmark | `phases/02-brand-identity.md` §3.4 (line 95), lines 152, 367; DD-013 |
| 5 | Other `DuxWordmark` uses (kept): expanded sidebar (17) and collapsed rail (13) `app_shell.dart:404, 415`; More sheet `phone_bottom_bar.dart:147` | grep |
| 6 | Quick-action chips on dashboards use `Icons.logout_rounded` for "Check Out" (`role_dashboards.dart:773, 1317, 1527`): **not** sign-out. Tests must scope to the app bar | grep |

### A3 — Sheet close tooltip

| [FACT] | Evidence |
|---|---|
| `showAppSheet` on desktop widths opens a right-hand side panel with a close `IconButton` whose tooltip is the literal `'Close'` | `core/layout/app_sheet.dart:54-59` |
| On phone widths it opens a bottom sheet with no close button, so A3 affects desktop widths only | `core/layout/app_sheet.dart:22-31` |
| `Close` already has Hindi (बंद करें) and Marathi (बंद करा) | `translations.dart:435` |
| It is the only `tooltip: 'Close'` in `lib/`. 84 files call `showAppSheet`. No test file references `showAppSheet` | grep |

### D1 — Responsive thresholds

Full verified inventory: §3. Headline [FACT]: one app-level breakpoint (`kDesktopBreakpoint = 1024`, `app_shell.dart:24`), one content cap
(`kContentMaxWidth = 1600`, `:27`); `isDesktopLayout` is called in 53 files (111 calls); eight places recompute the same condition
with `MediaQuery.sizeOf(context).width >= kDesktopBreakpoint` instead of calling it.

### T1 — Bottom-bar typography (deferred from Phase 3)

| [FACT] | Evidence |
|---|---|
| The bar label is a literal `TextStyle`: 11.5, height 1.2, weight 700 selected / 500 unselected, colour `primary` selected / `textSecondary` unselected. Bar height 68; the bar's own text scale is clamped to 1.15; `labelBehavior: alwaysShow`; indicator `primary` at 14% | `phone_bottom_bar.dart:62-83` |
| Phase 3 left four literal sizes in this file and assigned them to Phase 4: 11.5 (label), 12.5 (sheet heading), 15 (signed-in name), 12.5 (role and society line) | `phases/03-design-system.md` §13 criterion 7 table; `phone_bottom_bar.dart:80, 130, 154, 158` |
| Existing Phase 3 roles (no new token): `labelSmall` 12 / 1.3 / 600 / +0.2 / `textSecondary`; `labelMedium` 13 / 1.2 / 600; `bodySmall` 13 / 1.4 / 400 / `textSecondary`; `bodyMedium` 15 / 1.45 / 400. Rule: no text below 12 px in `core/theme/` and `shared/widgets/` | `app_theme.dart:268-275`; Phase 3 §4.7 |
| `phone_bar_layout_test.dart` already pins: five labels incl. "Complaints" on one line at text scale 1.0, 1.3 and 1.6, bar ≤ 90 px tall (not in your list, but it is the guard for this change) | `test/phone_bar_layout_test.dart:32-67` |
| Hindi and Marathi bundle only weights 400 and 600, so 500 and 700 render as 400 and 600 | DD-022 |

### T2 — Other literal sizes in the shell (recorded, not in scope)

[FACT] `app_shell.dart` has 9 literal text sizes (lines 239, 371, 419, 493, 541, 586, 645, 652, 657) plus two `DuxWordmark` sizes;
`menu_hub_screen.dart:133` has one (13.5). Phase 3's criterion covered only `core/theme/` and `shared/widgets/`. The two 11.5 px lines
(`app_shell.dart:419, 657`) are below the 12 px rule. They stay a **Phase 8 follow-up** (decision 7 names only the four bar literals).

### L1 — Menu Hub strings untranslated

[FACT] `menu_hub_screen.dart:35` (title fallback `Screens`), `:37` (`Nothing here`), `:47` (`Nothing here for your role`), `:48` (`Ask the
society office if you need access to more screens`) have no entry in `translations.dart`. `AppPage` and `AppEmptyState` translate their
text through `tr`, so Hindi and Marathi users see English. `Search screens` and `No screen matches` are translated (`:207-208`).

### I1 — Phase 3 exception E2: navigation text in `primary` on tints

| [FACT] | Where | Today | `primaryText` (design-time) |
|---|---|---|---|
| Sidebar active item and hovered item **text** (the icon keeps `primary`: a graphic, ≥ 3:1) | `app_shell.dart:457-495` (text colour `:495`) | `primary` on `primarySoft`: 4.22:1 | 5.45:1 on `primarySoft` |
| "← Dashboard" strip text (arrow icon keeps `primary`) | `app_shell.dart:236-239` | `primary` on the canvas: 4.43:1 | 5.72:1 |
| Account avatar initial | `app_shell.dart:645` | `primary` on `primarySoft`: 4.22:1 | 5.45:1 |
| Phone bar selected label (on the bar surface, `cardBg`) | `phone_bottom_bar.dart:79-83` | `primary`: 4.83:1 | 6.24:1 |

Command deck: `primaryText` equals `primary` (`#22D3EE`), so the deck does not change (8.24:1 on deck `primarySoft`). Only Light changes
(`#0057D9` instead of `#0066FF`). Hover composites (`hoverFill` at 70/75%) are not computed here; the tests compute them from rendered values.
**Not verified:** the phone bar's selected *icon* colour comes from Flutter's `NavigationBar` default (no `navigationBarTheme` in
`app_theme.dart`); its contrast is measured in a test before any claim (§7). `menu_architecture_test.dart:279-281` asserts the selected
sidebar entry's text colour is `AppTheme.primary`; this is the one existing assertion decision 8 allows to change (§6.3).

### I2 — Phase 3 exception E7: More-sheet accent tiles

| [FACT] | Evidence |
|---|---|
| The More sheet's account rows use `kAccents` directly: Language `[1]` violet, Switch society `[2]` teal, **Appearance `[3]` amber**, **Help `[5]` green**, Signed-in devices `[6]` indigo, **Sign out `[7]` coral** | `phone_bottom_bar.dart:223-273` |
| `accentFor(key)` hashes the label to a slot and returns the Phase 3 service override for slots 3, 4, 5, 7 (sky, fuchsia, slate, purple) | `shared/widgets/premium.dart:30-48` |
| `AccentBadge` takes only a gradient accent; it has no error variant | `premium.dart:57-82` |
| An existing pattern for an error-tone tile exists in shared code: `errorSoft` fill with an `error` icon | `shared/widgets/app_widgets.dart:131, 212` |

[FACT, my calculation using the same hash as `accentFor`]: `accentFor('Appearance')` returns slot 4, **fuchsia**; `accentFor('Help')` returns slot 1,
**violet** (the same violet as Language). Design-time contrast of the error icon on the `errorSoft` tile: Light 4.85:1, deck 6.38:1.
Feature-owned `kAccents[3]/[5]/[7]` uses (`resident_dues_card.dart:66`, `my_bills_screen.dart:166`, `my_ledger_screen.dart:146`) stay
**Phase 7**. Phase 3's E7 wording mentions an "AI assistant" row; the More sheet has none, so nothing is proposed for it.

---

## §3. D1 verified inventory (every width condition found, 2026-12-12)

**How it was verified.** Searches over `mobile/lib` (no code has changed since `4dfeb4ab`):
(a) every comparison of `…width`, `maxWidth`, `minWidth`, `kDesktopBreakpoint` against a 3–4 digit literal or the constant;
(b) every `MediaQuery.sizeOf(context).width` and `MediaQuery.of(…).size`: 15 window-width decision sites, no `MediaQuery.of(…).size`;
(c) every `LayoutBuilder`: 21 sites, each accounted for below (W10–W13, F3, F4, F6–F8, F10–F18, plus `typeahead_field.dart:142` and
`app_widgets.dart:198`, which use the box for sizing/scrolling and compare no width);
(d) `isWide/isNarrow/isCompact/isTablet/isPhone/isMobile` variables: none; `OrientationBuilder`: none; `Orientation.`: 2, both
`DeviceOrientation` locks in `main.dart:36-37`; `shortestSide`: 1, canvas geometry in `agent_hud.dart:342`; `FractionallySizedBox`: 1, a ratio.
Not listed individually: `maxWidth: <number>` caps (78 lines: they limit width, they do not switch layout) and extent-based grids
without a threshold (`maxCrossAxisExtent`: menu hub 190; dashboards 280 ×5 and 130; staff home 280). The Phase 1 audit counted "13 files";
I cannot reconstruct its search, so today's 16 files are not a diff against it.

**Legend.** *Source:* **W** = window width (`MediaQuery`), **P** = parent constraints (`LayoutBuilder`), **p** = a width passed in by the
parent. *Class:* **S** = shell/profile, **L** = a later phase. *Treatment:* **C** = consolidate onto `isDesktopLayout` (approved for the six
shared sites), **K** = keep as is, **D** = document only, **R** = candidate to follow the component's own width in its phase.

### §3.1 Window-width decisions (15)

| ID | File:line | Condition | Affects | Why it exists | Class | Treatment | Risk |
|---|---|---|---|---|---|---|---|
| W1 | `core/layout/app_shell.dart:29-30` | `width >= 1024` | The whole shell (`isDesktopLayout`) | The one app-level profile switch (DD-001) | S | **K** (definition) | none |
| W2 | `shared/widgets/app_form.dart:79` | `>= kDesktopBreakpoint` | `AppFormPage` gutter 32/16 | Profile decision, recomputed | S | **C** | none: identical expression |
| W3 | `app_form.dart:547` | `>= kDesktopBreakpoint` | `AppFormSheet` header padding (panel close button) | Panel vs bottom sheet | S | **C** | none |
| W4 | `app_form.dart:701` | `>= kDesktopBreakpoint` | `SettingsColumn` gutter | Profile decision | S | **C** | none |
| W5 | `app_form.dart:811` | `>= kDesktopBreakpoint` | `AppPage`: desktop header vs phone `Scaffold` | Profile decision | S | **C** | none |
| W6 | `shared/widgets/app_data_table.dart:421` | `>= kDesktopBreakpoint` | `HeaderActionButton` right padding 0 vs 24 | 24 clears a phone app bar's edge | S | **C** | none |
| W7 | `shared/widgets/auth_page.dart:46` | `>= kDesktopBreakpoint` | Sign-in/OTP pages: two-panel vs phone | Profile decision | S | **C** | none (layout unchanged; no auth logic touched) |
| W8 | `app_data_table.dart:436` | `width < 600` | `AppBarTextAction`: icon only vs icon + label | An app-bar action must not squeeze the title | L | **K** | low |
| W9 | `shared/widgets/app_widgets.dart:36-38` | `width < 840` (default; callers may pass another), content cap 720 (asset detail passes 820) | `ResponsiveBody`, about 70 call sites | Reading width for mobile-first lists/forms on wide windows; skipped inside `AppPage` (`insideAppPage`) | L | **K**, **D** | high if touched; not touched |
| F1 | `features/society_settings/…/society_settings_screen.dart:19` | `>= kDesktopBreakpoint` | Page gutter 32/0 | Profile decision | 7 | **C** in Phase 7 (not in the approved six) | none |
| F2 | `society_settings_screen.dart:673` | `< kDesktopBreakpoint` | Save button full width on phones | Profile decision | 7 | **C** in Phase 7 | none |
| F5 | `features/accounts/…/accounts_screen.dart:170` | `width < 600` | Short money format in phone tiles | A full figure does not fit a narrow tile | 7 | **R** (should follow the tile) | low |
| F19 | `features/assistant/…/help_assistant_screen.dart:36` | `width >= 480` | App bar: "User manual" label vs icon | App-bar action must not squeeze the title | 7 | **K** | none |
| F20 | `help_assistant_screen.dart:482-484` | `0.9 × width`, capped at 680 | Chat bubble max width | A ratio cap, not a breakpoint | 7 | **K** | none |
| F21 | `features/vendor/…/procurement_widgets.dart:200` | `width < 500` → 120 else 170 | Detail-row label column | Label width; inside a 520 px side panel it should follow the panel | 7 | **R** | low |

### §3.2 Parent-constraint decisions (19)

| ID | File:line | Condition | Affects | Why it exists | Phase | Treatment | Risk if changed |
|---|---|---|---|---|---|---|---|
| W10 | `shared/widgets/app_widgets.dart:616-617` | `maxWidth >= 600`, then `(maxWidth ~/ 220).clamp(2, 4)` | `KpiGrid` columns | Two per row on phones, up to four where the width allows | shared | **K** | none |
| W11 | `shared/widgets/app_form.dart:355-356` | `maxWidth >= 860` | `FormSection`: heading beside fields vs stacked | 260 + 40 px heading plus two field columns | shared | **K** | none |
| W12 | `app_form.dart:396` | `maxWidth >= 520` | `FormGrid`: `columns` vs one | Two fields need about 250 px each | shared | **K** | none |
| W13 | `shared/widgets/role_matrix.dart:143` | `maxWidth < 600` | Role matrix compact mode | Frozen role column plus form columns must fit | shared | **K** | none |
| F3 | `features/dashboard/admin_overview.dart:223` | `maxWidth >= 860 && !hero` | Collection card beside attention card | Two cards need about 430 px each | 5 | **K** | medium |
| F4 | `admin_overview.dart:548` | `maxWidth >= 720` | Collection ring (280) beside the society map | 280 + 24 + map | 5 | **K** | medium |
| F6 | `features/accounts/…/accounts_screen.dart:543` | `>= 900 → 4, >= 520 → 2, else 1` | `BooksGrid` columns | Tile content fit | 7 | **K** | none |
| F7 | `…/bank_reconciliation_statement_screen.dart:577` | `maxWidth >= 720` | Entries and rows panels side by side | Two panels | 7 | **K** | none |
| F8 | `…/financial_report_screen.dart:146` | `maxWidth >= 980 && sides == 2` | Report sides side by side | Two sides need about 490 px each | 7 | **K** | none |
| F9 | `…/financial_report_screen.dart:250-251` | `width >= 430` (a width passed in, **p**) | Prior-year column; amount width 112/96 | A second amount column needs room | 7 | **K** | none |
| F10 | `…/financial_report_screen.dart:347-348` | `maxWidth < 500`, then `>= 150 + amountW × columns` | Amount width 96/118; whether columns fit | Content fit (computed) | 7 | **K** | none |
| F11 | `…/voucher_form_screen.dart:614` | `maxWidth < 460` | Voucher line: ledger and amount stacked | Ledger chooser needs width | 7 | **K** | none |
| F12 | `features/maintenance_billing/…/bill_planner_panel.dart:392` | `maxWidth >= 520` | All period columns vs one | Content fit | 7 | **K** | none |
| F13 | `features/governance/…/committee_screen.dart:76` | `maxWidth > 720` | Member cards in one or two columns | Card width | 7 | **K** | none |
| F14 | `features/staff/…/paper_sheet_entry_screen.dart:281` | `maxWidth < 520` | Date button under the name | The code comment: the date button would squeeze the name | 7 | **K** | none |
| F15 | `features/accounts_agent/…/accounts_agent_dashboard_screen.dart:73` | `maxWidth > 560` | Hero core 96 vs 72 | Content fit | 7 | **K** | none |
| F16 | `…/accounts_agent_dashboard_screen.dart:117` | `maxWidth > 700 → 3 else 2` | Finding stat tiles | Content fit | 7 | **K** | none |
| F17 | `…/accounts_agent_dashboard_screen.dart:131` | `> 700 → 3, > 420 → 2, else 1` | Command tiles | Content fit | 7 | **K** | none |
| F18 | `features/accounts_agent/…/compliance_hub_screen.dart:105` | `> 760 → 3, > 480 → 2, else 1` | Section tiles | Content fit | 7 | **K** | none |

### §3.3 What the inventory says

[FACT] 34 conditions: **15 read the window**, **19 read parent constraints** (one of them, F9, a width handed down). The window ones are: the
profile decision itself (W1) and its eight recomputations (W2–W7 in shared code, F1–F2 in a feature file); window-level facts that are
legitimate (W9 reading-width cap, F20 bubble ratio); and four content decisions that really depend on the space a component is given
(W8, F5, F19, F21). No threshold is wrong today. They differ because each fits its own content. The one inconsistency to remove is the
profile decision being recomputed.

### §3.4 Responsive policy — **RECOMMENDATION, not an approved decision** (R-1)

Decision 5 approves only the six substitutions below. This policy is my recommendation for later phases. It is not approved, it does not
authorize editing `responsive-guidelines.md` during Phase 4 implementation, and it needs separate approval.

1. **App-level profile = `isDesktopLayout(context)`** (1024): shell, theme density, sidebar vs bar, table vs cards, panel vs bottom sheet,
   gutters. Do not compare the window width to `kDesktopBreakpoint` directly.
2. **A component adapts to the space it is given:** `LayoutBuilder` and the parent's `maxWidth`, not the window width, inside a page or panel.
3. **Local thresholds are allowed when the content needs them** (W10–W13, F3–F18 stay). Each should say in a comment what needs the width;
   they are not app breakpoints and must not be reused as one.
4. **Window width stays legitimate for window-level facts only:** the profile, the reading-width cap (`ResponsiveBody`, W9), and app-bar
   actions on the window's edge (W8, F19).
5. **No new global breakpoint**; 1024 and 1600 unchanged; no tablet profile (600–1023 keeps the phone profile, as today).
6. A new threshold needs a content reason in its proposal and a test at threshold ±1 px.

**Approved code action (decision 5), independent of the policy above: only W2–W7**, the six identified comparisons, become `isDesktopLayout(context)`. No value changes, no
new breakpoint, no responsive redesign. F1 and F2 (a feature file) wait for Phase 7. Rule 3's "comment what needs the width" is documentation
for later phases, not an edit to feature files now.

---

## §4. Proposed changes (each maps to a finding and an approved decision)

| ID | Change | Finding | Decision | Profile |
|---|---|---|---|---|
| **P1** | `confirmSignOut` translates all four strings with `ctx.tr(...)`; keep `logout()`, the `FilledButton` in `AppTheme.error`, and `Navigator.pop(ctx, true/false)` unchanged; add the two missing keys | A1 | 1, 4, + corrections | both |
| **P2** | Delete `_confirmLogout` from `_DashboardShell` | A1 | 1 | phone |
| **P3** | Remove the `DuxWordmark` and the sign-out `IconButton` from `_DashboardShell`'s phone `AppPage.actions` (list becomes empty). Wordmark stays in the More sheet, the sidebar and the rail | A2 | 3 | phone |
| **P4** | `showAppSheet`'s desktop close button: `ctx.tr('Close')` (existing key) | A3 | corrections | desktop |
| **P5** | `PhoneBottomBar` label from `labelSmall` (12 / 1.3 / 600, +0.2): selected `copyWith(color: primaryText)` at 600; unselected `textSecondary` at 500. Keep: 1.15 clamp, `alwaysShow`, one-line labels, height 68 (re-checked), indicator, shape, tabs | T1, I1 | 6, 7, 8 | phone |
| **P6** | Convert the other three deferred literals in `phone_bottom_bar.dart` to existing roles (table in §4.1) | T1 | 7 | phone |
| **P7** | Staff Home: **keep** the phone header sign-out icon (phone widths only), call `confirmSignOut(context, ref)`, delete `_logout`; tooltip `context.tr('Sign out')` (approved under decision 2, existing key). Platform Console: `_PlatformAccountMenu` calls `confirmSignOut`; delete `_signOut`; its menu entry stays | A1b | 1, 2 | phone |
| **P8** | Replace W2–W7 with `isDesktopLayout(context)` (identical behaviour) | D1 | 5 | both |
| **P9** | E2: `primaryText` for the **text** of the sidebar active/hovered item, the "← Dashboard" strip and the avatar initial (`app_shell.dart:495, 239, 645`); icons stay `primary`; one existing assertion updated (§6.3) | I1 | 8 | both |
| **P10** | E7, More sheet only: Appearance and Help badges use `accentFor('Appearance')` and `accentFor('Help')`; Sign out's tile is an `errorSoft` rounded square with an `error` icon: the proposed implementation of the approved semantic error treatment (existing pattern in `app_widgets.dart:131, 212`; no new component, colour or token). Translations for the Menu Hub strings and the sign-out dialog (§4.2) | I2, L1, A1 | 8, 9, 10 | phone |
| **P11** | The phone bar reads `Vendor Bill` for the `vendor_bills` tab (one entry in `_tabLabels`, the existing short-label map), with draft Hindi and Marathi. The feature stays `Vendor Bills` everywhere else; menu item, form code, route and access unchanged | T1 (found in review, §11.5) | 11 | phone |

### §4.1 Typography mapping for `phone_bottom_bar.dart` (decisions 6 and 7; existing roles only)

| Line | Today | Proposed role (`Theme.of(context).textTheme.X!.copyWith(…)`, the Phase 3 convention) | Change |
|---|---|---|---|
| 80 (bar label) | 11.5 / 1.2 / 700 sel., 500 unsel. | `labelSmall` (12 / 1.3 / 600 / +0.2); selected `color: primaryText`; unselected `fontWeight: w500` | +0.5 px, line height up; weight 700 → 600 |
| 130 (sheet section heading, "Account") | 12.5 / 700 / `textSecondary` | `labelSmall` (12 / 600 / `textSecondary`) | −0.5 px; 700 → 600 |
| 154 (signed-in name) | 15 / 700 | `bodyMedium` (15 / 1.45) `copyWith(fontWeight: w700)` | line height only |
| 158 (role and society line) | 12.5 / `textSecondary` | `bodySmall` (13 / 1.4 / 400 / `textSecondary`) | +0.5 px |

**Why these roles.** Each is the closest existing Phase 3 role by size and purpose: the bar label and the sheet heading are small labels
(`labelSmall`); the user's name is body text in the standard 15 px size, kept bold (`bodyMedium` plus `fontWeight`); the role/society line is
secondary body text (`bodySmall`, already `textSecondary`). The only size changes are +0.5 px (lines 80, 158) and −0.5 px (line 130); line
154's name keeps 15 px. All four literals become existing roles, no `fontSize` literal remains in the file's text styles, and **no new
typography token is required**. The `DuxWordmark(fontSize: 17)` at line 147 is a wordmark size, not a text-role literal, and is unchanged.
Decision 7 approved the conversion to existing roles; this table is the proposed mapping and is reviewed with the implementation checklist.

### §4.2 Translation review register (DD-008; every entry is an unreviewed draft)

All entries below are **drafts for native-speaker review**. No reviewer has been appointed; none is claimed reviewed. At implementation
each is added to `translations.dart` under a `// DRAFT: needs native review (DD-008)` comment. Existing keys (`Cancel`, `Sign out`, `Close`,
`More`, `Search screens`, `No screen matches`) are reused as they are.

| English (key) | Hindi (draft) | Marathi (draft) | Source | Confidence |
|---|---|---|---|---|
| `Sign out?` | साइन आउट करें? | साइन आउट करायचे? | sign-out dialog | medium (follows existing `Sign out` = साइन आउट) |
| `You will be returned to the login screen.` | आपको लॉगिन स्क्रीन पर वापस भेज दिया जाएगा। | तुम्हाला लॉगिन स्क्रीनवर परत नेले जाईल. | sign-out dialog | medium |
| `Screens` | स्क्रीन | स्क्रीन | Menu Hub title fallback | medium |
| `Nothing here` | यहाँ कुछ नहीं है | येथे काहीही नाही | Menu Hub empty state | medium |
| `Nothing here for your role` | आपकी भूमिका के लिए यहाँ कुछ नहीं है | तुमच्या भूमिकेसाठी येथे काहीही नाही | Menu Hub denied state | medium |
| `Ask the society office if you need access to more screens` | अधिक स्क्रीन चाहिए तो सोसाइटी कार्यालय से पूछें | अधिक स्क्रीन हव्या असल्यास सोसायटी कार्यालयाला विचारा | Menu Hub denied hint | low (check "society office" against existing office terms) |
| `Vendor Bill` | विक्रेता बिल | विक्रेता बिल | phone bar tab (decision 11, DD-032) | medium |

---

## §5. File-level scope

| # | File | Change | Finding |
|---|---|---|---|
| 1 | `mobile/lib/core/layout/sign_out.dart` | P1 | A1 |
| 2 | `mobile/lib/core/l10n/translations.dart` | six new keys (§4.2) | A1, L1 |
| 3 | `mobile/lib/features/dashboard/role_dashboards.dart` | P2, P3; drop imports that become unused (`DuxWordmark`; `authProvider` and the `desktop` flag only if unused elsewhere in the file) | A1, A2 |
| 4 | `mobile/lib/core/layout/app_sheet.dart` | P4 | A3 |
| 5 | `mobile/lib/core/layout/phone_bottom_bar.dart` | P5, P6, P10 (More-sheet accents and Sign out tile) | T1, I1, I2 |
| 6 | `mobile/lib/core/layout/app_shell.dart` | P9 (three text colours only) | I1 |
| 7 | `mobile/lib/features/staff/presentation/screens/staff_home_screen.dart` | P7 | A1b |
| 8 | `mobile/lib/features/platform/presentation/screens/platform_console_screen.dart` | P7 | A1b |
| 9 | `mobile/lib/shared/widgets/app_form.dart` (4 sites), `app_data_table.dart` (1), `auth_page.dart` (1) | P8 | D1 |
| 10 | `mobile/lib/core/navigation/app_menu.dart` (one `_tabLabels` entry only) | P11 | T1 |

**Tests (extend existing files):** `phone_bottom_bar_test.dart`, `menu_architecture_test.dart` (one assertion change, §6.3), `role_menu_visibility_test.dart`,
`dashboard_accessibility_test.dart`, `dashboard_states_test.dart`, `phone_bar_layout_test.dart`, `localization_test.dart`, `shared_widgets_translate_test.dart`,
`menu_hub_test.dart`, `app_form_test.dart`, `mobile/test/role_home_test.dart` (Staff Home tests: this file pumps `StaffHomeScreen`),
`mobile/test/auth_page_test.dart` (`AuthPage` breakpoint tests at 1023.5 and 1024, required by AC-15); Platform Console cases go into
`dashboard_states_test.dart` (it has a Platform console group); a new test file would need your approval.

**Unchanged by design:** `app_menu.dart` apart from the one `_tabLabels` entry (decision 11), `route_access.dart`, `app_router.dart`, `edition.dart`, `main.dart`, `app_theme.dart`,
`design_tokens.dart`, `premium.dart`, `menu_hub_screen.dart` (its strings reach `tr` through `AppPage`/`AppEmptyState`), `society_settings_screen.dart`, auth and
session code, backend, API, database, permissions, deployment and Railway configuration.

---

## §6. Tests and acceptance criteria

No screenshots (DD-014; Phase 3's DD-020 exception does not apply; no staging requirement is added). Tests use no network and no
production data. Both looks: `AppTheme.look = AppLook.deck`, reset in `tearDown` (as `app_look_test.dart` does).

### §6.1 Proposed tests

| Area | Test (extend) | Asserts |
|---|---|---|
| Shared sign-out (A1) | `phone_bottom_bar_test.dart`: More → Sign out | Dialog shows title, body, Cancel, Sign out; Cancel keeps the session and does not call `logout`; confirm calls `logout` once |
| | `menu_architecture_test.dart` desktop harness (1400): account menu → Sign out | The same dialog and outcomes, through one shared finder helper so any difference fails |
| | `role_home_test.dart`, Staff Home (phone width): header sign-out icon → same shared confirmation dialog, translated tooltip; at 1440 the icon is absent | Same dialog and outcomes; tooltip is translated |
| | Platform Console: phone account menu → Sign out | Same dialog and outcomes |
| Header (A2) | `dashboard_accessibility_test.dart` / `dashboard_states_test.dart` at 390, 1023, 1024, 1440 | No sign-out button and no `DuxWordmark` in the app bar of each `_DashboardShell` dashboard (finder scoped to the `AppBar`; the Check Out chip's `logout_rounded` must not count); the title is present; sidebar wordmark present at ≥ 1024 (`menu_architecture_test.dart:308-337`); More sheet wordmark present (`phone_bottom_bar_test.dart:182`) |
| Safety (A2) | `phone_bottom_bar_test.dart`, table-driven | For resident, security, field staff, security supervisor, committee, manager, admin and office home: `showsPhoneBar(tabs, menu, userRoleHome(user))` is true. Platform admin: no bar, console account menu offers Sign out |
| Localized dialog (A1) | `localization_test.dart` + a dialog test | New keys exist with non-empty `hi` and `mr`; the dialog shows Hindi and Marathi; Marathi at 390 and 1.3× text: no overflow |
| Sheet tooltip (A3) | `shared_widgets_translate_test.dart` | At 1440 the close tooltip is `Close` / `बंद करें` / `बंद करा`; at 390 the bottom sheet is unchanged |
| Typography (T1) | `phone_bar_layout_test.dart` | Labels one line at 1.0/1.3/1.6 in en, hi, mr; bar ≤ 90 px; label size ≥ 12 and resolved from `labelSmall`; selected vs unselected differ in weight and colour; effective scale ≤ 1.15; the other three literals resolve to the §4.1 roles (no `fontSize` literal left in the file's text styles); both looks |
| Contrast (I1) | `menu_architecture_test.dart`, `phone_bottom_bar_test.dart` | From rendered theme values, both looks (deck composited over the backdrop): sidebar selected and hovered text on its fill, "← Dashboard" strip text on its surface, avatar initial on `primarySoft`, bar label on the bar surface are all ≥ 4.5:1; the selected bar icon is measured (C-5) |
| More-sheet accents (I2) | `phone_bottom_bar_test.dart` | Appearance and Help badges equal `accentFor('Appearance')` / `accentFor('Help')` and are not amber, green or coral (`kAccents[3]/[5]/[7]`); the Sign out tile is `errorSoft` with an `error` icon, ≥ 3:1, both looks; the row text stays `error` |
| Widths (D1) | `menu_architecture_test.dart`, `phone_bottom_bar_test.dart` | At 1023 the phone frame and bar show, no sidebar; at 1024 and 1440 the sidebar, top bar and breadcrumbs show and no bar; 390 phone bar |
| Transition (D1) | `menu_architecture_test.dart` | Resizing 1023 → 1024 → 1023 in one session keeps the route, the sidebar collapsed state and group toggles; no exception |
| Consolidation (P8) | existing form/page tests, `app_form_test.dart` | Behaviour at 1023.5 and 1024 unchanged for `AppPage`, `AppFormPage`, `AppFormSheet`, `SettingsColumn`, `HeaderActionButton`, `AuthPage`; `FormSection`/`FormGrid` still switch on their own `maxWidth` inside a 520 px panel at a 1440 window |
| Hub strings (L1) | `menu_hub_test.dart` | The empty and denied states and the title fallback show Hindi and Marathi |
| Preservation | existing: `phone_bottom_bar_test.dart:20-62`, `menu_architecture_test.dart`, `role_menu_visibility_test.dart`, `menu_hub_test.dart` | Unchanged and passing: tabs per role, hubs, menu visibility, breadcrumbs, active selection, sidebar collapse |
| Narrow phone labels (P11) | `phone_bar_layout_test.dart`, `phone_bottom_bar_test.dart`, `localization_test.dart` | Every role's tab set at 390 and 411 px, en/hi/mr, both looks, 1.0/1.3/1.6 with the shipped fonts: one line, inside its own tab, `labelSmall`, cap 1.15, bar ≤ 90 px, no exception. Accounts Entry tabs read Home, Accounts, Vendor Bill, Notices; the menu item and More search still say Vendor Bills; route unchanged |

### §6.2 Acceptance criteria (checkable)

- **AC-1** `confirmSignOut` renders all four strings in English, Hindi and Marathi; no `const Text('…')` remains in `sign_out.dart`.
- **AC-2** The three duplicate confirmation-dialog implementations are gone: no `_confirmLogout` in `features/dashboard/role_dashboards.dart`, no `_logout` in `features/staff/presentation/screens/staff_home_screen.dart`, and no `_signOut` in `features/platform/presentation/screens/platform_console_screen.dart` (a check scoped to those three files only; no repository-wide grep). The intended entry points (desktop account menu, More sheet, Staff Home icon, Platform Console menu) all call the shared `confirmSignOut()`.
- **AC-3** Every entry point (desktop menu, More sheet, Staff Home icon, Platform Console menu) opens the same dialog and calls `logout()` exactly once on confirm and never on Cancel; `auth_provider.dart` unchanged.
- **AC-4** On a phone-width dashboard (390 and 1023) the `_DashboardShell` app bar has no `DuxWordmark` and no sign-out button; the title is the heading.
- **AC-5** `DuxWordmark` remains in the sidebar (expanded and collapsed) and in the More sheet.
- **AC-6** Staff Home keeps its phone-width sign-out icon, and its tooltip is translated through the existing `Sign out` key (English, Hindi, Marathi); the platform console keeps its account menu entry.
- **AC-7** For every role home the phone bar shows and More → Sign out is reachable (test); platform admin keeps the console menu.
- **AC-8** The desktop side panel's close tooltip is translated; phone bottom sheet, panel width, barrier and dismissal unchanged.
- **AC-9** The bar label resolves from `labelSmall`; the other three literals resolve to the §4.1 roles; ≥ 12 px; one line at 1.0/1.3/1.6 in en/hi/mr; bar ≤ 90 px; 1.15 clamp intact; no new typography token.
- **AC-10** Selected label uses `primaryText` (DD-015); every label colour ≥ 4.5:1 on the bar surface in both looks.
- **AC-11** E2: the four text sites of §2 I1 resolve to `primaryText` and are ≥ 4.5:1 in both looks; the icons keep `primary`; the deck is visually unchanged.
- **AC-12** E7 (More sheet only): Appearance and Help use `accentFor`; Sign out uses the `errorSoft`/`error` tile; no new colour, token or shared component; feature-owned E7 uses are untouched.
- **AC-13** Tab lists, routes, hubs, menu visibility, form codes and access are identical to `main`; `git diff` shows no change in `app_menu.dart`, `route_access.dart`, `app_router.dart`, `edition.dart`. **Amended 2026-12-13 (decision 11):** `app_menu.dart` may differ by the one `vendor_bills` entry in `_tabLabels`; that tab's bar label is the only tab-list difference.
- **AC-14** No literal width threshold value changes; `kDesktopBreakpoint` is 1024 and `kContentMaxWidth` 1600; no new breakpoint constant.
- **AC-15** No `>= kDesktopBreakpoint` / `< kDesktopBreakpoint` comparison remains in `core/` or `shared/` outside `app_shell.dart`; tests at 1023.5 and 1024 pass. (`society_settings_screen.dart` is a Phase 7 item.)
- **AC-16** The §3 inventory is in this document with results. `responsive-guidelines.md` is **not** edited unless R-1 is separately approved.
- **AC-17** All six new translation keys exist with non-empty `hi` and `mr`, each under a DD-008 "needs native review" comment; no document claims them reviewed. Decision 11 adds a seventh key, `Vendor Bill`, under the same rule.
- **AC-18** The four Menu Hub labels (`Screens`, `Nothing here`, `Nothing here for your role`, `Ask the society office…`) show in Hindi and Marathi.
- **AC-19** Exactly one existing assertion changes (§6.3); no assertion is removed or weakened.
- **AC-20** `flutter analyze --no-fatal-infos` shows no new warning or error (read the output with a filter that also matches lines that start without spaces: Phase 3's CI failure was an unused-import warning my filter had hidden); `flutter test` passes; `flutter build web --release --dart-define=API_BASE_URL=http://localhost:8000/api/v1` builds; `git diff --check` is clean.
- **AC-21** Light and Command deck both covered for the A1, A2, T1, I1 and I2 tests.
- **AC-22** The two 34 px staff-list strips (`staff_list_screen.dart` lines 179 and 202) remain recorded as Phase 7 follow-ups; no feature file other than `role_dashboards.dart`, `staff_home_screen.dart` and `platform_console_screen.dart` changes.
- **AC-23** No Phase 4 screenshot is taken; the results section says plainly that no rendered review was done.
- **AC-24** The Phase 3 analyzer figure reads 586 infos, 0 warnings, 0 errors in every document (a documentation correction, made on this branch).

### §6.3 The one assertion change (decision 8, E2)

| Item | Detail |
|---|---|
| File and line | `mobile/test/menu_architecture_test.dart:279-281`, the `selected()` helper: `return text.style?.color == AppTheme.primary;` |
| Change | `AppTheme.primary` → `AppTheme.primaryText` |
| Reason | E2: text in `primary` on `primarySoft` is 4.22:1 (< 4.5). The selected sidebar entry's text moves to `primaryText` (DD-015). The helper's purpose, "the selected entry is drawn in the accent colour, an unselected one is not", is unchanged; the six tests that use it keep their meaning |
| Looks | In the deck `primaryText == primary`, so the same assertion holds in both looks; the new contrast tests (§6.1) cover both |
| Not changed | Every other assertion in the six files of the brief and in `phone_bar_layout_test.dart`; none removed or weakened |

---

## §7. Risks and dependencies

| Risk | Mitigation |
|---|---|
| **Sign-out is harder to find on phones for roles other than field staff.** Today a header icon is one tap; after P3 it is More → scroll to the Account section (`phone_bottom_bar_test.dart:185` has to drag it into view). Staff Home keeps its icon (decision 2) | This is the intended effect of decision 3. Staff Home's icon is deliberately kept, so field staff keep one tap; the other phone dashboards do not. That inconsistency is deliberate |
| Removing the header wordmark takes the only DuxOS text off the phone dashboard page (it remains in More, the sidebar, sign-in and splash) | Decision 3; supersedes Phase 2 §3.4's phone-dashboard placement (§9.1). DD-013 stays in force |
| Shared dialog's destructive button is a `FilledButton`; dashboards and Staff Home used an `ElevatedButton`. Small visual change | Decision 4; no new style |
| Bar label: 12 px at height 1.3 is 15.6 px of line against 13.8 px today (about 1.8 px taller); at the 1.15 clamp the label reaches 13.8 px. Could overflow the 68 px bar or wrap "Complaints" in Hindi/Marathi | `phone_bar_layout_test.dart` extended first; if it fails, the proposal is revised, not the test |
| E2 changes Light's selected-navigation text from `#0066FF` to the slightly deeper `#0057D9` in the sidebar, strip, avatar initial and bar label. No screenshot until Phase 9 | Computed and tested contrast; the deck is unchanged (`primaryText == primary`) |
| After P10, **Help and Language are both violet** (`accentFor('Help')` is slot 1; Language uses `kAccents[1]`), and Appearance becomes fuchsia | Cosmetic; Language, Switch society and Signed-in devices are outside decision 8 and unchanged; say if you want them aligned |
| Sign out's tile is an inline `errorSoft`/`error` container, not an `AccentBadge` (which has no error variant) | Proposed implementation of the approved semantic error treatment; same pattern as `app_widgets.dart:131, 212`; no new shared component, token or colour |
| The phone bar's selected icon colour is Flutter's default, unmeasured | Measured by a test (§6.1, contrast row); if it fails 3:1 it is reported, not silently changed |
| Hindi/Marathi strings are drafts | §4.2 register; DD-008 |
| `ctx.tr` inside `showGeneralDialog`'s `pageBuilder` | Dialog routes sit under the app's `Localizations`; `confirmSignOut`'s `AlertDialog` already relies on the same; covered by the A3 test |
| Phase 5 redesigns the same header area | P3 only removes two items; Phase 5 owns dashboard layout |

**Dependencies:** none external. No new packages, no backend, no staging, no production data.

---

## §8. Out of scope and follow-ups

- **Not touched:** `app_menu.dart` ordering, menu items and form codes (only one `_tabLabels` entry was added, decision 11); routes, `route_access.dart`, redirects; `phoneTabsFor`, `_tabPreference`; hubs; breadcrumbs; sidebar collapse and group behaviour; field APK and roles; backend, API, database, permissions, roles, deployment, Railway.
- **Not changed:** any width threshold value; `kDesktopBreakpoint`; `kContentMaxWidth`; no tablet profile; no drawer.
- **Phase 5:** desktop multi-column dashboards (D2), role titles (E4), denied/empty states per tile (F1), `admin_overview.dart` thresholds F3/F4.
- **Phase 7:** the two 34 px `AppFilterPill` strips in `features/staff/presentation/screens/staff_list_screen.dart` (department strip line 179, status strip line 202; unresolved accessibility follow-ups from Phase 3); feature-file thresholds F1–F21 (converting F1/F2 to `isDesktopLayout`, F5 and F21 to constraints); feature-owned E7 uses (`resident_dues_card.dart:66`, `my_bills_screen.dart:166`, `my_ledger_screen.dart:146`); the Platform Console's other untranslated menu strings (`Account`, `Language`, `Appearance`, `Signed-in devices`).
- **Phase 8:** the nine remaining literal sizes in `app_shell.dart` and the one in `menu_hub_screen.dart` (T2); `withOpacity` in the shell files.
- **Phase 9:** running-app screenshots (phone 390, desktop 1440, both looks), native review of every Hindi and Marathi draft, real-device checks.
- **Never in this phase:** session or authentication changes (forced sign-outs, `onSignInAgain`, device sign-out stay as they are).

---

## §9. Approved design direction, open item and recommendation

### §9.1 The user's decisions (2026-12-12): design direction approved; implementation approved 2026-12-13 (§10)

| # | Decision | Where it is in this proposal |
|---|---|---|
| 1 | **Unify sign-out:** `confirmSignOut()` for every entry point (desktop, phone More, role dashboards, Staff Home, Platform Console); remove the duplicate dialogs | A1, A1b, P1, P2, P7, AC-2, AC-3; DD-026 |
| 2 | **Keep Staff Home's sign-out icon,** routed through the shared helper, with its tooltip translated through the existing `Sign out` key (approved) | A1b, P7, AC-6, §7 risk row 1; DD-026 |
| 3 | **Phone dashboard header:** remove the wordmark and the sign-out icon; keep the wordmark in More and the desktop sidebar. **This supersedes the phone-dashboard placement in Phase 2 §3.4** (the "phone dashboard app bar" entry of the ≤ 40 px wordmark row, and the 16 px mention in Phase 2 §5.1 item 8 and §9); the DD-013 small-size wordmark principle stands (text wordmark at small sizes, no monogram), and the sidebar, collapsed rail and More sheet placements stay | A2, P3, AC-4, AC-5; DD-027 |
| 4 | **Dialog styling:** the existing shared `FilledButton`; no new style | P1, §7; DD-026 |
| 5 | **Thresholds:** only the six `>= kDesktopBreakpoint` comparisons (W2–W7) become `isDesktopLayout(context)`; identical behaviour; no value change, no new breakpoint, no responsive redesign | §3, P8, AC-14, AC-15; DD-028 |
| 6 | **Bar typography:** `labelSmall` (12 px) for the labels | T1, P5, §4.1, AC-9; DD-029 |
| 7 | **Bar contrast and typography:** `primaryText` for the selected label (DD-015); all four deferred literals to existing roles; no new token | T1, P5, P6, §4.1, AC-9, AC-10; DD-029 |
| 8 | **E2 and E7:** address the navigation-owned E2 exceptions (sidebar active item, Dashboard strip, avatar initial, phone selected state); update the affected test expectation where necessary, with the reason; More-sheet part of E7 only (`accentFor` for Appearance and Help, semantic error treatment for Sign out; no new colour or token); feature-owned E7 uses stay in Phase 7 | I1, I2, P9, P10, §6.3, AC-11, AC-12, AC-19; DD-029, DD-030 |
| 9 | **Menu Hub translations:** all four labels (`Screens`, `Nothing here`, `Nothing here for your role`, `Ask the society office if you need access to more screens`) | L1, §4.2, AC-18; DD-031 |
| 10 | **Translation quality:** Hindi and Marathi drafts, including the dialog title and body; every new translation marked for native review (DD-008); none claimed reviewed | §4.2, AC-17; DD-031 |
| 11 | **Narrow-phone label (approved 2026-12-13):** the phone bar may say `Vendor Bill` while the feature remains `Vendor Bills` everywhere else; `app_menu.dart` is in scope for this only | P11, AC-9, AC-13 (amended); DD-032 |

Also required and represented: the shared dialog localized with `context.tr` and the missing title/body keys added (P1, §4.2); the desktop
Close tooltip localized with the existing key (P4); the complete verified inventory with window and parent-constraint decisions separated
(§3); screenshots stay deferred to Phase 9 (header, AC-23); the Phase 3 analyzer figure corrected to 586 infos, 0 warnings, 0 errors (AC-24).

### §9.2 Open confirmations: none

The Staff Home tooltip question (formerly C-1) is resolved: translating the retained icon's tooltip with the existing `Sign out` key is approved under
decision 2 (P7, AC-6, DD-026). Everything else previously listed as pending is also resolved: the Sign out tile is the proposed implementation of the approved
semantic error treatment (P10); the typography mapping is explicit (§4.1) under approved decision 7; measuring the phone bar's selected icon is a test step
(§6.1, §7), not a decision; the Help/Language colour overlap is a recorded consequence of decision 8 (§7).

### §9.3 Recommendation, not approved

| ID | Recommendation | Status |
|---|---|---|
| **R-1** | The six-rule responsive policy in §3.4, written into `responsive-guidelines.md` | **Not approved.** Not part of Phase 4 implementation unless you approve it separately |

**Conflicts with earlier decisions:** none beyond the one you chose. Decision 3 supersedes Phase 2 §3.4's phone-dashboard placement (recorded
here and in DD-027; the Phase 2 document itself is left as written). Decision 8 updates one Phase 3-era assertion with its reason (§6.3). DD-018
(service accents never use status hues) is not contradicted: Sign out is a status/action row, not a service, and gets the error tone.
Decision 2 deliberately leaves Staff Home with an exit icon that the other phone dashboards no longer have.

---

## §10. Implementation checklist — **APPROVED 2026-12-13; items 1–13 done (§11)**

Approved by the user in the conversation on 2026-12-13, separately from the design direction in §9.1.

- [x] 1. `sign_out.dart`: translate the four strings (P1)
- [x] 2. `translations.dart`: six draft entries under the DD-008 review comment (§4.2)
- [x] 3. `role_dashboards.dart`: delete `_confirmLogout`; remove the phone header wordmark and sign-out icon; drop unused imports (P2, P3)
- [x] 4. `app_sheet.dart`: translated close tooltip (P4)
- [x] 5. `phone_bottom_bar.dart`: label on `labelSmall` with `primaryText`; the other three literals to roles; More-sheet accents and Sign out tile (P5, P6, P10)
- [x] 6. `app_shell.dart`: three text colours to `primaryText` (P9)
- [x] 7. `staff_home_screen.dart`, `platform_console_screen.dart`: shared dialog; Staff Home keeps its icon, with its tooltip translated through `Sign out` (P7)
- [x] 8. `app_form.dart` (4), `app_data_table.dart` (1), `auth_page.dart` (1): `isDesktopLayout` (P8)
- [x] 9. Extend the tests in §6.1; change the one assertion in §6.3; remove or weaken none
- [x] 10. `flutter analyze --no-fatal-infos` (read warnings, not only the count), `flutter test`, `flutter build web --release --dart-define=API_BASE_URL=http://localhost:8000/api/v1`, `git diff --check`; restore the files the Flutter tools rewrite (`analysis_options.yaml`, `GeneratedPluginRegistrant.java`)
- [x] 11. Results section (§11), `PROJECT_STATUS.md`, `MOBILE_DESIGN_SYSTEM.md` navigation row and type-role note (`responsive-guidelines.md` only if R-1 is separately approved)
- [x] 12. Stop. Commit, push, PR, merge and deployment are separate instructions; Phase 5 does not start on its own
- [x] 13. Follow-up approved 2026-12-13: the `Vendor Bill` phone label (P11), its tests and these documents; a follow-up commit, leaving the WIP commit as it is

---

## §11. Results (2026-12-13, final; validated on the merge with the latest `main`)

### §11.1 Checks (run on the second merge commit `df55cfed`)

| Check | Result | Phase 4 before the merge (`7fd24542`) | Before Phase 4 |
|---|---|---|---|
| `flutter test` | **1,243 passed, 0 failed, 0 skipped** (first merge: 1,238; plus the four cases of §11.6; plus one test from the second merge) | 1,231 passed | 1,138 passed |
| `flutter analyze --no-fatal-infos` | **0 errors, 0 warnings, 585 infos** | 0, 0, 584 | 586 infos |
| `flutter build web --release --dart-define=API_BASE_URL=http://localhost:8000/api/v1` | succeeded; Wasm dry-run and icon-font notices from dependencies | succeeded | — |
| `git diff --check` (merge, branch against `main`, working tree) | clean | clean | — |
| `analysis_options.yaml`, `GeneratedPluginRegistrant.java` (rewritten by the Flutter tools) | restored | restored | — |

**Backend tests and database migrations were not run.** Phase 4 changes no backend file; `main` brought backend code and two migrations.

No screenshot of the running app and no manual visual review was done (DD-014); the widget tests do lay out and paint widgets in the test
environment. No real device was used. No backend was contacted.

### §11.2 What changed

P1–P11 as written in §4. Source: the eleven files of §5 rows 1–9 and `app_menu.dart` (one line, row 10). Tests: eleven existing files; no
new test file. `role_menu_visibility_test.dart`, listed in §5, needed no change. One existing assertion changed (§6.3); none was removed or
weakened. Two existing test helpers gained optional parameters.

**Review correction: account menus at enlarged text.** Each row of the desktop account menu (`app_shell.dart`) and of the Platform
Console's phone account menu was an icon and a label that could not wrap. The labels are now `Flexible` and wrap; no text size, style, item
or behaviour changed. The 46 px overflow first seen was a test-font artifact, but with the shipped fonts the rows did overflow at 1.6
(Hindi) and 2.0 (up to 60 px); this predates Phase 4. Regression tests use the shipped fonts (desktop menu en/hi/mr, console menu English
only, both looks, 1.0 to 2.0).

**Final review: narrow phones.** Testing every tab set at 390 px showed `Vendor Bills` (Accounts Entry, English, both looks, 1.3 and 1.6)
wrapping: Phase 4's 12 px label measured 80.6 px at the 1.15 cap in a 78 px tab (75.0 px at the old 11.5 px). Fixed by decision 11 (P11).
Typography, cap, letter spacing, bar height and tests of the one-line rule are unchanged.

**Text scale in tests.** The Staff Home sign-out tests run at the default 1.0 with the shipped fonts. Below-default scales that predate
Phase 4 remain in the older gate-panel tests of `role_home_test.dart` and in the shared helper of `dashboard_states_test.dart` (0.75), which
the new dashboard-header and Platform Console dialog tests also use.

### §11.3 Measurements

The phone bar's selected icon (Flutter's default colour) against the indicator under it: **Light 7.64:1, deck 11.08:1** (needs 3:1). Text
contrast on the bar, sidebar (selected and hovered), return strip and avatar is at least 4.5:1 in both looks, and the Sign out icon at
least 3:1 on its tile (asserted from rendered values).

### §11.4 Acceptance criteria

| Status and evidence | Criteria |
|---|---|
| Met: automated tests | AC-1, AC-3, AC-4, AC-5, AC-6, AC-7, AC-8, **AC-9** (every role's tab set, 390 and 411 px, en/hi/mr, both looks, 1.0/1.3/1.6), AC-10, AC-11, AC-12, AC-15, AC-18, AC-21 |
| Met: running the commands | **AC-20** (§11.1) |
| Met: source or diff inspection | AC-2, AC-13 as amended (a test also checks the menu item, route and label), AC-14, AC-16, AC-19, AC-22, AC-23, AC-24 |
| Met: tests and inspection | AC-17 (seven keys tested; the DD-008 comments and absence of any review claim checked by search) |
| Unresolved | none |

### §11.5 Limits and follow-ups

- **All seven new Hindi and Marathi strings are unreviewed drafts** (§4.2 and DD-032; DD-008).
- Bar labels were tested at 390 and 411 px; **narrower phones were not tested**.
- **Outside the account menus, at 2.0 text the desktop top bar and sidebar brand block still overflow** by about 11 to 13 px (fixed
  heights, `app_shell.dart`). Not in scope; predates Phase 4's colour changes. Candidate for Phase 8.
- The Platform Console account menu's strings remain English (§8, Phase 7).
- Phase 9: screenshots, real-device checks, native review.
- Unchanged follow-ups: §8.

### §11.6 Integration with `main` (2026-12-13)

- Merged `origin/main` `134427781c1d993839f7fa5a3324213b74ceafaa` (16 commits, pull requests #387 to #394: daily checklists by role, developer
  advance approve-and-post) into this branch with a merge commit, `50f0cc258061145fba41c03433bdb6cb8e862a5d`. No rebase; the earlier commits are unchanged.
- No conflicts. `role_dashboards.dart` and `staff_home_screen.dart` changed on both sides and merged automatically: `main` adds checklist
  content to the page bodies; Phase 4 changes the header and sign-out.
- The acceptance criteria in §11.4 remain met on the merged code, AC-9 and AC-20 by the fresh run above. Comparisons with `main` in §11.4
  (AC-13, AC-22) hold against the newer `main`: the branch's own changes are the same files as before.
- **Filled checklist with Phase 4 navigation** (test added at your request, a new file: `mobile/test/checklist_navigation_integration_test.dart`).
  At 390 px, Light and deck, inside the real shell with the shipped fonts and a fake checklist API: the Resident dashboard and Staff Home
  (Housekeeping Staff; it hosts the card in its own list) each show a filled card without a layout exception; the dashboard header has its
  title only, Staff Home keeps its sign-out icon, the bottom bar is there, and More → Sign out or the icon opens the shared dialog (Cancel
  keeps the session, confirm signs out once). No production code changed. Other dashboards, other widths and larger text were not tried
  with a filled card.
- **Follow-up from `main`, not Phase 4:** its nine new `tr()` strings have no Hindi or Marathi entry, and its report screen has plain English
  text.
- **Second merge, same day.** `origin/main` `ef253535b2a43d6698b022020e348965dcd208e8` (pull request #395: who prepared, submitted and
  approved a developer advance batch; 5 files) merged as `df55cfed605782f946c52788bca3a092217794b2`. No file in common with Phase 4 and no
  change to dashboards, checklists, navigation, sign-out or translations; no conflicts. §11.1 is the fresh run on this merge, and the
  acceptance criteria in §11.4 remain met. Its two new messages on the developer advance screen are plain English (a follow-up from `main`).
