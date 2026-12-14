# Accounts Agent — remaining defect register after Phase 3

## Closed in Phase 3

| Id | Status | Evidence |
|---|---|---|
| P1-04 | **FIXED** — flat tags on Advance Maintenance and the developer-advance ledgers are accepted; other ledgers still flagged | real billing flow clean; 6 tests, 4 failed on the old rule |
| P1-05 | **FIXED for every source type that can be looked up** (8 added). Two types cannot be looked up and are documented in code (`UNVERIFIABLE_SOURCES`); three listed in `MEMBER_VOUCHER_SOURCES` post no voucher | 11 tests incl. a guard that reads the posting code |
| P1-06 | **FIXED** as new rule `R-SUB-05` (strongly suspected, not confirmed — the app does not forbid a vendor-less creditors line) | 6 tests |
| P1-07 | **FIXED** — all 17 rule codes (and `R-SUB-05`) have positive and negative tests | `test_phase3_rule_coverage.py` |

## Still open

| Id | Severity | Defect | Notes |
|---|---|---|---|
| P1-08 | Low | `R-REV-01` unreachable on a healthy DB (foreign key) | tested in memory only |
| P1-09 | Low | A duplicate in a closed year cannot be corrected by the agent (proposal `FAILED`) | unchanged |
| P1-10 | Low | A human-proposed correction can be approved by the voucher's own maker | unchanged |
| P1-11 | Low | No fallback when nobody can receive alerts | unchanged |
| P1-12 | Low | Notification error after a successful scan logged as "scan failed" | unchanged |
| P2-01…P2-05 | Low/Info | see the Phase 2 register | unchanged |

## New observations from Phase 3 (not fixed; for your decision)

| Id | Severity | Observation |
|---|---|---|
| P3-01 | Low | **`payroll_payment` cannot be source-checked**, because its `source_id` is a uuid5 of the paid payslips. Presenting it as a proposed posting change (not made): store the run id or first payslip id as `source_id`. |
| P3-02 | Low | **`developer_advance_reversal` reuses the original's `source_id`**, so it cannot be looked up by type. The reversal rules cover it. |
| P3-03 | Low | **The app does not require a vendor on a manual Sundry Creditors line.** `R-SUB-05` reports it as suspected. Making it a posting rule (`_manual_lines`) would turn it into an enforced one; that is a posting change and was not made. |
| P3-04 | Info | **`R-SUB-02` accepts a flat tag on any of four ledgers on any voucher type.** It does not check *which* flat or *which* source goes with which ledger (e.g. Advance Maintenance on a vendor payment). A stricter pairing rule is possible later. |
| P3-05 | Info | `amenity_booking`, `amenity_booking_extra`, `parking_violation` are in `MEMBER_VOUCHER_SOURCES` but nothing posts a voucher with them (they reach the books through bills). Harmless; the list could be trimmed. |
| P3-06 | Info | The new rules apply to **future** events only. Existing vouchers are only re-judged if their events are re-queued (existing recovery tools); nothing was re-queued or changed. |
