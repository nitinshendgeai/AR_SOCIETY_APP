# Design system

The existing system is the foundation. Source of truth is code: `mobile/lib/core/theme/`,
`mobile/lib/shared/widgets/`, `mobile/lib/core/motion/`, `mobile/lib/core/layout/`. Supporting docs:
`docs/mobile/MOBILE_DESIGN_SYSTEM.md` (updated for Phase 3), `docs/UI_FORMS.md`,
`docs/UI_MOTION.md`. Re-read the files before relying on any value below.

## Tokens

### Colour: `AppPalette` (`core/theme/app_theme.dart`)

Two palettes, chosen per user (account menu → Appearance) and read through static getters on `AppTheme`
(`AppTheme.primary`, `AppTheme.textSecondary`, `AppTheme.cardBg`, …). Because getters read `AppTheme.look` at build
time, **never cache a colour in a `const` or a static final** in a screen; read it in `build`.

| Role | Light | Command deck |
|---|---|---|
| primary / primaryDark / primarySoft | `#0066FF` / `#0050CC` / `#E8F0FF` | `#22D3EE` / `#06B6D4` / `#0E2A3A` |
| secondary | `#6340E6` (Phase 2; was `#5856D6`) | `#A78BFA` |
| primaryText (blue **text**) | `#0057D9` | `#22D3EE` |
| surface (canvas) / cardBg | `#F3F5F9` / `#FFFFFF` | translucent navy / glass navy |
| textPrimary / textSecondary / textTertiary | `#1A2033` / `#5A6175` / `#646B7D` | `#E6F1FF` / `#9DB0CC` / `#8397B5` |
| success / warning / error | `#157535` / `#A85200` / `#C8281C` (text-safe) | `#34D399` / `#FBBF24` / `#FB7185` |
| fieldBorder = hairline (interactive boundary) / border (decorative) | `#747B8B` / `#E2E6EE` | `#5B7096` / `#1C2A47` |
| onPrimary | white | near-black `#03050C` |

Brand constants on `AppTheme` (same in both looks, Phase 2): `brandNavy`, `brandBlue`, `signalCyan`, `signalViolet`,
`nativeSplashBlack`, and the `signalSweep` gradient (non-text accents only). `HeroBanner.maxGlowOpacity` (10%) caps the
hero's glow discs; raising it needs a new contrast check.

Also on `AppTheme` (Phase 3 moved the look-dependent ones into the palette): `heroGradient`, `skeleton`/`skeletonShine`, `hairline`,
`hoverFill`, `inverseSurface`, `snackbarAction`, `scrim`, `chipFill`, `info`/`infoSoft`, `raisedShadow`/`barShadow`/`overlayShadow`,
`primaryFill` (stateful). Use these before inventing anything.

**Rules (Phase 3):** blue text uses `primaryText`, never `primary` (4.43:1 on the Light canvas); a control's boundary uses
`fieldBorder`/`hairline` (3:1), never `border` (decorative, 1.28:1); components never branch on `isDeck` for a colour.

### Status: `AppTone` + `kToneColors` (`core/theme/design_tokens.dart`)

`neutral, info, success, warning, danger`, each with `background`, `foreground` (≥ 4.5:1 on its background) and
`accent`. Status text and chips use tones. `AppTheme.success/warning/error` are for icons, fills and bars only.
For white text on a cautionary / affirmative button use `kWarningFill` / `kSuccessFill`.

### Spacing: `AppSpacing`

`xs 4, s 8, m 12, l 16, xl 24, xxl 32, xxxl 48`; `pageGutter 16` (phone), `pageGutterDesktop 32`; `minTouch 48`, `minPointer 32`.
Also `AppRadius` (xs 6 … xl 24, pill), `AppSize` (button, field, row and icon sizes) and `AppElevation` (card, raised, bar,
overlay shadows) in `design_tokens.dart`. Don't hand-roll gutters, radii or shadows.

### Type

Inter (bundled, variable) with `NotoSansDevanagari` fallback. Use `Theme.of(context).textTheme.*`; the desktop theme
re-densifies it automatically (`AppTheme.desktopTheme`). Shared widgets take every size from the text roles (no literal
`fontSize`; `labelSmall` is 12 px, nothing smaller in `core/theme` or `shared/widgets`); in feature code don't set `fontSize` inline
unless matching an existing pattern; never set `fontFamily` per widget. Amounts: `AppTheme.money(style)` (tabular figures).

