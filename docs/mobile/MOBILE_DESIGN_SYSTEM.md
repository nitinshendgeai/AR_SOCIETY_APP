# DuxOS Mobile Design System

Status: Phase 3 (core design system): approved, implemented, validated and merged by PR #386 (merge commit `4dfeb4ab`). Phase 3 changed token values and shared-widget internals, not public APIs (detail: `docs/ui-ux/phases/03-design-system.md`).
Source of truth in code: `mobile/lib/core/theme/app_theme.dart`, `core/theme/design_tokens.dart`, `shared/widgets/*`, `core/motion/*`.
Direction: premium enterprise SaaS for an Indian residential society. Calm, high-contrast, generous whitespace, numbers first.
Light is the default look; the Command deck is an existing alternate look, chosen per user (see section 10).

## 1. Principles
1. One screen, one job; the primary action is reachable with a thumb.
2. Numbers (dues, collections) are the hero; labels are quiet.
3. Colour never carries meaning alone: a status always has a word, usually an icon.
4. Every list has four states designed: loading, empty, error, success.
5. Reuse before adding. New widgets only for a gap listed here.

## 2. Colour (Light look values after Phase 3; contrast on white / on `surface` #F3F5F9; the Command deck keeps its palette except `fieldBorder`/`hairline`)

| Token | Hex | On white | On surface | Use |
|---|---|---|---|---|
| `primary` | #0066FF | 4.83 | 4.43 | Brand blue: filled buttons (white text), focus rings, indicators, icons. As text only on white cards. |
| `primaryText` | #0057D9 (deck #22D3EE) | 6.24 | 5.72 | **Blue text** the theme and shared widgets draw: text buttons, tab labels, selected chip, hovered/selected segment, floating labels, links. |
| `textPrimary` | #1A2033 | 16.17 | 14.82 | Body |
| `textSecondary` | #5A6175 | 6.17 | 5.66 | Secondary text (AA) |
| `textTertiary` | #646B7D | 5.33 | 4.88 | Tertiary text; still AA. A test locks every text colour at 4.5:1 on cards, page and fields. |
| `secondary` | #6340E6 | 6.16 | 5.52 | Violet from the logo ring, for emphasis; never for status. |
| `success` / `warning` / `error` | #157535 / #A85200 / #C8281C | 5.79 / 5.42 / 5.56 | 5.30 / 4.97 / 5.10 | **Text-safe in Light** (4.5:1 on white, canvas and their own 12% tint). The deck values stay bright neon. Status words still use the tone pairs below. |
| `info` | #0057D9 (deck #22D3EE) | 6.24 | 5.72 | Informational tone colour (same as `primaryText`). |
| `fieldBorder` = `hairline` | #747B8B (deck #5B7096) | 4.24 | 3.89 | **Interactive boundary**: text fields, dropdowns, checkbox outline, switch off-track, outlined buttons at rest, segmented-control outline. At least 3:1 against both sides. |
| `border` | #E2E6EE | 1.28 | – | **Decorative only**: dividers, card outlines, disabled outlines. Never the boundary of a control. |

**Brand ("DuxOS Signal", both looks, `AppTheme`):** `brandNavy` #0A123B (logo canvas), `brandBlue` #0066FF,
`signalCyan` #1FB0FF, `signalViolet` #7B4DFF and the `signalSweep` gradient (cyan → blue → violet). The sweep is
decorative only: never text, never status. `heroGradient` is navy → #0B1A4F → #0D3AB5 in Light and #0B1326 → #1E1B4B →
#0D3AB5 in the Command deck; white text down to 70% opacity stays ≥ 4.5:1 along it (locked by `design_tokens_test.dart`).

Status text uses the new **tone pairs** (`AppTone`, `kToneColors`), each at least 5.7:1 on its own soft background:
neutral, info, success, warning, danger. Finance screens use neutral surfaces and reserve danger for overdue.

## 3. Typography (existing, Inter + bundled NotoSansDevanagari)
Roles (`Theme.of(context).textTheme`): displayLarge/Medium/Small 34/28/24, headline 22/20/18, titleLarge 17, titleMedium 16, titleSmall 14, body 17/15, bodySmall 13, labelLarge 16, labelMedium 13, `labelSmall` 12 (was 11, now `textSecondary`). The desktop theme densifies them (for example 15 → 14). Shared widgets take their sizes from these roles instead of literal `fontSize`; no text below 12 px in `core/theme` or `shared/widgets`. Hindi and Marathi fall back to
Noto Sans Devanagari, which has taller glyphs: keep line height >= 1.4 and never fix a text container's height.
Money uses tabular figures: `AppTheme.money(style)` (Phase 3) adds `FontFeature.tabularFigures()`.
Text must survive 130% system font scale without clipping (test target).

