# Phase 3 — Core design system

**Status (2026-12-12): approved, implemented, validated and merged.** The §12 checklist was approved on 2026-12-12; the implementation on branch `ui-ux/phase-3-design-system` (commits `dcfb1d62` and the one-line fix `8663742a`, branch head `8663742ad31ff0f78447703f7235a944314993c3`) was merged through PR #386, merge commit `4dfeb4abd0a573fef40b589b53580b04f9593c2d` on `main`. DD-020 screenshots were taken and approved. This document does not record any deployment. The user's design decisions 1–15 are recorded in §11.1 and in
`docs/ui-ux/DESIGN_DECISIONS.md` (DD-015 to DD-024; DD-014 amended). **DD-022 (E9/E10) and DD-023 (accent icon rule) were
approved on 2026-12-12, and decision 4's amber and green gradient darkening was withdrawn (DD-024).** The §12
implementation checklist was **approved on 2026-12-12** (implementation only; commit, push, PR and merge were separate instructions, since given). The `PHASE3_PROPOSED` test gate is removed. Results: §13.
No design exception remains open: E9 and E10 are resolved by DD-022 (implemented); E2–E8 keep their owning phases.

**History:** started 2026-12-11 on `main` at `b22c69cd`; revised 2026-12-11 (user decisions 1–9, primary-text
correction, boundary test method, decisions 10–12) and cleaned up 2026-12-12 (duplicates and contradictions removed;
no decision changed); 2026-12-12 (readiness follow-up): E9 resolution proposed (§6.7), overlay figures documented
(§4.3), accent regression test (§9.1), conflict C1 recorded (§7); 2026-12-12 (second follow-up): E9 revised to A + B′ with a
focus ring (E10), every figure recomputed by script, C1 resolved by a dark icon (§7), test coverage G1–G7 and C1 added
(off until approved); 2026-12-12 (third follow-up): your direction on DD-022 (A + B′, focus outline kept) and DD-023 (whole-footprint
icon rule) recorded; tests applied to the repository behind `--dart-define=PHASE3_PROPOSED=true`; 2026-12-12 (final design review):
DD-022 and DD-023 approved, amber and green darkening withdrawn (DD-024), §5.1, §6.5, §6.7, §7, §8, §9, §10, §11 and §12
made consistent; 2026-12-12 (implementation): §12 approved and implemented, `PHASE3_PROPOSED` gate removed, local demo environment and screenshots (§13); 2026-12-12 (review corrections): text-role adoption completed in the approved shared files, exceptions listed in §13 for approval, Marathi 1.3x test, accentFor slot tests, documents reconciled.

**Contrast figures in this document are design-time calculations** from source hex values. They are not test
evidence: the implementation must compute and assert every figure, and only test output counts as a pass.

**Builds on:** DD-002 (existing system is the foundation), DD-006 and DD-011 (Light stays default; cool neutrals in
Phase 3), DD-010 (DuxOS Signal), DD-004 and DD-009 (access unchanged), DD-005 (screenshots on demo/staging only).

**How to cite:** sections §1–§13; tokens by name (for example `fieldBorder`); checklist items as §12 item *n*.

---

## §1. Executive summary

The app already has a real design system: two palettes (`AppPalette.light`, `AppPalette.deck`) behind static
`AppTheme` getters, a full Material 3 theme with a desktop density layer, status tones (`AppTone`), spacing
(`AppSpacing`), radii, motion and a mature shared-widget set. Phase 3 does **not** rewrite it and adds **no**
`ThemeExtension` (decision 2).

Phase 3 fixes what is wrong inside that system, in `core/theme/` and the shared layer only:

1. **Text-safe colours.** Light `success`/`warning`/`error` are remapped app-wide to values that read as text
   (decision 1); a new `primaryText` token (`#0057D9`) carries blue text where the brand blue `#0066FF` falls below
   4.5:1 (§4.3), while `#0066FF` stays the brand and fill colour (Phase 2).
2. **Visible control boundaries**: `fieldBorder` Light `#747B8B`, Command deck `#5B7096` (decision 3) for fields,
   dropdowns, checkboxes and switches; outlined buttons get the same boundary value through `hairline` (§4.6, §6.6).
   Decorative dividers keep the soft `border`. Every control is tested pair by pair (§6.6).
3. **One status rule**: `StatusPill` keeps its API but maps every colour it receives to a status tone, or to a
   contrast-corrected colour for unknown inputs (§5.5).
4. **Named scales** for type roles, radius, elevation and sizes; shared widgets stop using literals.
5. **Cool brand neutrals** for Light (DD-011), one toast look (decision 5), accent clean-up that keeps service
   identities (decision 4).

Phase 3 does **not** make the whole app meet 4.5:1: feature files are out of scope, so the exceptions in §6.5 remain
until the module phases. Screenshots on demo/staging are **required before merge** (decision 7).

---

## §2. Current state (inspected 2026-12-11, `main` at `b22c69cd`)

### §2.1 Architecture

| Area | Where | What exists |
|---|---|---|
| Palettes | `core/theme/app_theme.dart:9-56` | `AppPalette` (20 colours + `cardShadow`); `light`, `deck`. Every field is required, so both looks must define it |
| Colour access | `app_theme.dart:92-114` | `AppTheme.look` → `palette` → static getters, read in `build`; the look switch rebuilds the tree (`app_look.dart:28-49`) |
| Brand constants | `app_theme.dart:116-141` | `brandNavy`, `brandBlue`, `nativeSplashBlack`, `signalCyan`, `signalViolet`, `signalSweep`, `heroGradient` (Phase 2) |
| Look colours outside the palette | `app_theme.dart:143-163, 451` | `skeleton`, `skeletonShine`, `hairline`, `inverseSurface`, snackbar action `#7FB2FF` (inline `isDeck ? … : …`) |
| Radii | `app_theme.dart:171-174` | `radiusS 10`, `radiusM 14`, `radiusL 18`, `radiusXl 24` |
| Phone theme | `app_theme.dart:191-544` | Text theme (15 roles) and component themes for buttons, FAB, fields, card, dialog, sheet, snackbar, divider, list tile, chip, switch, checkbox, radio, tabs, tooltip, menus |
| Desktop theme | `app_theme.dart:553-734`; `main.dart:168-169` at ≥ 1024 | Dense text, 40 px buttons, outlined fields (`hairline`), bordered cards; radii 8 / 12 / 16 as literals |
| Look-independent tokens | `core/theme/design_tokens.dart` | `AppSpacing`, `kWarningFill`, `kSuccessFill`, `AppTone` + `kToneColors` |
| Deck backdrop | `core/theme/app_look.dart:84-175` | Base `#03050C`; painted gradient `#060A1A → #03050C → #050817`, violet glow 16%, cyan glow 9%, cyan grid 7%, cyan horizon 6%, stars |
| ThemeExtension | — | None (and none proposed) |
| Motion / loading | `core/motion/motion.dart`, `loading.dart` | `AppMotion` 120/200/320 ms; `AppLoader`, `Shimmer`, `SkeletonBox`, `SkeletonList` |

### §2.2 Shared components (inventory)

| File | Public components (APIs preserved by this phase) |
|---|---|
| `shared/widgets/app_widgets.dart` | `ResponsiveBody`, `AppLoadingOverlay`, `AppErrorBanner`, `AppErrorState`, `AppPrimaryButton`, `AppToast`, `showErrorToast`, `AppFilterPill`, `AppEmptyState`, `KpiCard`, `KpiGrid`, `AppTextField` |
| `shared/widgets/app_form.dart` | `AppPage`, `AppPageSkin`, `AppPageHeader`, `AppFormPage`, `FormSection`, `FormGrid`, `FormFull`, `FormFieldBox`, `FormSwitchTile`, `FormDateField`, `AppSheetFrame`, `SheetSearchField`, `PickerRow`, `SettingsColumn` |
| `shared/widgets/app_data_table.dart` | `AppDataTable`, `AppDataColumn`, `StatusPill`, `TwoLineCell`, `HeaderActionButton`, `AppBarTextAction`, `TableSearchField`, `tableDate`, `tableDateTime`, `tableMoney` |
| `shared/widgets/app_status.dart` | `AppStatusChip`, `AppSectionHeader`, `AppSuccessState`, `AppConnectionBanner` |
| `shared/widgets/premium.dart` | `kAccents`, `AppAccent`, `accentFor`, `AccentBadge`, `PremiumSurface`, `HeroBanner`, `SectionHeading`, `solidTint` |
| Others | `typeahead_field.dart`, `role_matrix.dart`, `confirm_remove.dart`, `connection_banner.dart`, `auth_page.dart`, `dux_logo.dart`; `core/layout/app_sheet.dart` |

### §2.3 Usage across `lib/features` (415 files)

| Pattern | Count |
|---|---|
| Inline `fontSize:` | 1,644 lines in 226 files (+118 in shared/core); 103 lines at ≤ 11 px in `lib` |
| `TextStyle(` constructed / `textTheme.` used | 2,044 / 10 |
| Literal `BorderRadius.circular(n)` / via `AppTheme.radius*` | 109 / 273 |
| `Color(0x` | 32 in 8 feature files; 9 in `shared` (`kAccents` 8, one shadow); 1 in `core/layout` |
| `.withOpacity(` | 244 in features (302 in `lib`) |
| `BoxDecoration(` / `Card(` / `PremiumSurface(` | 322 / 118 / 10 |
| `AppTheme.success` / `warning` / `error` / `primary` references | 323 / 300 / 488 / 339 (207 files use the three semantic colours) |
| `StatusPill(` / `AppStatusChip(` | 126 (incl. definition) / 9 |
| `AppToast.`+`showErrorToast` / direct `ScaffoldMessenger.of` | 574 / 111 |
| `AppLoader` / skeletons / raw `CircularProgressIndicator` | 150 / 56 / 90 |
| `TextFormField` / `TextField` / `DropdownButtonFormField` | 354 / 192 / 190 (all styled by `inputDecorationTheme`) |
| `shrinkWrap` / `VisualDensity.compact` | 41 in `lib` |

### §2.4 Findings

Contrast is WCAG 2.1, computed from source hex values; translucent colours are composited and rounded to 8 bits as
in `design_tokens_test.dart`.

| ID | Sev | Finding | Evidence |
|---|---|---|---|
| F1 | H | Light `success` `#34C759` 2.22:1 on white, `warning` `#FF9500` 2.20, `error` `#FF3B30` 3.55, used as text in 156 feature lines | `app_theme.dart:29-31` |
| F2 | H | `StatusPill` draws 12 px text in any colour on that colour's 12% tint: warning 1.99:1, success 2.01, error 3.01, primary 4.08, textSecondary 4.47 | `app_data_table.dart:368-384` |
| F3 | H | Control boundaries below 3:1: Light `fieldBorder` 1.37, `hairline` 1.52 (desktop field outline and desktop outlined button), `border` 1.28 (phone outlined button, checkbox, switch off-track); deck `fieldBorder` 1.51, `border` 1.31. Deck switch: white thumb on the on-track `success` 1.92 | `app_theme.dart:32-34, 48-50, 293-310, 388-411, 485-500, 633-652, 695-700` |
| F4 | H | Brand primary `#0066FF` as text: 4.83 on white, **4.33 on today's canvas, 4.43 on the proposed canvas, 4.22 on `primarySoft`**. The theme draws text in `primary` on the canvas and on tints (text buttons, tab labels, selected chip, hovered/selected segment, desktop outlined-button hover); 26 feature lines in 20 files and the navigation shell do the same (§4.3, §6.5) | `app_theme.dart:302-322, 348-350, 476-479, 509, 647-675` |
| F5 | M | Light bright icons below 3:1: success 2.22, warning 2.20 (`AppToast` icons, switch track) | `app_widgets.dart:337-342`; `app_theme.dart:487-489` |
| F6 | M | Light neutrals are Apple greys; `textTertiary` `#6E6E73` ≈ `textSecondary` `#6C6C70` | `app_theme.dart:32-34` |
| F7 | M | Type scale bypassed; `labelSmall` 11 px; shared widgets use literal sizes | §2.3 |
| F8 | M | Two toast looks: `AppToast` (white card) vs theme snackbar (dark slab) | `app_widgets.dart:345-361`; `app_theme.dart:449-457` |
| F9 | M | Radius tokens missing for 6, 8, 12, 16, pill; desktop theme radii are literals | grep; `app_theme.dart:572, 708, 714, 723` |
| F10 | L | Elevation not tokenised (`cardTheme.shadowColor` Light literal in both looks; bar shadows literal) | `app_theme.dart:423`; `phone_bottom_bar.dart:71`; `app_form.dart:277` |
| F11 | L | Look colours outside the palette, so parity is not enforced for them | `app_theme.dart:144-156, 451` |
| F12 | L | `KpiCard` chevron at 60%: 2.79:1 in secondary (Phase 2 exception) | `app_widgets.dart:537` |
| F13 | L | `AppPrimaryButton` compact height 44 (< 48) | `app_widgets.dart:270-273` |
| F14 | L | `kAccents`: amber, rose, green and coral share status hue families; teal, amber and green fail 3:1 for the white icon at the tile centre (2.76, 2.70, 2.71); over the whole icon box white also fails for rose, coral and sky (§7 C1). Resolved by the icon rule of DD-023, not by changing gradients | `premium.dart:19-28, 42-56` |
| F15 | Info | Kept: deck text contrast (§4.4); tone pairs 5.7–10.8:1; themed hover/focus states; `showAppSheet`; `AppDataTable`; `AppPage`/`AppFormPage` adoption; deck backdrop honours reduced motion | — |

