# Phase 3 — Core design system

**Status: Proposed — awaiting user approval.** All requested proposal corrections are incorporated and every §11
question is decided (§11.1). The revised §12 implementation checklist is **still awaiting explicit user approval**.
No Phase 3 application implementation has started or been authorised; no application code, tokens, components or
tests have been changed.

**Started:** 2026-12-11 on `main` at `b22c69cd`. **Revision 2** (2026-12-11): user decisions 1–9 applied; primary-text
contrast corrected (§4.3); `StatusPill` mapping, accent rules, deck composites and boundary checks specified;
`AppDeniedState` removed (Phase 5); screenshots made a merge gate. **Revision 3** (2026-12-11): interactive boundaries
separated from decorative borders, with a per-control test method (§6.6); outlined buttons, checkbox, switch, text
field and dropdown boundaries specified per state, look and layout; U1–U3 decided (decisions 10–12); exactly three
approved assertion changes (§9.1); test-file lists aligned (§8.2).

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
   Decorative dividers keep the soft `border`. Each control is tested against its own interior and its parent
   surfaces, per state, look and layout; deck surfaces are composited over the real backdrop.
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
| F14 | L | `kAccents`: amber, rose, green and coral share status hue families; teal, amber and green fail 3:1 for the white icon at the tile centre (2.76, 2.70, 2.71) | `premium.dart:19-28, 42-56` |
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
| `primaryText` | — | `#0057D9` **new** | 6.24 white, 5.72 canvas, 5.45 `primarySoft`, 5.86 hovered row, 5.00 on a 10% primary overlay, 4.58 on a 16% pressed overlay |
| `primaryDark` | `#0050CC` | same | filled-button hover (white text 6.96) |
| `primarySoft` / `hoverFill` | `#E8F0FF` | same | — |
| `secondary` | `#6340E6` | same (Phase 2) | 6.16 white |
| `surface` (canvas) | `#F2F2F7` | `#F3F5F9` **changed** | — |
| `cardBg` | `#FFFFFF` | same | — |
| `inputFill` | `#F2F3F6` | `#F3F5F9` **changed** (= canvas) | — |
| `textPrimary` | `#1C1C1E` | `#1A2033` **changed** | 16.17 white, 14.82 canvas |
| `textSecondary` | `#6C6C70` | `#5A6175` **changed** | 6.17 white, 5.66 canvas, 5.39 `primarySoft` |
| `textTertiary` | `#6E6E73` | `#646B7D` **changed** | 5.33 white, 4.88 canvas, 4.65 `primarySoft` |
| `border` (divider, decorative outline) | `#E3E3E8` | `#E2E6EE` **changed** | decorative; no 3:1 requirement |
| `fieldBorder` (control boundary) | `#DADCE2` | `#747B8B` **changed** (decision 3) | 4.24 field fill (white), 3.89 canvas / `inputFill`, 3.98 hovered row, 3.91 role-matrix hover (60%), 3.71 `primarySoft` |
| `hairline` (outlined-button boundary) | `#D1D1D6` | `#747B8B` **changed** (= `fieldBorder`) | interactive boundary, same figures as `fieldBorder`; after Phase 3 its only use is the outlined button (fields move to `fieldBorder`) |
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
| `fieldBorder` | `#233457` | `#5B7096` **changed** (decision 3) | 3.73 / 3.68 card, 3.97 / 3.49 canvas, 3.77 `inputFill`, 3.34 hovered row (50%), 3.28 role-matrix hover (60%); **2.98 on opaque `primarySoft`, so no control boundary may sit on opaque deck `primarySoft`** (§6.6) |
| `border` | `#1C2A47` | same | decorative only |
| `hairline` | `#233457` | `#5B7096` **changed** (= `fieldBorder`) | outlined-button boundary, same figures as `fieldBorder` |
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
| Button boundary | `hairline` | `#747B8B` | `#5B7096` | Outlined buttons at rest, phone and desktop (interactive; same value as `fieldBorder`, kept as a separate getter because `theme_hover_states_test.dart:35` pins the desktop outline to `AppTheme.hairline`) |

