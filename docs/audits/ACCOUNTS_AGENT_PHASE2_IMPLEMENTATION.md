# Accounts Agent — Phase 2 reliability fix: implementation report

**Approved scope: P1-01, P1-02, P1-03 only.** Implemented and tested on the working tree of branch
`claude/share-capital-posting-1797245847` (tree identical to `origin/main` `c132084` before this work). **Nothing is committed or pushed.**
P1-04 to P1-12 are untouched (see `ACCOUNTS_AGENT_PHASE2_REMAINING_DEFECTS.md`). Test numbers are in
`ACCOUNTS_AGENT_PHASE2_TEST_RESULTS.md`. Phase 3 has not been started.

## 1. Root-cause analysis

The three defects have **one root cause: the agent's checks return a list of findings, and "the check did not run" is
indistinguishable from "the check ran and found nothing"** — both are an empty list.

```
 rule/detector raises  ──▶  caught, logged  ──▶  contributes NOTHING to the list
                                                    │
        the caller then reads "no drafts" as a clean result:
        P1-01  process_event  → event "done", settings.last_error = None, last_monitored_at = now
        P1-02  approve / _verify → "the duplicate is gone" → proposal STALE, finding RESOLVED, "no longer detected"
        P1-03  run_scan → live set lacks the failed check's keys → auto_resolve() closes its open findings;
               the scan is logged as a completed "compliance_scan"
```

Contributing causes found while investigating:

| # | Cause | Where |
|---|---|---|
| 1 | The failure is only a log line; no field, status or audit row carries it | `engine.analyse`, `compliance.run_scan` |
| 2 | Success is written unconditionally at the end of processing (`status=done`, `last_error=None`) | `engine.process_event` |
| 3 | "Absence of a finding" is used as evidence to **close** things (auto-resolve on edit, stale proposals, scan auto-resolve) | `engine.resolve_cleared`, `proposals._duplicate_still_holds/_verify`, `compliance.auto_resolve` |
| 4 | A scan with a failed check was stored under the same audit action as a good one, so the scheduler counted it as done for 24 hours and the status API could not tell the difference | `compliance.run_scan`, `worker.scan_due` |
| 5 | The retry and dead-letter machinery existed (exception → back-off → dead) but a swallowed exception never reached it | `worker._fail` |

## 2. Design: explicit success / failure / partial states

| Unit | Success | Failure | Partial failure |
|---|---|---|---|
| One voucher's analysis | `Analysis.complete == True` (new `Analysis` list subclass; `.failed == []`) | — | `Analysis.failed == [rule names]`; what the other rules found is kept |
| Monitoring event | `done` (only when every rule ran) | `failed` → retried with back-off → `dead` after 6 attempts (existing machinery now reached) | a failed event may already have stored findings from the working rules (kept, announced) |
| Correction approval | applies, then re-verifies | `503`, proposal stays `PENDING`, finding open, audited `verification_failed` | after an applied correction, an incomplete re-check is recorded as `verification_incomplete` with the failed rule names |
| Compliance scan | `status: complete`, audit `compliance_scan` | exception → logged, retried next pass | `status: partial`, audit `compliance_scan_partial`; nothing auto-resolved; admins notified; retried hourly; parked after 6 in a row |

Compatibility: `Analysis` *is* a `list`, so every existing caller and test that iterates `analyse()` works unchanged; only the code
that closes or resolves something now also asks `.complete`.

## 3. The fixes — before and after

### P1-01 — a crashing detector no longer yields a clean verification

| | Before | After |
|---|---|---|
| Event after a rule crashes | `done`, `last_error = None`, `last_monitored_at` set | `failed`, `attempts+1`, `next_attempt_at` in the future; `last_error = "DetectorFailure: verification incomplete; did not run: check_duplicates"`; `last_monitored_at` **not** advanced |
| Findings from the working rules | kept | kept, committed and announced |
| Trace | one ERROR log line | audit row `detector_failed` (rules, attempt, voucher, findings kept) on every attempt; settings `last_error` "verification incomplete: a check could not run; will retry"; status API shows it |
| Retry | none | back-off 30 s·2ⁿ; a transient fault recovers on the next attempt and the finding appears once |
| Persistent failure | invisible | dead event after 6 attempts, admin alert "monitoring job is failing", status `degraded`, admin can requeue/acknowledge (existing recovery) |
| Edit events | open findings closed by "No longer detected after the voucher was edited" even though a rule did not run | nothing closed while any rule failed; closed only after a complete re-check |

