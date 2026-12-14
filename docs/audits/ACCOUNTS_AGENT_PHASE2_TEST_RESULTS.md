# Accounts Agent — Phase 2 reliability fix: regression and PostgreSQL test results

All numbers are from runs made in this session on the working tree **after** the Phase 2 changes (2026-12-14). Everything ran **serially**
(one pytest process at a time; the suites share SQLite files), on throw-away databases only. PostgreSQL 16 was a local server on port
54329 (databases `agent_test`, `audit_e2e`), stopped and deleted afterwards. Flutter was not run and not changed.

## 1. Result summary

| # | Suite | Command argument | Result | Time |
|---|---|---|---|---|
| 1 | **New Phase 2 regression tests (SQLite)** | `tests/accounts_agent/test_phase2_reliability.py` | **17 passed** (standalone; one assertion of mine — a count of findings in the "other rules' findings are kept" test — had been too narrow on the first run and was corrected before this run) | 23 s |
| 1b | Same 17 tests against the **pre-fix** code (app changes stashed, tests kept) | same | **14 failed, 3 passed** — the 14 are the defects; the 3 that passed are the invariants that must not change (maker–checker first, stale check first, posting never interrupted) | 22 s |
| 2 | Accounts Agent, complete (PostgreSQL files deselected) | `tests/accounts_agent` | **462 passed** (445 existing + 17 new), 0 failed | 7 m 32 s |
| 3 | **PostgreSQL 16**: existing integration + new Phase 2 tests | `AGENT_TEST_PG_URL=… test_postgres_integration.py test_phase2_reliability_pg.py` | **17 passed** (10 existing + 7 new) | 24 s |
| 4 | Accounting | `tests/accounts` | **220 passed** | 4 m 48 s |
| 5 | Billing (incl. integration) | `tests/billing` | **472 passed** | 6 m 11 s |
| 6 | Vendor | `tests/vendor` | **99 passed** | 1 m 22 s |
| 7 | Share, payroll, fixed-deposit posting | `tests/shares tests/payroll tests/fd_register` | **76 passed** | 30 s |
| 8 | Notifications + health/migration checks | `tests/notifications tests/security/test_health_and_migrations.py` | **26 passed** | 12 s |
| 9 | PostgreSQL migrations | `alembic upgrade head` on an empty database; `alembic heads` | succeeded; single head `f3b5d7a9c1e4` (no migration was added) | — |
| 10 | PostgreSQL end-to-end scenarios S1–S6 (`docs/audit/accounts_agent_probes/e2e_pg.py`) | database `audit_e2e` | completed; results below | 12 s |

Totals (runs 2–8, serial): **1,372 passed, 0 failed, 0 skipped.** The existing suites are unchanged: 445 + 10 + 220 + 472 + 99 + 76 + 26 = 1,348
before, identical after; the difference is the 24 new tests.

## 2. The new regression tests and the requirement each one proves

SQLite file `test_phase2_reliability.py` (17) and PostgreSQL file `test_phase2_reliability_pg.py` (7).