**Interactive vs decorative.** `fieldBorder` and `hairline` are interactive boundaries and must pass 3:1 (§6.6).
`border` is decorative (dividers, table lines, desktop card outline) and has no contrast requirement; it must never be
the only boundary of a control.
| Inverse slab | `inverseSurface` | `#1A2033` | `#1C2B4D` | Tooltips (snackbars move to the white card, decision 5) |
| Scrim | `scrim` | black 32% | black 32% | Dialog / sheet barrier |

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
| Toggle | `SegmentedButton`, `ChoiceChip`, `AppFilterPill` | ≥ 48 row | 36 | chip selected label and segment hovered/selected foreground → `primaryText` (decision 10); segmented outline unchanged (§6.5 E9) |
| Checkbox | themed | 48 target | — | unselected outline `border` → `fieldBorder`, transparent interior; selected `primary` fill with `onPrimary` tick (unchanged) |
| Switch | themed | 48 target | — | off: track fill `border` → `inputFill`, outline transparent → `fieldBorder`, thumb white → `fieldBorder`; on: track `success`, thumb white → `onPrimary` (Light white, deck `#03050C`) |
| Radio | themed | 48 target | — | unchanged (unselected `textTertiary`, selected `primary`); covered by the §6.6 tests |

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
| Interactive boundaries | 3:1 against the control's interior **and** every parent surface (§6.6) | Outlined buttons, text fields, dropdowns, checkbox, switch (segmented group: §6.5 E9) |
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
| E9 | `SegmentedButton` outer outline stays the decorative `border` (Light est. 1.28:1). Moving it to `hairline` would sit against the selected segment's opaque `primarySoft` fill (deck est. 2.98:1), so it needs a combined outline-and-selected-fill change. Segments stay identifiable by their text labels and the `primaryText` selected foreground | `app_theme.dart:345-348` | Needs a design choice beyond the approved values (decision 3); not requested in this revision | Follow-up proposal (Phase 4 or a Phase 3 amendment) |

### §6.6 Interactive boundaries: requirement and test method

**Requirement (WCAG 2.1 SC 1.4.11, non-text contrast):** the visual boundary that identifies a control, and the
indicator that shows its state, has at least **3:1** against **each** adjacent colour: the control's own interior
(fill or track) **and** every parent surface it is placed on. Disabled controls are exempt. Decorative borders are
not boundaries and are not counted as one.

**Method (tests in `theme_hover_states_test.dart` and `design_tokens_test.dart`):**

1. **Read the rendered values from the theme, not from the palette.** For each control, resolve the theme property
   that Flutter paints (`ButtonStyle.side` / `backgroundColor`, `InputDecorationTheme.enabledBorder` /
   `focusedBorder` / `fillColor`, `CheckboxThemeData.side` / `fillColor`, `SwitchThemeData.trackColor` /
   `trackOutlineColor` / `thumbColor`) for the state under test (`{}`, `{hovered}`, `{focused}`, `{selected}`).
2. **Composite before measuring.** Translucent colours are blended over what is behind them, 8-bit rounded, as in
   `design_tokens_test.dart`. A transparent interior means the parent surface. Deck surfaces use the §4.4 composites
   (darkest and lightest backdrop).
3. **Measure against both sides.** Boundary vs interior, and boundary vs every parent surface in the table below.
   Pass = each ratio ≥ 3.0. A test asserts the ratio, not only the token name.
4. **Every look and layout.** Loop over `AppLook.values`; evaluate `AppTheme.lightTheme` (phone) and
   `AppTheme.desktopTheme(...)` (desktop) wherever the control's theme differs between them.
5. **Surfaces are listed, not assumed.** The parent-surface list is the set of surfaces the theme and shared widgets
   place controls on. Adding a new one means adding it to the test.

| Control | States tested separately | Boundary / indicator | Interior | Parent surfaces |
|---|---|---|---|---|
| Outlined button (phone) | rest; hovered / focused | rest `hairline`; hover/focus `primary` | rest transparent (= parent); hover `hoverFill` | `cardBg`, `surface`, hovered row |
| Outlined button (desktop) | rest; hovered / focused | rest `hairline`; hover/focus `primary` | rest `cardBg`; hover `hoverFill` | `cardBg`, `surface`, hovered row |
| Text field (phone and desktop) | unfocused; focused; error | `fieldBorder`; `primary`; `error` | `fillColor` (`cardBg`) | `cardBg`, `surface`, `inputFill`, hovered row, `FormSwitchTile`/role-matrix hover tints |
| Dropdown (`DropdownButtonFormField`) | unfocused; focused | as text field | as text field | as text field |
| Checkbox | unselected; selected | unselected `fieldBorder`; selected `primary` fill | unselected transparent (= parent) | `cardBg`, `surface`, hovered row, role-matrix hover (60%) |
| Switch | off; on | off: `fieldBorder` outline and `fieldBorder` thumb; on: `success` track, `onPrimary` thumb | off track `inputFill`; on track `success` | `cardBg`, `surface`, `FormSwitchTile` on tint |
| Radio (unchanged values) | unselected; selected | unselected `textTertiary` ring; selected `primary` | transparent (= parent) | `cardBg`, `surface`, hovered row |