Code: `services/engine.py` (`Analysis`, `DetectorFailure`, `analyse`, `process_event`), `worker.py` (`run_once` handler, `_fail`).
Tests: `test_a_crashing_detector_fails_the_event…`, `test_an_actual_duplicate_is_not_lost…`, `test_what_the_other_rules_found_is_kept…`,
`test_a_transient_detector_failure_is_retried…`, `test_a_detector_that_never_recovers_ends_in_the_dead_letter…`,
`test_an_edit_whose_recheck_fails_closes_nothing…`, PG: `test_pg_detector_failure…`, `test_pg_retry_exhaustion…`.

### P1-02 — a crash at approval time no longer decides anything

| | Before | After |
|---|---|---|
| Approve while the duplicate rule crashes | HTTP 409 "no longer a duplicate"; proposal `STALE`; finding `RESOLVED` — though neither copy was cancelled | HTTP **503** "could not re-check … nothing was applied … try again"; proposal **`PENDING`**; finding unchanged; voucher untouched; audit `verification_failed` |
| After a correction, re-check cannot run | "Re-checked: the issue is no longer detected." / or "still detected" | `verification_incomplete: true`, `finding_cleared: null`, failed rule names; finding stays open; audit `proposal_verification_incomplete` |
| Maker–checker | enforced first | enforced first (unchanged): a proposer approving their own proposal still gets 403 even while verification is failing |
| Stale-voucher check | fingerprint first | unchanged; a really changed voucher is still `STALE` (409) |
| Recovery | n/a | once the check works the same proposal is approved normally and verified (`finding_cleared: true`) |

Code: `services/proposals.py` (`_duplicate_still_holds` now returns `True/False/None`, new `_refuse_unverified`, `_verify`).
Tests: `test_a_crashing_detector_at_approval_applies_nothing…`, `test_maker_checker_still_comes_first…`,
`test_a_stale_voucher_is_still_refused_as_stale…`, `test_post_correction_recheck_that_cannot_run…`, PG: `test_pg_failed_verification_at_approval…`.

### P1-03 — a failed compliance check no longer resolves findings or hides itself

