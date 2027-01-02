# DuxOS Society UI/UX — Design decisions

One entry per decision the user has approved. Check here before proposing anything that might contradict an earlier
decision. Newest at the bottom. Proposals that were rejected are recorded too, so they aren't re-proposed.

Template:

```markdown
## DD-NNN — <short title>
- Date: YYYY-MM-DD
- Phase: <n — name>
- Decision: <what was decided>
- Why: <reason / user impact>
- Alternatives considered: <and why not>
- Approved by: <user>
- Affects: <files, components, screens>
```

---

## DD-001 — One unified design skill for phone and web
- Date: 2026-12-11
- Phase: 0 — setup
- Decision: Phone, Android field APK and desktop web are designed through one skill (`duxos-society-design`) with two
  layout profiles (phone < 1024 px, desktop ≥ 1024 px), not separate per-platform skills or design systems.
- Why: the app is one Flutter codebase that switches layout by width (`AppShell`, `isDesktopLayout`); screens are
  shared and most list screens already switch between cards and `AppDataTable`.
- Alternatives considered: separate mobile and web skills, rejected because they would drift apart on one codebase.
- Approved by: user
- Affects: all UI/UX work

## DD-002 — Existing design system is the foundation
- Date: 2026-12-11
- Phase: 0 — setup
- Decision: Build on `AppPalette` (Light, Command deck), `AppSpacing`, `AppTone`, `AppPage`/`AppFormPage` and the
  shared widgets. New shared components and tokens need justification and approval; no arbitrary colours; no new
  breakpoints without architectural approval; keep the 4.5:1 contrast standard. Light and Command deck are audited and
  improved, not replaced wholesale.
- Why: consistency across 182 screens; the theme already reaches every screen through palette getters.
- Approved by: user
- Affects: all UI/UX work

## DD-003 — Phased, approval-gated delivery
- Date: 2026-12-11
- Phase: 0 — setup
- Decision: Work proceeds in the nine phases of the approval workflow (audit → brand → design system → navigation →
  dashboards → visitors → remaining modules → polish → QA/demo). Each phase waits for explicit approval and never
  rolls into the next automatically.
- Approved by: user
- Affects: process

## DD-004 — Access and editions are out of design scope
- Date: 2026-12-11
- Phase: 0 — setup
- Decision: Redesigns never change who can open a screen: backend authorization, form-code menus, route guards and
  the field edition stay as they are unless a change is separately approved.
- Approved by: user
- Affects: all screens

## DD-005 — Running-app screenshots only against a demo/staging backend
- Date: 2026-12-11
- Phase: 1 — audit (decision 1)
- Decision: Later phases include real running-app checks with phone (~390 px) and desktop (~1440 px) screenshots in
  both Light and Command deck. They use a local build connected to a designated demo/staging backend only: never
  production, never real resident data, and no changes to production data.
- Why: the Phase 1 audit was code-only; visual quality needs rendered evidence.
- Approved by: user
- Affects: test step of every phase that changes UI; Phase 9 (full pass for every role)

## DD-006 — Light stays the default look
- Date: 2026-12-11
- Phase: 1 — audit (decision 2)
- Decision: Light stays the default for everyone. Phase 2 may explore other brand directions, including the role of
  the Command deck, but the default does not change until the user approves a brand proposal.
- Approved by: user
- Affects: `app_look.dart` default, Phase 2

## DD-007 — Translation priority: Staff portal → Residents → Gate
- Date: 2026-12-11
- Phase: 1 — audit (decision 3)
- Decision: Localization work goes in this order: Staff portal, then resident screens, then gate/security, putting
  field APK workflows first. Office (web-only) modules come after.
- Why: field APK users depend most on Hindi and Marathi; the staff module had only 2 translated strings (audit E1).
- Approved by: user
- Affects: Phases 6 and 7 sequencing

## DD-008 — Translations prepared, uncertain ones flagged; no reviewer assumed
- Date: 2026-12-11
- Phase: 1 — audit (decision 4)
- Decision: Hindi and Marathi translations may be written, but every uncertain string is marked for native-speaker
  review. Do not assume a reviewer has been appointed, and don't present flagged strings as reviewed.
- Approved by: user
- Affects: `core/l10n/translations.dart` changes and their phase documents

## DD-009 — Role access and field APK eligibility unchanged
- Date: 2026-12-11
- Phase: 1 — audit (decision 5)
- Decision: Admin, Committee and Manager stay web-only. Role permissions, field APK eligibility
  (`AppEdition.fieldRoles`, `fieldFormCodes`) and access controls are not changed. Existing functionality and business
  logic are preserved.
- Approved by: user
- Affects: all phases (reinforces DD-004)

## DD-010 — "DuxOS Signal" brand direction
- Date: 2026-12-11
- Phase: 2 — brand identity (decision 1)
- Decision: One DuxOS identity taken from the logo and shared by Light and Command deck: brand navy `#0A123B`, brand
  blue `#0066FF`, and a cyan → blue → violet "signal sweep" used only as non-text accents. Both looks are kept; the
  Command deck is aligned to the identity, not replaced.
- Why: the two looks shared nothing but the logo; the logo already holds a distinctive palette.
- Alternatives considered: replacing either look (ruled out by DD-002), alternative directions (not requested).
- Approved by: user (direction in principle, then the final checklist in `docs/ui-ux/phases/02-brand-identity.md` §5,
  both 2026-12-11; implemented on `ui-ux/phase-2-brand`, results in §9)
- Affects: `app_theme.dart`, `HeroBanner`, splash, web shell

## DD-011 — Light: hero and accents now, neutrals in Phase 3
- Date: 2026-12-11
- Phase: 2 — brand identity (decision 2)
- Decision: Light stays the default. Phase 2 changes only the navy-to-blue hero and the brand accent direction.
  Background, surface and text-colour changes (the "cool neutral shift") are deferred to Phase 3, where tokens are
  defined and verified.
- Approved by: user
- Affects: Phase 2 scope, Phase 3 scope

## DD-012 — Product name "DuxOS"
- Date: 2026-12-11
- Phase: 2 — brand identity (decision 3)
- Decision: User-facing product naming is standardised to "DuxOS". Society and customer names (for example Example
  Residency) are never renamed and keep identifying the society wherever they do today.
- Alternatives considered: "DUX OS" (logo artwork), keeping the mix.
- Approved by: user
- Affects: app title, web title and manifest, Android label, in-app strings; the logo artwork itself is unchanged