**Design-time estimates** (to be confirmed by the tests; not evidence): Light `#747B8B` 3.71–4.24 on every listed
surface, 3.39 against today's off-track fill; deck `#5B7096` 3.28–3.97 on every listed surface but **2.86 against
today's deck off-track fill `#1C2A47`** (hence the off-track fill moves to `inputFill`, est. 3.77) and **2.98 on
opaque deck `primarySoft`**. No shared control sits on opaque `primarySoft` today (opaque uses carry text only:
`role_matrix.dart:292`, `typeahead_field.dart:237`); the test makes that a rule. Deck switch on-state: white thumb on
`success` est. 1.92 today, `onPrimary` thumb est. 10.6.

**If a test fails**, the implementation stops and reports the failing pair. Approved values (decision 3) are not
changed and no assertion is relaxed without the user's approval.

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
- **Accents (decision 4):** `kAccents` (public, indexed) keeps every hue and its dark end; only the light ends that
  fail the white-icon check are darkened, same hue: teal `#3DD6C0 → #1FB3A0` (centre 3.41), amber `#FFB454 →
  #F09A2E` (3.07), green `#5BD98B → #33B86A` (3.33). `accentFor(key)` keeps its hash and slot index; for the four
  slots whose hue implies a status it returns a non-status hue instead: slot 3 amber → sky `#4FB3F0`/`#0369A1`
  (3.62), slot 4 rose → fuchsia `#D96BE8`/`#A21CAF` (4.30), slot 5 green → slate `#8A9BB5`/`#475569` (4.50), slot 7
  coral → purple `#B07CF5`/`#6D28D9` (4.66). Services hashed to blue, violet, teal and indigo keep exactly their
  colour; services on the four status-hued slots change once to a stable new hue. Direct `kAccents[i]` uses are
  unaffected (E7). Approved by decisions 11 and 12.
- **Service identity vs status (decision 12):** service accents identify *what* something is; `success`, `warning`,
  `error` and the status tones say *how it is*. An `accentFor` service tile must not use a hue that reads as a status
  (green, amber/orange, red or pink-red). Slot 4 rose is re-hued for that reason: next to `error` pills it reads as
  danger. `error`/`errorSoft` and `AppTone.danger` stay reserved for status and are never returned by `accentFor`.
- **Localization and accessibility:** no change to `context.tr`/`trf`; existing semantics kept.

---

## §8. File-level scope (proposed, not approved)

### §8.1 Files to modify

| # | File | Change |
|---|---|---|
| 1 | `mobile/lib/core/theme/app_theme.dart` | §4.2–§4.6 values and new palette fields (both looks); move look literals into the palette; `primaryText` in text foregrounds including segments (§4.3); `hairline` at boundary grade and on the phone outlined button; `fieldBorder` outlines (fields phone and desktop, checkbox); switch off-track, thumbs and outline (§5.1); `labelSmall`; radius and elevation tokens; `cardTheme.shadowColor`; scrim; snackbar card look; `money()` |
| 2 | `mobile/lib/core/theme/design_tokens.dart` | `AppSpacing` additions; `AppRadius`, `AppSize`, `AppElevation`; `toneForColor`, `statusPillColors` |
| 3 | `mobile/lib/shared/widgets/app_widgets.dart` | `AppPrimaryButton` compact 48; `AppToast` card + tone icon; `KpiCard` roles and full-colour chevron; `AppErrorBanner`/`AppErrorState`/`AppEmptyState` roles |
| 4 | `mobile/lib/shared/widgets/app_data_table.dart` | `StatusPill` via `statusPillColors`; `TwoLineCell`, header and cell roles; radii |
| 5 | `mobile/lib/shared/widgets/app_status.dart` | Text roles; `AppRadius.pill` |
| 6 | `mobile/lib/shared/widgets/app_form.dart` | Action-bar shadow → `AppElevation.bar`; literal sizes → roles |
| 7 | `mobile/lib/shared/widgets/premium.dart` | `kAccents` light ends (3 slots); `accentFor` service hues (4 slots); `PremiumSurface` shadow token |
| 8 | `mobile/lib/shared/widgets/typeahead_field.dart` | Highlight text `primaryText`; literal size → role |
| 9 | `mobile/lib/shared/widgets/role_matrix.dart` | Header text `primaryText`, 11 → 12 px |
| 10 | `mobile/lib/core/layout/phone_bottom_bar.dart` | Bar shadow → `AppElevation.bar` only (no navigation, label or accent change) |
| 11 | `mobile/lib/core/layout/app_sheet.dart` | Barrier `scrim`; panel shadow `AppElevation.overlay` |