### §2.5 Semantic-colour usage audit (decision 1)

Every `AppTheme.success|warning|error` reference in `lib/features` (1,111 references in 207 files) was classified by
role with grep; status maps and `KpiCard` calls were read individually.

| Role (approximate, by pattern) | success | warning | error |
|---|---|---|---|
| Text colour (`TextStyle`/`style`/`foregroundColor`) | 18 | 29 | 172 (mostly validation and error messages) |
| Icon colour | 31 | 36 | 30 |
| Tint (`withOpacity`) | 12 | 28 | 23 |
| `StatusPill` argument | 21 | 23 | 9 |
| Border | 3 | 11 | 16 |
| Solid fill / progress / active colour | 86 | 64 | 127 |
| Other (passed through variables, maps, conditionals) | remainder of 323 | of 300 | of 488 |

**Semantically correct (status meaning):** status maps such as `approved/pending/rejected` (amenities,
certificates, levy, transfers), `ACTIVE/EXPIRED/SUSPENDED` (platform), `paid/partial/unpaid` (`society_map.dart`),
`urgent/high` (notices), `working/not_working` (lights check), agreement `active/expired/terminated`, KPI tiles such as
Collected/Paid/Reconciled (success), Pending Review/Unpaid Bills/In default (warning), Overdue/Outstanding/Defaulters
(error). These keep their meaning; only the shade deepens.

**Category or identity uses of status colours** (a colour that implies "good" or "warning" where there is no status):

| Colour | Where (feature files, out of scope) |
|---|---|
| success | `KpiCard` "Flats", "Rented out", "Share capital", "Slot holders", "Cash in Hand", "Net pay", "Income", "Interest earned so far", "Advance maintenance held"; `ResidentType.owner` (`resident_master_widgets.dart`); flat `owner_occupied` (`flat_list_screen.dart`); shop `rented` (`shops_screen.dart`) |
| warning | `KpiCard` "Employer PF + ESI", "Spent", "Still to spend", "Vacant", "Ready to deposit", "Drafts", "Maturing in 90 days"; flat `tenant_occupied`; shop `vacant` |

These are recorded as Phase 7 follow-ups (move to `secondary`, neutral or an accent). The remap does not make them
worse: they stay green/orange, only deeper. No error-colour misuse was found outside status and validation.

---

## §3. Design principles

1. **Evolve, don't replace** (DD-002); `AppTheme` getters and every shared widget's public API stay as they are.
2. **DuxOS Signal stays** (DD-010): `brandNavy` `#0A123B`; `brandBlue` = Light `primary` `#0066FF` for fills, focus,
   indicators and icons; the cyan/blue/violet sweep only as a non-text accent. No new gradients.
3. **Light is the default** (DD-006, DD-011); the Command deck keeps its identity with the same token names.
4. **Text-safe by construction**: a colour the theme or a shared widget uses for text passes 4.5:1 on every surface
   that component can sit on; a control boundary passes 3:1 against both sides.
5. **Meaning never by colour alone** (existing rule).
6. **Tokens and shared layer only**; no feature file changes in Phase 3.
7. **No competitor designs**; values come from the DuxOS logo, the code and WCAG.

---

## §4. Tokens (exact values)

**new** / **changed** mark proposals; other values are current and listed for completeness. Light figures use the
proposed canvas `#F3F5F9`; the Light hovered table row is `primarySoft` 50% over white = `#F4F8FF`.

### §4.1 Token architecture

| Layer | Lives in | Holds |
|---|---|---|
| Brand constants | `AppTheme` static const | `brandNavy`, `brandBlue`, `signalCyan`, `signalViolet`, `signalSweep`, `nativeSplashBlack`, `heroGradient` (unchanged) |
| Look palette | `AppPalette.light` / `.deck` | Every look-dependent colour, including those moved in from inline `isDeck` branches (F11) and the shadows |
| Getters | `AppTheme.<name>` | Read the current palette in `build`; existing getters kept, new ones added |
| Status tones | `design_tokens.dart` `AppTone`, `kToneColors` | Unchanged values; `toneForColor` added (§5.5) |
| Scales | `design_tokens.dart` | `AppSpacing` (extended), new `AppRadius`, `AppSize`, `AppElevation` |
| Type roles | `lightTheme` / `desktopTheme` `TextTheme` | 15 roles + `AppTheme.money()` |
| Component themes | `lightTheme` / `desktopTheme` | Built only from the layers above |

No `ThemeExtension` (decision 2): it would be a second source of truth for values every screen already reads through
`AppTheme`, and the look switch already rebuilds the tree.

### §4.2 Light palette

| Token | Current | Proposed | Contrast (proposed) |
|---|---|---|---|
| `primary` | `#0066FF` | `#0066FF` (brand; unchanged) | fill, focus, indicator, icon; text only on `cardBg` (4.83) |
| `primaryText` | — | `#0057D9` **new** | 6.24 white, 5.72 canvas, 5.45 `primarySoft`, 5.86 hovered row; on primary overlays see §4.3 (overlay table) |
| `primaryDark` | `#0050CC` | same | filled-button hover (white text 6.96) |
| `primarySoft` / `hoverFill` | `#E8F0FF` | same | — |
| `secondary` | `#6340E6` | same (Phase 2) | 6.16 white |
| `surface` (canvas) | `#F2F2F7` | `#F3F5F9` **changed** | — |
| `cardBg` | `#FFFFFF` | same | — |
| `inputFill` | `#F2F3F6` | `#F3F5F9` **changed** (= canvas) | — |
| `textPrimary` | `#1C1C1E` | `#1A2033` **changed** | 16.17 white, 14.82 canvas |
| `textSecondary` | `#6C6C70` | `#5A6175` **changed** | 6.17 white, 5.66 canvas, 5.39 `primarySoft` |
| `textTertiary` | `#6E6E73` | `#646B7D` **changed** | 5.33 white, 4.88 canvas, 4.65 `primarySoft` |
| `border` | `#E3E3E8` | `#E2E6EE` **changed** | decorative (§4.6) |
| `fieldBorder` | `#DADCE2` | `#747B8B` **changed** (decision 3) | 4.24 white, 3.89 canvas / `inputFill`, 3.98 hovered row, 3.91 role-matrix hover (60%), 3.71 `primarySoft` |
| `hairline` | `#D1D1D6` | `#747B8B` **changed** (= `fieldBorder`) | as `fieldBorder` |
| `onPrimary` | `#FFFFFF` | same | 4.83 on `primary` |
| `inverseSurface` / `onInverseSurface` | `textPrimary` / white | `#1A2033` / white (moved into palette) | 16.17 |
| `snackbarAction` | `#7FB2FF` literal | same (moved into palette) | 7.9 on inverse |
| `skeleton` / `skeletonShine` | `#E9EBF0` / `#F7F8FA` | same (moved into palette) | — |
| `scrim` | black 32% literal | same **new token** | — |

### §4.3 Primary contrast: correction

The first draft both required 4.5:1 for text and kept `#0066FF` as the text colour on the canvas (4.43:1). Revised
rule:

- **`primary` `#0066FF` (brand blue, unchanged):** filled buttons (white text 4.83), focus rings and the focused field
  border (3:1 rule: 4.83 white, 4.43 canvas), tab indicator, progress, checkbox/radio fill, icons (≥ 3:1 on every
  Light surface), selected-state accents. **As text, only on `cardBg` white (4.83).**
- **`primaryText` `#0057D9` (new):** every text the theme or a shared widget draws in the primary colour, because a
  component cannot know whether it sits on white, the canvas or a tint: `TextButton` foreground (phone and desktop),
  phone `OutlinedButton` foreground, desktop `OutlinedButton` hover/focus foreground (approved assertion change 2),
  `SegmentedButton` hovered/selected foreground (approved assertion change 3), `TabBar` label, chip selected label,
  field floating label, `AppSectionHeader` action, `TypeaheadField` highlight
  (`typeahead_field.dart:224`), `RoleMatrix` header (`role_matrix.dart:301`). Deck value: `#22D3EE` (= `primary`,
  ≥ 8.24 on every deck surface).
- `info` (new semantic getter, §4.5) has the same value `#0057D9`.

**Overlay figures: method and compositing background.** Contrast is WCAG 2.1 relative luminance. A translucent
overlay is composited as `round(primary × α + base × (1 − α))` per 8-bit channel, with `primary` = `#0066FF` and
`base` = the opaque surface the overlay is painted on, then `primaryText` `#0057D9` is measured against the result.
The figures first published here (5.00 and 4.58) used the **canvas** `#F3F5F9` as the base; they were correct for
that base but did not say so. All three bases that can sit under a primary overlay:

| Overlay (α) | Base white `#FFFFFF` | Base canvas `#F3F5F9` | Base `primarySoft` `#E8F0FF` |
|---|---|---|---|
| Hover 8% | `#EBF3FF` 5.59 | `#E0EAF9` 5.14 | `#D5E5FF` 4.90 |
| Hover / focus 10% | `#E6F0FF` 5.43 | `#DBE7FA` **5.00** | `#D1E2FF` 4.76 |
| Pressed 14% | `#DBEAFF` 5.12 | `#D1E1FA` 4.71 | `#C8DDFF` 4.53 |
| Pressed 16% | `#D6E7FF` 4.97 | `#CCDEFA` **4.58** | `#C3DAFF` **4.40** |

One cell is below 4.5: the 16% pressed overlay painted over `primarySoft` (4.40). No theme or shared widget places a
`TextButton` on `primarySoft` today, so no listed combination fails; the tests (§9.1) must resolve the real overlay
and base for each placement and must add this pair if a placement appears. The deck has no such issue (`primaryText`
≥ 8.24 on every deck surface). Segmented overlays are specified separately in §6.7.

**What this does not fix (feature or navigation code, out of scope):** see §6.5. The 4.5:1 rule is therefore claimed
**for the theme and the shared widgets only**, not for the whole app.

### §4.4 Command deck palette (checked on composited surfaces)

Deck surfaces are translucent. Contrast is computed on the **actual composites**: the painted backdrop at its darkest
(`#03050C`) and lightest (base `#060A1A` + violet glow 16% + cyan glow 9% + cyan grid 7% + cyan horizon 6% =
`#1C3E61`), then `surface` `#B3070B19` (70%) over it, then `cardBg` `#E60B1326` (90%) over that:

| Composite | Darkest | Lightest |
|---|---|---|
| Canvas | `#060915` | `#0D1A2E` |
| Card | `#0B1224` | `#0B1427` |
| Hovered row (`primarySoft` 50% over card) | — | `#0D1F31` |

Opaque deck surfaces: `inputFill` `#0A1122`, `primarySoft` `#0E2A3A`. Stars (white dots ≤ 1.2 px at ≤ 36%) are
ignored.

| Token | Current | Proposed | Lowest contrast over all deck surfaces above |
|---|---|---|---|
| `primary` = `primaryText` | `#22D3EE` | same; `primaryText` **new**, same value | 8.24 (`primarySoft`) |
| `primaryDark` / `primarySoft` | `#06B6D4` / `#0E2A3A` | same | — |
| `secondary` | `#A78BFA` | same | 5.47 |
| `textPrimary` / `textSecondary` / `textTertiary` | `#E6F1FF` / `#9DB0CC` / `#8397B5` | same | 13.03 / 6.74 / 5.00 |
| `success` / `warning` / `error` | `#34D399` / `#FBBF24` / `#FB7185` | same | 7.74 / 8.92 / 5.53 |
| `info` / `infoSoft` | — | `#22D3EE` / `#0E2A3A` **new** | 8.24 |
| `fieldBorder` | `#233457` | `#5B7096` **changed** (decision 3) | 3.73 / 3.68 card, 3.97 / 3.49 canvas, 3.77 `inputFill`, 3.34 hovered row (50%), 3.28 role-matrix hover (60%), 2.98 opaque `primarySoft` (see §6.6) |
| `border` | `#1C2A47` | same | decorative (§4.6) |
| `hairline` | `#233457` | `#5B7096` **changed** (= `fieldBorder`) | as `fieldBorder` |
| `onPrimary` | `#03050C` | same | 11.27 on primary |
| `inverseSurface` / `snackbarAction` / `skeleton` / `skeletonShine` | `#1C2B4D` / primary / `#16203A` / `#22325A` | same, moved into palette | — |
| Tone pairs (`kToneColors` deck) | — | unchanged | 9.04–10.78 on their own backgrounds |

### §4.5 Semantic colours (decision 1)

