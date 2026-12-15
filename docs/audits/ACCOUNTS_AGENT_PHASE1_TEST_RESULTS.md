# Accounts Agent — Phase 1 correctness audit: test results (actually executed)

All numbers below were produced in this audit session on 2026-12-14, on the tree of `origin/main` (`c132084`; local branch
`032415e`, identical tree). No production system, Railway service, real society or secret was touched. Flutter was not run (not installed
here; the audit covers the backend agent).

## Environment

| | |
|---|---|
| Python | 3.13 (CI uses 3.12) |
| SQLite suites | `DATABASE_URL=sqlite:///./test_p1_<suite>.db SECRET_KEY=… APP_ENV=test SCHEDULER_ENABLED=false python3 -m pytest -q -p no:cacheprovider …` — **one pytest process at a time** (the suites share one SQLite test file) |
| PostgreSQL | a throw-away PostgreSQL 16 server started for this audit (port 54329, data directory under `/var/tmp`, databases `agent_test` and `audit_e2e`), stopped and deleted at the end |
| Run order | one script, serial: probes → agent → PostgreSQL integration → accounts → billing → vendor → share/payroll/FD → notifications+migrations check → PG end to end |

**Honest note on a discarded run.** My first attempt started the suite runner and, while it was running, I ran the read-only probe file
in a second pytest process. The suites share one SQLite file, so the first run produced 196 spurious errors. I stopped it, threw its
result away and re-ran everything from the start in one serial script. Only the serial run is reported here.

## Results

| # | Suite (command argument) | Result | Time |
|---|---|---|---|
| 1 | Audit probes 1 + 2 (`test_phase1_probes.py`, `test_phase1_probes2.py`; temporary copies in `tests/accounts_agent/`, deleted after) | **16 passed** | 23 s |
| 2 | Accounts Agent (`tests/accounts_agent`, PG integration file excluded here) — detection, rules, worker/monitoring, auto-correction, maker–checker, phase 1/2/3 controls, entry drafting, bills, legal/compliance, API security | **445 passed** | 7 m 10 s |
| 3 | PostgreSQL integration (`AGENT_TEST_PG_URL=postgresql://postgres@localhost:54329/agent_test … test_postgres_integration.py`) | **10 passed** | 8 s |
| 4 | Accounting (`tests/accounts`) | **220 passed** | 4 m 44 s |
| 5 | Billing, including its integration tests (`tests/billing`) | **472 passed** | 5 m 59 s |
| 6 | Vendor (`tests/vendor`) | **99 passed** | 1 m 21 s |
| 7 | Auto-posting modules (`tests/shares tests/payroll tests/fd_register`) | **76 passed** | 29 s |
| 8 | Notifications and health/migration checks (`tests/notifications`, `tests/security/test_health_and_migrations.py`) | **26 passed** | 11 s |
| 9 | Audit probe 3 — approval path (`test_phase1_probes3.py`, temporary copy) | **4 passed** | 6 s |
| 10 | PostgreSQL migrations: `alembic upgrade head` on an empty database | succeeded; single head `f3b5d7a9c1e4`; 221 public tables | — |
| 11 | PostgreSQL end-to-end scenarios S1–S6 (`docs/audit/accounts_agent_probes/e2e_pg.py` on database `audit_e2e`) | completed (`DONE`); outputs below | 11 s |

Totals: **1,368 tests passed, 0 failed, 0 skipped, 0 errors** in the serial run (16 + 445 + 10 + 220 + 472 + 99 + 76 + 26 + 4 = 1,368 —
the 10 PostgreSQL tests are skipped in the normal CI run and executed here).

The existing "Worker tests" and "Correction approval tests" are inside run 2 (`test_monitoring.py` 13, `test_auto_correction.py` 11,
`test_phase1_controls.py` 5, `test_remediation_legal_approval.py` 8, `test_api_security.py` 22, `test_detection.py` 22,
`test_entry_correctness.py` 13, `test_bill_posting.py` 8, `test_bill_consistency.py` 5 — counts from the verbose log).

## What the passing suites do **not** prove