### §8.2 Tests to modify (§9.1)

| File | Role |
|---|---|
| `mobile/test/design_tokens_test.dart` | Extended (tokens, text contrast, `StatusPill`, accents); approved assertion change 1 |
| `mobile/test/theme_hover_states_test.dart` | Extended (theme text foregrounds, §6.6 boundaries); approved assertion changes 2 and 3 |
| `mobile/test/app_look_test.dart` | Extended (default look, deck values) |
| `mobile/test/app_form_test.dart` | Re-run; extended only where a shared form widget's layout changes |
| `mobile/test/marathi_screens_test.dart` | Re-run; extended only for the 12 px label in Marathi at 390 px and 1.3× |
| `mobile/test/dashboard_states_test.dart` | Re-run; extended only where `KpiCard` or a state widget changes size |

Re-run only, never edited (they pin values Phase 3 keeps): `mobile/test/menu_architecture_test.dart`,
`mobile/test/bank_reconciliation_statement_test.dart`. No other test file is in scope.

### §8.3 New files

None. (`AppDeniedState` deferred to Phase 5.)

### §8.4 Documentation after implementation

`docs/mobile/MOBILE_DESIGN_SYSTEM.md`, `.claude/skills/duxos-society-design/references/design-system.md` and
`brand-principles.md` (accent and colour rules; `hairline` described as an interactive boundary, `border` as
decorative), this document (§13), `docs/ui-ux/PROJECT_STATUS.md`, `docs/ui-ux/DESIGN_DECISIONS.md` (implementation
results added to DD-015 to DD-021, which record decisions 1–8 and 10–12 at proposal time).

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

| File | Add (each rule runs for **both** `AppLook.light` and `AppLook.deck`) |
|---|---|
| `design_tokens_test.dart` | Exact token values (§4.2–§4.5); text tokens and `primaryText` ≥ 4.5 on `cardBg`, `surface`, `inputFill`, `primarySoft`, hovered row (deck: on the darkest and lightest composites of §4.4); Light `success/warning/error/info` ≥ 4.5 on white, canvas and own 12% tint and white text on each ≥ 4.5; `fieldBorder` ≥ 3 against field fill, canvas, `inputFill`, hovered row (deck composites); `toneForColor` for every palette input in §5.5; `statusPillColors` ≥ 4.5 for every listed input including the hardcoded colours and the hovered-row case, and for a sweep of hues; accent tiles: white icon ≥ 3 at gradient centre for every `kAccents` slot and every `accentFor` slot; `accentFor` returns the same `AppAccent` as before for slots 0, 1, 2, 6 |
| `theme_hover_states_test.dart` | Text-button, tab, chip-selected, segment, phone outlined and floating-label foregrounds are `primaryText` and ≥ 4.5 on their backgrounds; **every row of the §6.6 table**: boundary ≥ 3 against interior and each parent surface, per state (rest/unfocused, hovered/focused, selected/on, error), per look, for phone and desktop themes where they differ; desktop field outline is `fieldBorder`; `hairline == fieldBorder` in both looks; no control boundary in the §6.6 table uses `border` (segmented outline excepted, E9) |
| `app_look_test.dart` | Light still default; deck values unchanged except `fieldBorder`, `hairline`, new `primaryText`/`info`/`infoSoft` |
| `app_form_test.dart`, `marathi_screens_test.dart`, `dashboard_states_test.dart` | Re-run; extend where `KpiCard`/state widgets change size (12 px label in Marathi at 390 px and 1.3×) |