| Token | Light current | Light proposed | White / canvas / own 12% tint / white text on it | Deck |
|---|---|---|---|---|
| `success` | `#34C759` | `#157535` | 5.79 / 5.30 / 4.87 / 5.79 | `#34D399` |
| `successSoft` | `#E6F9EC` | same | `#157535` on it 5.27 | `#0C2A25` |
| `warning` | `#FF9500` | `#A85200` | 5.42 / 4.97 / 4.58 / 5.42 | `#FBBF24` |
| `warningSoft` | `#FFF3E0` | same | `#A85200` on it 4.95 | `#2B2310` |
| `error` | `#FF3B30` | `#C8281C` | 5.56 / 5.10 / 4.59 / 5.56 | `#FB7185` |
| `errorSoft` | `#FFEBEA` | same | `#C8281C` on it 4.85 | `#2E1220` |
| `info` | — | `#0057D9` **new** | 6.24 / 5.72 / 5.18 / 6.24 | `#22D3EE` |
| `infoSoft` | — | `#E8F0FF` **new** | `#0057D9` on it 5.45 | `#0E2A3A` |
| `kSuccessFill` / `kWarningFill` | `#15803D` / `#B45309` | kept unchanged (public constants; white text 5.02) | — | — |

Effect: every feature that writes text, icons or fills in these getters becomes readable without a feature edit; all
Light green/orange/red accents deepen (switch tracks, KPI icons, `society_map.dart` chart fills, progress). Status
text in pills still goes through tones (§5.5), whose values do not change.

### §4.6 Roles: backgrounds, surfaces, borders, dividers

| Role | Token | Light | Deck | Use |
|---|---|---|---|---|
| Page canvas | `surface` | `#F3F5F9` | translucent over backdrop | Behind cards |
| Raised surface | `cardBg` | `#FFFFFF` | glass `#E60B1326` | Cards, dialogs, sheets, menus, fields |
| Field fill | `inputFill` | `#F3F5F9` | `#0A1122` | Fields placed on a card |
| Hover / selected | `primarySoft` | `#E8F0FF` | `#0E2A3A` | Hover row, active item, selected chip/segment; text on it uses `primaryText` |
| Divider / decorative outline | `border` | `#E2E6EE` | `#1C2A47` | Dividers, desktop card outline, table lines |
| Control boundary | `fieldBorder` | `#747B8B` | `#5B7096` | Text fields and dropdowns (phone and desktop), checkbox outline, switch off-track outline and off thumb |
| Button boundary | `hairline` | `#747B8B` | `#5B7096` | Outlined buttons at rest, phone and desktop |
| Inverse slab | `inverseSurface` | `#1A2033` | `#1C2B4D` | Tooltips (snackbars move to the white card, decision 5) |
| Scrim | `scrim` | black 32% | black 32% | Dialog / sheet barrier |

`fieldBorder` and `hairline` are interactive boundaries; `border` is decorative. The requirements for both are in
§6.1 and §6.6 only. `hairline` keeps its own getter (same value as `fieldBorder`) because
`theme_hover_states_test.dart:35` asserts the desktop outlined-button outline is `AppTheme.hairline`.

### §4.7 Typography

Inter + `NotoSansDevanagari` (unchanged). Values are today's roles unless marked.

| Role | Use | Phone size / line / weight | Desktop | Colour |
|---|---|---|---|---|
| `displayLarge` / `Medium` / `Small` | Hero numbers / greeting | 34 / 28 / 24, 1.15–1.2, 700 | same | `textPrimary` |
| `headlineLarge` / `Medium` / `Small` | — / KPI value / dialog title | 22 / 20 / 18, 1.25–1.3, 600 | same | `textPrimary` |
| `titleLarge` | Page and app-bar title | 17 / 1.3 / 600 | 20 / 700 | `textPrimary` |
| `titleMedium` | Section header, card title | 16 / 1.3 / 600 | 15 | `textPrimary` |
| `titleSmall` | List title, table cell primary | 14 / 1.3 / 600 | 13.5 | `textPrimary` |
| `bodyLarge` / `bodyMedium` | Body | 17 / 15, 1.45, 400 | 15 / 14, 1.4 | `textPrimary` |
| `bodySmall` | Secondary line, helper | 13 / 1.4 / 400 | 12.5 | `textSecondary` |
| `labelLarge` | Buttons | 16 / 1.2 / 600 | 14 | button foreground |
| `labelMedium` | Chip, pill, table header | 13 / 1.2 / 600 | 13 | `textSecondary` |
| `labelSmall` | Caption, KPI label | **12** (was 11) / **1.3** (was 1.2) / 600 | 12 | **`textSecondary`** (was `textTertiary`) |
| `AppTheme.money(style)` **new** | Amounts | role + `FontFeature.tabularFigures()` | — | — |

Rules: no text below 12 px in `core/theme/` and `shared/widgets/`; body line height ≥ 1.4 (Devanagari); no fixed-height
text containers.

### §4.8 Spacing and sizing

| Token | Value | Status |
|---|---|---|
| `AppSpacing.xs / s / m / l / xl / xxl` | 4 / 8 / 12 / 16 / 24 / 32 | existing |
| `AppSpacing.xxxl` | 48 | **new** |
| `AppSpacing.pageGutter` / `pageGutterDesktop` | 16 / 32 | existing / **new name** for `AppFormPage`'s value |
| `AppSpacing.minTouch` / `minPointer` | 48 / 32 | existing / **new** |
| `AppSize.buttonPhone` / `buttonDesktop` / `buttonCompact` | 52 / 40 / **48** (was 44) | named |
| `AppSize.fieldMinHeight` | 48 | named |
| `AppSize.tableRowDesktop` / `tableHeaderDesktop` | 36 / 44 | named (existing values) |
| `AppSize.iconS / iconM / iconL` | 16 / 20 / 22 | named |

### §4.9 Radius, elevation, shadows

`AppRadius` (new; `AppTheme.radiusS/M/L/Xl` stay as aliases): `xs 6`, `sm 8`, `s 10`, `md 12`, `m 14`, `lg 16`,
`l 18`, `xl 24`, `pill 999`. Desktop theme uses `sm` (fields, tooltips), `md` (cards, list tiles), `lg` (dialogs)
instead of literals.

| Level | Light | Deck | Use |
|---|---|---|---|
| 0 flat | none | none | Desktop cards (outlined), fields, dialogs, sheets |
| 1 card | `cardShadow` with colour `#1A2033` (6% / 4%) | current deck glow + black | `PremiumSurface`, phone `Card` (`cardTheme.shadowColor` from palette) |
| 2 raised | `#1A2033` 12%, blur 16, y 6 | black 40%, blur 16, y 6 | Menus, dropdowns |
| 3 bar | `#1A2033` 10%, blur 20, y −4 | black 40%, blur 20, y −4 | Phone bottom bar, form action bar |
| 4 overlay | black 16%, blur 24 | black 50%, blur 24 | Desktop side panel |

---

## §5. Component standards

Public APIs of all shared widgets are preserved; "Change" lists internal edits only.

### §5.1 Buttons and interactive controls

| Level | Component | Phone | Desktop | Change |
|---|---|---|---|---|
| Primary | `AppPrimaryButton`, `ElevatedButton`, `FilledButton` | 52, full width, `primary` fill | 40, auto width | Compact height 44 → 48 |
| Secondary | `OutlinedButton` | 52, transparent fill, `hairline` outline (was `border`), `primaryText` label; hover/focus `primary` outline on `hoverFill` | 40, `cardBg` fill, `hairline` outline; hover/focus `primary` outline + `primaryText` label on `hoverFill` | phone outline `border` → `hairline`; `hairline` value → boundary grade; label → `primaryText` |
| Tertiary | `TextButton` | ≥ 48 target | 36, ≥ 32 | foreground → `primaryText` |
| Destructive | `FilledButton` with `error` fill | as primary | as primary | white on new `error` 5.56 |
| Icon-only | `IconButton` | 48, translated tooltip | 40 | hover icon `primary` (icon, ≥ 3:1) unchanged |
| Toggle | `SegmentedButton`, `ChoiceChip`, `AppFilterPill` | ≥ 48 row | 36 | chip selected label and segment hovered/selected foreground → `primaryText` (decision 10); segmented outline, selected fill, overlays, label weight and keyboard focus outline: §6.7 (E9/E10, DD-022 approved) |
| Checkbox | themed | 48 target | — | unselected outline `border` → `fieldBorder`, transparent interior; selected `primary` fill with `onPrimary` tick (unchanged) |
| Switch | themed | 48 target | — | off: track fill `border` → `inputFill`, outline transparent → `fieldBorder`, thumb white → `fieldBorder`; on: track `success`, thumb white → `onPrimary` (Light white, deck `#03050C`) |
| Radio | themed | 48 target | — | unchanged (unselected `textTertiary`, selected `primary`); tested as §6.6 R1–R2 |

Example: `AppPrimaryButton(label: 'Save', onPressed: _save, isLoading: saving)`.

### §5.2 Text fields, dropdowns and form controls

`inputDecorationTheme` (reaches every `TextFormField`, `TextField`, `DropdownButtonFormField`): fill `cardBg`; rest
(unfocused) border `fieldBorder` (phone and desktop; desktop stops using `hairline`); focused border `primary` 1.6 /
2 px; error and focused-error border `error`; disabled `border` (disabled controls are exempt from 3:1 under WCAG
1.4.11); floating label `primaryText`; helper `bodySmall`; error text `error` (5.56). Dropdowns use the same
decoration, so their rest and focused boundaries are the field's; they are still tested separately (§6.6) because
they are separate widgets. Pages: `AppFormPage` + `FormSection`; pickers `showAppSheet` + `PickerRow`; dates
`FormDateField`.

### §5.3 Cards, panels and containers

Phone: `Card`/`PremiumSurface`, `cardBg`, radius `l`, elevation 1. Desktop: radius `md`, `border` outline, no shadow.
`KpiCard`: value `headlineMedium`, label `labelSmall` (12), chevron in the card colour at full opacity (fixes F12:
secondary 6.16, primary 4.83, new success 5.79). `solidTint` for tinted panels. `HeroBanner` unchanged.

### §5.4 Tables and data presentation

`AppDataTable` (desktop) / cards (phone). Header `labelMedium`; cell `titleSmall` / `bodySmall`; row 36, header 44;
hovered row `primarySoft` 50%. Money right-aligned via `tableMoney` with tabular figures. Status via `StatusPill` or
`AppStatusChip` (§5.5).

### §5.5 Status badges and indicators

**Canonical:** `AppStatusChip(label, tone, icon)`. **`StatusPill(label, color)` keeps its API** and resolves its
colours through a new pure function in `design_tokens.dart`:

```dart
/// What a StatusPill drawn in [color] shows, in the look in use.
({Color background, Color foreground}) statusPillColors(Color color, {required Color surface, Color? hoveredSurface})
AppTone? toneForColor(Color color)   // exact match against the current palette, else null
```

Every `StatusPill` input found in code (126 calls; variable arguments resolved through their helper functions, for
example `billStatusColor`, `levyStatusColor`, `serviceColor`, `workOrderColor`, `fdStatusColor`, `chequeColor`):

| Input colour (value at build time) | Source | Mapping | Text on pill (worst of card and hovered row) |
|---|---|---|---|
| `AppTheme.success` | 13 direct + most helpers | `AppTone.success` (opaque tone pair) | Light 5.98, deck 10.03 |
| `AppTheme.warning` | 18 direct + helpers | `AppTone.warning` | 6.20 / 10.78 |
| `AppTheme.error` | 7 direct + helpers | `AppTone.danger` | 5.70 / 9.08 |
| `AppTheme.primary`, `AppTheme.info` | 9 direct + helpers | `AppTone.info` | 7.19 / 10.27 |
| `AppTheme.textSecondary`, `textTertiary`, `textPrimary` | 9 direct + helpers | `AppTone.neutral` | 7.82 / 9.04 |
| `AppTheme.secondary` | 1 direct (`chart_of_accounts_screen.dart`) | own hue: 12% tint, text `secondary` | Light 4.86, deck 5.10 |
| Hardcoded visitor colours `#D97706`, `#0EA5E9`, `#DC2626`, `#16A34A`, `#6B7280` | `visitor_entities.dart:69-73` via `v.status.color` | fallback | Light → `#9D5604` 4.64, `#096E9C` 4.72, `#C42020` 4.60, `#107636` 4.73, `#626875` 4.55; deck → `#0EA5E9` 5.02, `#888E9B` 4.52, `#E55B5B` 4.51 |
| Defaulters `#F2B400`, `#9B1C1C` (`color` argument) | `defaulters_screen.dart` | fallback | Light `#876400` 4.77, `#9B1C1C` 6.22; deck `#E15A5A` 4.51 |
| `Colors.grey` | `flat_recovery_sheet.dart` | fallback | Light `#6B6B6B` 4.54; deck `#9E9E9E` 5.18 |
| Any other colour | future code | fallback | ≥ 4.5 by construction |

**Fallback (unknown colours):** background = the colour at 12% over the pill's surface (as today). Foreground = the
same hue and saturation with HSL lightness moved in 1% steps (darker in Light, lighter in the deck) until contrast is
≥ 4.5:1 against **both** the background composited over the card and over the hovered table row (Light `#F4F8FF`;
deck `primarySoft` 50% over the lightest card composite). The loop ends at black/white, which always passes.

Tone backgrounds are opaque, so a hovered row cannot change their contrast. Dots and icons: ≥ 3:1 and always beside
a word.

### §5.6 Dialogs, bottom sheets and notifications

- `AlertDialog` (themed) / `confirmRemove`: phone title `headlineSmall`, desktop `titleLarge`; destructive action in
  `error`.
