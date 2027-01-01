# DuxOS Society UI/UX — Project status

Skill: `.claude/skills/duxos-society-design/` (invoke with `/duxos-society-design`).
Workflow: `.claude/skills/duxos-society-design/references/approval-workflow.md`. Every phase waits for explicit
approval before implementation and before the next phase.
Decisions: `docs/ui-ux/DESIGN_DECISIONS.md`.

Last updated: 2026-12-26 (Phase 3 post-merge verification recorded; Phase 4 status below remains historical/local-only)

## Current phase

**Phase 2 (Brand identity): Approved and merged into `main`.** Implemented on branch `ui-ux/phase-2-brand` as
commit `fa1873c25a408a1af8e6f8e65c5003f68cff28b5`, merged by pull request #382 (merge commit
`a9c2bafc1bb3ec7f1bf2abc64861a92075b75afc`). Results: `docs/ui-ux/phases/02-brand-identity.md` §9; checklist §5;
acceptance criteria §6. Phase 9 device verification and screenshots remain pending (see Open items).

**Phase 3 (Design system): approved, implemented, validated and merged.** Merged into `main` by PR #386 (merge commit `4dfeb4abd0a573fef40b589b53580b04f9593c2d`); branch `ui-ux/phase-3-design-system` head before merge `8663742ad31ff0f78447703f7235a944314993c3` (commits `dcfb1d62` and the one-line fix `8663742a`). The proposal was merged earlier by PR #384 (`18cce0ef`). DD-022 (E9/E10), DD-023 (accent icon rule) and DD-024 (amber/green darkening withdrawn) are implemented; DD-025 records the approved code-hygiene exceptions. Local results before the commit (2026-12-12): `flutter test` 1,138 passed, 0 failed, 0 skipped (baseline 1,092); web release build succeeds; `git diff --check` clean. **Analyzer:** 586 infos, 0 warnings, 0 errors (baseline 597 infos) after `8663742a`; before it the run carried one unused-import warning in `test/marathi_screens_test.dart` that CI reported (587 issues) and my output filter had hidden, so the pre-merge "0 warnings" was wrong; the Marathi test file passed after the fix and the full suite was not re-run after that one-line change. CI as last observed by the user: Flutter CI, field APK build, Secret Scan and migrations passed; the full backend test suite was still running at the last check and is **not** claimed as passed here. DD-020 screenshots were taken on a local throwaway demo environment (separate PostgreSQL, synthetic ARSDEMO data, no production access) and approved; Hindi/Marathi visual widths and large-text settings were not tested in the running app. **`AppFilterPill` accessibility:** the shared widget gives a 48 x 48 px *pointer* hit area where the parent allows (tested), accessibility semantics bounds are not verified as 48 x 48, and two feature-owned 34 px strips in `staff_list_screen.dart` (department strip line 179, status strip line 202) remain **unresolved Phase 7 follow-ups**. Details and deviations: phase doc §13.

**Phase 4 (Responsive navigation): implementation complete and integrated with the latest `main`; ready for pull-request review** (branch `ui-ux/phase-4-responsive-navigation`). Design direction approved 2026-12-12; implementation checklist approved 2026-12-13; the narrow-phone label exception (DD-032) approved 2026-12-13. Committed locally: proposal `cea768d3`, implementation WIP `6fb54dbb`, follow-up `7fd24542`, merge of `origin/main` `13442778` as `50f0cc25`, integration results `14c53a8d`, a test commit `bcd6a23e` for a filled daily checklist with Phase 4 navigation, merge of `origin/main` `ef253535` as `df55cfed`, and a documentation commit with these figures. **Not pushed, no pull request, not merged into GitHub `main`, not deployed.** Results on the merged code (phase doc §11): `flutter test` 1,243 passed, 0 failed, 0 skipped (Phase 4 alone: 1,231; before Phase 4: 1,138); analyzer 0 errors, 0 warnings, 585 infos; web release build succeeds; `git diff --check` clean; all acceptance criteria met. Backend tests and migrations were not run. Delivered: one translated sign-out flow; phone dashboard header cleanup; translated sheet Close tooltip; bottom bar and More sheet on existing type roles and accents; `primaryText` for navigation text; six `isDesktopLayout` substitutions; account menus that wrap at enlarged text; the phone tab `Vendor Bill`; Menu Hub, sign-out and tab-label translations as **unreviewed drafts** (DD-008). The broader responsive policy (R-1) is not approved. Screenshots and real-device checks stay deferred to Phase 9. Phase 5 has not started. Decisions DD-026 to DD-032.

## Phases

