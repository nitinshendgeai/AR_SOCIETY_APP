# Phase 5 — Dashboards

Status: one slice implemented (admin and committee overview). The rest of the phase is not started.
Scope approved: "Approve all six changes" (2026-12-24). Changes and reasons: `../DESIGN_DECISIONS.md` DD-040.

## Acceptance criteria
- Chart labels show in full; an unbilled cycle draws no zero ring or donut.
- At 1440 px the money cards are above the collection card; at phone width they stay below it.

## Test results
- `flutter analyze --no-fatal-infos` (3.47.9): no errors or warnings. `flutter test`: 1,313 passed.
- Visual check: overview widget rendered in the test harness at 1216 px, Light, synthetic data. Running-app
  screenshots, Command deck, Hindi/Marathi widths and phone were not visually checked (DD-005).

## Follow-ups (out of scope)
- Many strings in `admin_overview.dart` are still not wrapped in `context.tr`.

## Slice 2: desktop redesign (2026-12-24, DD-041)
- `flutter analyze --no-fatal-infos`: no errors or warnings. `flutter test`: all passed.
- Visual check: overview rendered in the test harness (Command deck, 1200 px, synthetic data), without the page
  header or trial banner. Running app, Light, Hindi/Marathi widths not visually checked.