A green run is not a clean bill: `grep` shows that **17 deterministic rule codes appear in no test at all** (R-BAL-02, R-ACC-01/02,
R-SUB-01/02/03/04, R-VND-02/03, R-FY-01/02, R-SRC-01/02/03, R-REV-01/02/04). The audit probes exercise 15 of them and all 15 fire as designed on corrupted data;
`R-SUB-02` also raises false findings on real advance vouchers, `R-REV-01` is unreachable, and `R-SRC-03` was not run (see GAPS P1-04, P1-07, P1-08).

## Probe outputs (read-only, throw-away databases)

Probes 1 (SQLite, built through the real `AccountsService`, then corrupted by a direct write):

```
R-BAL-02 ['R-BAL-02']          R-SUB-01 ['R-SUB-01']          R-FY-01 ['R-FY-01']
R-ACC-01 ['R-ACC-01']          R-SUB-02 ['R-SUB-02']          R-FY-02 ['R-FY-02']
R-ACC-02 ['R-ACC-02']          R-SUB-03 ['R-SUB-03']          R-REV-02 ['R-REV-02']   R-REV-04 ['R-REV-04']
R-VND-01 ['R-VND-01']  R-VND-02 ['R-VND-02']  R-VND-03 ['R-SUB-01','R-VND-03']        R-SUB-04 ['R-SUB-04']
R-SRC-01 ['R-SRC-01']  R-SRC-02 (maintenance_bill, missing document) ['R-SRC-02']
R-SRC-02 for source_type=advance_allocation with a missing document   []     <-- not detected (P1-05)
Sundry Creditors line with no vendor tag                              []     <-- not detected (P1-06)
R-REV-01  unreachable: reversal_of_id is a foreign key; the database refuses a missing original (P1-08)
```

Probe 2 — real billing flow through the API (cycle → bills → payment of ₹6,000 against ₹5,000 due → next cycle issued), every
resulting voucher analysed by the agent:

```
VOUCHER online_payment    receipt [(cash 6000 Dr), (members_dues 5000 Cr, flat), (advance_maintenance 1000 Cr, flat)] -> ['R-SUB-02']
VOUCHER advance_allocation journal [(advance_maintenance 1000 Dr, flat), (members_dues 1000 Cr, flat)]               -> ['R-SUB-02']
SUMMARY: maintenance_bill ×6 → no findings; online_payment ×1 → R-SUB-02; advance_allocation ×1 → R-SUB-02
```

Probe 1 (worker / scan failure):

```
duplicate detector crashes on a real duplicate pair, drain():
  {'claimed': 2, 'done': 2, 'failed': 0}  event statuses ['done']  settings.last_error None  duplicate findings 0  last_monitored_at set
every compliance check crashes during a scan:
  open findings before 5 → after 0; auto-resolved as 'No longer detected by the compliance scan' 5; failed_checks ['boom']
```

Probe 3 (approval path):

```
approve with the duplicate detector crashing : 409 "no longer a duplicate" | proposal STALE | finding RESOLVED ("No longer a duplicate")
proposer approves own proposal               : 403 proposal_self_approval_refused (audited)
edit after the proposal                      : 409 | proposal STALE | proposal_stale audited
closed financial year                        : 409 | proposal FAILED | voucher not cancelled | proposal_failed audited
normal approval by a second administrator    : EXECUTED | duplicate cancelled, original kept | verification finding_cleared true
                                               audit: proposal_created, proposal_approved, proposal_verified
```

PostgreSQL end-to-end (S1–S6): 2 vouchers → 2 events; drain claimed 3, done 3, failed 0; one `R-DUP-02` finding with an auto-prepared
`cancel_voucher` proposal; society B sees 0 findings; cross-society approve → 404; stale approve → 409; double approve → 409;
voucher-maker approving the agent's correction → 403; 6 failed attempts → dead event, status `degraded`, 2 admins notified,
requeue → drained, acknowledge → `operational`, other society unaffected; compliance scan: 5 new findings, second scan stable, ids disjoint
between societies.

## Not run

* Flutter analyze/tests and the web build (CI only).
* Parking, developer-advance and amenity suites (not part of this audit's list; their posting lines were not traced).
* Any AI-model call (token-guarded paths run with the model disabled, as in CI).
* Load or concurrency beyond the two-worker claim test on PostgreSQL.