| # | Phase | Status | Approved | Document |
|---|---|---|---|---|
| — | Setup (pre-phase): skill and tracking docs created | Done | 2026-12-11 | `.claude/skills/duxos-society-design/`, this file |
| 1 | Audit | **Approved / Completed** | 2026-12-11 | `docs/ui-ux/audits/01-ui-ux-audit.md` |
| 2 | Brand identity | **Approved / Merged** (PR #382, `a9c2bafc`) | 2026-12-11 | `docs/ui-ux/phases/02-brand-identity.md` |
| 3 | Design system | **Approved, implemented, validated and merged** (PR #386, `4dfeb4ab`) | 2026-12-11 (proposal), 2026-12-12 (implementation) | `docs/ui-ux/phases/03-design-system.md` |
| 4 | Responsive navigation | **Integrated with latest `main`; ready for PR review (local only: not pushed, merged or deployed)** | Direction 2026-12-12; checklist and DD-032 2026-12-13 | `docs/ui-ux/phases/04-navigation.md` |
| 5 | Dashboards | Partly: admin/committee overview (DD-040, DD-041) | — | `docs/ui-ux/phases/05-dashboards.md` |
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

## Phase 3 follow-ups (2026-12-12)

Final design review recorded: **DD-022** (E9/E10: Option A + B′, whole-control 2 px `primary` keyboard focus outline, G1–G7),
**DD-023** (icon white only if the complete footprint reaches 3:1, else `AppTheme.brandNavy`; gradients and identities
preserved) and **DD-024** (amber and green gradient darkening withdrawn; all other approved colour changes stand) are approved
design decisions. E9 and E10 are resolved by decision; §12 was approved and the implementation is merged (PR #386; see the Phase 3 paragraph above and the phase document §13).

Implementation and review corrections (2026-12-12, phase doc §13): `PHASE3_PROPOSED` gate removed; `flutter test` 1,138 passed, 0 skipped (baseline 1,092); analyzer 586 infos, 0 warnings, 0 errors after `8663742a` (baseline 597); web release build succeeds; `git diff --check` clean. Added: accentFor slot 3/4/5/7 tests, Marathi 390 px at 1.3x widget test, `AppFilterPill` hit-target tests. The three approved assertion changes are applied; no assertion removed or weakened.



### Phase 3 post-merge verification (2026-12-26)

Verified against GitHub `main` at `530d17f8ff969422370893eeb1bdec5cf2d1c87f` (135 commits after the Phase 3 merge commit; no Phase 3 merge commits missing). This is a CI verification of the merged code, not a new implementation or deployment.

- Latest Flutter CI: `flutter test` **1,332 passed**; `flutter build web --release` succeeded.
- `flutter analyze --no-fatal-infos`: **582 informational issues, 0 warnings, 0 errors**.
- Latest workflow checks observed: Flutter CI, Backend CI, field APK build and Secret Scan succeeded; Railway service commit statuses also succeeded.
- Phase 3-specific regression suites were included in the passing Flutter run: design tokens, theme hover states, app look, Marathi screens and dashboard states.
- Existing accessibility limitations remain unchanged: `AppFilterPill` semantics bounds are not verified at 48 x 48 px; department and status strips in `staff_list_screen.dart` remain 34 px high and are Phase 7 follow-ups. Hindi/Marathi visual widths and large-text settings in the running app remain unverified.
- Workflow log caveats: non-fatal widget-test hit-test warnings and two `LateInitializationError` log messages appeared during resident-list test execution; the test job nevertheless completed successfully. These are recorded for follow-up, not treated as test failures.

The historical 2026-12-12 local results above are retained as historical evidence; this section records the later CI result. No application files were changed by this verification.

## Standing requirements (apply to every later phase)

From the user, 2026-12-11:

- **Running-app visual check.** (Phase 3 was the exception: DD-020 made screenshots a merge requirement; satisfied locally, see phase doc §13.) Phone (~390 px) and desktop (~1440 px) screenshots of the running app, in **both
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
- 159 test files, 1,092 tests passing after Phase 2 (1,076 before it); analyzer 597 infos, 0 warnings, 0 errors (local Flutter 3.47.1; CI uses
  3.47.5). No golden tests. CI runs analyze, test and build web.

## Known documentation drift

- `docs/FLUTTER_ARCHITECTURE.md` lists `google_fonts` and a placeholder dashboard (outdated).
- `docs/mobile/MOBILE_DESIGN_SYSTEM.md`: the "light theme now" line was corrected in Phase 3 (Light is the default, the Command deck an alternate look).
- No doc covers the desktop shell or desktop theme as a design system.

## Open items / waiting on

- Phase 9 (and any later phase): screenshots need a demo/staging backend. Phase 3's DD-020 set was taken against a local throwaway demo environment (phase doc §13) and approved; a shared staging backend still does not exist (DD-005, DD-014);
  none available. Findings and the safe options are in the 2026-12-12 staging report (not yet a document). Default
  `mobile/.env` and the in-code fallback both point at **production**; any screenshot run must override `API_BASE_URL`.
- Design decisions: none open. E9/E10 (DD-022) and the accent icon rule (DD-023) are implemented; DD-024 withdrew the amber/green darkening. The §9.3 criterion 7 exceptions were approved 2026-12-12 (DD-025). Unresolved Phase 7 accessibility follow-ups (feature file): the department strip (line 179) and status strip (line 202) in `staff_list_screen.dart` cap the `AppFilterPill` hit height at 34 px. Phase 3 is merged; deployment is not tracked here.
- Phase 9 real-device checks (Phase 2 §5.2); no phone or emulator is available here:
  - Android 7–11: the black `launch_background.xml` splash → Flutter splash (black fading to navy).
  - Android 12+: the Android system splash (launcher icon); its background is not set by the app and not yet
    verified, nor is the launcher-icon → Flutter splash transition.
  - Web needs no device check for this: navy loader → navy Flutter splash from the first frame.

## Billing: bills by flat (2026-12-25)

- Approved and implemented; screenshots pending a demo backend: `phases/07-billing-bills-by-flat.md`.

## Billing: bill email screens (2026-12-28)

- Approved and implemented locally; screenshots pending: `phases/07-bill-email.md`.

## Phone approvals (2027-01-01)

- Approved and implemented (DD-058); checked on a local web preview at 360 px, not yet on a phone.

## Shifting charges screens (2027-01-01)

- Approved and implemented (DD-059), checked on a local web preview; not yet deployed: `phases/07-shifting-charges.md`.
