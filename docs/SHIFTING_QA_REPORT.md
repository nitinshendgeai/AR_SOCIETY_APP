# Shifting charges: Stage 5 test report (2027-01-01)

**Recommendation: ready** for the tested scope; gaps are at the end. This covers local testing only, not the live app.

## Under test

- `main` at `2b7827e` (pull request 499), migration head `e9c4f6a1b3d5`.
- SQLite and PostgreSQL 16 on a database built by the migrations; made-up data only.
- Testing changed no application code; the fixes below came after. Added: `backend/tests/shifting/test_shifting_acceptance.py`.

## Results

| Run | Result |
|---|---|
| Full backend suite, SQLite (`tests/`, without `tests/ci`) | 3863 passed, 156 skipped, 0 failed |
| `tests/shifting`, PostgreSQL 16 | 42 passed |
| Concurrency, real app on PostgreSQL, 3 rounds of 8 checks | 24 of 24 passed |
| `flutter test`, on the same tree as `main` | 1438 passed |

Concurrency checks: the same request made 8 times; 8 flats at once; approve against reject; one request collected 8
times; 8 requests collected at once; shifting and maintenance receipts issued together (one series, no gaps or
repeats); one receipt cancelled 6 times; withdraw against collect (withdraw won every time, so the other order was not
exercised). The script is not in the repository.

## The 23 scenarios

| Scenarios | Covered by | Result |
|---|---|---|
| 1-12 requests, ₹5,000, collection, ledgers, two receipts, ₹10,000 | acceptance `scenarios_1_to_18_and_20_21` | Pass |
| 13-15 flat-wise, ledger-wise, PDF / Excel / CSV | same | Pass (files are produced; Excel contents not re-read here) |
| 16 duplicates, 17 reprint, 18 cancel and reverse | same, plus concurrency | Pass |
| 19 permissions | acceptance `permissions_of_every_role`, `nothing_is_read_or_changed_from_another_society` | Pass |
| 20 audit trail, 21 receipts against vouchers and ledgers | acceptance `scenarios_1_to_18_and_20_21` | Pass |
| 22 several tenant changes on one flat | acceptance `scenario_22` | Pass |
| 23 continuing tenancy raises no charge | acceptance `scenario_23` | Pass |

Also: a bank receipt is matched to its statement row and the row is freed when the receipt is cancelled; a
Treasurer-pending receipt is not in the bank reconciliation until approved; a collection account of another society or
a non-bank ledger is refused; closed-year collection and cancellation (existing tests).

## Seen in a browser (local build, phone width)

Collecting from the sheet, the printed receipt (all required fields and the signature line), the billed-charge panel
with Collect disabled, the unpaid warning on a flat, and list, request and register in Marathi with the dark look.

## Defects found, and fixed on 2027-01-01

| | Severity | Defect | Fix |
|---|---|---|---|
| D1 | Medium | A bank-cleared receipt cancelled after its year was closed was reversed, but its statement row stayed "matched". | `AccountsService.reverse` now frees statement rows, as `cancel` does. It is shared accounting code, so this applies to every reversed voucher. Test added. |
| D2 | Low | Marathi and Hindi: "Collected" reused the parcel wording ("taken"). | Shifting status, tab and register filter now read "Payment received". |
| D3 | Low | Marathi and Hindi screens showed server text in English: billed-charge warning, register total and column headings. | Worded in the app; type, status and mode values too. PDF, Excel and CSV files stay in English. Widget test added. |

Steps for D1: collect by UPI dated in the previous financial year; import a bank statement and auto-match; close that
year; cancel the receipt; open the statement rows.

After the fixes: full backend suite on SQLite 3864 passed, 156 skipped, 0 failed, `flutter test` 1439 passed, `flutter analyze` no errors or
warnings. PostgreSQL and concurrency runs were made before the fixes and not repeated. The translated screens are
checked by a widget test, not by eye.

## Not tested

- The live app, a real phone, and load or speed.
- Hindi by eye; the move-in / move-out sheet warning by eye; an Accounts Entry user through the screens.
- GST, which stays switched off.