## Page abstractions

| Use | Widget | File |
|---|---|---|
| List, detail, card page | `AppPage` (title, subtitle, actions, bottom TabBar, FAB, drawer) | `shared/widgets/app_form.dart` |
| Full-page form | `AppFormPage` + `FormSection`, `FormGrid`, `FormFieldBox`, `FormFull`, `FormSwitchTile`, `FormDateField` | `shared/widgets/app_form.dart` |
| Sheet / side panel | `showAppSheet` + `AppSheetFrame`, `SheetSearchField`, `PickerRow` | `core/layout/app_sheet.dart`, `app_form.dart` |
| Settings pages | `SettingsColumn` | `app_form.dart` |
| Before sign-in | `AuthPage` | `shared/widgets/auth_page.dart` |
| Legacy body centering | `ResponsiveBody` (no-op inside `AppPage`) | `shared/widgets/app_widgets.dart` |

Baseline: ~150 screens use `AppPage`, ~17 `AppFormPage`; only 3 screens are a raw `Scaffold` (help assistant,
splash, society settings); 49 more files nest a `Scaffold` inside `AppPage` for tabs or sheets, which is fine.
Migrating a raw `Scaffold` screen to `AppPage` is a normal part of redesigning it.

## Components

| Need | Use |
|---|---|
| Desktop list | `AppDataTable<T>` + `AppDataColumn`, `StatusPill`, `TwoLineCell`, `TableSearchField`, `HeaderActionButton`, `AppBarTextAction`; format with `tableDate`, `tableDateTime`, `tableMoney` |
| Metrics | `KpiCard`, `KpiGrid` |
| Hero / premium surfaces | `HeroBanner`, `PremiumSurface`, `SectionHeading`, `AccentBadge`, `accentFor`, `solidTint` (`premium.dart`) |
| Status | `AppStatusChip`, `AppSectionHeader`, `AppSuccessState` (`app_status.dart`) |
| Empty / error | `AppEmptyState`, `AppErrorState`, `AppErrorBanner`, `showErrorToast`, `AppToast` |
| Filters | `AppFilterPill` (30 px look, 48 x 48 px pointer hit area where the parent has room) |
| Buttons / fields | `AppPrimaryButton`, `AppTextField`, `TypeaheadField` |
| Loading | `AppLoader`, `Shimmer`, `SkeletonBox`, `SkeletonList`, `AppLoadingOverlay` (`core/motion/loading.dart`) |
| Motion | `AppMotion` durations/curves, `PressableScale`, `AppReveal`, `AppPageTransitions` (`core/motion/motion.dart`) |
| Connection | `ConnectionBanner` (shell adds it), `AppConnectionBanner` |
| Confirm destructive | `confirm_remove.dart` |
| Role grid | `role_matrix.dart` |
| Brand | `DuxLogo` (full badge, ≥ 72 px), `DuxWordmark` (text "DuxOS", small sizes, ≥ 12 px; no monogram) |

## Rules

1. **Reuse first.** Search `shared/widgets/` and the feature's own `widgets/` before writing UI.
2. **New shared component** only with a written justification: the gap, why no existing widget or a parameter on one
   fits, which screens will use it (at least two), and how it behaves in both profiles and both looks. Needs approval.
3. **No arbitrary colours.** No `Color(0x…)` or `Colors.<hue>` in feature code. If a token is missing, propose one in
   `core/theme/` (approval needed). Baseline drift to clean up, not copy: 32 `Color(0x` lines in 8 feature files.
4. **Prefer themed components** over hand-rolled `Container(decoration: BoxDecoration(...))` cards; hand-rolled cards
   don't follow look changes.
5. **Contrast** stays at ≥ 4.5:1 for text, locked by `mobile/test/design_tokens_test.dart`. Any token change must keep
   that test green in both looks.
6. **Changing a token or shared widget** changes the whole app: list affected screens (grep) in the proposal.

## Design-system improvement candidates (to assess in phase 3, not to do now)

- ~~Update `MOBILE_DESIGN_SYSTEM.md`~~ done in Phase 3 (colour, type roles, scales, boundaries, accents).
- Consolidate local `LayoutBuilder` widths (430/480/520/600/720/860/900/980) and `ResponsiveBody` (840/720).
- Migrate raw `Scaffold` screens; remove hardcoded colours.
- ~~A documented elevation/radius scale~~ done in Phase 3 (`AppRadius`, `AppElevation`).