## 4. Spacing, shape, elevation
- Spacing (`AppSpacing`): 4, 8, 12, 16, 24, 32; page gutter 16; minimum touch target 48.
- Scales (`design_tokens.dart`): `AppRadius` xs 6, sm 8, s 10, md 12, m 14, lg 16, l 18, xl 24, pill 999 (`AppTheme.radiusS/M/L/Xl` remain as aliases); `AppSize` (buttons 52 phone, 40 desktop, 48 compact; rows 36/44; icons 16/20/22); `AppElevation` (card, raised, bar, overlay shadows per look); `AppSpacing` adds `xxxl 48`, `pageGutterDesktop 32`, `minPointer 32`.
- Radius use: cards 14 (phone) / 12 (desktop), sheets 24 top, chips full pill.
- Elevation: `AppTheme.cardShadow` (soft two-layer) on cards over `surface`; `raisedShadow` for menus, `barShadow` for the bottom bar and form action bar, `overlayShadow` for the desktop side panel. `border` is for dividers only.

## 5. Components

| Component | Status | Where | Notes |
|---|---|---|---|
| Primary button | exists | `AppPrimaryButton`, themed `FilledButton` | 52 px full-width on phone, 48 px compact (`AppPrimaryButton` with `expand: false`), 40 px on desktop; one per screen |
| Text field | exists | `AppTextField`, `app_form.dart` (`AppFormPage`, `FormSection`, `FormFieldBox`) | labels above fields, helper text, inline validation; set `keyboardType` (phone, number, email) |
| Filter pill | exists | `AppFilterPill` | for list filters and More groups. Looks 30 px high; its pointer hit area is at least 48 x 48 px wherever the parent has room (a fixed 34 px strip caps it at 34; two such strips in `staff_list_screen.dart` are a Phase 7 follow-up). Semantics bounds are the visual 30 px (not verified as 48). |
| KPI card / grid | exists | `KpiCard`, `KpiGrid` | one announcement for screen readers |
| Toast | exists | `AppToast.success/error/warning/info`, theme snackbar | transient confirmation; one look for both (card on `cardBg`, tone icon on `AppToast`, `primaryText` action) |
| Segmented control | themed | `SegmentedButton` | `hairline` outline, selected fill = `primary` 6% over `inputFill`, 2 px `primary` outline on the whole control for keyboard focus, labels 600 selected / 500 unselected (Phase 3, DD-022) |
| Sheet | exists | `showAppSheet` | bottom sheet on phone, side panel on desktop |
| Bottom navigation | exists | `PhoneBottomBar` | Phase 4: labels use `labelSmall` (selected `primaryText` 600, unselected `textSecondary` 500), text scale capped at 1.15x. Labels stay on one line in widget tests with the shipped fonts for every role's tab set at 390 and 411 px, in English, Hindi and Marathi, both looks, at text 1.0 to 1.6 (narrower phones and devices not tested); the `vendor_bills` tab reads "Vendor Bill" (DD-032). In the More sheet the heading, name and role line use `labelSmall`, `bodyMedium` (bold) and `bodySmall`; Appearance and Help use `accentFor`; Sign out is an `errorSoft` tile with an `error` icon. Every sign-out goes through `confirmSignOut()`; the phone dashboard header has no wordmark or sign-out icon |
| Loading | exists | `AppLoader`, `Shimmer`, `SkeletonBox/List` | prefer skeleton over spinner for lists |
| Empty | exists | `AppEmptyState` | icon, title, hint, optional action |
| Error | exists | `AppErrorState` (+ `compact`), `AppErrorBanner` | always with retry |
| **Status chip** | **new** | `AppStatusChip` | label + tone + optional icon |
| **Section header** | **new** | `AppSectionHeader` | semantic header + 48 dp action |
| **Success state** | **new** | `AppSuccessState` | after a completed task, with next step |
| **Connection banner** | **new** | `AppConnectionBanner` | presentation only; detection comes later |
| **Connection banner (wired)** | **new** | `ConnectionBanner` in the shell | shows while no request reaches the server; Retry probes `/health` |
| **Menu hub** | **new** | `MenuHubScreen` | Operations / Finance / People tabs for admin, committee, manager |
| Money text | planned | Phase 3 | single INR formatter; today 6 private `NumberFormat` copies exist |
| Mobile list card | planned | Phase 3 | replaces table rows at phone width |
| App bar | themed | `AppTheme` | back arrow on detail pages, bar hidden there only on tab pages |
| Dialog | themed | `AlertDialog` | required for destructive and financial confirmations |

## 6. Screen patterns
- **Hub tab**: header with greeting/summary, 2 x N grid of destination cards (icon, label, count badge), searchable.
- **List screen**: search field, filter pills, cards with status chip and one key figure, pull to refresh, skeleton while loading.
- **Detail screen**: summary card on top, grouped sections, sticky primary action.
- **Form**: one column, grouped sections, keyboard-aware, confirm dialog before irreversible money actions.
- **Tables at phone width**: never shrink; show as card list with expandable details (full table retained at >= 1024 dp).

