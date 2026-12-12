# DuxOS brand principles

DuxOS Society is a society ERP and community app for Indian residential societies (Maharashtra first: Marathi and
Hindi alongside English). It must look and feel like DuxOS, recognisably, on a phone at the gate and on a laptop in
the society office.

## Brand values and what they mean on screen

| Value | On screen |
|---|---|
| **Technology** | Crisp, precise geometry; real-time feel (live counts, presence of the gate); restrained motion that confirms rather than decorates. The Command deck look is the strongest expression. |
| **Intelligence** | The app anticipates: the next thing to do is on top (dues to pay, visitor waiting, approvals pending). Accounts Agent findings and suggestions are presented as calm, explained advice, never alarms. |
| **Trust** | Numbers are exact and legible (₹ with Indian grouping, `tableMoney`), every status has a word not just a colour, nothing changes silently, confirmations before destructive actions (`confirm_remove.dart`). |
| **Security** | Gate and visitor flows feel controlled and certain: clear who is inside, who is waiting, who approved. Sign-in, devices and biometric lock look solid and quiet. |
| **Simplicity** | One screen, one job. Role-specific homes show only what that person does. Plain words (the codebase already prefers "Pay" over "Remit"). |
| **Premium community living** | Generous spacing, soft layered surfaces, warm human touches for residents (greeting, society name, notices) without luxury clichés. |

## Current identity assets (audit, don't replace blindly)

- **Light look** (`AppPalette.light`): vivid single accent `#0066FF` (blue text uses `primaryText` `#0057D9`), cool
  navy-tinted neutrals since Phase 3 (`#F3F5F9` canvas, `#1A2033` text, white cards; DD-011), soft two-layer shadows,
  visible control boundaries (`#747B8B`). Since Phase 2 the hero is brand navy → deep blue with the signal sweep (see Brand
  core below). Service accent tiles (`accentFor`) never use a status hue (green, amber, red); their icon is white or `brandNavy`
  by contrast (DD-018, DD-023).
- **Command deck** (`AppPalette.deck`, `app_look.dart`): deep-space navy, glass panels, neon cyan `#22D3EE` and
  violet, animated starfield (`HudBackdrop`). Strongly distinctive and on-brand for "technology"; risk: density of
  effects on low-end phones, contrast of glass over starfield, and fit for residents vs. office users.
- **Logo:** `shared/widgets/dux_logo.dart`, `assets/branding/duxos_logo.png` (512 px, opaque black corners). Full
  badge `DuxLogo` at 72 px and up only; `DuxWordmark` ("DuxOS", ≥ 12 px, never a monogram or abbreviation) at small
  sizes (DD-013).
- **Brand core (Phase 2, "DuxOS Signal", DD-010):** `AppTheme.brandNavy` #0A123B, `brandBlue` #0066FF, `signalCyan`
  #1FB0FF, `signalViolet` #7B4DFF, `signalSweep` (decorative only). Hero is navy → #0D3AB5 in both looks; glow discs
  ≤ 10%. Web: navy loader and navy Flutter splash from the first frame. Android: the Flutter splash fades black → navy;
  Android 7–11 show the black `launch_background.xml` first (kept black: opaque logo corners); Android 12+ show the
  system splash with the launcher icon, background and transition not yet verified on a device (Phase 9). Product name
  in UI text is "DuxOS" (DD-012).
- **Type:** Inter + Noto Sans Devanagari, bundled.

A brand phase (phase 2) audits both looks against the values above and recommends: what to keep, what to adjust
(token values, hero treatment, iconography, illustration style), and whether one look should become the default for a
given profile. It proposes; it does not change themes before approval.

## Direction for proposals

- Build distinctiveness from **DuxOS-owned elements**: the hero gradient treatment, a consistent accent system
  (`AppAccent`/`accentFor` in `premium.dart`), the logo mark, a consistent icon style (Material Rounded is in use;
  keep one family), illustration style for empty states, and the Command deck's HUD motifs used sparingly in Light.
- Keep a **single primary accent per look**. Secondary (violet) is for emphasis, never for status.
- Status meaning always comes from `AppTone`, never from brand colours. Service accents (sky, fuchsia, slate, purple and the unchanged blue, violet, teal, indigo) identify *what* something is, never *how it is*.
- Desktop office use favours calm density; phone resident use favours warmth and clarity; gate/security favours
  high contrast and big targets. One brand, three moods.

## Competitors

Competitor society apps may be studied for **functionality and usability only** (what tasks exist, how many steps a
flow takes, what residents expect). Never copy their branding, layouts, colours, icons, illustrations, names or
copy. When citing a competitor finding, describe the usability point in neutral terms and design the DuxOS answer
from DuxOS principles.

## Things to avoid

- Stock "smart city" or skyline illustrations, generic 3D blobs, gradients on body text.
- Colour as the only carrier of meaning.
- Neon (deck) colours used as small text on light surfaces.
- Emoji as icons in production UI.
- Marketing language inside operational screens.
