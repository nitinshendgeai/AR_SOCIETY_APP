# Accounts Agent — remaining defect register after Phase 5

## Closed
| Id | Status |
|---|---|
| P3-01 | **FIXED** (option b): new payroll payment vouchers carry a payslip id; old ones keep theirs and still guard against double posting |
| P3-03 | **FIXED**: every manual Sundry Creditors line must name its vendor; `R-SUB-05` stays as the safety net |
| P3-02 | Partly addressed: `payroll_payment` is now checkable; `developer_advance_reversal` still reuses the original's id (covered by the reversal rules) |

## Open observations (no defect is blocking)
| Id | Observation |
|---|---|
| P5-01 | **Older payroll payment vouchers stay unverifiable** (their id is a hash). `R-SRC-02` is also silent for a *new* one whose payslip was deleted. Closing both needs a backfill of existing vouchers — an edit of existing financial records, not done. |
| P5-02 | **Workflow change.** Journals or receipts that adjust Sundry Creditors without a vendor are now refused (payments already were). Treasurers must pick a vendor per line. |
| P5-03 | **Date-rollover flake** in `tests/accounts/test_outstanding.py` when the suite runs across midnight in the society's time zone (see Phase 5 test results). Pre-existing, not touched. |
| P2-03 | Events a crashed rule marked `done` before Phase 2 cannot be identified; re-queue a period through the recovery tools if wanted |
| P2-04 | Scan parking is derived from the audit log, not a stored flag |
| P2-05 | The Flutter app does not show `compliance_scan`, `no_alert_recipients` or the `reverse_voucher` action (Flutter out of scope) |
| P3-04 | `R-SUB-02` does not pair a flat-taggable ledger with its expected source type |
| P3-05 | `amenity_booking`, `amenity_booking_extra`, `parking_violation` in `MEMBER_VOUCHER_SOURCES` post no voucher of their own |
| P3-06 | New rules apply to future events only |
| P4-01 | The per-check owner map is learned from earlier scans; a first partial scan resolves nothing |
| P4-02 | Maker-checker is stricter in two-person societies |