- `showAppSheet`: sheet with handle on phone, side panel on desktop; barrier `scrim`; panel shadow level 4.
- **Toasts (decision 5): one look for `AppToast` and the theme snackbar** (so the 111 direct `showSnackBar` calls
  match): `cardBg` card, radius `m`, elevation level 2, text `textPrimary` `bodyMedium`, a leading tone icon from
  `kToneColors[tone].foreground` (Light ≥ 5.70, deck ≥ 9.04 on its own background; on white: info 8.23, success 6.57,
  warning 6.80, danger 6.54). The theme snackbar has no tone, so it shows no icon, only the card look; action text
  `primaryText`. `AppToast` API unchanged.
- Persistent problems: `AppErrorBanner`, `ConnectionBanner`, `EmergencyBanner` (tone colours).

### §5.7 Loading, empty and error states

| State | Component | Phase 3 change |
|---|---|---|
| Loading list | `SkeletonList`, `AppDataTable` skeleton rows | — |
| Loading page/action | `AppLoader` | — |
| Empty | `AppEmptyState` | title `titleMedium`, hint `bodySmall` instead of literals |
| Error | `AppErrorState`, `AppErrorBanner` | same; keep Retry and live region |
| Success | `AppSuccessState` | — |
| Offline | `ConnectionBanner` | — |
| Permission denied | **deferred to Phase 5** (decision 6) | none in Phase 3 |

---

## §6. Accessibility, touch, responsive, localization

### §6.1 Contrast requirements (WCAG 2.1 AA)

| Element | Minimum | Scope in Phase 3 |
|---|---|---|
| Text | 4.5:1 on every surface the component can sit on | Theme and shared widgets; §6.5 lists what remains |
| Interactive boundaries and state indicators | 3:1 (§6.6) | Outlined buttons, text fields, dropdowns, checkbox, switch, radio; the segmented outline and its keyboard focus outline are covered by §6.7 (DD-022, approved) |
| Decorative borders, dividers | none | `border` only; never a control's only boundary |
| Meaningful icons, focus indicators | 3:1 | Palette semantics, `primary`, accent tiles (white icon at tile centre) |
| Status | word + colour (+ icon) | unchanged rule |

### §6.2 Touch and keyboard

Phone ≥ 48×48; no `shrinkWrap`/`compact` in `shared/widgets/`. Desktop ≥ 32 click targets, visible hover and focus
(locked by `theme_hover_states_test.dart`), logical tab order, Enter/Esc in `AppFormPage`, no keyboard traps,
translated tooltips on icon-only buttons.

### §6.3 Responsive

Single breakpoint 1024 (no new ones). Same tokens in both profiles; only component themes differ (density, radius
`md`/`lg`, outline instead of shadow on desktop). Phone layouts survive 1.3× text; bottom bar capped at 1.15×.

### §6.4 Localization

Phase 3 adds **no user-facing strings** (the denied state moved to Phase 5). Shared widgets keep translating their own
labels. Devanagari line height ≥ 1.4 kept; `labelSmall` at 12 px is checked in Marathi at 390 px and 1.3×.

### §6.5 Known exceptions after Phase 3 (not fixable in this phase)

| ID | Exception | Where | Why not now | Phase |
|---|---|---|---|---|
| E1 | *Resolved:* `SegmentedButton` hovered/selected text moves to `primaryText` in Phase 3 (decision 10, assertion change 3). ID kept so earlier references stay valid | — | — | 3 |
| E2 | Navigation shell text in `primary` on tints/canvas: sidebar active item on `primarySoft` (4.22), "← Dashboard" strip on canvas (4.43), avatar initial on `primarySoft`, phone bar selected label on a 14% primary indicator | `app_shell.dart:239, 457-495, 645`; `phone_bottom_bar.dart:77-83` | Navigation is Phase 4; `menu_architecture_test.dart:280` asserts the selected entry is `primary` | 4 |
| E3 | Feature text in `primary`: 26 lines in 20 files; passes only where drawn on a white card | `lib/features` | Feature files out of scope | 6–7 |
| E4 | Feature text in hardcoded colours outside `StatusPill` (visitor statuses, defaulters amber `#F2B400` 1.63:1, accounts-agent HUD, complaint priority) | 8 files with `Color(0x` | Feature files out of scope (audit C1–C3) | 6–7 |
| E5 | Feature literal text sizes below 12 px (103 lines) and 41 `shrinkWrap`/`compact` targets | `lib/features` | Out of scope | 7–8 |
| E6 | Category uses of status colours (§2.5) | `lib/features` | Out of scope | 7 |
| E7 | Direct `kAccents[3]`/`[5]`/`[7]` uses keep amber/green/coral (owes/paid; AI assistant, help, sign-out in the More sheet) | `resident_dues_card.dart:66`, `my_bills_screen.dart:166`, `my_ledger_screen.dart:146`, `phone_bottom_bar.dart:223-273` | Intentional status meaning in features; More sheet is navigation (Phase 4) | 4, 7 |
| E8 | Feature-built control borders (`Border.all`, `OutlineInputBorder`, custom checkboxes) that do not go through the theme | `lib/features` | Out of scope; the §6.6 tests cover the theme and shared widgets only | 7 |
| E9 | `SegmentedButton` outer outline was the decorative `border` (Light 1.28:1); `hairline` alone fails in the deck (selected `primarySoft` 2.98:1; pressed overlay 2.79:1). **Resolved by DD-022 (§6.7, Options A + B′): outline `hairline`; selected fill and overlays re-derived from existing tokens; heavier selected label.** | `app_theme.dart:344-355` | In scope of Phase 3 (approved 2026-12-12); implementation pending, in §12 item 4 | **Resolved by decision; implementation pending** |
| E10 | `SegmentedButton` keyboard focus was shown only by a faint overlay (about 1.1:1). **Resolved by DD-022 (§6.7): while any segment has keyboard focus the whole outline and dividers become `primary`, 2 px (≥ 3.80:1 Light, ≥ 8.61:1 deck against every fill and parent surface).** | `app_theme.dart:344-355` | Part of DD-022; in §12 item 4 | **Resolved by decision; implementation pending** |

### §6.7 E9 and E10: `SegmentedButton` outline, selected cue and focus ring (DD-022, APPROVED 2026-12-12; implemented)

**Approved by the user on 2026-12-12 as documented here: Option A + Option B′, including the whole-control 2 px `primary`
keyboard focus outline (E10) and the G1–G7 test coverage.** B′ is Option B built so that it works in Hindi and Marathi.
Implemented 2026-12-12 (§13). G1–G7 run by default (§9.1).

**Investigation (code and Flutter source, 3.47).**
- One theme serves the 27 `SegmentedButton`s in `lib/features` (the accounts-agent HUD has its own theme,
  `agent_hud.dart:127`, out of scope). Today: stadium shape; `side` = `border` (decorative, 1.28:1 on white); selected
  fill `primarySoft`; hovered/selected label `primary`; overlay 8% hover, 14% pressed; focus unthemed. 10 of the 27 call
  sites pass `showSelectedIcon: false`, so there the selected state is carried only by fill and label.
- **The outline is resolved per control, not per segment** (`segmented_button.dart:449-456, 648-653`): its states are
  *selected* (true whenever anything is selected), *hovered* and *focused* (true if any segment is), *disabled*. The same
  `side` also draws the dividers between segments. Fill, overlay, label and text style are resolved **per segment**
  (hovered, pressed, focused, selected of that segment). The tests are built on this split.
- A theme `textStyle` **replaces** the default label style (it is not merged), so it must carry the role's size: 16 phone,
  14 desktop. The desktop theme therefore needs its own copy built from its own `labelLarge`.
- Fonts: Inter is a variable font (any weight). **Noto Sans Devanagari ships only Regular 400 and SemiBold 600**
  (`pubspec.yaml`). A selected label at 700 would resolve to the same SemiBold face as today's 600, so Option B as
  written (selected w700) gives Hindi and Marathi no cue at all.

**Why `hairline` alone is not enough.** Light is fine (3.71 against `primarySoft`). In the deck `#5B7096` is 2.98 against
opaque `primarySoft` and 2.79 against an unselected segment under the 14% pressed overlay. Decision 3 fixes the boundary
colours, so the surface behind the outline changes, not the outline colour.

**Options.**

| Option | What changes | Meets 3:1 (boundary) | Cost |
|---|---|---|---|
| **A + B′ (approved)** | Outline `hairline`; selected fill `alphaBlend(primary 6%, inputFill)`; overlays 4% hover, 5% pressed and focused; label weight 500 unselected, 600 selected; focus ring (E10) | Yes, every state, both looks (tables below) | `app_theme.dart` only; no new token; deck selected-fill difference falls 1.23 → 1.08; unselected labels lighten from 600 to 500 |
| B as first written (selected w700) | A plus selected 700 | Same numbers | **Fails its purpose in Hindi/Marathi** (no 700 face); also widens the selected segment |
| C | New token `segmentSelected` | Yes | New token needs separate approval; duplicates something derivable |
| D | Keep `border` | **No** (1.28:1) | 27 controls without a 3:1 boundary; not a resolution |

**Approved values (A + B′).**
- `side` (per control): disabled → `border` (exempt); focused → `primary`, width 2; otherwise `hairline` (= `fieldBorder`).
  The 2 px focus ring is drawn inside the control's box (default stroke alignment), so nothing reflows.
- `backgroundColor`: selected → `Color.alphaBlend(primary.withValues(alpha: 0.06), inputFill)` (Light `#E4ECF9`, deck `#0B1D2E`); else `cardBg`.
- `foregroundColor`: selected or hovered → `primaryText`; else `textSecondary`.
- `textStyle`: the role's `labelLarge` with `fontWeight` w600 when selected, w500 when not. Semi-bold (600) equals today's weight, so the
  selected label does not change; unselected labels become lighter (Latin w500; Devanagari resolves to Regular 400).
- `overlayColor`: pressed or focused → `primary` 5%; hovered → `primary` 4%; else none.
- Built by one shared helper used by both `lightTheme` and `desktopTheme` (the latter passes its own `labelLarge`).

**Contrast method.** WCAG 2.1; translucent colours composited per 8-bit channel over the opaque base (§4.3); deck
`cardBg` over the §4.4 composites gives unselected bases `#0B1224` (darkest) and `#0B1427` (lightest); `inputFill` is
`#F3F5F9` (Light) and `#0A1122` (deck). The outline is measured against both sides: the fill inside (per state) and the
parent surface outside. Disabled is exempt. All figures below were produced by script (`calc.py`/`e9.py` in the session
scratchpad) and cross-checked against the earlier hand figures; every earlier §6.7 number was reproduced. They remain
design-time figures; the tests (G1–G7) are the evidence.

*Outline `hairline` against the fill inside the segment (minimum 3:1):*

| State | Light unselected | Light selected | Deck unselected (dark / light card) | Deck selected |
|---|---|---|---|---|
| Rest | 4.24 (`#FFFFFF`) | 3.57 (`#E4ECF9`) | 3.73 / 3.68 | 3.42 (`#0B1D2E`) |
| Hover (4%) | 4.02 | 3.40 | 3.50 / 3.44 | 3.18 |
| Pressed or focused (5%) | 3.95 | 3.34 | 3.44 / 3.37 | 3.11 |

*Outline `hairline` against the parent surface outside (minimum 3:1):* Light `cardBg` 4.24, canvas 3.89, hovered row 3.98,
`inputFill` 3.89, `primarySoft` 3.71. Deck card 3.73 / 3.68, canvas 3.97 / 3.49, hovered row 3.34, `inputFill` 3.77.

*Labels (minimum 4.5:1):* Light selected `primaryText` 5.25 / 5.00 / 4.91 (rest / hover / pressed-or-focused); unselected
`textSecondary` 6.17 / 5.84 / 5.74. Deck selected `primaryText` 9.45 / 8.79 / 8.61; unselected `textSecondary` 8.45
down to 7.64.

*E10 focus ring, `primary` 2 px, against the fill inside (minimum 3:1):* Light unselected 4.83 / 4.58 / 4.49
(rest / hover / pressed-or-focused), selected 4.07 / 3.87 / 3.80; deck unselected 10.32 down to 9.33, selected 9.45 /
8.79 / 8.61. *Against the parent outside:* Light `cardBg` 4.83, canvas 4.43, hovered row 4.54, `inputFill` 4.43,
`primarySoft` 4.22; deck 9.24 to 10.99. Lowest anywhere: Light selected segment under pressed or focused, 3.80.

*Why these overlay values:* a 10% selected fill with the old overlay sizes (8% hover, 10–14% pressed) takes the deck
selected segment to 2.69 hovered and 2.56 pressed, and an unselected segment to 2.79 under 14%; lowering the fill and the
overlays keeps the outline at its approved value.

**E10 (keyboard focus visibility).** Today nothing but a faint overlay marks the focused segment (Material's default,
roughly 10%, ≈ 1.1:1). The outline state is per control, so "any segment focused" can recolour the whole outline and its
dividers: `primary`, 2 px, 3.80:1 or more against every fill and parent in both looks (above). That is a compliant
non-text focus indicator without a new widget, a new token or a feature edit. Limits stated: it marks the *control*, not
the single focused segment (the 5% overlay still marks the segment); a mouse click does not show it, because Flutter
buttons take focus from the keyboard only in practice, but G7 proves the keyboard path and the hover non-path.

