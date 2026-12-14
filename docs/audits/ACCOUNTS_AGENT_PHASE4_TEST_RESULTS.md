# Accounts Agent — Phase 4 test results

Serial runs (one pytest process at a time).

| Suite | Result |
|---|---|
| New Phase 4 tests, SQLite (`test_phase4_remaining.py`) | 11 passed |
| PostgreSQL 16 (`test_postgres_integration` 10 + `test_phase2_reliability_pg` 7 + `test_phase3_rule_coverage_pg` 4 + `test_phase4_remaining_pg` 6) | **27 passed** |
| Full agent suite (run with `-p no:logging`) | 519 passed, 27 skipped (PostgreSQL), **1 failed, 1 error** — see below |
| The two files containing those: `test_phase4_remaining.py` + `test_remediation_legal_approval.py`, re-run normally | 19 passed |
| `tests/accounts` | 220 passed |
| `tests/billing` | 472 passed |
| `tests/vendor` | 99 passed |
| `tests/shares tests/payroll tests/fd_register` | 76 passed |
| `tests/developer_advance tests/amenity tests/parking` | 151 passed |
| `tests/notifications tests/platform_admin tests/ci` | 69 passed, 1 skipped |

## The one failure and the one error (both explained, neither hidden)

* **Failed: `test_remediation_legal_approval.py::test_d09_applies_to_edit_corrections_too`.** It encoded the *old* behaviour: the
  chairman proposes a correction and the **admin, who had approved the voucher**, approves it. That is exactly what P1-10 now
  refuses. I updated the test to the approved new rule (admin → 403 "made or approved"; a person independent of the voucher and
  the proposer approves → executed). It was not skipped or weakened: it now asserts the refusal as well.
* **Error: `test_p1_12_…` "fixture 'caplog' not found".** My own run flag `-p no:logging` disables the fixture; the test passes
  in a normal run (CI does not use that flag), as the re-run above shows.

## What the new tests cover

| Area | Tests |
|---|---|
| P1-09 | closed-year duplicate → `reverse_voucher` proposal; maker-checker applies; approval posts the exact mirror in the open year, original marked reversed (not cancelled), finding resolved; stale proposal refused with nothing posted; open-year duplicate still cancels |
| P1-10 | voucher's maker and approver refused (403, audited, books unchanged); independent approver succeeds |
| P1-11 | no recipients → one audit row per day, `no_alert_recipients` true; society with an admin → false, no audit row |
| P1-12 | notification error after a scan → logged as "notifying failed", scan kept, not "scan failed" |
| P2-01 | five dead events → one notification |
| P2-02 | quiet check's findings resolved while a failed check's findings are untouched; no earlier scan → nothing resolved |
| PostgreSQL | P1-09 ×2, P1-10 ×2, P2-02, P1-11 on a real PostgreSQL 16 |

## Not tested
* The Flutter display of `reverse_voucher` and `no_alert_recipients` (Flutter out of scope).
* Notification delivery to a real push provider.