## DD-013 — Logo usage without a source file
- Date: 2026-12-11
- Phase: 2 — brand identity (decision 4)
- Decision: No logo source or designer is available. Keep the existing full logo where it reads well (large sizes);
  use a clean "DuxOS" text wordmark at small sizes. Do not invent or finalise a replacement "DX" mark without
  approval.
- Approved by: user
- Affects: `DuxLogo` uses at 30, 36 and 40 px (including the collapsed desktop sidebar), which use the text wordmark;
  no monogram is made

## DD-014 — Screenshots deferred to Phase 9
- Date: 2026-12-11
- Phase: 2 — brand identity (decision 5)
- Decision: Before/after running-app screenshots move to Phase 9. No demo/staging backend URL or credentials are
  available now. DD-005 still governs how they are taken when they are.
- Approved by: user
- Affects: Phase 2 to 8 verification (tests and code evidence only), Phase 9
- Amended: DD-020 makes screenshots a merge requirement for Phase 3.

## DD-015 — Text-safe Light semantic colours and a primaryText token
- Date: 2026-12-11
- Phase: 3 — design system (decision 1; primary-contrast correction)
- Decision: Light `success`/`warning`/`error` are remapped app-wide to text-safe values (`#157535`, `#A85200`,
  `#C8281C`). Brand blue `#0066FF` stays `primary` for fills, focus, indicators and icons; a new `primaryText`
  (`#0057D9` Light, `#22D3EE` deck) is used for primary-coloured text in the theme and shared widgets.
- Why: the bright values fail 4.5:1 as text; `#0066FF` is 4.43:1 on the proposed canvas.
- Alternatives considered: keeping bright values for fills only (156 feature text uses would stay unreadable);
  darkening the brand blue (would change the Phase 2 identity).
- Approved by: user (proposal decisions; implementation not yet approved)
- Affects: `app_theme.dart`; Phase 3 §4.3, §4.5; feature exceptions in Phase 3 §6.5

## DD-016 — Phase 3 scope: no ThemeExtension; AppDeniedState in Phase 5
- Date: 2026-12-11
- Phase: 3 — design system (decisions 2 and 6)
- Decision: `AppTheme`/`AppPalette` remain the single source of truth; no `ThemeExtension`. `AppDeniedState` and its
  strings are deferred entirely to Phase 5.
- Why: a second token source would duplicate values every screen already reads; the denied state belongs with role
  experiences.
- Alternatives considered: a `ThemeExtension` for semantic tokens; a denied-state widget in Phase 3.
- Approved by: user
- Affects: Phase 3 scope, Phase 5 scope

## DD-017 — Interactive boundaries separate from decorative borders
- Date: 2026-12-11
- Phase: 3 — design system (decision 3; revision 3 corrections)
- Decision: `fieldBorder` is Light `#747B8B`, Command deck `#5B7096`. Interactive boundaries (fields, dropdowns,
  checkbox, switch via `fieldBorder`; outlined buttons via `hairline`, given the same value) must reach 3:1 against the
  control's interior and every parent surface, per state, look and layout, measured from rendered theme values. `border`
  is decorative only. No control boundary may sit on opaque deck `primarySoft`. The `SegmentedButton` outer outline is
  an open exception (Phase 3 §6.5 E9), not covered by this decision.
- Why: today's boundaries are 1.28–1.52:1; a general token check does not prove each control passes.
- Alternatives considered: one token for all borders (would make dividers heavy); a new boundary token for outlined
  buttons (would change a pinned test assertion).
- Approved by: user
- Affects: `app_theme.dart`; `theme_hover_states_test.dart`; Phase 3 §6.6

## DD-018 — Service accents keep their identity; status hues are reserved
- Date: 2026-12-11
- Phase: 3 — design system (decisions 4, 11, 12)
- Decision: `kAccents` keeps every hue; only failing light ends are darkened. `accentFor()` slots 3, 4, 5, 7 become
  sky, fuchsia, slate and purple; slots 0, 1, 2, 6 are unchanged. Rose (slot 4) is re-hued because it reads as danger.
  Service accents never use status hues; `error` and the danger tone stay reserved for status.
- Why: service colours say what something is, status colours say how it is; the two must not be confused.
- Alternatives considered: blanket replacement of all accents (rejected: loses service identities); keeping rose.
- Approved by: user
- Affects: `premium.dart`; Phase 3 screenshots (accent tiles)
- Amended 2026-12-12 by DD-024 (amber and green darkening withdrawn; gradients unchanged) and DD-023 (icon colour rule).

## DD-019 — One toast look
- Date: 2026-12-11
- Phase: 3 — design system (decision 5)
- Decision: `AppToast` and the theme snackbar both use a white (`cardBg`) card; `AppToast` adds a status-tone icon.
- Why: two toast looks today (white card and dark slab).
- Alternatives considered: dark inverse slab for both.
- Approved by: user
- Affects: `app_theme.dart`, `app_widgets.dart`

## DD-020 — Screenshots required before the Phase 3 merge
- Date: 2026-12-11
- Phase: 3 — design system (decision 7)
- Decision: Phase 3 cannot be merged until phone (~390 px) and desktop (~1440 px) screenshots in Light and Command
  deck are taken and reviewed. DD-005 governs how: demo/staging only, never production or resident data. Without a
  staging environment the work may be reviewed on its branch but stays unmerged. Amends DD-014 for Phase 3. **Met 2026-12-12 on a local throwaway demo environment (separate PostgreSQL, synthetic data, no production access); screenshots approved. Hindi/Marathi widths and large-text settings were not tested in the running app.**
- Why: token-wide colour changes need rendered evidence.
- Alternatives considered: tests and code evidence only until Phase 9 (DD-014).
- Approved by: user
- Affects: Phase 3 merge gate

## DD-021 — Phase 3 test assertion changes
- Date: 2026-12-11
- Phase: 3 — design system (decisions 8 and 10)
- Decision: exactly three existing assertions may change: `design_tokens_test.dart` white-on-success/warning
  contrast now requires ≥ 4.5; `theme_hover_states_test.dart:36` desktop outlined hover foreground is `primaryText`;
  `theme_hover_states_test.dart:43` segmented hovered foreground is `primaryText` (the selected foreground gets a new
  assertion, which is an addition, not a change). No other assertion is removed or weakened.
- Why: these assertions pinned the values being corrected.
- Alternatives considered: leaving segments on `primary` as an exception.
- Approved by: user
- Affects: `design_tokens_test.dart`, `theme_hover_states_test.dart`