**Selected cue (Option B′).** The selected fill is close to the unselected fill (1.19:1 Light, 1.08:1 deck, against 1.15
and 1.23 today), so selection is carried by label colour **and** weight. Weights 600/500 differ in Latin and (400/600) in
Devanagari. Consequence to watch in the screenshots: segments are equal width (the widest label sets the width), so
selecting the widest label may widen the whole control by a pixel or two. The unit environment cannot measure this
(its test font has no weights), so it is a §9.2 screenshot check.

**Still not covered (stated, not hidden):** the accounts-agent HUD theme; any feature that passes its own `style`;
selected-state visibility rests on label colour and weight; the whole-control focus ring does not identify which segment.

**Tests (additions in `theme_hover_states_test.dart`; run by default since implementation).** Both
`AppLook` values; phone theme and desktop theme (desktop gets its own segmented theme, so it is resolved separately).

| ID | Assertion |
|---|---|
| G1 | Outline per control: rest, selected and hovered+selected = `hairline` (never `border`); focused+selected = `primary`, width ≥ 2; disabled = `border` |
| G2 | For every segment state {rest, hovered, pressed, focused} × {unselected, selected} on every parent surface: composite fill, then overlay (rounded to 8 bits); `hairline` against that fill ≥ 3:1 |
| G3 | `hairline` and the focus ring against every parent surface ≥ 3:1 (Light: `cardBg`, canvas, hovered row, `inputFill`, `primarySoft`; deck: the §4.4 composites and `inputFill`) |
| G3b | The focus ring against every composited fill, every state, every parent ≥ 3:1 |
| G4 | Label against the composited fill ≥ 4.5:1 in every state and parent; hovered and selected labels = `primaryText` |
| G5 | Selected fill = `alphaBlend(primary 6%, inputFill)` and is not `primarySoft`; unselected = `cardBg`; no `isDeck` colour branch (§9.3 criterion 7) |
| G6 | Selected weight 600, unselected < 600 (straddles the Noto 400/600 faces), size = the theme's `labelLarge` size (16 phone, 14 desktop) |
| G7 | Rendered check: pump a real `SegmentedButton`; the border Flutter paints (`_SegmentedButtonRenderWidget.enabledBorder.side`) is `hairline` at rest and on mouse hover, and `primary` ≥ 2 px after Tab |

**How the tests were validated.** In the repository with the switch on and the source unchanged, 15 of the 16 E9 tests fail (the one that passes is the deck label check, which already holds); that is the expected red phase and shows they detect today's defect. In a throwaway copy of `mobile/` in the session scratchpad with the proposed theme
patched in (and the Phase 3 `hairline`, `inputFill`, canvas and `primaryText` values): G1–G7 pass in both looks. A
negative control (selected fill back to `primarySoft`, overlays 8/14%, outline `border`) fails G1, G2 and G3 as it must.
The repository's application code was not touched. In the copy the one existing assertion that fails is
`theme_hover_states_test.dart:43` (hovered segment foreground), which is exactly approved assertion change 3; the repo
version is unchanged and passes.

### §6.6 Interactive boundaries: requirement and test method

**Requirement (WCAG 2.1 SC 1.4.11, non-text contrast).** Each pair in the table below reaches at least **3:1**, in
both looks, on every listed surface. A pair is a boundary or state indicator and a colour it is actually seen against;
no colour is compared with itself. Disabled controls are exempt. Text on these controls (labels, helper and error text)
follows the 4.5:1 text rule of §6.1 and is tested separately (§9.1).

**Method** (in `theme_hover_states_test.dart`):

1. **Resolve rendered values.** Read each colour from the theme property Flutter paints, for the state in the table
   (`{}`, `{hovered}`, `{focused}`, `{selected}`, `{error}`), never from the palette directly:
   - outlined button: `ButtonStyle.side`, `ButtonStyle.backgroundColor`;
   - text field and dropdown: `InputDecorationTheme.enabledBorder`, `focusedBorder`, `errorBorder`,
     `focusedErrorBorder`, `fillColor`;
   - checkbox: `CheckboxThemeData.side`, `fillColor`, `checkColor`;
   - switch: `SwitchThemeData.trackColor`, `trackOutlineColor`, `thumbColor`;
   - radio: `RadioThemeData.fillColor`.
2. **Composite.** Blend every translucent colour over what is behind it and round to 8 bits, as
   `design_tokens_test.dart` does. A transparent interior counts as the parent surface. Deck surfaces are the §4.4
   composites over the darkest and the lightest backdrop.
3. **Cover every look and theme.** Run each row for both `AppLook` values. Resolve `AppTheme.lightTheme` (phone) and
   `AppTheme.desktopTheme(...)` (desktop) as the row's "Theme" column says. *Desktop inherits* means `desktopTheme`
   does not override that component theme today; the test still resolves it, so a later override cannot break a pair
   unnoticed.
4. **Assert.** One assertion per pair and per listed surface, on the ratio (not only the token name), against the
   row's minimum.

**Parent surfaces** (the only surfaces on which the theme and shared widgets place these controls; adding one means
adding it to the tests):

- **P-card:** `cardBg`, `surface`, hovered table row (`primarySoft` 50% over `cardBg`).
- **P-field:** P-card plus `inputFill` and the role-matrix hover (`primarySoft` 60% over `cardBg`).
- **P-check:** P-card plus the role-matrix hover.
- **P-switch:** `cardBg`, `surface`, `FormSwitchTile` on-tint (`primarySoft` 50% over `cardBg`).

**Pair table.** The estimates are design-time calculations, the lowest value over the listed surfaces; they are not
evidence.

| ID | Control and state | Theme | Foreground (rendered value) | Measured against | Min | Est. Light / deck |
|---|---|---|---|---|---|---|
| B1 | Outlined button, rest | phone | `side({})` = `hairline` | P-card (`backgroundColor({})` is transparent) | 3:1 | 3.89 / 3.34 |
| B2 | Outlined button, rest | desktop | `side({})` = `hairline` | `backgroundColor({})` = `cardBg`; P-card | 3:1 | 3.89 / 3.34 |
| B3 | Outlined button, hovered / focused | both | `side({hovered})`, `side({focused})` = `primary` | `backgroundColor({hovered})` = `hoverFill`; P-card | 3:1 | 4.22 / 8.24 |
| T1 | Text field, unfocused | both | `enabledBorder` = `fieldBorder` | `fillColor` = `cardBg`; P-field | 3:1 | 3.89 / 3.28 |
| T2 | Text field, focused | both | `focusedBorder` = `primary` | `fillColor`; P-field | 3:1 | 4.43 / 9.07 |
| T3 | Text field, error | both | `errorBorder`, `focusedErrorBorder` = `error` | `fillColor`; P-field | 3:1 | 5.10 / 6.09 |
| D1–D3 | Dropdown (`DropdownButtonFormField`), unfocused / focused / error | both | as T1–T3, resolved from the dropdown's own decoration | as T1–T3 | 3:1 | as T1–T3 |
| C1 | Checkbox, unselected | phone (desktop inherits) | `side` = `fieldBorder`; `fillColor({})` transparent | P-check | 3:1 | 3.89 / 3.28 |
| C2 | Checkbox, selected | phone (desktop inherits) | `fillColor({selected})` = `primary` | P-check | 3:1 | 4.43 / 9.07 |
| C3 | Checkbox, selected tick | phone (desktop inherits) | `checkColor({selected})` = `onPrimary` | `fillColor({selected})` = `primary` | 3:1 (the existing ≥ 4.5 assertion is kept) | 4.83 / 11.27 |
| S1 | Switch off, track | phone (desktop inherits) | `trackOutlineColor({})` = `fieldBorder` | P-switch, off-state surfaces (`cardBg`, `surface`) | 3:1 | 3.89 / 3.34 |
| S2 | Switch off, thumb | phone (desktop inherits) | `thumbColor({})` = `fieldBorder` | `trackColor({})` = `inputFill` | 3:1 | 3.89 / 3.77 |
| S3 | Switch on, track | phone (desktop inherits) | `trackColor({selected})` = `success` | P-switch | 3:1 | 5.30 / 8.69 |
| S4 | Switch on, thumb | phone (desktop inherits) | `thumbColor({selected})` = `onPrimary` | `trackColor({selected})` = `success` | 3:1 | 5.79 / 10.6 |
| R1 | Radio, unselected | phone (desktop inherits) | `fillColor({})` = `textTertiary` | P-check | 3:1 | 4.88 / 5.51 |
| R2 | Radio, selected | phone (desktop inherits) | `fillColor({selected})` = `primary` | P-check | 3:1 | 4.43 / 9.07 |

**Opaque deck `primarySoft`.** No control boundary may sit on it (`fieldBorder` est. 2.98:1, §4.4). No shared control
does today; its opaque uses carry text only (`role_matrix.dart:292`, `typeahead_field.dart:237`).

**Design-time result.** Every pair meets its minimum in both looks; the lowest is C1 and T1 in the deck at est.
3.28:1 on the role-matrix hover. No failure was found and no approved value is questioned. For reference, today's deck
off-track fill `#1C2A47` would give the S2 thumb 2.86:1 (hence `inputFill`), and today's white thumb on deck `success`
is 1.92:1 (hence `onPrimary` for S4).

**If a pair fails** during implementation, stop and report it. No approved value (decision 3) or assertion changes
without the user's approval.

---

## §7. Technical architecture

- **Tokens:** `AppPalette` gains `primaryText`, `info`, `infoSoft`, `hairline`, `inverseSurface`, `snackbarAction`,
  `skeleton`, `skeletonShine`, `scrim`, `raisedShadow`, `barShadow`, `overlayShadow`; getters added on `AppTheme`;
  existing getters keep their names (`hairline`, `skeleton`, `inverseSurface` now read the palette).
  `design_tokens.dart` gains `AppRadius`, `AppSize`, `AppElevation`, `AppSpacing` additions, `toneForColor`,
  `statusPillColors`.
- **Consumption:** shared widgets read only `AppTheme` getters, `kToneColors`, the scales and
  `Theme.of(context).textTheme`; no `Color(0x`, literal radius or `fontSize:` in `shared/widgets/` (exceptions:
  `DuxWordmark` size API, `kAccents` constants).
- **Both looks:** components never branch on `isDeck` for a colour; the remaining `isDeck` branches are structural
  (transparent scaffold over the backdrop, glass, deck border on `HeroBanner`). Parity is enforced by the required
  `AppPalette` fields and by tests that run every rule for `AppLook.values`.
- **Accents (decision 4, as amended by DD-024):** `kAccents` (public, indexed) keeps **every gradient value unchanged**: the
  amber and green light-end darkening that decision 4 once included is **withdrawn** (DD-024), and teal was never changed.
  `accentFor(key)` keeps its hash and slot index; for the four slots whose hue implies a status it returns a non-status hue
  instead: slot 3 amber → sky `#4FB3F0`/`#0369A1`, slot 4 rose → fuchsia `#D96BE8`/`#A21CAF`, slot 5 green → slate
  `#8A9BB5`/`#475569`, slot 7 coral → purple `#B07CF5`/`#6D28D9`. Services hashed to blue, violet, teal and indigo keep
  exactly their colour; services on the four status-hued slots change once to a stable new hue. Direct `kAccents[i]` uses are
  unaffected (E7): amber, rose, green and coral stay amber, rose, green and coral. White icons that fail 3:1 are handled by
  the icon rule below, not by changing colours. Approved by decisions 11 and 12, DD-023 and DD-024.
