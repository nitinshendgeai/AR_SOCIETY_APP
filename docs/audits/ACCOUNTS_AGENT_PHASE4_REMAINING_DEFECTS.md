# Accounts Agent — remaining defect register after Phase 4

## Closed in Phase 4
P1-09, P1-10, P1-11, P1-12, P2-01, P2-02 — fixed (see `ACCOUNTS_AGENT_PHASE4_IMPLEMENTATION.md`).
P1-08 — **accepted as is**: `R-REV-01` is defence-in-depth behind the foreign key; tested in memory.

## Still open — awaiting your approval (posting changes, proposals written)
| Id | Defect | Where |
|---|---|---|
| P3-01 | `payroll_payment` source id is a uuid5, so it cannot be source-checked | `ACCOUNTS_AGENT_PHASE4_POSTING_CHANGE_PROPOSALS.md` |
| P3-03 | The app does not require a vendor on a manual Sundry Creditors line (`R-SUB-05` flags it as suspected) | same |

## Observations, no action proposed
| Id | Observation |
|---|---|
| P2-03 | Events a crashed rule marked `done` before Phase 2 cannot be identified; re-queue a period through the recovery tools if wanted |
| P2-04 | Scan parking is derived from the audit log, not a stored flag |
| P2-05 | The Flutter app does not show `compliance_scan`, `no_alert_recipients` or the `reverse_voucher` label (Flutter out of scope) — a small mobile change is needed to display them nicely |
| P3-02 | `developer_advance_reversal` reuses the original's source id (covered by the reversal rules) |
| P3-04 | `R-SUB-02` does not pair a flat-taggable ledger with its expected source type |
| P3-05 | `amenity_booking`, `amenity_booking_extra`, `parking_violation` in `MEMBER_VOUCHER_SOURCES` post no voucher of their own |
| P3-06 | New rules apply to future events only |
| P4-01 | **P2-02 owner map is learned, not declared.** The first scan has no owners, so it behaves as before (a partial first scan resolves nothing). A rule that has never been produced by a successful check stays protected. |
| P4-02 | **P1-10 is stricter in two-person societies.** If the only authorised people are the voucher's maker and its approver, an agent or human proposed correction can no longer be approved by either; the refusal tells them to add a third person. |