## DD-022 — E9 and E10: SegmentedButton outline, selected cue and focus ring (APPROVED 2026-12-12; implemented)
- Date: 2026-12-12 (direction chosen and the documented decision approved by the user the same day)
- Phase: 3 — design system (E9 follow-up from the implementation-readiness review)
- Decision: `SegmentedButton` outline uses `hairline` (3:1 against every fill and parent surface, both
  looks, hover/pressed/focused included). The selected fill becomes `alphaBlend(primary 6%, inputFill)` instead of
  `primarySoft`; overlays 4% hover / 5% pressed and focused. **Option B′:** selected label weight 600, unselected 500 (a 700
  selected label would map to the same SemiBold face in Hindi and Marathi, which have only 400 and 600). **E10:** while any
  segment has keyboard focus, the whole outline and dividers become `primary`, 2 px (≥ 3.80:1 everywhere); the user chose to
  retain this whole-control focus outline. One shared helper serves the phone and desktop themes (a theme `textStyle` replaces
  the default, so each needs its own label size). No new token; decision 3's values unchanged; no `isDeck` colour branch.
  Details, figures and tests G1–G7: Phase 3 doc §6.7.
- Why: `hairline` alone fails in the deck (selected `primarySoft` 2.98:1; pressed 2.79:1); `border` gives Light 1.28:1 on 27
  controls; today's focus cue is about 1.1:1.
- Alternatives considered: B as first written (ineffective in Devanagari); new `segmentSelected` token (needs separate
  approval); leaving E9 open to Phase 4; weakening 3:1 (rejected).
- Known consequences: deck selected/unselected fill difference falls from 1.23:1 to 1.08:1 (cue carried by label colour and
  weight); a selected wide label may widen the control by a pixel or two (screenshot check); the ring marks the control, not
  the single focused segment.
- Tests: G1–G7 are in `theme_hover_states_test.dart` and run by default (the switch was removed on implementation). Before
  the implementation 15 failed against the old source (expected); they now pass in both looks, phone and
  desktop themes. The switch was removed when the implementation was built (2026-12-12).
