# Accounts Agent — remaining defect register after Phase 2

Phase 2 closed the three approved high-severity defects. Everything else from Phase 1 is **still open and was deliberately not touched**
(scope: P1-01, P1-02, P1-03 only). Nothing below has been started; Phase 3 waits for explicit approval.

## Closed in Phase 2

| Id | Was | Status | Evidence |
|---|---|---|---|
| P1-01 | A crashing detector left the event `done` and the voucher looking verified | **FIXED** — event `failed` → retry → dead letter; partial findings kept; audited; shown in status | 17 SQLite + 7 PostgreSQL tests; 14 of them failed on the old code |
| P1-02 | A crash at approval marked the proposal stale and resolved the finding | **FIXED** — 503, proposal `PENDING`, finding open, nothing applied, audited; incomplete post-correction re-check is reported as incomplete | same |
| P1-03 | A failing compliance check silently resolved its findings and the scan looked complete | **FIXED** — partial scan keeps every finding, visible in status/notification/audit, retried, parked after 6 | same |

## Still open (unchanged from Phase 1)

| Id | Severity | Defect | Notes after Phase 2 |
|---|---|---|---|
| P1-04 | Medium | `R-SUB-02` raises a false "confirmed" finding on every advance receipt and advance set-off | Now more visible: with Phase 2 nothing hides it. Smallest fix is one rule exemption plus a real-flow test |
| P1-05 | Medium | Source-document check skips `advance_allocation`, amenity deposits/refunds, `parking_violation`, `payroll_payment`, developer-advance sources | unchanged |
| P1-06 | Medium | A Sundry Creditors line with no vendor is not detected | unchanged |
| P1-07 | Medium | 17 deterministic rule codes have no test | Phase 2 added tests for the failure paths, not for these rule codes |
| P1-08 | Low | `R-REV-01` is unreachable (foreign key) | unchanged |
| P1-09 | Low | A duplicate in a closed year cannot be corrected by the agent (proposal `FAILED`) | unchanged |
| P1-10 | Low | Maker–checker: a human-proposed correction can be approved by the voucher's own maker | unchanged (the Phase 2 approval path keeps the existing order: maker–checker → stale check → re-verification) |
| P1-11 | Low | No notification fallback when a society has nobody who can receive alerts | Phase 2's new alerts (`scan incomplete`, `keeps failing`) use the same recipient list and so share this gap |
| P1-12 | Low | A notification error after a successful scan is logged as "compliance scan failed" | unchanged on purpose: `scan_due` keeps its original single `try` |

## New observations from Phase 2 (not fixed, for your decision)

| Id | Severity | Observation |
|---|---|---|
| P2-01 | Low | **Alert volume.** A rule that fails permanently now parks *every* voucher event as dead after 6 attempts, and the existing dead-event alert is per event (`job-failed:<event id>`). A long outage could send many alerts. Grouping them per society and hour would fix it (not done: outside the approved scope). |
| P2-02 | Low | **Auto-resolve is paused for the whole scan, not per check.** A partial scan keeps *every* finding, including ones that a working check would have legitimately cleared; they close on the next complete scan. This is the safe choice (the scan does not record which check owns which finding); a per-check owner map would let the working checks resolve their own findings. |
| P2-03 | Info | **No retroactive signal.** Events that a crashed rule marked `done` before this fix cannot be identified afterwards (no record was kept). Re-queuing old events is possible through the existing recovery tools if you want a re-check of a period. |
| P2-04 | Info | **Scan parking is derived from the audit log** (6 consecutive `compliance_scan_partial` rows), not from a stored flag; it survives restarts but is reset by the next complete scan only. A stored flag would need a migration (not done). |
| P2-05 | Info | `GET /status` gained `compliance_scan` and the manual scan response gained `status`; the Flutter app does not display them yet (Flutter was out of scope). The existing `last_error` and `state` fields already surface the problem in the current UI. |

## Suggested next step (not started)

Take **P1-04 + P1-07** next (one-line rule exemption plus tests for the 17 untested rule codes, including a real-flow negative test), then
P1-05/P1-06. Waiting for your explicit approval before Phase 3.
