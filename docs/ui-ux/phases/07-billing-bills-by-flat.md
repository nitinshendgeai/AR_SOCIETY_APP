# Phase 7 — Billing cycle: delete unissued bills, bill chosen flats

Status: Proposed (awaiting approval)

## Findings
- `billing_cycle_screen.dart`: once a cycle has any bill there is no way to bill more flats (`_action` offers only
  Issue). Bills can be regenerated, or the whole cycle deleted (app bar bin icon), but not the bills alone.
- `cycle_preview_screen.dart`: generates all flats or nothing.
- The API now has `generate-selected` and `delete-bills` (PR #441). Roles, route and form code are unchanged.

## Proposal
1. **Delete bills** (cycle screen; shown when the cycle has bills and `canDelete`).
   - Desktop: header action beside "Regenerate bills". Phone: outlined error-colour button under "Regenerate Bills".
   - Confirm: "Delete N unissued bills?" — "The cycle stays, so you can make the bills again." Button "Delete bills".
   - The app bar bin keeps deleting the whole cycle; its tooltip already says "Delete this cycle".
2. **Choose flats** (preview screen).
   - A checkbox on each flat card, all ticked at first; "Select all" / "Clear" above the list; search keeps the ticks.
   - The bottom button reads "Generate N Bills" for the ticked flats; disabled at 0.
3. **Bill other flats** (cycle screen, when the cycle has bills): opens the preview showing only flats with no bill;
   when there are none it says "Every flat has a bill". Desktop: header action. Phone: button in the bottom bar.
4. **Interest question** for a subset: the preview gives one interest total for all flats. Add per-flat interest to the
   preview response so the question shows the amount for the ticked flats (small, additive API change).

Components: existing only (`AppPage`, `AppBarTextAction`, `AlertDialog`, `CheckboxListTile`/`Checkbox`, `AppEmptyState`).
New text through `context.tr`/`trf`, with Hindi and Marathi drafts marked for native review.

## Acceptance criteria
- With an issued bill, "Delete bills" is not shown; deleting leaves the cycle on screen with "No bills yet".
- Ticking 1 of 3 flats generates exactly that bill; "Bill other flats" then lists the other 2.
- Totals on the preview follow the ticked flats. Buttons are at least 48 px at 390 wide, in Marathi and both looks.
- Widget tests at phone and desktop widths; `flutter analyze` and `flutter test` pass in CI.

## Not in scope
Deleting issued or paid bills; translating the existing strings on these two screens.
