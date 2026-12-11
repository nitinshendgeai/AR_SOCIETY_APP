# Localization and accessibility

## Localization

- Languages: English (`en`, source), Hindi (`hi`), Marathi (`mr`): `kSupportedLocales` in
  `mobile/lib/core/l10n/app_locale.dart`.
- Every user-facing string goes through `context.tr('English text')`; strings with values use
  `context.trf('Across {n} open bills', {'n': count})`. Translations live in `kTranslations`
  (`core/l10n/translations.dart`); missing ones fall back to English.
- **Never hardcode user-facing text** without `tr`. Shared widgets translate their own labels (locked by
  `mobile/test/shared_widgets_translate_test.dart`): pass English into them.
- When adding a string, add `hi` and `mr` entries in the same change. If a translation is uncertain, flag it in the
  phase document for native review rather than guessing silently.
- Keep slot names (`{n}`) in templates; don't build sentences by concatenating translated fragments.
- Numbers and money: Indian grouping and ₹ (`tableMoney`, `NumberFormat` with `en_IN`); dates via the existing
  helpers (`tableDate`, `tableDateTime`).
- Devanagari: rendered with bundled `NotoSansDevanagari`, which has taller glyphs. Line height ≥ 1.4; never fix a text
  container's height; allow two lines for labels and buttons; Marathi strings often run 20–40% longer than English.

### Overflow checks (every redesigned screen)

- Marathi at phone width (~390) and at text scale 1.3: no `RenderFlex overflowed`, no clipped button labels.
- Bottom bar labels stay on one line (bar is clamped to 1.15×).
- Table headers on desktop wrap or ellipsize with a tooltip, never overflow.
- Existing coverage to extend: `marathi_screens_test.dart`, `localization_test.dart`.

## Themes

- Every screen must be checked in **Light** and **Command deck** (`AppTheme.look = AppLook.deck` in tests; reset in
  `tearDown`, see `app_look_test.dart`).
- Deck surfaces are translucent over a starfield: check text on glass, focus rings, disabled states and charts.
- Don't use colours that only make sense in one look; use palette getters and `AppTone`.

## Accessibility (target: WCAG 2.1 AA)

- **Contrast:** text ≥ 4.5:1 (≥ 3:1 for large text and UI component boundaries). Existing guard:
  `design_tokens_test.dart`. Bright success/warning/error are not text colours.
- **Touch targets:** ≥ 48×48 on phone (`AppSpacing.minTouch`); ≥ 24 px with spacing on desktop pointers.
- **Meaning:** never colour alone; statuses have a word and usually an icon.
- **Semantics:** icon-only buttons have a `tooltip` or `Semantics(label:)` (translated); images and logos have labels
  or are excluded from semantics; group related text in cards with `MergeSemantics` where it helps reading order.
  Existing guard to extend: `dashboard_accessibility_test.dart`.
- **Focus and keyboard (desktop):** visible focus for every interactive element (see `theme_hover_states_test.dart`),
  logical order, no keyboard traps in sheets/dialogs, shortcuts in `AppFormPage` (`keyboard_entry_test.dart`).
- **Text scaling:** layouts survive 1.3× (phone) without loss of content or function.
- **Motion:** keep `AppMotion` timings; avoid motion that conveys information alone; respect
  `MediaQuery.disableAnimations` where a new animation is added.
- **Errors:** form errors explain what to fix, sit under the field, and are announced (use the form validators,
  not toasts alone). Use `friendly_error_message` patterns for API errors.
- **Sound:** the visitor ring has a visible equivalent (the alert dialog); keep both.

## Per-screen QA checklist

- [ ] All strings via `tr`/`trf`, with `hi` and `mr` entries
- [ ] Marathi at 390 px and 1.3× text: no overflow
- [ ] Light and Command deck: contrast and legibility checked
- [ ] Targets ≥ 48 on phone; focus visible on desktop
- [ ] Icon-only controls labelled
- [ ] States: loading, empty, error, denied, success, offline (where applicable)
