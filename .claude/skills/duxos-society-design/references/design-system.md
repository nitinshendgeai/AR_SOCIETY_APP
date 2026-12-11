# Design system

The existing system is the foundation. Source of truth is code: `mobile/lib/core/theme/`,
`mobile/lib/shared/widgets/`, `mobile/lib/core/motion/`, `mobile/lib/core/layout/`. Supporting docs:
`docs/mobile/MOBILE_DESIGN_SYSTEM.md` (still says "light theme now": the deck look exists), `docs/UI_FORMS.md`,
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
| surface (canvas) / cardBg | `#F2F2F7` / `#FFFFFF` | translucent navy / glass navy |
| textPrimary / textSecondary / textTertiary | `#1C1C1E` / `#6C6C70` / `#6E6E73` | `#E6F1FF` / `#9DB0CC` / `#8397B5` |
| onPrimary | white | near-black `#03050C` |

Brand constants on `AppTheme` (same in both looks, Phase 2): `brandNavy`, `brandBlue`, `signalCyan`, `signalViolet`,
`nativeSplashBlack`, and the `signalSweep` gradient (non-text accents only). `HeroBanner.maxGlowOpacity` (10%) caps the
hero's glow discs; raising it needs a new contrast check.

Also on `AppTheme`: `heroGradient`, `skeleton`/`skeletonShine`, `hairline`, `hoverFill`, `inverseSurface`,
`primaryFill` (stateful). Use these before inventing anything.

### Status: `AppTone` + `kToneColors` (`core/theme/design_tokens.dart`)

`neutral, info, success, warning, danger`, each with `background`, `foreground` (≥ 4.5:1 on its background) and
`accent`. Status text and chips use tones. `AppTheme.success/warning/error` are for icons, fills and bars only.
For white text on a cautionary / affirmative button use `kWarningFill` / `kSuccessFill`.

### Spacing: `AppSpacing`

`xs 4, s 8, m 12, l 16, xl 24, xxl 32`; `pageGutter 16` (phone); `minTouch 48`. Desktop gutters come from the page
abstractions (`AppFormPage` uses 32). Don't hand-roll new gutters.

### Type

Inter (bundled, variable) with `NotoSansDevanagari` fallback. Use `Theme.of(context).textTheme.*`; the desktop theme
re-densifies it automatically (`AppTheme.desktopTheme`). Don't set `fontSize` inline unless matching an existing
pattern; never set `fontFamily` per widget.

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
| Filters | `AppFilterPill` |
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

- Update `MOBILE_DESIGN_SYSTEM.md` for the Command deck and the desktop theme.
- Consolidate local `LayoutBuilder` widths (430/480/520/600/720/860/900/980) and `ResponsiveBody` (840/720).
- Migrate raw `Scaffold` screens; remove hardcoded colours.
- A documented elevation/radius scale (currently embedded in component themes).
