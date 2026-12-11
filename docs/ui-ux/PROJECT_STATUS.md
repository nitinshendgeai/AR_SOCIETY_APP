# DuxOS Society UI/UX — Project status

Skill: `.claude/skills/duxos-society-design/` (invoke with `/duxos-society-design`).
Workflow: `.claude/skills/duxos-society-design/references/approval-workflow.md`. Every phase waits for explicit
approval before implementation and before the next phase.
Decisions: `docs/ui-ux/DESIGN_DECISIONS.md`.

Last updated: 2026-12-11

## Current phase

**Phase 2 (Brand identity): Approved and merged into `main`.** Implemented on branch `ui-ux/phase-2-brand` as
commit `fa1873c25a408a1af8e6f8e65c5003f68cff28b5`, merged by pull request #382 (merge commit
`a9c2bafc1bb3ec7f1bf2abc64861a92075b75afc`). Results: `docs/ui-ux/phases/02-brand-identity.md` §9; checklist §5;
acceptance criteria §6. Phase 9 device verification and screenshots remain pending (see Open items).

**Phase 3 (Design system): Not started; requires separate user approval.**

## Phases

| # | Phase | Status | Approved | Document |
|---|---|---|---|---|
| — | Setup (pre-phase): skill and tracking docs created | Done | 2026-12-11 | `.claude/skills/duxos-society-design/`, this file |
| 1 | Audit | **Approved / Completed** | 2026-12-11 | `docs/ui-ux/audits/01-ui-ux-audit.md` |
| 2 | Brand identity | **Approved / Merged** (PR #382, `a9c2bafc`) | 2026-12-11 | `docs/ui-ux/phases/02-brand-identity.md` |
| 3 | Design system | Not started | — | `docs/ui-ux/phases/03-design-system.md` |
| 4 | Responsive navigation | Not started | — | `docs/ui-ux/phases/04-navigation.md` |
| 5 | Dashboards | Not started | — | `docs/ui-ux/phases/05-dashboards.md` |
| 6 | Visitor management | Not started | — | `docs/ui-ux/phases/06-visitors.md` |
| 7 | Remaining modules | Not started | — | `docs/ui-ux/phases/07-<module>.md` |
| 8 | Visual polish | Not started | — | `docs/ui-ux/phases/08-polish.md` |
| 9 | QA and demo readiness | Not started | — | `docs/ui-ux/phases/09-qa-demo.md` |

The read-only architecture inspection done before the skill existed was part of Setup, not a separate phase. Phase 1
is the only audit phase.

## Phase 1 outcome

- The approval covered the audit report and its mapping of findings to Phases 2–9 (see the audit's "Proposal"
  table). The report is kept as written.
- The user's answers to the audit's five open decisions are recorded as DD-005 to DD-009 in `DESIGN_DECISIONS.md`.
- No application files changed. Two files the local Flutter tools rewrote were restored with `git checkout`.

## Phase 2 decisions (2026-12-11)

Recorded as DD-010 to DD-014: "DuxOS Signal" direction; Light keeps default, hero and accents now, neutrals in
Phase 3; product name "DuxOS"; text wordmark at small sizes, no new mark; screenshots deferred to Phase 9.

## Standing requirements (apply to every later phase)

From the user, 2026-12-11:

- **Running-app visual check.** Phone (~390 px) and desktop (~1440 px) screenshots of the running app, in **both
  Light and Command deck**, are deferred to Phase 9 because no demo/staging backend is available (DD-014). When they
  are taken: only a local build connected to a designated demo/staging backend; never production, never real
  resident data, never modify production data (DD-005). Until then each phase verifies with tests and code evidence
  and says plainly that screenshots are pending.
- **Default look stays Light** (DD-006, confirmed by DD-011). Changing the default needs separate approval.
- **Translation order:** Staff portal → Residents → Gate, putting field APK workflows first (DD-007). Mark uncertain
  Hindi and Marathi strings for native-speaker review. No reviewer has been appointed (DD-008).
- **Access unchanged:** Admin, Committee and Manager stay web-only. Do not change role permissions, field APK
  eligibility or access controls (DD-009).
- **Preserve** all existing application behaviour, permissions and business logic.
- **Product name** in user-facing text is "DuxOS"; society/customer names are never changed (DD-012).
- **Logo:** full logo at large sizes, "DuxOS" text wordmark at small sizes; no new mark without approval (DD-013).
- **No new dependencies** without separate approval.

## Verified baseline (2026-12-11, `main` at `cc1750ba`, re-checked in Phase 1)

- One Flutter codebase `mobile/`, entry `mobile/lib/main.dart`; 469 Dart files, 182 screen files, 40 feature modules.
- Riverpod 2; GoRouter with 121 routes in one `ShellRoute` → `AppShell`.
- Breakpoint 1024 (`kDesktopBreakpoint`), content max 1600; desktop sidebar/top bar/breadcrumbs; phone bottom bar
  and menu hubs.
- Looks: Light (default) and Command deck. Languages: en, hi, mr (438 translated strings).
- Field APK: `APP_EDITION=field`, 7 roles, 15 form codes.
- ~150 screens on `AppPage`, 17 on `AppFormPage`, 3 truly raw `Scaffold` screens (49 more nest a `Scaffold` inside
  `AppPage`); 32 hardcoded `Color(0x` lines in 8 feature files; ~57 files switch layout on `isDesktopLayout`; local
  breakpoints 430–980 in 13 files.
- 159 test files, 1,076 tests passing; analyzer 597 infos, 0 warnings, 0 errors (local Flutter 3.47.1; CI uses
  3.47.5). No golden tests. CI runs analyze, test and build web.

## Known documentation drift

- `docs/FLUTTER_ARCHITECTURE.md` lists `google_fonts` and a placeholder dashboard (outdated).
- `docs/mobile/MOBILE_DESIGN_SYSTEM.md` says "light theme now", but the Command deck exists.
- No doc covers the desktop shell or desktop theme as a design system.

## Open items / waiting on

- Phase 9 screenshots need a demo/staging backend URL and demo logins (DD-005, DD-014); none available yet.
- Phase 9 real-device checks (Phase 2 §5.2); no phone or emulator is available here:
  - Android 7–11: the black `launch_background.xml` splash → Flutter splash (black fading to navy).
  - Android 12+: the Android system splash (launcher icon); its background is not set by the app and not yet
    verified, nor is the launcher-icon → Flutter splash transition.
  - Web needs no device check for this: navy loader → navy Flutter splash from the first frame.