A general `fieldBorder` contrast check is **not** accepted as proof for a control: each control's rendered theme
values are resolved and measured separately (§6.6).

**Approved assertion changes (decisions 8 and 10), exactly these three and no others:**

1. `design_tokens_test.dart:56-64`: `expect(_contrast(Colors.white, AppTheme.warning), lessThan(4.5))` and the same for
   `success` become `greaterThanOrEqualTo(4.5)` (the new minimum; the bright colours they documented no longer
   exist). The `kWarningFill`/`kSuccessFill` assertions in the same tests are kept.
2. `theme_hover_states_test.dart:36`: the hovered desktop outlined-button foreground changes from `AppTheme.primary`
   to `AppTheme.primaryText` (named `onPrimarySoft` in the first draft; same assertion, final token name).
3. `theme_hover_states_test.dart:43`: the `SegmentedButton` hovered foreground changes from `AppTheme.primary` to
   `AppTheme.primaryText` (selected uses the same resolver and is covered by a new assertion).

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

1. Light remains the default; `app_look.dart` default logic unchanged.
2. `git diff --stat` lists only files in §8.1, §8.2 and §8.4.
3. No change under `mobile/lib/features/`, `core/router/`, `core/navigation/`, `core/config/`, `core/api/`,
   `core/layout/app_shell.dart`, `backend/`, `pubspec.*`, CI, Docker or Railway.
4. Public APIs of every shared widget and every existing `AppTheme` getter and constant are unchanged (signatures
   compile against existing callers without edits).
5. Every token in §4 equals the approved value (tested).
6. Every rule in §9.1 passes for both looks, deck rules on the §4.4 composites.
7. `StatusPill` text ≥ 4.5:1 for every input in §5.5 on the card and on the hovered row, in both looks.
8. Every row of the §6.6 table passes (≥ 3:1 against interior and each parent surface) for each listed state, both
   looks and both layouts where the theme differs; measured from the rendered theme values, composited, by test.
   `hairline` and `fieldBorder` are the only boundary tokens on the §6.6 controls; `border` is decorative only (the
   segmented outline is the documented exception E9).
9. Theme and shared-widget text in the primary colour uses `primaryText`, segments included; the 4.5:1 claim is made
   only for theme and shared widgets, with §6.5 exceptions documented.
10. `shared/widgets/` contains no `Color(0x` except `kAccents`/service accents, no `BorderRadius.circular(<number>)`, no
    `fontSize:` except `DuxWordmark`; no text below 12 px in `core/theme/` or `shared/widgets/`.
11. `AppPrimaryButton` compact ≥ 48; no `shrinkWrap`/`compact` in `shared/widgets/`.
12. No colour `isDeck ? … : …` left in `app_theme.dart`; both palettes define every field.
13. `Color(0x` lines in `lib/features` still 32.
14. Only the three approved assertions (§9.1) changed; no assertion removed or weakened; only the test files in §8.2
    edited.
15. Analyze: no new issues; all tests pass; web build succeeds.
16. Screenshots per §9.2 taken on demo/staging and reviewed **before merge**, including the boundary and accent checks.
17. Docs in §8.4 updated; decisions recorded as DD entries.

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
| `accentFor` changes colour for services on slots 3, 4, 5, 7 | Only status-hued slots change; test pins slots 0, 1, 2, 6; purple vs violet proximity checked in screenshots |
| Remaining exceptions E2–E9 | Documented with owning phase |
| No staging backend | Phase 3 stays unmerged (decision 7) |

**Dependencies:** a demo/staging backend and demo logins for §9.2; approval of §12; no new packages.

---

## §11. Decisions

### §11.1 Decided by the user (2026-12-11)

