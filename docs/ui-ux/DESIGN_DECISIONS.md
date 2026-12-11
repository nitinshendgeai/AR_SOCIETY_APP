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
