# Accounts Agent — Phase 3 test results

All runs serial (one pytest process at a time), against the working tree with the Phase 2 and Phase 3 changes.

| Suite | Result |
|---|---|
| New Phase 3 tests (SQLite): rule coverage 44 + real flows 4 | 48 passed |
| Same new tests with `rules.py` reverted to its Phase 2 state | at least 21 failed (the P1-04/05/06 behaviour tests and the source-guard test; my output listing was cut at 30 lines, so the exact count was not recorded); the tests of the unchanged rules do not depend on the change |
| Complete Accounts Agent suite (`tests/accounts_agent`) | **510 passed**, 21 skipped (the PostgreSQL tests, which need `AGENT_TEST_PG_URL`) |
| PostgreSQL 16 (`test_postgres_integration` 10 + `test_phase2_reliability_pg` 7 + `test_phase3_rule_coverage_pg` 4) | **21 passed** |
| `tests/accounts` | 220 passed |
| `tests/billing` | 472 passed |
| `tests/vendor` | 99 passed |
| `tests/shares tests/payroll tests/fd_register` | 76 passed |
| `tests/developer_advance tests/amenity tests/parking` | 151 passed |
| `tests/notifications tests/platform_admin tests/ci` | 69 passed, 1 skipped |

Total run this phase: 510 + 21 + 220 + 472 + 99 + 76 + 151 + 69 = **1,618 passed, 0 failed** (22 skipped by design).
(The Phase 2 "notifications + health" group of 26 does not exist as a directory; this phase ran the notification, platform
and CI directories instead.)

## Coverage of the requirements

| Requirement | Where |
|---|---|
| Positive and negative test per affected rule | R-BAL-02, R-ACC-01/02, R-SUB-01…05, R-VND-02/03, R-FY-01/02, R-SRC-01/02/03, R-REV-01/02/04 in `test_phase3_rule_coverage.py` |
| No false positives on legitimate flows | advance receipt, advance set-off, developer-advance ledgers, amenity deposit, vendor invoice, manual payment with voucher-level vendor, reversal; and every voucher of the real billing flow (`test_phase3_real_flows.py`) |
| No false negatives | flat on bank/expense (also on an advance voucher), foreign flat on the advance ledger, invented source for 8 types, creditors line without vendor |
| Tenant isolation | foreign ledger / flat / vendor / source / reversal (rules); findings per society (SQLite and PostgreSQL) |
| Maker–checker and correction approval | executable proposal: self-approval 403, a second person decides; source-review is acknowledge-only |
| Stale-voucher protection | edited voucher → 409, proposal `STALE`, nothing cancelled (SQLite and PostgreSQL) |
| Double-entry preservation | every entry snapshot identical before/after analysis; debit total equals credit total on every real voucher |
| PostgreSQL | `test_phase3_rule_coverage_pg.py` (4) plus the 17 earlier PostgreSQL tests |

## Not covered / limits

* No parking or developer-advance **end-to-end** posting test inside the agent suite: parking posts no voucher of its own, and
  the developer-advance ledger pairs are covered by hand-built vouchers using the app's real ledger keys; their own module
  suite (151 tests) passed unchanged.
* `payroll_payment` and `developer_advance_reversal` cannot be source-checked (see the remaining-defect register).