| # | Decision |
|---|---|
| 1 | Remap Light `success`/`warning`/`error` to text-safe values app-wide (§4.5); semantic-correctness audit in §2.5 |
| 2 | No `ThemeExtension`; `AppTheme`/`AppPalette` remain the single source of truth |
| 3 | `fieldBorder`: Light `#747B8B`, Command deck `#5B7096`, tested against actual adjacent surfaces (§4.2, §4.4) |
| 4 | `kAccents`: keep service identities; re-hue only status-conflicting or failing colours, no blanket replacement (§7) |
| 5 | Toasts: white card with a semantic tone icon for `AppToast` and theme snackbars (§5.6) |
| 6 | `AppDeniedState` deferred entirely to Phase 5 |
| 7 | Screenshots mandatory before merge, demo/staging only; without staging Phase 3 is not merged (§9.2) |
| 8 | The two identified assertion changes are approved; no other assertion weakened or removed (§9.1). Decision 10 adds the third and last |
| 9 | Document renamed to `03-design-system.md`, matching `approval-workflow.md` and `PROJECT_STATUS.md` |
| 10 | U1 decided: `SegmentedButton` hovered/selected foreground uses `primaryText`; `theme_hover_states_test.dart:43` is the third and only additional approved assertion change (§9.1) |
| 11 | U2 decided: `accentFor` slots 3, 4, 5, 7 become sky, fuchsia, slate, purple (§7); all other service identities kept; verified in screenshots (§9.2) |
| 12 | U3 decided: rose (slot 4) is re-hued because it can be read as danger; service accents stay separate from `error`/danger status colours (§7) |

Decisions 1–8 and 10–12 are recorded in `docs/ui-ux/DESIGN_DECISIONS.md` as DD-015 to DD-021; DD-020 amends DD-014
for Phase 3 (screenshots before merge). Decision 9 is a file name, not a design decision.

### §11.2 Open questions

None. Proposal-level questions are decided; the remaining gate is approval of §12. Items found during review that
need a later decision are listed as exceptions (§6.5 E9: segmented outline).

---

## §12. Implementation checklist — NOT APPROVED

**Proposal only.** Approving the proposal document (and committing it) is not approval of this checklist. Nothing
below may be implemented until the user explicitly approves this revised §12 checklist.

1. Create branch `ui-ux/phase-3-design-system` from `main`; no commit, push or merge unless asked.
2. `design_tokens.dart`: `AppSpacing` additions, `AppRadius`, `AppSize`; `toneForColor` and `statusPillColors` with
   tests for every §5.5 input in both looks, including hovered rows.
3. `app_theme.dart` palette: new fields for both looks; Light neutrals, semantic, `primaryText`, `info`/`infoSoft`;
   `fieldBorder` and `hairline` both looks; move inline look colours into the palette. Extend
   `design_tokens_test.dart` (both looks, deck composites) and apply approved assertion change 1.
4. `app_theme.dart` component themes: `primaryText` for text foregrounds including segments; `hairline` on phone and
   desktop outlined buttons; `fieldBorder` on fields and checkbox; switch off-track `inputFill`, outline and off
   thumb `fieldBorder`, on thumb `onPrimary`; `labelSmall`; radius and elevation tokens; `cardTheme.shadowColor`;
   scrim; snackbar card look. Extend `theme_hover_states_test.dart` with the §6.6 boundary tests (per control, state,
   look and layout); apply approved assertion changes 2 and 3. If a boundary test fails, stop and report.
5. `AppElevation`; apply in `premium.dart`, `app_form.dart`, `phone_bottom_bar.dart` (shadow only), `app_sheet.dart`.
6. `StatusPill` through `statusPillColors`; `AppToast` card + tone icon.
7. `KpiCard`, `AppPrimaryButton`, `AppEmptyState`, `AppErrorState`, `AppErrorBanner`, `TwoLineCell`, table header,
   `typeahead_field.dart`, `role_matrix.dart`: roles, tokens, `primaryText`; Marathi 390 px / 1.3× check.
8. Accents: `kAccents` light ends (3 slots); `accentFor` service hues for slots 3, 4, 5, 7 only (decisions 11, 12);
   tests, including unchanged slots 0, 1, 2, 6.
9. Analyze, full test run, web build; restore Flutter-rewritten files; check `git diff --stat` against §8.
10. Screenshots per §9.2 on demo/staging only (boundary and accent checks included); if unavailable, stop here:
    implemented and reviewable on the branch, not mergeable.
11. Documentation §8.4; results in §13; acceptance criteria §9.3 with evidence.
12. Commit, push or pull request only when the user asks; merge only after criterion 16.

---

## §13. Implementation results

Not started. Phase 3 is **proposed**; the §12 checklist awaits explicit approval. No contrast test or screenshot has
been run for Phase 3; the figures above are design-time calculations.