- Approved by: user, 2026-12-12 ("approved as documented: Option A + B′, including the 2px whole-control keyboard focus
  outline and G1–G7 test coverage"). Phase 3 implementation was approved afterwards (2026-12-12), implemented, validated and merged by PR #386 (merge commit `4dfeb4ab`).
- Affects: `app_theme.dart` segmented theme (phone and desktop); `theme_hover_states_test.dart`

## DD-023 — C1: accent icon colour by whole-footprint contrast (APPROVED 2026-12-12; implemented)
- Date: 2026-12-12 (revised the same day; the centre-only rule is replaced at the user's direction; approved the same day)
- Phase: 3 — design system
- Decision: every gradient value in `kAccents` is unchanged (teal `#3DD6C0 → #0B8577` included) and every
  accent identity is preserved. The icon on an accent tile is **white only when the complete icon footprint reaches 3:1
  against the gradient; otherwise `AppTheme.brandNavy` (`#0A123B`)**. Footprint = the icon box (half the tile, centred),
  gradient positions 0.25 to 0.75. Result: dark icon on six tiles (white worst case: teal 2.22, amber 2.17 / 2.62, rose 2.68,
  green 2.20 / 2.92, coral 2.84, sky 2.89; ink worst case 5.12, 5.35 / 5.00, 4.21, 5.26 / 4.76, 4.12, 3.94); white on the
  other six (blue 3.42, violet 3.39, indigo 3.88, fuchsia 3.55, slate 3.52, purple 3.72). Supersedes the "white icon at the tile centre"
  check. The four re-hued `accentFor` slots are untouched; amber and green keep their original gradients (DD-024). The rule
  lives privately in `AccentBadge`; no new token or public API.
- Why: the centre-only check left white icons below 3:1 at the light corner of several tiles even after Phase 3; the two
  earlier options (leave the teal failure; change the protected teal slot) were declined.
- Alternatives considered: (a) leave the teal failure; (b) darken teal; the centre-only rule (rejected by the user).
- Related: DD-024 withdraws the amber and green darkening, whose only remaining effect would have been the tile colour.
- Consequence: dark icons on teal, amber, rose, green, coral and sky tiles (More sheet and wherever `accentFor` or
  `kAccents` returns them); to be checked in the screenshots.
- Tests: `design_tokens_test.dart` group "C1 accent tile icon…": maths for 12 tile variants always on; rendered-pixel check
  of the real `AccentBadge` (both looks, 38 and 44 px). They run by default since implementation (they failed on the
  pre-implementation source and pass now).
- Approved by: user, 2026-12-12 ("approved as documented, using the whole-icon-area contrast rule"). Phase 3 implementation was approved afterwards (2026-12-12), implemented, validated and merged by PR #386 (merge commit `4dfeb4ab`).
- Affects: `premium.dart` (`AccentBadge`); `design_tokens_test.dart`

## DD-024 — Amber and green gradient darkening withdrawn from decision 4 (APPROVED 2026-12-12)
- Date: 2026-12-12
- Phase: 3 — design system (amends decision 4 / DD-018)
- Decision: the light-end darkening of `kAccents` amber (`#FFB454 → #F09A2E`) and green (`#5BD98B → #33B86A`) is withdrawn.
  Both keep their original gradient values (as do all eight `kAccents`). Their white-icon contrast failure is handled by
  DD-023 (dark `AppTheme.brandNavy` icon). Every other approved colour change stands, including the four `accentFor` re-hues
  (sky, fuchsia, slate, purple), the semantic colours, `primaryText`, `fieldBorder` and `hairline`.
- Why: under DD-023's whole-icon rule amber and green take the dark icon with or without the darkening, so the darkening
  no longer fixed anything and only changed the tile colour.
- Alternatives considered: keeping the darkening for tile colour only (rejected by the user).
- Approved by: user, 2026-12-12 ("Withdraw the amber and green gradient darkening from decision 4").
- Affects: Phase 3 §7, §8.1, §12 item 8; `premium.dart` (no `kAccents` value changes); `design_tokens_test.dart` pins all
  eight gradients. DD-018's sentence "only failing light ends are darkened" no longer applies to amber and green.

## DD-021 note (2026-12-12)
The two test titles that accompany assertion change 1 were corrected (they cited the old 2.2:1 values); no assertion
was changed, so DD-021's count of three assertion changes is unaffected. A regression test pinning accent slots 0, 1, 2
and 6 was added (an addition, not an assertion change).

## DD-025 — Phase 3 code-hygiene exceptions (APPROVED 2026-12-12)

- Context: §9.3 criterion 7 of the Phase 3 proposal could not be met everywhere inside the approved scope.
- Decision: accepted as scoped exceptions, explanations preserved in the phase document §13: `auth_page.dart` display sizes
  (not an approved file); `Radius.circular(20)` (picker sheet) and `circular(2)` (handle, heading bar), no token; `AppFilterPill`
  `shrinkWrap` and `VisualDensity.compact` (the 48 px default clipped the 34 px strips); `shrinkWrap: true` on content-sized
  lists (`app_widgets.dart`, `typeahead_field.dart`); `isDeck` for `heroGradient` and the transparent scaffold; the bottom bar's
  own font sizes (`phone_bottom_bar.dart`, shadow-only scope).
- Condition: `AppFilterPill` must have an actual hit target of at least 48 x 48 px. Result: a shared hit-area extension widens the
  **pointer hit area** to 48 x 48 px where the parent allows, keeping the 30 px look; tests cover pointer hit-testing only.
  Accessibility semantics bounds were probed and remain the visual 30 px (not verified as 48 x 48). The requirement is not met
  universally: the two fixed 34 px strips in `staff_list_screen.dart` (department strip line 179, status strip line 202, a feature file)
  cap the hit height at 34 px. Both are **unresolved accessibility follow-ups for Phase 7**.
- Approved by: user, 2026-12-12. Status: approved, implemented, validated and merged by PR #386 (merge commit `4dfeb4ab`).

## DD-026 — One translated sign-out flow for every entry point (design direction APPROVED 2026-12-12; implementation APPROVED 2026-12-13, completed, awaiting review)
- Date: 2026-12-12
- Phase: 4 — responsive navigation (decisions 1, 2, 4; finding A1, A1b)
- Decision: every sign-out entry point (desktop account menu, phone More sheet, role dashboards, Staff Home, Platform Console) uses the shared
  `confirmSignOut()`; the duplicate dialogs are removed. The shared dialog is localized with `context.tr` (title, body, Cancel, Sign out) and
  keeps its existing `FilledButton` styling: no new visual style. Staff Home keeps its phone sign-out icon, routed through the helper, and its tooltip is translated with the existing `Sign out` key (approved under decision 2); the
  Platform Console keeps its account-menu entry (a platform admin has no bottom bar). Forced and per-device sign-outs and all session logic are unchanged.
- Why: the shared helper and three duplicate confirmation dialogs (`_confirmLogout` in the role dashboards, `_logout` in Staff Home, `_signOut` in the Platform Console) are all English-only; the helper translates none of its strings.
- Alternatives considered: leaving Staff Home and the console as they were (would leave three English-only dialogs).
- Design direction approved: 2026-12-12, by the user (decisions 1, 2 and 4). Implementation approved: 2026-12-13.
- Implementation status: completed on `ui-ux/phase-4-responsive-navigation`, awaiting review. Committed locally; not pushed, merged or deployed.
- Affects: `sign_out.dart`, `role_dashboards.dart`, `staff_home_screen.dart`, `platform_console_screen.dart`, `translations.dart`

## DD-027 — Phone dashboard header without wordmark or sign-out icon (design direction APPROVED 2026-12-12; implementation APPROVED 2026-12-13, completed, awaiting review)
- Date: 2026-12-12
- Phase: 4 — responsive navigation (decision 3; finding A2)
- Decision: the phone dashboard header drops the DuxOS wordmark and the sign-out icon, giving the page title the room and removing a second exit.
  The wordmark stays in the phone More sheet, the desktop sidebar and the collapsed rail. **This supersedes the phone-dashboard placement in Phase 2
  §3.4** (the "phone dashboard app bar" entry of the ≤ 40 px wordmark row, and the 16 px mention in Phase 2 §5.1 item 8 and §9); DD-013's principle (text wordmark at small sizes, no monogram) stands. Desktop is unchanged.
- Why: the More sheet already carries the wordmark and Sign out; every phone dashboard has the bar (Home tab is `userRoleHome`).
- Alternatives considered: keeping the icon on every dashboard (duplicate exit, crowded title).
- Design direction approved: 2026-12-12, by the user (decision 3). Implementation approved: 2026-12-13.
- Implementation status: completed on `ui-ux/phase-4-responsive-navigation`, awaiting review. Committed locally; not pushed, merged or deployed.
- Affects: `role_dashboards.dart` (`_DashboardShell`)

## DD-028 — Responsive thresholds: one profile test; no new breakpoint (design direction APPROVED 2026-12-12; implementation APPROVED 2026-12-13, completed, awaiting review)
- Date: 2026-12-12
- Phase: 4 — responsive navigation (decision 5; finding D1)
- Decision: the six direct `MediaQuery…width >= kDesktopBreakpoint` comparisons in shared code (`app_form.dart` ×4, `app_data_table.dart`, `auth_page.dart`)
  become `isDesktopLayout(context)`, with identical behaviour. `kDesktopBreakpoint` (1024) and `kContentMaxWidth` (1600) are unchanged; no breakpoint is added; no
  threshold value changes; no responsive redesign. The remaining thresholds are content-fit decisions and stay with their phases. The complete inventory (34 conditions: 15
  window-width, 19 parent-constraint) is in Phase 4 §3. The broader six-rule responsive policy (Phase 4 §3.4) is a recommendation only, is not approved by this entry,
  and does not authorize editing `responsive-guidelines.md`.
- Why: one condition was written eight times; the other thresholds each fit their own content.
- Alternatives considered: unifying local thresholds (rejected: they are content-fit, not breakpoints).
- Design direction approved: 2026-12-12, by the user (decision 5). Implementation approved: 2026-12-13.
- Implementation status: completed on `ui-ux/phase-4-responsive-navigation`, awaiting review. Committed locally; not pushed, merged or deployed.
- Affects: `app_form.dart`, `app_data_table.dart`, `auth_page.dart` (`responsive-guidelines.md` is not part of this decision)

## DD-029 — Navigation typography and contrast (design direction APPROVED 2026-12-12; implementation APPROVED 2026-12-13, completed, awaiting review)
- Date: 2026-12-12
- Phase: 4 — responsive navigation (decisions 6, 7, 8-E2; findings T1, I1)
- Decision: the bottom-bar label uses the existing `labelSmall` role (12 px), selected in `primaryText` (DD-015); the four literals Phase 3 deferred in
  `phone_bottom_bar.dart` move to existing roles; no new typography token. The navigation-owned E2 exceptions are addressed: the text of the sidebar active
  item, the "← Dashboard" strip and the avatar initial, and the bar's selected label use `primaryText` (icons keep `primary`). One existing assertion changes
  with its reason: `menu_architecture_test.dart:280` `selected()` compares to `primaryText` instead of `primary`. The deck is unchanged (`primaryText == primary`).
- Why: `primary` text on `primarySoft` is 4.22:1 and on the canvas 4.43:1, below 4.5:1; the bar label was a literal 11.5 px.
- Alternatives considered: deferring E2 to a later approval (declined).
- Design direction approved: 2026-12-12, by the user (decisions 6, 7 and 8). Implementation approved: 2026-12-13.
- Implementation status: completed on `ui-ux/phase-4-responsive-navigation`, awaiting review. Committed locally; not pushed, merged or deployed.
- Affects: `phone_bottom_bar.dart`, `app_shell.dart`, `menu_architecture_test.dart`, `phone_bar_layout_test.dart`

## DD-030 — More-sheet accents (E7, More-sheet portion only) (design direction APPROVED 2026-12-12; implementation APPROVED 2026-12-13, completed, awaiting review)
- Date: 2026-12-12
- Phase: 4 — responsive navigation (decision 8-E7; finding I2)
- Decision: in the More sheet, Appearance and Help use `accentFor(...)` (service accents that never use status hues); Sign out uses a semantic error treatment with
  existing colours only (`errorSoft` tile, `error` icon). No new colour, token or shared component. Feature-owned E7 uses stay in Phase 7.
- Why: the More sheet used amber, green and coral gradients directly (DD-018).
- Design direction approved: 2026-12-12, by the user (decision 8). Implementation approved: 2026-12-13.
- Implementation status: completed on `ui-ux/phase-4-responsive-navigation`, awaiting review. Committed locally; not pushed, merged or deployed.
- Affects: `phone_bottom_bar.dart` (More sheet)

## DD-031 — Menu Hub and sign-out translations as drafts (design direction APPROVED 2026-12-12; implementation APPROVED 2026-12-13, completed, awaiting review)
- Date: 2026-12-12
- Phase: 4 — responsive navigation (decisions 9, 10; findings L1, A1)
- Decision: Hindi and Marathi are added for `Screens`, `Nothing here`, `Nothing here for your role`, `Ask the society office if you need access to more screens`, `Sign out?`
  and `You will be returned to the login screen.`. The desktop sheet Close tooltip uses the existing key. Every new translation is a draft marked for native-speaker
  review (DD-008); none is claimed reviewed and no reviewer is assumed. Draft texts: Phase 4 §4.2.
- Design direction approved: 2026-12-12, by the user (decisions 9 and 10). Implementation approved: 2026-12-13.
- Implementation status: completed on `ui-ux/phase-4-responsive-navigation`, awaiting review. Committed locally; not pushed, merged or deployed.
- Affects: `translations.dart`, `app_sheet.dart`

## DD-032 — Phone bar says "Vendor Bill" (APPROVED 2026-12-13; implemented, awaiting review)
- Date: 2026-12-13
- Phase: 4 — responsive navigation (decision 11; found in the final review)
- Decision: the phone bottom bar labels the `vendor_bills` tab `Vendor Bill`, through the existing short-label map (`_tabLabels` in `app_menu.dart`).
  The feature keeps its name, `Vendor Bills`, in the Menu Hub, the More sheet, screen titles, desktop navigation and everywhere else. Menu item, form code,
  route, access and behaviour are unchanged. Hindi and Marathi for `Vendor Bill` (विक्रेता बिल) are drafts needing native-speaker review (DD-008).
  This is an exception to Phase 4's "`app_menu.dart` unchanged" rule (AC-13), for this label only.
- Why: at 390 px a tab is 78 px wide, and `Vendor Bills` at 12 px and the 1.15 cap (80.6 px) wrapped to two lines.
- Alternatives considered: a 1.1 text cap (shrinks large text for everyone); accepting two lines (changes AC-9); returning to 11.5 px (undoes DD-029);
  removing letter spacing (not enough).
- Approved by: user, 2026-12-13.
- Implementation status: completed on `ui-ux/phase-4-responsive-navigation`, awaiting review. Committed locally; not pushed, merged or deployed.
- Affects: `app_menu.dart`, `translations.dart`, `phone_bar_layout_test.dart`, `phone_bottom_bar_test.dart`, `localization_test.dart`

## DD-033 — Maintenance & Financial Report (Excel) action on the Registers page (APPROVED 2026-12-15; implemented, awaiting CI)
- Date: 2026-12-15
- Phase: outside the numbered UI phases — a feature action added to an existing screen, on a feature branch (PR #411).
- Decision: the Registers page gets one more tile, `Maintenance & Financial Report (Excel)`. It opens the standard sheet (`showAppSheet` + `AppSheetFrame`) with a
  date-range button (default: this financial year to today) and Download / Share Excel buttons, the same pattern as the vehicle report. No new shared component, route,
  menu item or permission: the page keeps its existing access, and the server limits the report to managers and above (a 403 shows as the usual error toast).
- Why: the committee circulates this report every month; it was built by hand in Excel.
- Alternatives considered: a new route and menu entry (changes navigation and access, not approved); a button on the financial statements page (that page is always a whole financial year).
- Approved by: user, 2026-12-15 ("Yes, add the Download Excel button in this PR").
- Hindi and Marathi texts are drafts needing native-speaker review (DD-008).
- Affects: `registers_hub_screen.dart`, `maintenance_report_sheet.dart`, `registers_api.dart`, `translations.dart`, `more_registers_test.dart`

## DD-034 — Committee officers get the society's reports in the Android (field) app (APPROVED 2026-12-16; implemented, awaiting CI)
- Date: 2026-12-16
- Phase: outside the numbered UI phases — an access change to the field edition, on a feature branch.
- Decision: people whose role is Committee Chairman, Secretary or Treasurer may sign in to the field APK and, besides their usual field screens, open the report screens:
  Financial Statements, Day Book, Cash & Bank Book, Members' Ledger, Registers (with the Maintenance & Financial Report), spend by maintenance element, Depreciation,
  Defaulters and Advance Report (`AppEdition.officerReportPaths`). Voucher entry, approvals, the chart of accounts and every other web screen stay on the web app and bounce as before.
  Committee Member, Society Admin and Manager stay web-only; an Admin or Manager role held on top of an officer role keeps the person on the web app.
  An officer lands on the plain Home (the list of their screens), or on their flat's dashboard if they live in a flat, instead of the committee dashboard whose shortcuts are web screens.
- Why: officers asked for reports on the phone; the server already grants these roles the Accounts forms, so only the field build's own limits stood in the way.
- Alternatives considered: the full-edition APK for them (a second APK to hand out, every web screen); opening the whole `accounts` form code (also exposes entry screens); all four committee roles (not asked for).
- Approved by: user, 2026-12-16 ("correct", to the written proposal).
- Access is unchanged on the server: every request is still checked there. The app only decides what to show.
- Affects: `edition.dart`, `route_access.dart`, `app_menu.dart`, `app_router.dart` (`userRoleHome`, redirect), `field_edition_test.dart`

## DD-035 — Dashboard billing-cycle selector (APPROVED 2026-12-17; implemented, awaiting CI)

- **What:** the Admin and Committee overview (`AdminOverview`) gets a "Billing cycle" picker at the top. The collection card, its trend and the flat map follow the picked cycle. It opens on the current cycle (the one on today's date; else the newest started; else the newest) every visit.
- **Map rule:** each flat is coloured by that cycle's **own** bill (paid / part paid / unpaid / not issued / no bill). Older arrears no longer colour the current month; they stay in "Needs attention" and Defaulters.
- **Not cycle-based (as of today):** money (financial year), occupancy, staff, visitors, needs attention. The picker's sheet says so.
- **API:** `GET /dashboard/society/{id}?cycle_id=` (optional; another society's or unknown cycle is a 404). The reply adds `cycles` (newest first, up to 36) and `selected_cycle_id`.
- Applies to committee officers in the Android app too (shared overview). Manager and Resident dashboards unchanged. Hindi/Marathi strings are drafts for native review.

## DD-036 — Duplicate Check: find, highlight and reverse duplicate entries (APPROVED 2026-12-19; implemented, awaiting CI)

- **What:** a "Duplicate Check" screen (Accounts → Review & setup, Society Admin only) lists groups of entries that look repeated: payments received, vouchers, vendor bills and vendor payments. Each group says why (confirmed: same reference / bill number / source posted twice; possible: only amount and date match).
- **Reverse, never delete:** the Society Admin ticks the extra entries and reverses them with a reason. The original stays on record as reversed (a payment becomes rejected and its bills are freed; a voucher is cancelled, or mirrored in the open year if its year is closed; a vendor bill or payment is cancelled/reversed). A voucher posted from a bill or payment is reversed through that bill or payment. A payment matched to a bank statement row is refused until unmatched.
- **Select yourself:** an administrator can mark any Day Book voucher as a duplicate (row button on the desktop table, long-press on the phone list) and can say "Not a duplicate" so it stops being flagged. Both are recorded with a reason and the person.
- **Highlighted by default:** flagged rows carry a "Duplicate / Possible duplicate / Marked duplicate" tag (words, not colour alone) and a light tint in the Day Book and the Receipts Register. The Receipts Register gets a "Duplicate?" column (only when something is flagged) which also appears in its PDF and CSV exports. Everyone who can open those registers sees the highlight; only a Society Admin can act on it.
- **Rights:** Society Admin and Platform Admin only (server-enforced). Existing cancel/reverse buttons elsewhere keep their current rights. Not in the Android field app.
- **API:** `GET /duplicates/{society}` (admin), `GET /duplicates/{society}/flags` (manager and above), `POST /duplicates/{society}/mark | dismiss | unmark | reverse` (admin). New table `duplicate_marks` (migration `a1d7c3e9b5f2`). Voucher groups reuse the Accounts Agent's own duplicate rules.
- **Not covered yet:** highlight in the other registers and the vendor bill / payment lists (they appear in Duplicate Check); marking payments or vendor entries by hand (only vouchers can be marked from a list); a "Duplicate?" column in the Excel report.

## DD-036 — Bank Reconciliation: Bank Receipts / Bank Payments / BRS Summary (APPROVED 2026-12-19; implemented, awaiting CI)

- **What:** the four tabs (Statement, Match, Bank rows, Cleared) become three — Bank Receipts, Bank Payments, BRS Summary —
  under one row of actions (Upload bank statement, Auto reconcile, Start over). Receipts and payments tabs each pair the
  books (blue, left) with the bank statement (purple, right; stacked on a phone), with Pending / Cleared / All chips and a
  search per side. The tally reports (BRS statement, uncleared items, bank entries not in books, monthly tally) sit on BRS
  Summary with PDF and Excel.
- **Why:** the user found the screen too complicated: duplicated buttons and receipts mixed with payments.
- **Alternatives considered:** keeping the Match tab with a receipts/payments toggle (one more control); a separate reports
  screen (one more menu entry).
- **Approved by:** user, 2026-12-19 ("Build screen and reports", to the written proposal).
- Access unchanged: same route, form code and server checks. Existing components only (`AppPage`, `AppSheetFrame`,
  `RegisterTotals`, `StatusPill`); no new breakpoint (the 720 px side-by-side split was already there).
- Hindi and Marathi drafts for the main labels; the rest of the screen's text was already English-only and stays so for now.
- Affects: `bank_reconciliation_statement_screen.dart`, `bank_reconciliation_api.dart`, `translations.dart`,
  `bank_reconciliation_statement_test.dart`; backend `bank_reconciliation_reports.py`, `accounts.py` (report route).

## DD-037 — Full-screen sheets on desktop, Bank Reconciliation only (APPROVED 2026-12-20, revised the same day)

- **What:** `showAppSheet(fullScreen: true)` opens the sheet over the whole window on desktop widths, its body centred at
  up to 1,100 px (`desktopFormMaxWidth`), Close top-right, Esc closes. Only the Bank Reconciliation screen uses it (report
  view, opening uncleared items, match a bank row). Every other form keeps the 520 px side panel; phones keep the bottom sheet.
- **Why:** the user asked for full-screen forms ("Always full screen", #424), then narrowed it: "only Bank Reconcile form
  should be in full mode". Those sheets hold wide tables that the side panel cramped.
- **Alternatives considered:** every form full screen (shipped in #424, reversed); wider panel with a full-screen button.
- **Approved by:** user, 2026-12-20.
- Affects: `app_sheet.dart`, `bank_reconciliation_statement_screen.dart`, `shared_widgets_translate_test.dart`.

## DD-038 — Admin dashboard: charts only, no flat map (APPROVED 2026-12-23)

- **What:** the per-flat map on the Admin and Committee overview (a tile for every flat, wing by wing) is removed. The
  "Maintenance collection" card keeps the collection ring and trend, and the map's place now holds a status donut with
  a legend of counts and one stacked bar per wing (paid / part paid / owing / not issued / no bill). No flat number is
  shown or tappable on the dashboard; flat-level bills stay in Maintenance Billing.
- **Why:** the user asked that the dashboard report show only charts or diagrams, not flats.
- **Alternatives considered:** keeping the map behind a "Show flats" toggle (the user chose to remove it).
- **Approved by:** user, 2026-12-23 ("remove the map", to the written proposal).
- Access, routes and the API are unchanged (the server still sends the per-flat list; the app no longer draws it).
  Existing tokens and status colours only; no new breakpoint. Affects: `society_map.dart` (`CollectionBreakdown`
  replaces `SocietyMap`), `admin_overview.dart`, `translations.dart`, `society_map_test.dart`.

## DD-039 — Admin dashboard: no wing-wise bars either; faster overview (APPROVED 2026-12-24)

- **What:** the per-wing bars added by DD-038 are removed too. The collection card keeps the ring, the trend bars and the
  status donut with its legend of counts. No flat or wing is shown on the dashboard.
- **Why:** the user asked ("Do not show the wing wise dashboard also. Remove it") and found the dashboard slow to load.
- **Speed (server):** the overview no longer builds every bill of the last six cycles as objects to add up four totals
  (one grouped query now), no longer builds a per-flat list for the map (counts only; the per-flat and per-wing lists
  are no longer sent), counts occupancy in the database, and the defaulters figure no longer reads every receipt,
  reminder and resident of the society. Same figures. On a test society of 330 flats and 8 cycles the collection block
  went from about 0.6 to 0.01 s and the whole call from about 0.26 to 0.10 s on a local database; against a remote
  database the saving is larger, as the rows read fall from thousands to a few.
- **Approved by:** user, 2026-12-24.
- Affects: `society_map.dart`, `dashboard_service.py`, `defaulters.py` (`light`), `test_flat_map.py`, `society_map_test.dart`.

## DD-040 — Admin and committee overview on a computer (APPROVED 2026-12-24; implemented)

- Decision: on desktop the greeting banner becomes a "society · date" line under the title; the money cards come first;
  Collection and Needs attention share a row (3:2); the trend and status charts sit beside the ring. On every width a
  cycle with no issued bill shows "Bills not generated/issued yet" instead of zero charts, and cycle names ending in
  "Maintenance" get the short "Sep 26" chart label. Phone order and greeting are unchanged.
- Why: on a live computer screen December showed 0% and ₹0, chart labels were cut off, most of the collection card
  was empty and the money figures were below the fold.
- Approved by: the user ("Approve all six changes"). A scoped slice of Phase 5; the rest of Phase 5 has not started.
- Affects: `admin_overview.dart`, `role_dashboards.dart`, `translations.dart` (Hindi/Marathi drafts).

## DD-041 — Admin and committee overview redesigned for a computer (APPROVED 2026-12-24; implemented)

- Decision (desktop only; phone unchanged): full content width (`kContentMaxWidth`); cycle picker and Open billing in the
  header; a compact four-figure strip; the collection as one figures row, a progress bar and a chart with a rupee axis
  (no rings), beside a Needs-attention list with count badges that now carries the Accounts Agent's work; Society today
  beside compact Quick Actions. New private widgets in `admin_overview.dart`, because `KpiCard` is a tall tile and no
  shared widget draws an axis chart or a count row.
- Why: the user found the DD-040 layout unprofessional; approved from a mockup after a look at public dashboard guidance.
- Supersedes DD-040's desktop layout.
- Test change: `society_map_test.dart` expects the ring and donut on a phone only.

## DD-042 — Billing cycle: bill chosen flats, delete unissued bills (APPROVED 2026-12-25; implemented)

- **What:** checkboxes on the bill preview; "Bill other flats" and "Delete bills" on the cycle screen.
- **Why:** bills could only be generated for every flat at once, and unissued bills could not be removed without
  deleting the cycle.
- **Note:** on a computer the two buttons sit under the summary cards because the header is full.
- **Approver:** project owner.

## DD-043 — Billing: chosen bill date; cycle header "More" menu (APPROVED 2026-12-25; implemented)

- **What:** a "Bill date" row on the bill preview and in the regenerate confirmation. On a computer the cycle screen's
  header keeps Print all bills, the next step and Refresh; the other actions are in a "More" menu. Phones unchanged.
- **Why:** the date printed on a bill could not be chosen, and the header ran past its width.
- **Approver:** project owner ("Approve both").

## DD-044: Editing an advance payment
- **What:** "Edit payment" on the payment's own screen, society admin only, offered while nothing of the payment is set
  off against a bill; otherwise a line says why it is not offered. A reason is required.
- **Why:** some advances were entered or imported with wrong details. An adjusted one has already paid bills, so only
  the existing "Change date" applies to it.
- **Approved by:** the user's request of 2026-12-26.

## DD-045: Named PDF actions on a maintenance bill
- **What:** "View / Print", "Download" and "WhatsApp / Share" as labelled buttons under the bill summary, replacing the
  two header icons. Receipts on the bill gained "View / Print".
- **Why:** icon-only actions were being missed. Sharing uses the device's share sheet, so the person picks WhatsApp;
  where a browser cannot share files the PDF is downloaded instead. Printing is from the PDF viewer (no new package).
- **Approved by:** the user's request of 2026-12-26.

## DD-046 — Billing: "Download Excel" for a cycle's bills (APPROVED 2026-12-26; implemented)

- **What:** on a computer, "Download Excel" in the cycle screen's "More" menu; on a phone, a button under the summary
  cards. Shown once the cycle has bills.
- **Why:** the owner asked for the bills as a sheet (cycle, flat, resident, total, paid, outstanding).
- **Approver:** project owner ("Approve the button").

## Advance adjustment shown bill by bill (2026-12-26)

- **What:** the bill (print and screen) lists, per receipt, the bills the advance was adjusted in, their total and the
  balance; the payment screen shows received, number of bills, amount and balance; the payments list shows the count,
  amount and balance under each advance.
- **Why:** the owner asked to see how many bills an advance was adjusted in and how much.
- **Details:** a bill shows history up to itself only; the print totals all but the latest 12 bills on one line.
- **Approver:** project owner ("Build all three").

## DD-047 — Parking allocations: show all, confirm release, edit (APPROVED 2026-12-26; implemented)

- **What:** the Allocations tab lists every active allocation; Release asks first; Edit changes the flat, vehicle, slot
  or monthly charge. Edit and Release are stacked on each card.
- **Why:** the list stopped at 50 records, release happened on one tap, and a mistake needed release and re-allotting.
- **Approver:** project owner ("Build all three").

## DD-048 — Fines & Charges cards: view, edit, open bill (APPROVED 2026-12-27; implemented)

- **What:** tap or View shows the details; Edit on a waiting charge; Open bill on a billed one; a chip shows cancelled ones.
- **Why:** the cards could not be opened and a mistake needed cancel and re-add.
- **Details:** flat and kind can't be edited; charges raised by other modules are view only.
- **Approver:** project owner ("Build card changes").

## DD-049 — NOC check (APPROVED 2026-12-27; implemented)

- **What:** an icon on Maintenance Billing opens a read-only list of let-out flats with the reason for each, problems first.
- **Why:** the owner could not tell why some rented flats had no non-occupancy charge.
- **Approver:** project owner ("yes, build NOC check screen").

## DD-050 — Flat on parking slots (APPROVED 2026-12-28; implemented)

- **What:** an allotted slot box shows the wing and flat number in place of "Occupied"; the colour is unchanged.
- **Why:** the owner could not tell from the Slots tab which flat holds a slot.
- **Approver:** project owner ("Build flat on slots").

## DD-051 — Printed bill on one page (APPROVED 2026-12-28; implemented)

- **What:** the advance adjustment prints on the bill's own page, with Bill Cycle and Bill Amount columns; a bill too tall for A4 is scaled down.
- **Why:** the adjustment was going to a second page.
- **Approver:** project owner ("adjust that on single page ... make changes and commit it").

## DD-052 — DuxOS line on printed bills (APPROVED 2026-12-28; implemented)

- **What:** one small grey centred line at the foot of every bill layout: "Powered by DuxOS Society · society.duxos.in".
- **Why:** product branding, kept small so the society's letterhead leads.
- **Alternatives:** the line without the website. Receipts are not changed.
- **Approver:** project owner ("Line with website").

## DD-053 — One password for residents, and copy (APPROVED 2026-12-28; implemented)

- **What:** the existing starting-password dialog gains "Also reset residents who have already signed in"; temporary password dialogs get a Copy button that says "Copied" inside the dialog.
- **Why:** the society is in implementation and wants one password to hand out; tapping the password did not copy it.
- **Alternatives:** a different temporary password per resident (proposed, not chosen).
- **Approver:** project owner ("Build bulk reset, we will set common password").

## DD-054 — Total due with arrears on the cycle screen (APPROVED 2026-12-28; implemented)

- **What:** "Total due" column (a line on the phone tile) and "With arrears" under the Outstanding card.
- **Why:** the card counted only this cycle's bills, so a flat's older unpaid balance was not visible there.
- **Alternatives:** changing the Outstanding figure itself (would double count across cycles).
- **Approver:** project owner ("Yes, add total outstanding").

## DD-055 — Bill email screens (APPROVED 2026-12-28; implemented locally)

- **What:** a "Bill email" tab in Society Settings, an "Email" card on the office's bill screen, bill email switches on the resident page and on My Home.
- **Why:** the API had no screens.
- **Alternatives:** the office switches on the resident form (they save on their own calls, so they are on the resident page). "Email all bills" waits for bulk sending.
- **Approver:** project owner ("Approve and build").

## DD-056 — Wing-wise billing (APPROVED 2026-12-29; implemented locally)

- **What:** an "All wings" dropdown on the cycle's bill list and on the bill preview; generate and issue act on the chosen wing.
- **Why:** societies bill and issue wing by wing.
- **Alternatives:** issuing bills one request at a time from the app (rejected: stops if the screen is closed). Emailing a wing waits for bulk sending (Step 5).
- **Approver:** project owner ("Yes" to stage 1).

## DD-057 — Bank Reconciliation: ignored lines and "As on" (APPROVED 2026-12-31; implemented)

- **What:** ignored bank lines are listed (marked Ignored) while the balances differ, with a hint to bring them back; "As on" starts on the last statement's date until the user picks another.
- **Why:** an ignored line left the month untallied with nothing listed, and the check looked lost on reopening.
- **Alternatives considered:** removing "ignore" altogether (needed for wrong or repeated lines).
- **Approved by:** user, 2026-12-31 ("Fix both problems"). No access, route or schema change.

## DD-058 — Approvals in the phone app (2027-01-01, approved by the product owner)

- **What:** the phone build now lets the admin, manager and every committee member sign in. They get one **Approvals**
  page (resident changes, certificates, amenity bookings, domestic help, staff attendance, staff leave), each row
  opening the screen that decides it. A committee member who also holds the **Resident** role keeps the resident's
  home and screens, with an Approvals tab. Staff leave got its first approval screen.
- **Why:** approvers asked to decide daily requests from their phones; data entry stays on the web.
- **Not included:** money approvals (vouchers, work sanction, transfers, levy, developer advance, resident payment
  screenshots) and alerts to approvers.
- **Server:** unchanged; it still decides who may approve what.

## DD-059 — Shifting charges screens (2027-01-01, approved by the product owner)

- **What:** one request page carries every action (approve, reconcile billed charges, collect, receipt, cancel); the
  office list, register and settings sit under Finance & Maintenance, owners get Payments > Shifting, and approvers get
  an Approvals row. Unpaid charges only warn. New form codes `shifting` and `my_shifting`.
- **Why:** the buttons shown are the ones the server allows, so each role uses the same page.
- **Not included:** the field APK; choosing the cash or bank ledger while collecting.


## DD-060 — Rented parking register (2027-01-01, asked by the product owner)

- **What:** a **Rented** tab in Parking Management: owner's wing and flat, renter's wing and flat, rent per month,
  from and to dates, optional parking number and notes; register with PDF and Excel. Admin and committee only.
- **Record only:** no bill, no accounting entry, no change to slot allocation or the gate check.

## DD-061 — Receipts follow the society's own format (2027-01-02, asked by the product owner)

- **What:** maintenance and shifting receipts print on one A5 portrait sheet like the society's sample: "Resident
  Copy", a dark title band, underlined fields, the amount box, payment-mode tick boxes, the online-copy statement, a
  note and two signature lines. The title and wording change with the kind of receipt.
- **Kept:** receipt numbers and amounts, the CANCELLED and pending marks, "Subject to Realisation of Cheque", the
  revenue stamp space above Rs. 5,000 and the DuxOS line. Amounts read "Rs." (the PDF fonts have no rupee sign).
- **Not included:** a printable Society Copy; a typed advance period (the payment record has none).

## DD-062 — Credit notes on a flat (2027-01-02, approved by the product owner)

- **What:** a "Credit notes" page (a button at the top of Fines & Charges, and from Approvals). A manager or admin raises one on the
  computer against a charge already billed to the flat; a different admin or committee member approves it, also on the
  phone. The bill prints "Less: Credit Note CN-0001 (head)".
- **Order:** the flat's oldest unpaid bill first, then the next bill issued.
- **Not included:** several flats at once; paying a credit back in cash; crediting a bill of a closed financial year.