## 7. Motion
Existing `core/motion`. Durations 150 to 250 ms, ease-out, no motion that blocks input, honour reduced motion (`MediaQuery.disableAnimations`).

## 8. Localisation and formats
English, Marathi, Hindi through `context.tr`. Rupees as `₹1,23,456.00` (en_IN grouping); dates `dd MMM yyyy`; times 12-hour with server UTC converted via `parseStamp`.
Marathi strings need native review before release.

## 9. Accessibility checklist
Targets >= 48 dp; text AA (see section 2); every icon-only button has a tooltip/semantic label; status not by colour alone; live regions for errors; focus order follows reading order; test at 130% and 200% text scale and on 360 x 640.

## 10. Dark theme path
The dark "Command deck" look now exists (`AppPalette.deck`, chosen in the account menu); Light stays the default. A
full `ThemeExtension` migration (screens still read `AppTheme.x` getters) is a design-system question for Phase 3.


## Pitfalls found by rendering the screens (keep out of new code)

1. **A card is one outer box.** Put the colour, outline and shadow on a `Container`, and the ink on a transparent `Material` inside it. A shadow drawn above a coloured `Material` tints the whole card grey. Prefer the outline (`AppTheme.border`) like the neighbouring cards; use the shadow only on a card with nothing coloured above it.
2. **Never replace a button's `textStyle`.** `ButtonStyle(textStyle:)` throws away the theme font (and the Marathi fallback). Set the size or weight on the `Text` instead, which merges.
3. **Status words use the tone colours (`kToneColors`).** Light `success`/`warning`/`error` are text-safe since Phase 3, but the deck's are bright neon: do not rely on them for small text in the deck, and do not put white text on a bright fill. For a filled caution button use `kWarningFill`.
4. **Say a figure once per screen.** If a dues card is at the top, no second card, chip and row repeating it.
5. **No placeholder tiles** ("Coming soon") in a shipped screen.
6. **Translate inside shared widgets, not at every call site.** A helper that draws text (`_SectionLabel`, a chip, a tile, a card) calls `context.tr`; then every screen that uses it is translated for free. For text with values, use `context.trf('Across {n} open bills', {'n': count})`: the template is the key, each language keeps the slots in its own order, and a test checks no `{slot}` reaches the screen. Keep English plural forms as two templates (`... bill` / `... bills`).
7. **Action labels are imperative; statuses are descriptive.** "Check Out" (do it) and "Checked Out" (it happened) are different texts and need different translations.
8. **No see-through fill under a shadow.** A box with `color: tint.withOpacity(0.08)` and a `boxShadow` shows the shadow through the fill and turns it a muddy grey on a real phone. Use `solidTint(color)` (a solid colour laid over the card white). Found on a device, not in tests.
9. **Labels in a fixed bar must not wrap.** The bottom bar caps its own text scale at 1.15x and uses one-line label styles; "Complaints" wrapped at a larger text setting before that. Test with the real font (`FontLoader`), not the test placeholder font, whose letters are far wider.
10. **The test renderer cannot show shadows.** It draws them as hard bands (and `Card` and button elevation as rings). Judge layout in rendered tests and shadows on a device.

## Premium building blocks (`shared/widgets/premium.dart`)
| Piece | Use |
|---|---|
| `HeroBanner` | the brand banner (home screens, login): `heroGradient` with cyan and violet glow discs (at most `HeroBanner.maxGlowOpacity`, 10%) and a 3 px signal-sweep line on its bottom edge |
| `AccentBadge` + `accentFor(label)` | gradient icon tile; a label always gets the same accent, so a service keeps its colour everywhere. The icon is white where white reaches 3:1 over the whole icon area, otherwise `brandNavy` (DD-023). `accentFor` returns sky, fuchsia, slate and purple for slots 3, 4, 5, 7; `kAccents` gradients are unchanged. |
| `PremiumSurface` | white card with a soft shadow and ink on a transparent Material |
| `SectionHeading` | section title with a short accent bar |
| `solidTint(color)` | a solid light tint for a card background that also has a shadow |

**Logo and wordmark** (`shared/widgets/dux_logo.dart`, DD-013): the full badge `DuxLogo` only at 72 px and up (splash,
sign-in); the text wordmark `DuxWordmark` ("DuxOS", never abbreviated, never below 12 px) at small sizes: phone app
bar, desktop sidebar including the collapsed rail, More sheet. Splash: on web the loader and the Flutter splash are navy
from the first frame. On Android the Flutter splash starts black and fades to navy. Android 7–11 show the black
`launch_background.xml` first (kept black because the launch logo has opaque black corners), so the hand-over matches;
Android 12+ show the system splash with the launcher icon, whose background and transition are not yet verified on a
device (Phase 9).

The theme also gives every `Card` a soft shadow and buttons a resting glow in the brand colour; the bottom bar floats on a soft top shadow.
