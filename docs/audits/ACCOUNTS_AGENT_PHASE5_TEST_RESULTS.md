# Accounts Agent — Phase 5 test results

Serial runs (one pytest process at a time) on the working tree.

| Suite | Result |
|---|---|
| New Phase 5 tests, SQLite (`test_phase5_posting.py`) | 11 passed |
| PostgreSQL 16 (all agent PostgreSQL files: 10 + 7 + 4 + 6 + new 5) | **32 passed** |
| Full agent suite | 532 passed, 32 skipped (PostgreSQL, need `AGENT_TEST_PG_URL`) |
| `tests/accounts` | 220 passed (see note) |
| `tests/billing` | 472 passed |
| `tests/vendor` | 99 passed |
| `tests/shares tests/payroll tests/fd_register` | 76 passed |
| `tests/developer_advance tests/amenity tests/parking` | 151 passed |
| `tests/notifications tests/platform_admin tests/ci` | 69 passed, 1 skipped |

Total: 532 + 32 (PostgreSQL) + 220 + 472 + 99 + 76 + 151 + 69 = **1,651 passed, 0 failed** (33 skipped by design).

**Note on `tests/accounts`.** The first full run reported 2 failures in `test_outstanding.py` (receivable/payable ageing). That run
crossed 18:30 UTC, which is midnight in the society's time zone (IST), so the report's "today" changed while the tests were
running. The same file passed alone on the changed code and on the untouched code, and the whole `tests/accounts` suite then
passed in a re-run (220). I believe it is a date-rollover flake, not related to this change; the evidence is the re-run, not a
code fix. They will fail the same way if CI happens to run across that boundary.

## What the new tests cover

| Area | Tests |
|---|---|
| P3-03 | line without vendor refused (nothing posted); vendor on the line accepted and the agent is quiet; vendor on the voucher alone is **not** enough; journal credit to creditors needs the vendor; an edit cannot drop the vendor; a vendor of another society is refused (tenant isolation) — all five also on PostgreSQL |
| P3-01 | a real payroll payment carries a payslip id and the agent finds it; a payslip of another society → `R-SRC-03`; an old uuid5 voucher raises no false finding and still blocks a second posting; posting the same batch twice posts once |
| Existing | payroll posting (76 incl. the earlier payroll tests), accounts, vendor, billing suites unchanged and green |
| Double entry | the posting tests assert balanced vouchers; the new payment voucher is the same Dr Salary Payable / Cr bank as before |

## Not covered
* Importing historical vouchers with vendor-less creditors lines (no importer posts to Sundry Creditors by hand).
* A payroll run paid in several partial batches end to end (the one-batch path and the guard are covered; `pay` only targets
  unpaid payslips, which is what makes the smallest payslip id unique per batch).