| Required regression | SQLite test | PostgreSQL test |
|---|---|---|
| Detector exception during normal event processing | `test_a_crashing_detector_fails_the_event_instead_of_marking_it_done` — event `failed`, `attempts 1`, back-off, `last_monitored_at` not advanced, `last_error` visible in status | `test_pg_detector_failure_fails_the_event_retries_and_recovers` |
| Actual duplicate voucher with detector failure | `test_an_actual_duplicate_is_not_lost_when_its_detector_fails` — no finding and no "verified" while the rule is down; after recovery exactly one `R-DUP-02` | same PG test |
| Detector exception during correction approval | `test_a_crashing_detector_at_approval_applies_nothing_and_decides_nothing` — 503, voucher not cancelled | `test_pg_failed_verification_at_approval_changes_nothing_then_succeeds` |
| Existing finding preservation | `test_an_edit_whose_recheck_fails_closes_nothing_and_keeps_the_proposal` — finding stays `UNDER_REVIEW` | `test_pg_audit_history_only_grows_and_findings_are_kept` |
| Correction proposal preservation | same test (proposal stays `PENDING`, not `STALE`); approval test (proposal `PENDING`, not `STALE`/`FAILED`) | same two PG tests |
| Compliance scan detector failure | `test_a_partial_scan_keeps_every_finding_and_says_it_was_partial`, `test_a_partial_scan_is_visible_to_administrators` | `test_pg_partial_scan_keeps_findings_reports_and_recovers` |
| Multiple findings across a partially failed scan | the partial-scan test: ≥ 2 findings from different categories, 3 checks crash, **every** finding survives, checks that ran still report (`detected > 0`) | PG partial-scan test (same assertions) |
| Retry after transient detector failure | `test_a_transient_detector_failure_is_retried_and_then_verified` — first attempt fails, second succeeds, `attempts == 2`, one finding | PG detector-failure test |
| Dead-letter after retry exhaustion | `test_a_detector_that_never_recovers_ends_in_the_dead_letter_with_an_alert` — 6 attempts → `dead`, admin alert, status `degraded`, 6 audit rows; **scans:** `test_a_scan_that_keeps_failing_is_retried_then_parked_with_an_alert` | `test_pg_retry_exhaustion_is_dead_lettered_and_can_be_requeued`, `test_pg_scan_retry_is_parked_after_repeated_failures` |
| Successful verification after recovery | requeue → `done` → status `operational`; recovered approval → `EXECUTED`, `finding_cleared: true`; recovered scan → `complete`, `last_error` cleared | the same flows on PG |
| PostgreSQL integration | — | the 7 PG tests above (true transactions, rollbacks, `FOR UPDATE SKIP LOCKED` claiming), plus the 10 existing PG tests re-run green |
| Tenant isolation | `test_a_failure_in_one_society_never_touches_another`, `test_a_failed_scan_in_one_society_leaves_another_societys_scan_complete` | `test_pg_tenant_isolation_of_failures_audit_and_status` |
| Audit history | the edit test asserts the earlier audit sequence is an unchanged prefix of the later one; `detector_failed`, `verification_failed`, `compliance_scan_partial` rows are added; no `finding_auto_resolved` during a failure | `test_pg_audit_history_only_grows_and_findings_are_kept` |
| Maker–checker maintained | `test_maker_checker_still_comes_first_when_verification_is_failing` (403 while the detector is down); `test_a_stale_voucher_is_still_refused_as_stale_not_as_unverified` | the PG approval test (403 for the proposer, then the second administrator succeeds) |
| Agent failures never interrupt posting | `test_agent_detector_failures_never_interrupt_voucher_posting` (three rules crash; voucher posts, event waits `pending`, books untouched) | — |
| Post-correction re-check that cannot run | `test_post_correction_recheck_that_cannot_run_leaves_the_finding_open` | — |

## 3. Before / after evidence (same tests, old vs new code)

| Test (abridged) | Before the fix | After the fix |
|---|---|---|
| crashing detector, normal processing | event `done`, 0 findings, `last_error None` | event `failed`, retry scheduled, `last_error` set, nothing marked verified |
| duplicate + detector down | silent, no finding | no finding but event `failed`; after recovery 1 finding |
| partial findings kept + audited | no audit row | `detector_failed` row with rule names and findings kept |
| transient fault | event done on attempt 1, finding missed | attempt 1 `failed`, attempt 2 `done`, finding found once |
| never recovers | event `done` | `dead` after 6, alert, `degraded`, requeue works |
| edit while detector down | finding auto-resolved | finding and proposal untouched; resolved only after recovery |
| approval while detector down | 409, proposal `STALE`, finding `RESOLVED` | 503, proposal `PENDING`, finding open, `verification_failed` audited |
| post-correction re-check down | "issue no longer detected" | `verification_incomplete`, finding open |
| scan with failing checks | 5 open findings → 0 | all 5 kept, `status: partial`, `degraded`, alert, retry/park |
| tenant isolation | n/a | A fails, B verified normally |

(1b above: the 17-test file run against the pre-fix application code — 14 failed, 3 passed, as expected.)

## 4. PostgreSQL integration details

* Existing `test_postgres_integration.py`: **10 passed** (outbox atomic with the voucher, a broken agent table cannot abort a posting,
  two workers claim disjoint batches, scan end to end, row lock on approval, duplicate with vendor tag removed, wrong-flat receipt,
  maker–checker, dead-letter retry, auto-prepared correction).
* New `test_phase2_reliability_pg.py`: **7 passed** — detector failure/retry/recovery; retry exhaustion → dead → requeue → done;
  failed verification at approval changes nothing then succeeds, maker–checker still enforced; partial scan keeps findings, shows
  `degraded`, recovers; scan retries parked after 6; tenant isolation of failures, audit rows, status and notifications; audit history
  only grows and findings/proposals are preserved.
* End-to-end scenarios on a database built with `alembic upgrade head` (S1–S6), unchanged behaviour:

```
S1  2 vouchers → 2 events; drain claimed 3, done 3, failed 0; one R-DUP-02 finding, auto-prepared proposal; society B: 0 findings
S2  cross-society approve → 404
S3  voucher changed since the proposal → 409 "Nothing was applied"; second approve → 409
S4  6 failed attempts → dead; status degraded; requeue ok; drain → done; after acknowledge → operational; society B unaffected
S5  compliance scan {status: complete, checks 33, detected 5, new_findings 5, auto_resolved 0, auto_resolve_skipped false};
    second scan stable (7, 7); society ids disjoint
S6  the voucher's own maker approving the agent's correction → 403
```

## 5. Not run

Flutter analyze/tests/build (no Flutter change was made); parking, developer-advance and amenity suites (not touched);
AI-model calls; load tests.
