# Approval workflow

All DuxOS Society UI/UX work runs in controlled phases. A phase never starts, and implementation never begins,
without the user's explicit approval in the conversation. Silence, "looks good" on a different question, or approval
of an earlier phase is not approval of the next one.

## The phases (in order)

| # | Phase | Output | Typical scope |
|---|---|---|---|
| 1 | Audit | `docs/ui-ux/audits/01-ui-ux-audit.md` | Read-only review of shells, themes, components, top screens per role, states, localization, contrast, tests |
| 2 | Brand identity | `docs/ui-ux/phases/02-brand-identity.md` | DuxOS identity proposal, Light and Command deck audit, logo/hero/illustration direction |
| 3 | Design system | `docs/ui-ux/phases/03-design-system.md` | Token changes, component gaps, deprecations, contrast verification |
| 4 | Responsive navigation | `docs/ui-ux/phases/04-navigation.md` | Desktop shell, phone bar, hubs, breadcrumbs, menu labels |
| 5 | Dashboards | `docs/ui-ux/phases/05-dashboards.md` | Role dashboards (admin, committee, manager, supervisor, security, staff, resident, platform) |
| 6 | Visitor management | `docs/ui-ux/phases/06-visitors.md` | Gate (phone-first), resident approvals, visitor lists (desktop) |
| 7 | Remaining modules | `docs/ui-ux/phases/07-<module>.md` per module or batch | One module or an agreed batch at a time |
| 8 | Visual polish | `docs/ui-ux/phases/08-polish.md` | Motion, empty-state art, spacing consistency, hardcoded-colour cleanup |
| 9 | QA and demo readiness | `docs/ui-ux/phases/09-qa-demo.md` | Full test run, rendered-screen review, demo society walkthrough per role |

The order may change only when the user says so; record that in `DESIGN_DECISIONS.md`.

## The loop inside every phase

1. **Inspect.** Read the current code and docs for this phase's scope. Re-verify the baseline in `SKILL.md`; note
   anything that changed.
2. **Document.** Write findings in the phase document: what exists, with file paths and line numbers; what's wrong and
   why it matters (user impact, by role and profile).
3. **Propose.** Concrete changes, each tied to a finding. For each: files touched, components reused or added
   (with justification), phone and desktop behaviour, both looks, risk.
4. **Acceptance criteria.** Checkable statements, e.g. "At 390 px the Log Visitor button is ≥ 48 px tall and fully
   visible above the keyboard in Marathi"; "No `Color(0x` added outside `core/theme/`".
5. **Wait.** Stop, summarise the proposal in the conversation, and ask for approval. Name exactly what would be
   implemented. Do not continue in the same turn.
6. **Implement approved scope only.** Anything discovered on the way that is out of scope is written down as a
   follow-up, not done.
7. **Test.** `flutter analyze --no-fatal-infos` and `flutter test` in `mobile/`; new or updated widget tests per
   `flutter-engineering-standards.md`; a running-app visual check with phone (~390) and desktop (~1440) screenshots
   in both Light and Command deck for any phase that changes UI (DD-005). Use only a local build connected to a
   designated demo/staging backend: never production, never real resident data. Report failures with output; never
   claim a pass you didn't see. Running Flutter locally can rewrite tracked files (`analysis_options.yaml`, the
   Android plugin registrant): check `git status` afterwards and restore anything you didn't intend to change.
8. **Document results.** Update the phase document (what changed, test results, screenshots if taken, deviations),
   `docs/ui-ux/PROJECT_STATUS.md`, and add approved decisions to `docs/ui-ux/DESIGN_DECISIONS.md`.

Then stop. The next phase starts only when the user asks for it.

## Phase document template

```markdown
# Phase N — <name>

Status: Inspecting | Proposed (awaiting approval) | Approved <date> | Implemented | Verified
Scope approved: <exact wording of the approval>

## Findings
## Proposal
## Acceptance criteria
## Implementation notes (after approval)
## Test results
## Follow-ups (out of scope)
```

## What always needs separate approval, even inside an approved phase

- A new shared component or a new token / colour.
- A new breakpoint or a change to `kDesktopBreakpoint` / `kContentMaxWidth`.
- Any change to routing, form codes, route guards, the field edition, APIs or schemas.
- Adding a dependency.
- Removing or rewriting an existing test (as opposed to adding or extending).
- Commits, pushes and pull requests.