- **Icon rule (DD-023, APPROVED 2026-12-12; implemented).** `kAccents` keeps every gradient value (teal, amber and
  green included) and every accent identity. What changes is the icon on the tile (`AccentBadge`, a private rule; its
  public API, `kAccents` and `accentFor` are untouched): **white only when the complete icon footprint reaches 3:1;
  otherwise `AppTheme.brandNavy` `#0A123B`** (existing constant, no new token). This replaces the earlier centre-only check,
  which left white icons below 3:1 at the light corner of several tiles.
  - *Footprint.* `AccentBadge` draws the icon in a box of half the tile size, centred, on a `topLeft → bottomRight`
    gradient. On a square tile the gradient position at a point is the mean of its x and y fractions, so the box spans
    positions **0.25 to 0.75** (corner to corner). The glyph lies inside the box, so the box is the conservative
    footprint. Contrast is lowest at the light end (0.25) for white and at the dark end (0.75) for ink (checked at 51
    positions; the implementation samples 9, which gives the same result). The rendered-pixel tests confirm the footprint
    on real painted glyphs.
  - *Method.* WCAG 2.1; gradient colour = per-channel sRGB lerp (Flutter's own interpolation); the tile is opaque and the same
    in both looks, so no look, state or parent surface changes any figure. Tiles are 38 to 44 px in current use; the footprint
    is proportional.
  - *All tiles (worst case over the footprint, 3:1 minimum), with the original gradients:*

    | Tile | White (worst, at 0.25) | `#0A123B` (worst, at 0.75) | Icon |
    |---|---|---|---|
    | slot 0 blue | 3.42 | 3.53 | white |
    | slot 1 violet | 3.39 | 3.44 | white |
    | **slot 2 teal** | **2.22** | 5.12 | **ink** |
    | **slot 3 amber** | **2.17** | 5.35 | **ink** |
    | **slot 4 rose** | **2.68** | 4.21 | **ink** |
    | **slot 5 green** | **2.20** | 5.26 | **ink** |
    | slot 6 indigo | 3.88 | 2.79 | white |
    | **slot 7 coral** | **2.84** | 4.12 | **ink** |
    | `accentFor` **sky** (slot 3) | **2.89** | 3.94 | **ink** |
    | `accentFor` fuchsia (slot 4) | 3.55 | 3.44 | white |
    | `accentFor` slate (slot 5) | 3.52 | 3.10 | white |
    | `accentFor` purple (slot 7) | 3.72 | 3.12 | white |

    Six tiles take the dark icon: teal, amber, rose, green, coral and sky. Every tile has at least one colour that clears
    3:1 over its whole footprint (the chosen one is never lower than 3.39 for white or 3.94 for ink), so no tile is left
    without a compliant icon, and the rule never reduces a requirement.
  - *Consequences.* Dark icons on six tiles, among white icons on the other six: services that hash to teal and sky, and
    wherever `kAccents` amber, green, rose or coral are used directly (E7). Gradients, hues and the `accentFor` slot mapping
    are unchanged. The check is made again in the screenshots (More sheet).
  - *Tests.* In `design_tokens_test.dart`: always on, the rule table above, the chosen colour at least 3:1 over the whole
    footprint for every tile, exactly those six tiles on ink, white failing 3:1 at the light end of each of them, and every
    `kAccents` gradient untouched. Always on: a rendered check for all 12 tile variants in both looks at 38 and
    44 px that paints the real `AccentBadge`, paints the same gradient without an icon, finds every fully painted glyph pixel
    and asserts the painted icon colour against the gradient pixel behind it at 3:1 or better, plus the `Icon` colour itself.
- **Amber and green darkening withdrawn (DD-024, 2026-12-12).** Decision 4 originally lowered the light end of amber
  (`#FFB454 → #F09A2E`) and green (`#5BD98B → #33B86A`). That darkening is withdrawn: both keep their original gradients and
  their icon contrast is handled by the icon rule above. All other approved colour changes stand.
- **Service identity vs status (decision 12):** service accents identify *what* something is; `success`, `warning`,
  `error` and the status tones say *how it is*. An `accentFor` service tile must not use a hue that reads as a status
  (green, amber/orange, red or pink-red). Slot 4 rose is re-hued for that reason: next to `error` pills it reads as
  danger. `error`/`errorSoft` and `AppTone.danger` stay reserved for status and are never returned by `accentFor`.
- **Localization and accessibility:** no change to `context.tr`/`trf`; existing semantics kept.

---

## §8. File-level scope (approved 2026-12-12)

### §8.1 Files to modify

| # | File | Change |
|---|---|---|
| 1 | `mobile/lib/core/theme/app_theme.dart` | §4.2–§4.6 values and new palette fields (both looks); move look literals into the palette; `primaryText` in text foregrounds including segments (§4.3); `hairline` at boundary grade and on the phone outlined button; `fieldBorder` outlines (fields phone and desktop, checkbox); switch off-track, thumbs and outline (§5.1); `labelSmall`; radius and elevation tokens; `cardTheme.shadowColor`; scrim; snackbar card look; `money()`; **segmented-button theme (DD-022): `hairline` outline, 2 px `primary` keyboard focus outline, selected fill, overlays, label weights, one helper for the phone and desktop themes** |
| 2 | `mobile/lib/core/theme/design_tokens.dart` | `AppSpacing` additions; `AppRadius`, `AppSize`, `AppElevation`; `toneForColor`, `statusPillColors` |
| 3 | `mobile/lib/shared/widgets/app_widgets.dart` | `AppPrimaryButton` compact 48; `AppToast` card + tone icon; `KpiCard` roles and full-colour chevron; `AppErrorBanner`/`AppErrorState`/`AppEmptyState` roles |
| 4 | `mobile/lib/shared/widgets/app_data_table.dart` | `StatusPill` via `statusPillColors`; `TwoLineCell`, header and cell roles; radii |
| 5 | `mobile/lib/shared/widgets/app_status.dart` | Text roles; `AppRadius.pill` |
| 6 | `mobile/lib/shared/widgets/app_form.dart` | Action-bar shadow → `AppElevation.bar`; literal sizes → roles |
| 7 | `mobile/lib/shared/widgets/premium.dart` | `accentFor` service hues (slots 3, 4, 5, 7 only); `AccentBadge` whole-footprint icon colour rule (DD-023); **`kAccents` gradient values unchanged** (DD-024); `PremiumSurface` shadow token |
| 8 | `mobile/lib/shared/widgets/typeahead_field.dart` | Highlight text `primaryText`; literal size → role |
| 9 | `mobile/lib/shared/widgets/role_matrix.dart` | Header text `primaryText`, 11 → 12 px |
| 10 | `mobile/lib/core/layout/phone_bottom_bar.dart` | Bar shadow → `AppElevation.bar` only (no navigation, label or accent change) |
| 11 | `mobile/lib/core/layout/app_sheet.dart` | Barrier `scrim`; panel shadow `AppElevation.overlay` |

### §8.2 Tests to modify (§9.1): as done

| File | What happened |
|---|---|
| `mobile/test/design_tokens_test.dart` | Extended: "Phase 3 tokens" group, accent pins, `accentFor` slot 3/4/5/7 tests, C1 icon group (maths and rendered pixels); approved assertion change 1 |
| `mobile/test/theme_hover_states_test.dart` | Extended: E9/E10 G1–G7, `AppFilterPill` hit-target group; approved assertion changes 2 and 3 |
| `mobile/test/app_look_test.dart` | Extended 2026-12-12 (final pass): one test, "the Command deck keeps its values; only the control boundaries change and primaryText, info and infoSoft are added". "Light is the default" already existed ("Light is the default when nothing has been saved") and is unchanged. The deck's `primaryText`, `info`, `infoSoft`, `fieldBorder` and `hairline` were also asserted in `design_tokens_test.dart` ("deck keeps its colours except the control boundaries") |
| `mobile/test/marathi_screens_test.dart` | Extended: shared widgets in Marathi at 390 px and 1.3x text, both looks (no overflow; pills, chips, filter pills and segments not cut) |
| `mobile/test/app_form_test.dart` | Re-run only, passes unchanged (no shared form widget changed size beyond text roles) |
| `mobile/test/dashboard_states_test.dart` | Re-run only, passes unchanged |

Re-run only, never edited (they pin values Phase 3 keeps): `mobile/test/menu_architecture_test.dart`,
`mobile/test/bank_reconciliation_statement_test.dart`. No other test file is in scope.

### §8.3 New files

None. (`AppDeniedState` deferred to Phase 5.)

### §8.4 Documentation after implementation: as done

All three reference files exist and are Git-tracked; each was updated in the final pass (2026-12-12), keeping its structure and
unrelated content:

- `docs/mobile/MOBILE_DESIGN_SYSTEM.md`: status line; colour table (Light values after Phase 3, `primaryText`, `info`, text-safe
  `success`/`warning`/`error`, `fieldBorder`/`hairline` as the interactive boundary, `border` decorative); type roles incl.
  `labelSmall` 12 and `AppTheme.money`; `AppRadius`/`AppSize`/`AppElevation`/`AppSpacing` additions; filter pill (48 x 48 hit area where
  the parent has room, semantics bounds not verified), toast, segmented control; pitfall 3 (status colours); accent rules.
- `.claude/skills/duxos-society-design/references/design-system.md`: palette table, new tokens, `primaryText`/boundary rules, shared
  widgets take sizes from roles, scales, filter pill; two improvement candidates marked done.
- `.claude/skills/duxos-society-design/references/brand-principles.md`: Light look description (cool neutrals, `primaryText`,
  boundaries), accent rule (no status hues, icon white or `brandNavy`), service accents vs status.

Also updated: this document (§13), `docs/ui-ux/PROJECT_STATUS.md` and `docs/ui-ux/DESIGN_DECISIONS.md` (results added to DD-015 to
DD-024; DD-025 added). Earlier decisions that still apply: DD-002, DD-004, DD-005, DD-006, DD-009, DD-010, DD-011. Decision 9 (file
name) has no entry.

### §8.5 Reused unchanged

`AppPage`, `AppFormPage`, `FormSection`, `FormGrid`, `FormDateField`, `showAppSheet` (API), `AppSheetFrame`, `PickerRow`,
`AppDataTable` (API), `KpiGrid`, `AppLoader`, `SkeletonList`, `Shimmer`, `AppSuccessState`, `AppConnectionBanner`,
`ConnectionBanner`, `confirmRemove`, `AppFilterPill`, `HeroBanner`, `DuxLogo`, `DuxWordmark`, `AppMotion`, `kToneColors`
values.

### §8.6 Out of scope

- Every file under `mobile/lib/features/` (E3–E8).
- `core/layout/app_shell.dart` and navigation labels/indicators (E2, Phase 4); `core/router/`, `core/navigation/`,
  `core/config/`, `core/api/`.
- APIs, database, permissions, roles, form codes, field edition, business logic, backend, deployment, `pubspec.yaml`.
- Brand constants, `heroGradient`, logo, splash (Phase 2).
- `AppDeniedState` and any new user-facing string (Phase 5).
- `withOpacity` sweep (Phase 8); golden tests (separate approval).

---

## §9. Tests and acceptance criteria

### §9.1 Tests (extend; no assertion removed or weakened)

| File | Mode | Looks and layouts | Add |
|---|---|---|---|
| `design_tokens_test.dart` | Extended | Both `AppLook` values | Exact token values (§4.2–§4.5); text tokens and `primaryText` ≥ 4.5 on `cardBg`, `surface`, `inputFill`, `primarySoft`, hovered row (deck: on the darkest and lightest composites of §4.4); Light `success/warning/error/info` ≥ 4.5 on white, canvas and own 12% tint and white text on each ≥ 4.5; token-level `fieldBorder`/`hairline` ≥ 3 against the §4.2/§4.4 surfaces (a token check only: it is not accepted as proof for any control, which §6.6 pairs provide); `toneForColor` for every palette input in §5.5; `statusPillColors` ≥ 4.5 for every listed input including the hardcoded colours and the hovered-row case, and for a sweep of hues; accent tiles: icon colour per the whole-footprint rule (§7 C1) for every `kAccents` slot and every `accentFor` slot, the chosen colour ≥ 3:1 over the footprint, rendered-pixel check; `accentFor` returns the same `AppAccent` as before for slots 0, 1, 2, 6 (**regression test already added and passing, 2026-12-12**: `design_tokens_test.dart`, group "service accents on slots 0, 1, 2 and 6 keep their colours"; it pins today's literal values for `kAccents[0,1,2,6]` and for `accentFor('Complaints'|'Events'|'Flats'|'Accounts')`; passes on current code; slot 2 stays pinned under C1) |
| `theme_hover_states_test.dart` | Extended | Both `AppLook` values (the file's existing `AppLook.values` loop); phone and desktop themes per the §6.6 "Theme" column | **Every §6.6 pair (B1–B3, T1–T3, D1–D3, C1–C3, S1–S4, R1–R2)** by the §6.6 method; text-button, tab, chip-selected, segment (hovered and selected), phone outlined and floating-label foregrounds are `primaryText` and ≥ 4.5 on their backgrounds; desktop field outline is `fieldBorder`; `hairline == fieldBorder`; no §6.6 boundary uses `border`. The existing tick assertion (`checkColor` vs `primary` ≥ 4.5) is kept unchanged and serves as C3 |
| `app_look_test.dart` | Extended | Per look by design | Light still default; deck values unchanged except `fieldBorder`, `hairline`, new `primaryText`/`info`/`infoSoft` |
| `app_form_test.dart`, `marathi_screens_test.dart`, `dashboard_states_test.dart` | Regression re-run; extended only where a shared widget's size changes (§8.2) | As each file runs today; any added case runs in both looks | 12 px label in Marathi at 390 px and 1.3×; `KpiCard` and state widgets still fit |
| `menu_architecture_test.dart`, `bank_reconciliation_statement_test.dart` | Regression re-run only; never edited | As each file runs today | — (they pin `primary` values Phase 3 keeps) |

**DD-022 and DD-023 coverage (both approved).** G1–G7 (including G3b) in `theme_hover_states_test.dart`; the group "C1 accent tile icon…" in
`design_tokens_test.dart`; plus the always-on accent pins (slots 0, 1, 2, 6 and, through the C1 group, every `kAccents`
gradient). All additions; no existing assertion is touched. **Status:** the `PHASE3_PROPOSED` switch is removed and all these tests run by default and pass (1,138 passed, §13). **Evidence before implementation (source unchanged, switch on):** 19 failed as they had to (15 E9/E10, 4 rendered-icon). In a scratchpad copy with the decisions patched in they passed, except `theme_hover_states_test.dart:43`, which is approved assertion change 3 (now applied).

**Test titles (done 2026-12-12, no assertion touched):** the titles of the two tests that carry assertion change 1 no
longer say "the bright orange/green is 2.2:1" (true today, false after the change); they now read "the cautionary
button fill carries white text at 4.5:1" and "the affirmative button fill carries white text at 4.5:1". The assertions
(`lessThan(4.5)` on `warning`/`success`) are unchanged until implementation.

**Approved assertion changes (decisions 8 and 10), exactly these three and no others:**

1. `design_tokens_test.dart:56-64`: `expect(_contrast(Colors.white, AppTheme.warning), lessThan(4.5))` and the same for
   `success` become `greaterThanOrEqualTo(4.5)` (the new minimum; the bright colours they documented no longer
   exist). The `kWarningFill`/`kSuccessFill` assertions in the same tests are kept.
2. `theme_hover_states_test.dart:36`: the hovered desktop outlined-button foreground changes from `AppTheme.primary`
   to `AppTheme.primaryText`.
3. `theme_hover_states_test.dart:43`: the existing assertion checks the `SegmentedButton` **hovered** foreground; its
   expected value changes from `AppTheme.primary` to `AppTheme.primaryText`. The **selected** foreground is checked
   by a new assertion (an addition, not a fourth change).

Not changed: `theme_hover_states_test.dart:35` (desktop outlined rest side stays `AppTheme.hairline`; the token's
value changes, the assertion does not), `:34` and `:42` (`primary` for the hovered outline and icon, still correct),
`menu_architecture_test.dart:280` (sidebar, E2), every `AppTheme.primary` assertion in
`bank_reconciliation_statement_test.dart` and `app_look_test.dart` (primary is unchanged). No assertion is removed or
weakened.

Commands: `flutter analyze --no-fatal-infos` (≤ 597 infos, 0 warnings, 0 errors), `flutter test` (all pass; baseline
1,092 plus new), `flutter build web --release`; restore Flutter-rewritten files.

### §9.2 Screenshots (decision 7: mandatory before merge, DD-005)

Phase 3 **cannot be merged** until this set exists. Only a local build connected to a designated demo/staging backend;
never production, never real resident data, no production data changes. If no staging environment is available,
implementation may be completed and reviewed on its branch, but it stays unmerged.

Required: phone ~390 and desktop ~1440, Light and Command deck, for sign-in; a resident, a staff and an admin home;
one list with status pills (`AppDataTable` and phone cards, including a hovered row on desktop); one form with focus
and an error; a dropdown; a checkbox and switch; a dialog; a sheet (phone) and side panel (desktop); a toast; an empty
and an error state; the More sheet (accent tiles). Before/after pairs for the same screens.

Visual checks the screenshots must show, in both looks:

- Outlined buttons (phone and desktop, rest and hover), text fields and dropdowns (unfocused, focused, error),
  checkboxes and switches (off and on): the boundary is visible against the card and the canvas.
- **Accent tiles (decisions 11, 12):** services hashed to `accentFor` slots 3, 4, 5 and 7 show sky, fuchsia, slate and
  purple; services on slots 0, 1, 2 and 6 are unchanged against the before shots; the re-hued slot 4 no longer reads
  as danger next to an `error` pill; purple (slot 7) is distinguishable from violet (slot 1).
- `StatusPill` and `AppStatusChip` on a list, including a hovered row on desktop.

### §9.3 Acceptance criteria

1. **Scope.** `git diff --stat` lists only files in §8.1, §8.2 and §8.4. Nothing changes under `mobile/lib/features/`,
   `core/router/`, `core/navigation/`, `core/config/`, `core/api/`, `core/layout/app_shell.dart`, `backend/`,
   `pubspec.*`, CI, Docker, Railway or native Android resources; `Color(0x` lines in `lib/features` stay at 32.
2. **APIs and defaults.** Light remains the default (`app_look.dart` default logic unchanged). Public APIs of every
   shared widget and every existing `AppTheme` getter and constant are unchanged (existing callers compile without
   edits).
3. **Tests.** Every extended §9.1 rule passes in the looks and layouts §9.1 names (deck on the §4.4 composites), and
   every regression re-run passes unchanged. This includes: every §4 token value;
   `StatusPill` text ≥ 4.5:1 for every §5.5 input on the card and the hovered row; every §6.6 pair (B1–R2) as §6.6
   specifies; G1–G7 (§6.7) and the C1 icon and rendered-pixel tests (§7), with the `PHASE3_PROPOSED` switch removed.
4. **Assertions.** Exactly the three approved assertion changes (§9.1); no assertion removed or weakened; only the
   §8.2 test files edited.
5. **Text colour.** Theme and shared-widget text in the primary colour uses `primaryText`, segments included; the
   4.5:1 claim is made only for theme and shared widgets, with §6.5 exceptions documented.
6. **Boundaries.** `fieldBorder` and `hairline` are the only boundary tokens on the §6.6 controls; `border` is
   decorative only. The segmented outline (DD-022): G1–G7 pass, `hairline` is its only boundary at rest and the
   2 px `primary` outline appears on keyboard focus.
7. **Code hygiene.** `shared/widgets/` has no `Color(0x` except accent constants, no `BorderRadius.circular(<number>)`,
   no `fontSize:` except `DuxWordmark`, no `shrinkWrap`/`compact`; no text below 12 px in `core/theme/` or
   `shared/widgets/`; `AppPrimaryButton` compact ≥ 48; no colour `isDeck ? … : …` in `app_theme.dart`; both palettes
   define every field.
8. **Build.** `flutter analyze --no-fatal-infos` adds no issues; `flutter test` all pass; web build succeeds.
9. **Screenshots (merge gate).** §9.2 set taken on demo/staging only and reviewed before merge, including the
   boundary and accent checks.
10. **Documentation.** §8.4 documents updated with results.

---

## §10. Risks and dependencies

| Risk | Mitigation |
|---|---|
| Light semantic remap deepens every green/orange/red (fills, switch, charts, KPI icons) | Values stay recognisable; screenshot review before merge; deck unchanged |
| Darker `fieldBorder` makes forms look heavier | Approved values (decision 3); focus stays distinct (2 px `primary`) |
| Boundary-grade `hairline` makes outlined buttons more prominent | Intended (interactive boundary); screenshots |
| A boundary test fails on a surface not yet measured (deck values are close to 3:1, e.g. est. 3.28 on the role-matrix hover) | Stop and report (§6.6); no value or assertion changed without approval |
| Switch off-state look changes (`inputFill` track, `fieldBorder` thumb) | Matches the Material 3 off-state pattern; screenshots |
| Neutral shift (`#1A2033`, cool canvas) | Small hue change, contrast improves; screenshots |
| `primaryText` beside `#0066FF` fills reads as two blues | Same hue family, used only for text; screenshots |
| `StatusPill` pills change hue (tone backgrounds; darkened fallbacks) | Tones already used in 144 places; tested inputs |
| `accentFor` changes colour for services on slots 3, 4, 5, 7 | Only status-hued slots change; test pins slots 0, 1, 2, 6 and every `kAccents` gradient; purple vs violet proximity checked in screenshots |
| Remaining exceptions E2–E8 | Documented with owning phase; E9 and E10 are resolved by DD-022 (implemented) |
| §6.7 lowers segmented hover/pressed overlays and darkens the deck selected fill | Needed for 3:1; screenshots; B′ label weight is the non-colour selected cue |
| Six tiles take the dark icon (DD-023, whole-footprint rule) | Gradients and identities unchanged (amber and green keep their original gradients, DD-024); screenshots check the More sheet |
| Selected segment may widen the control by a pixel or two (500 vs 600 label) | Screenshot check (§9.2); no test can measure it |
| No shared staging backend | The isolated local demo environment satisfied Phase 3's DD-020 demo and screenshot prerequisite. A reusable shared staging environment remains a future operational requirement, but does not block Phase 3.

**Dependencies:** a demo/staging backend and demo logins for §9.2; no new packages. §12 was approved on 2026-12-12, and the local demo and screenshot prerequisite has been completed (a local throwaway demo environment, §13).

---

## §11. Decisions

### §11.1 Decided by the user (2026-12-11 and 2026-12-12)

| # | Decision |
|---|---|
| 1 | Remap Light `success`/`warning`/`error` to text-safe values app-wide (§4.5); semantic-correctness audit in §2.5 |
| 2 | No `ThemeExtension`; `AppTheme`/`AppPalette` remain the single source of truth |
| 3 | `fieldBorder`: Light `#747B8B`, Command deck `#5B7096`, tested against actual adjacent surfaces (§4.2, §4.4) |
| 4 | `kAccents`: keep service identities; re-hue only status-conflicting colours, no blanket replacement (§7). **Amended 2026-12-12 (decision 15): the failing-colour darkening of amber and green is withdrawn** |
| 5 | Toasts: white card with a semantic tone icon for `AppToast` and theme snackbars (§5.6) |
| 6 | `AppDeniedState` deferred entirely to Phase 5 |
| 7 | Screenshots mandatory before merge, demo/staging only; without staging Phase 3 is not merged (§9.2) |
| 8 | Assertion changes 1 and 2 (§9.1) are approved; no other assertion weakened or removed |
| 9 | Document renamed to `03-design-system.md`, matching `approval-workflow.md` and `PROJECT_STATUS.md` |
| 10 | (was U1) `SegmentedButton` hovered and selected foreground use `primaryText`; assertion change 3 (`theme_hover_states_test.dart:43`) is approved, the last of the three (§9.1) |
| 11 | (was U2) `accentFor` slots 3, 4, 5, 7 become sky, fuchsia, slate, purple (§7); all other service identities kept; verified in screenshots (§9.2) |
| 12 | (was U3) rose (slot 4) is re-hued because it can be read as danger; service accents stay separate from `error`/danger status colours (§7) |

**Decided 2026-12-12 (final design review):**

| # | Decision |
|---|---|
| 13 | **DD-022 approved as documented:** `SegmentedButton` Option A + B′, the whole-control 2 px `primary` keyboard focus outline, and tests G1–G7 (§6.7). Resolves E9 and E10 |
| 14 | **DD-023 approved as documented:** icon white only when the whole icon footprint reaches 3:1, otherwise `AppTheme.brandNavy`; existing gradient values and accent identities preserved (§7) |
| 15 | **DD-024:** the amber and green gradient darkening is withdrawn from decision 4; their original gradient values are retained and their icon contrast is handled by decision 14. All other approved colour changes stand |

Mapping to the decision log: §8.4.

### §11.2 Workflow gates (no design decisions open)

- **No design decisions remain open.** The §12 checklist was approved on 2026-12-12 and implemented (§13); the DD-020 screenshots were
  taken on a local throwaway demo environment and approved.
- **Workflow gates, each a separate instruction from you; all given and completed except deployment, which this document does not track:** final human diff review, commit, push, PR #386 and merge.

U1–U3 are decided (decisions 10–12) and are no longer open.

---

## §12. Implementation checklist — APPROVED 2026-12-12; items 1–12 done (§13); merged by PR #386

**Approved 2026-12-12 and implemented** (original wording: approving the proposal document was not approval of this
checklist; the checklist was approved separately). Items 1–11 were done on the branch (§13). Item 12 followed on your instruction:
commit `dcfb1d62`, fix `8663742a`, push, PR #386, merge `4dfeb4ab`.

1. Create branch `ui-ux/phase-3-design-system` from `main`.
2. `design_tokens.dart`: `AppSpacing` additions, `AppRadius`, `AppSize`, `AppElevation`; `toneForColor` and
   `statusPillColors`. Tests in `design_tokens_test.dart` for every §5.5 input in both looks, including hovered rows.
3. `app_theme.dart` palette: new fields for both looks; Light neutrals, semantic colours, `primaryText`,
   `info`/`infoSoft`; `fieldBorder` and `hairline` for both looks; inline look colours moved into the palette. Extend
   `design_tokens_test.dart` (both looks, deck composites) and `app_look_test.dart`; apply approved assertion change 1.
4. `app_theme.dart` component themes: `primaryText` for text foregrounds, segments included; `hairline` on phone and
   desktop outlined buttons; `fieldBorder` on fields and checkbox; switch off-track `inputFill`, outline and off thumb
   `fieldBorder`, on thumb `onPrimary`; `labelSmall`; radius and elevation tokens; `cardTheme.shadowColor`; scrim;
   snackbar card look; **the segmented-button theme of DD-022 (§6.7) for phone and desktop**. Extend `theme_hover_states_test.dart` with every §6.6 pair (B1–R2); enable G1–G7 (remove the `PHASE3_PROPOSED` switch); apply approved assertion
   changes 2 and 3. If any pair fails, stop and report it; do not change a value or an assertion without approval.
5. Elevation and scrim in shared files: `premium.dart` (`PremiumSurface`), `app_form.dart` (action bar),
   `phone_bottom_bar.dart` (shadow only), `app_sheet.dart` (barrier and panel shadow).
6. `StatusPill` through `statusPillColors`; `AppToast` white card with tone icon.
7. Text roles, tokens and `primaryText` in `app_widgets.dart` (`KpiCard`, `AppPrimaryButton`, `AppEmptyState`,
   `AppErrorState`, `AppErrorBanner`), `app_data_table.dart` (`TwoLineCell`, header, cells, radii), `app_status.dart`,
   `app_form.dart`, `typeahead_field.dart`, `role_matrix.dart`; re-run `app_form_test.dart`,
   `marathi_screens_test.dart`, `dashboard_states_test.dart` and extend them only as §8.2 allows.
8. Accents in `premium.dart`: `accentFor` hues for slots 3, 4, 5, 7 only; `kAccents` gradient values stay exactly as they are (amber,
   green and teal included, DD-024); `AccentBadge` whole-footprint icon rule (DD-023). Enable the C1 icon and rendered-pixel
   tests (remove the switch), keep the pins for slots 0, 1, 2, 6 and every `kAccents` gradient.
9. Run analyze, the full test suite and the web build; restore Flutter-rewritten files; check `git diff --stat`
   against §8 and §9.3 criterion 1.
10. Screenshots per §9.2 on demo/staging only. If no staging is available, stop: implemented and reviewable on the
    branch, not mergeable.
11. Update the §8.4 documents and record results and §9.3 evidence in §13.
12. Commit, push or open a pull request only when the user asks; merge only after §9.3 criterion 9.

E9 and E10 are implemented through item 4 (theme) and the tests above.

---

## §13. Implementation results

**Status (2026-12-12): approved, implemented, validated and merged** (PR #386, merge commit `4dfeb4abd0a573fef40b589b53580b04f9593c2d`; branch head before merge `8663742ad31ff0f78447703f7235a944314993c3`). DD-020 screenshots taken and approved. The check results below are the local results recorded before the commit; they are kept as recorded.
The §9.3 criterion 7 exceptions below were **approved 2026-12-12** as scoped exceptions, with one verification condition (`AppFilterPill` hit target), addressed for pointer hits only; see the precise record below (semantics not verified, two staff-list strips unresolved).

**Checks (2026-12-12, local, after the review corrections):**

| Check | Result | Baseline |
|---|---|---|
| `flutter test` | **1,138 passed, 0 failed, 0 skipped** | 1,092 before Phase 3 |
| `flutter analyze --no-fatal-infos` | **586 infos, 0 warnings, 0 errors** (after `8663742a`) | 597 infos |
| `flutter build web --release` (`API_BASE_URL` overridden to localhost) | Built `build/web` | — |
| `git diff --check` | clean | — |

**Analyzer record (corrected 2026-12-12).** The result for the merged branch is **586 infos, 0 warnings, 0 errors**. Before commit `8663742a`
the run had one additional warning, an unused import in `test/marathi_screens_test.dart` introduced by this phase (CI printed it as
"587 issues found"); my output filter had not shown it, so the count recorded before the merge was wrong. `8663742a` removed that one import
(no behaviour change); the local analyzer then reported 586 issues, all infos, and `test/marathi_screens_test.dart` passed (9 tests). The full
suite was not re-run after that one-line removal. The other rows stand as recorded. CI results for the merged PR as last observed by you:
Flutter CI, field APK build, Secret Scan and migrations passed; the full backend test suite was still running at the last check and is not
claimed here.

**Tests.** The `PHASE3_PROPOSED` gate is removed; G1–G7 and the C1 rendered-icon tests run by default. Approved assertion
changes applied exactly as listed in §9.1 (1: `warning`/`success` vs white `greaterThanOrEqualTo(4.5)`; 2 and 3: hovered
outlined-button and segment foreground `primaryText`, plus a new selected-foreground assertion). Added: "Phase 3 tokens" group
(palette values in both looks, 4.5:1 text and semantic colours, 3:1 boundaries incl. deck composites, `toneForColor`,
`statusPillColors` over card and hovered row, hardcoded visitor/defaulter colours, hue sweep); **`accentFor` slot tests**
(slots 3, 4, 5, 7 return sky, fuchsia, slate, purple; `kAccents[3,4,5,7]` unchanged; the pins for slots 0, 1, 2, 6 and all
eight `kAccents` gradients are kept); **Marathi at 390 px and 1.3x text** in `marathi_screens_test.dart` (both looks: `KpiGrid`
and `KpiCard` with a note, `StatusPill`, `AppStatusChip`, `AppFilterPill`, a four-segment `SegmentedButton`, `AppErrorBanner`,
`AppEmptyState`, `AppPrimaryButton`: no overflow; pills, chips, filter pills and segment labels not cut). No assertion removed
or weakened.

**Implemented:** palette fields and values for both looks (including `chipFill`), `AppRadius`/`AppSize`/`AppElevation`,
`AppSpacing` additions, `toneForColor`, `statusPillColors`, `AppTheme.money`; `primaryText` text foregrounds; `hairline` and
`fieldBorder` boundaries; switch and checkbox; one toast look; scrim and bar/panel shadows; the segmented-button theme (DD-022);
`StatusPill` via `statusPillColors`; `accentFor` re-hues for slots 3, 4, 5, 7 and the `AccentBadge` whole-footprint icon rule
(DD-023); `kAccents` unchanged (DD-024). Text roles: every literal `fontSize:` in the approved shared files now comes from the
theme text roles (`displaySmall` 24, `headlineMedium` 20, `titleMedium` 16, `bodyMedium` 15, `titleSmall` 14/13.5/14.5,
`labelMedium` 13, `bodySmall` 12.5, `labelSmall` 12) with the original weight, colour and line height kept (`height: 1.2` where the
original had none, so layouts do not move). Sizes follow the role, so on desktop a role is up to 1 px smaller than before
(for example 15 → 14, 14 → 13.5); on phone 12.5 → 13 and 13.5 → 14.

**§9.3 criterion 7 (code hygiene): scoped exceptions, APPROVED 2026-12-12 (explanations kept as approved).** Remaining in `shared/widgets/` and
`core/theme/`, none changed:

| File:line | What | Why it remains | Approved exception |
|---|---|---|---|
| `shared/widgets/auth_page.dart` 71, 80, 204, 207, 218 | `fontSize` 24/28, 15, 36, 18, 15 | `auth_page.dart` is not one of the 11 approved files (§8.1); the sizes are marketing-panel display sizes (28, 36, 18) with no role | Leave to Phase 7 / a sign-in redesign; or approve adding the file to scope |
| `shared/widgets/app_form.dart` 593 | `Radius.circular(20)` (picker sheet top) | No `AppRadius` step of 20 (18 and 24 exist); a new token or a 2 px change was not approved | Keep 20, or approve `l`/`xl` |
| `shared/widgets/app_form.dart` 602, `premium.dart` 184 | `BorderRadius.circular(2)` (drag handle, heading bar) | Hairline 2 px shapes; no token | Keep 2 (shape detail, not a corner radius scale value) |
| `shared/widgets/app_widgets.dart` 392 | `VisualDensity.compact` (+ `shrinkWrap` tap target, line 391) in `AppFilterPill` | Deliberate: the 48 px default target clipped the 34 px strip (commented in code); the bubble is the target | Keep; the strip height is the constraint. **Condition: pointer hit area widened to 48 x 48 where the parent allows, look unchanged; semantics bounds not verified; two staff-list strips remain unresolved (see below)** |
| `shared/widgets/app_widgets.dart` 596, `typeahead_field.dart` 205 | `ListView/GridView(shrinkWrap: true)` | Layout need (content-sized lists inside scroll views), not a density setting | Keep |
| `core/theme/app_theme.dart` 186, 305 | `isDeck ? … : …` for `heroGradient` (list of colours) and the transparent scaffold | `heroGradient` is the Phase 2 constant (locked by tests); the scaffold branch is structural (deck backdrop) | Keep |
| `core/layout/phone_bottom_bar.dart` 80, 130, 154, 158 | `fontSize` 11.5, 12.5, 15, 12.5 | Outside the criterion's folders; §8.1 limits this file to the shadow change ("no navigation, label or accent change"); 11.5 is the bar's own label | Keep for Phase 4 (navigation) |

`app_theme.dart` itself still sets literal sizes, as it defines the roles. The remaining `isDeck` colour branch in the chip
theme was replaced by a `chipFill` palette field with identical values.

**`AppFilterPill` hit target (approval condition; recorded precisely).**
- *Before:* pointer hit area equalled the visual size, 162.4 x 30 px for "Residents".
- *Implementation (shared, `app_widgets.dart`):* a private `_MinHitTarget` keeps the layout size (30 px, so strips are neither outgrown nor
  clipped) and accepts **pointer hits** over at least 48 x 48 px centred on the pill, as far as the parent's bounds allow.
- *What the tests establish* (`theme_hover_states_test.dart`, "AppFilterPill hit target", both looks): taps at each edge of the 48 x 48
  area (one pixel inside) trigger `onTap`; taps two pixels outside do not; the pill is at most 34 px high; in a fixed 34 px strip
  there is no overflow, no clipping, and taps at the top and bottom of the strip hit. They prove **pointer hit-testing only**.
- *Semantics not verified as 48 x 48:* a probe (2026-12-12, not a test) showed the accessibility semantics bounds are still the visual
  162.4 x 30 px. The requirement is therefore **not** claimed as met for assistive-technology bounds, and it is **not** met universally.
- *Unresolved follow-ups for Phase 7 (feature-owned, not edited):* the two fixed 34 px strips in
  `mobile/lib/features/staff/presentation/screens/staff_list_screen.dart`: the department strip (`SizedBox(height: 34)`, line 179) and
  the status strip (line 202). Inside them the hit height is capped at 34 px (the pills' strip is the constraint). Making them 48 px
  tall needs a feature-file change. Where a pill sits in a `Wrap`, column or other parent with room (for example the More sheet), the
  48 px hit height is available.

**Other deviations.** `KpiCard` keeps `height: 1.2` (the roles' own 1.25 to 1.3 overflowed existing layouts by 3.7 to 5 px).
The theme snackbar has the card look and a `primaryText` action but no tone icon, as §5.6 says. In Flutter tests text is drawn
in the Ahem font (one em per glyph), wider than Noto Sans Devanagari, so the Marathi test cannot assert that a long label in a
half-width `KpiCard` fits without an ellipsis (it asserts no overflow); real glyph widths need screenshots.

**Local demo environment (DD-005, DD-020).** Separate throwaway PostgreSQL 18 cluster (own data directory, port 5544,
database `phase3_demo`); fresh random `SECRET_KEY`; `SCHEDULER_ENABLED=false`; SMTP and Firebase empty; `alembic upgrade head`
then `python -m app.utils.seed_demo` (synthetic society ARSDEMO, logins in `docs/DEMO_SOCIETY.md`); backend on `127.0.0.1:8000`;
web build with `--dart-define=API_BASE_URL=http://localhost:8000/api/v1` served on `127.0.0.1:8080`. All API traffic went to
`localhost:8000` (browser also fetched public CDN assets from gstatic: CanvasKit, fonts, Firebase JS, no DuxOS data). No
production data or service, no Railway change.

**Screenshots (DD-020): taken and approved 2026-12-12.** Phone (390) and desktop (1440), Light and Command deck: home; the phone
More sheet (dark-icon tiles: sky, amber, coral legible; blue, violet, indigo keep white); New Receipt segmented control at rest
and with real keyboard focus (Tab on phone, Shift+Tab on desktop until `document.activeElement` was a segment), 8 full-page and
8 cropped files `seg-*` plus the home, More and Tab-sequence set in the session scratchpad `shots/`. Findings: no clipping,
the Receipt segment is 74.95 px at rest and focused (no width change), one continuous 2 px focus outline in all four
combinations, deck rest outline muted but visible (3.11:1). **Not tested: Hindi and Marathi visual widths in the running
app, and large-text or zoom accessibility settings in the running app** (the Marathi 1.3x widget test above covers only
overflow in the test environment). The deck More sheet is see-through over the dashboard (existing glass `cardBg`, not a Phase 3
change).


### §13.1 Post-merge CI verification (2026-12-26)

A subsequent read-only verification was performed against GitHub `main` at `530d17f8ff969422370893eeb1bdec5cf2d1c87f`, 135 commits after the Phase 3 merge commit `4dfeb4abd0a573fef40b589b53580b04f9593c2d`. The comparison reported no missing commits from the Phase 3 merge. This verifies the merged code as part of the later mainline build; it does not claim a new Phase 3 deployment.

| Check | Latest main CI result |
|---|---|
| `flutter test` | **1,332 passed** |
| `flutter analyze --no-fatal-infos` | **582 infos, 0 warnings, 0 errors** |
| `flutter build web --release` | **Succeeded** (`build/web`) |
| Backend CI | **Succeeded** |
| Field Android APK build | **Succeeded** |
| Secret Scan | **Succeeded** |
| Railway service commit statuses | **Succeeded** (three contexts) |

The Phase 3-specific regression suites were included in the passing Flutter test job: `design_tokens_test.dart`, `theme_hover_states_test.dart`, `app_look_test.dart`, `marathi_screens_test.dart` and `dashboard_states_test.dart`. The analyzer's 582 findings were all informational; no warnings or errors were reported.

**Log observations (non-failing):** the Flutter test log included widget-test hit-test warnings around the “What is it for?” text and two `LateInitializationError: Field '_dio...' has not been initialized.` messages during resident-list test execution. The test command still completed with 1,332 passing tests and the CI job succeeded. These log messages are worth reviewing if the affected tests or flows are next modified; this verification does not infer a production defect from them.

**Outstanding items remain as recorded in §13:** the 48 x 48 px pointer hit-area test does not establish 48 x 48 px accessibility semantics bounds; the staff department and status filter strips remain constrained to 34 px in `staff_list_screen.dart` and are Phase 7 follow-ups. Hindi/Marathi visual widths and large-text/zoom settings in the running app remain unverified. No real-device recheck or deployment is claimed.

This verification was read-only with respect to application code. No application source, tests, configuration, or runtime behaviour were changed.