| | Before | After |
|---|---|---|
| Findings when a check fails | every open finding not re-detected (including the failed check's) auto-resolved: 5 → 0 | **none** auto-resolved (`auto_resolved: 0`, `auto_resolve_skipped: true`); all findings and their history untouched; findings from the checks that ran are still stored |
| How the scan is recorded | `compliance_scan` (looks complete; next scan in 24 h) | `compliance_scan_partial`; `compliance_scan` only for a complete scan |
| Visibility | `failed_checks` buried in one audit row | `GET /status` → `compliance_scan {status, failed_checks, partial_attempts, last_complete_at, last_partial_at}`; `state: "degraded"`; `last_error: "compliance scan incomplete: N check(s) could not run; findings were left unchanged; will retry"`; admin notification "compliance scan incomplete"; manual scan response carries `status: partial` |
| Retry | in 24 h | at the next hourly pass; after 6 partial scans in a row it is parked until the next day with an alert "compliance scan keeps failing" |
| Recovery | n/a | the next complete scan resolves normally, clears `last_error` (only its own message) and the partial state |

Code: `legal/compliance.py` (`run_scan`, `_scan_error`, `SCAN_*`), `worker.py` (`scan_attempts`, `scan_due`), `services/notify.py`
(`notify_scan_incomplete`), `services/queries.py` (`scan_state`, `status`), `routes/legal.py` (manual scan alert).
Tests: `test_a_partial_scan_keeps_every_finding…` (≥ 2 findings from different checks, 3 checks crash, all survive),
`test_a_partial_scan_is_visible_to_administrators`, `test_a_scan_that_recovers…`, `test_a_scan_that_keeps_failing_is_retried_then_parked…`,
`test_a_failed_scan_in_one_society_leaves_another…`, PG: `test_pg_partial_scan…`, `test_pg_scan_retry_is_parked…`.

## 4. Requirement traceability

| # | Requirement | How it is met | Test evidence |
|---|---|---|---|
| 1 | Investigate the shared root cause | § 1 | — |
| 2 | Explicit success / failure / partial states | § 2 (`Analysis.complete/failed`, event `failed`, `status: partial`) | all new tests |
| 3 | Never convert detector exceptions into success | event not `done`; approval refuses; scan not "complete" | P1-01/02/03 tests |
| 4 | Never auto-resolve when verification fails | `resolve_cleared` only after a complete analysis; scan skips `auto_resolve` when partial | `…edit_whose_recheck_fails…`, `…partial_scan_keeps_every_finding…` |
| 5 | Never mark proposals stale solely because verification failed | `_duplicate_still_holds → None` → 503, PENDING; edit events do not run `resolve_cleared`/`_stale_pending_proposals` on failure | `…applies_nothing_and_decides_nothing`, `…edit_whose_recheck_fails…` |
| 6 | Preserve findings and audit history | nothing is closed or deleted on failure; audit rows only added; test asserts the earlier audit sequence is a prefix of the later one | `…edit_whose_recheck_fails…`, `test_pg_audit_history_only_grows…` |
| 7 | Failed scans visible to administrators | status API, `last_error`, `degraded`, notification, audit | `…visible_to_administrators`, `…parked_with_an_alert` |
| 8 | Retry and dead-letter | events: existing back-off/dead path now reached (6 attempts, alert, requeue); scans: hourly retry, parked after 6 | `…never_recovers_ends_in_the_dead_letter…`, `…keeps_failing_is_retried_then_parked…` |
| 9 | Maker–checker maintained | unchanged and asserted while verification fails | `…maker_checker_still_comes_first…` |
| 10 | Agent failures never interrupt voucher posting | posting never calls the analysis; asserted with three crashing rules | `test_agent_detector_failures_never_interrupt_voucher_posting` |

## 5. Changed-file inventory

Seven application files modified (177 insertions, 24 deletions), two test files added, two documents; **no migration, no Flutter, no
accounting/posting/voucher-generation file**.

| File | Change |
|---|---|
| `backend/app/modules/accounts_agent/services/engine.py` | `Analysis` (list + `.failed`/`.complete`), `DetectorFailure`; `analyse` records failed rules; `process_event` stores partial findings, audits `detector_failed`, raises instead of marking done |
| `backend/app/modules/accounts_agent/worker.py` | `DetectorFailure` branch in `run_once` (commit partial work, announce, fail the event); `_fail` message for incomplete verification; `scan_attempts`, `SCAN_MAX_PARTIAL`; `scan_due` retries partial scans, parks after 6, alerts |
| `backend/app/modules/accounts_agent/services/proposals.py` | `_duplicate_still_holds` tri-state; `_refuse_unverified` (503, audit, PENDING); `_verify` reports incomplete verification |
| `backend/app/modules/accounts_agent/legal/compliance.py` | `run_scan` partial state (skips `auto_resolve`, separate audit action, `status`), `_scan_error`, constants |
| `backend/app/modules/accounts_agent/services/queries.py` | `scan_state`; `status` adds `compliance_scan` and degrades when the last scan was partial |
| `backend/app/modules/accounts_agent/services/notify.py` | `notify_scan_incomplete` |
| `backend/app/modules/accounts_agent/routes/legal.py` | manual scan alerts administrators when partial |
| `backend/tests/accounts_agent/test_phase2_reliability.py` | **new** — 17 regression tests (SQLite) |
| `backend/tests/accounts_agent/test_phase2_reliability_pg.py` | **new** — 7 tests on PostgreSQL 16 (skipped unless `AGENT_TEST_PG_URL` is set, like the existing PG file) |
| `docs/CHANGELOG.md` | entry |
| `docs/audits/ACCOUNTS_AGENT_PHASE2_*.md` | these reports |

API addition (backward compatible): `GET /accounts-agent/status` gains `compliance_scan`; the manual scan response gains `status` and
`auto_resolve_skipped`. `state` can now also be `degraded` after a partial scan. The Flutter app ignores unknown fields and was not changed.

## 6. Scope check

* P1-04 … P1-12: not touched (`check_subledgers`, `SOURCE_MODELS`, reversal rules, maker–checker for human proposals, notification
  fallback, scan-notification labelling are as they were; the one structural change near P1-12 — `scan_due` — keeps its original single
  `try` so that behaviour is unchanged).
* Accounting posting rules, voucher generation, `AccountsService`, existing entries: not touched. No migration. No Flutter.
* No production data, configuration or service was accessed; PostgreSQL 16 was a throw-away local server (stopped and deleted afterwards).
* No commit, no push.

**Stopped here. Waiting for explicit approval before Phase 3.**
