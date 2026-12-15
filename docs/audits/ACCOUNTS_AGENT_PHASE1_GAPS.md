# Accounts Agent — Phase 1 correctness audit: defects and gaps

**Audit only. No fix has been made; nothing here is approved for implementation.** Severity: **Critical** (books or money wrong, or a
control silently off) · **High** (a stated requirement fails silently) · **Medium** (wrong or missing finding, no harm to the books) ·
**Low** (design, polish, dead code). "Evidence" names the executed test or probe (see `…_TEST_RESULTS.md`); "code read" means it was
read but not run, and is marked as such.

No **Critical** defect was found: the agent cannot change the books on its own, every correction needs a second authorised person, and the
outbox/posting path is atomic. Three **High** defects share one root cause — *a failure is treated as "nothing found"*.

## Summary

| Id | Severity | Defect | Status of evidence |
|---|---|---|---|
| P1-01 | **High** | A crashing detector leaves an event `done` with no trace; the verification looks complete | probe, run |
| P1-02 | **High** | The same crash at approval time reports "no longer a duplicate", marks the proposal stale and resolves the finding | probe, run |
| P1-03 | **High** | A failing compliance check silently **resolves its open findings**; the scan is recorded as complete | probe, run |
| P1-04 | Medium | `R-SUB-02` ("flat on the wrong ledger", *confirmed* class) fires on every advance receipt and every advance set-off | real billing flow, run |
| P1-05 | Medium | Source-document check does not cover five source types | probe, run |
| P1-06 | Medium | A Sundry Creditors line with no vendor is not detected (missing sub-ledger) | probe, run |
| P1-07 | Medium | 17 deterministic rule codes are referenced by no test | grep + probes |
| P1-08 | Low | `R-REV-01` cannot fire (foreign key) | probe, run |
| P1-09 | Low | Duplicate in a closed year: approval fails; the agent offers no reversal route | probe, run |
| P1-10 | Low | Maker–checker: a human proposal can be approved by the voucher's own maker | code read |
| P1-11 | Low | No fallback when a society has no one who can receive notifications (including the dead-letter alert) | code read |
| P1-12 | Low | A notification error after a successful scan is logged as "compliance scan failed" | code read |

---

## P1-01 — Detector failure is invisible (High)

* **File / function:** `backend/app/modules/accounts_agent/services/engine.py::analyse` (lines 57-67) and `::process_event` (lines 230-231).
* **Actual implementation:** every deterministic rule and statistical detector runs in `try/except Exception: logger.exception(...)` and
  continues. The caller cannot tell that a rule did not run. `process_event` then sets `event.status="done"` and
  `settings.last_error=None`, `settings.last_monitored_at=now`.
* **Expected behaviour:** a detector that did not run means the voucher was **not fully verified**. That must be recorded (on the event or
  the voucher's verification record), shown on the dashboard status, retried, and alert the administrators — and never reported as
  "monitored OK".
* **Reproduction:** two payments with the same date, amount, ledgers and reference (a confirmed duplicate); make
  `check_duplicates` raise; run the worker. Observed: `drain → claimed 2, done 2, failed 0`, both events `done`, `last_error None`,
  `last_monitored_at` set, **0 duplicate findings**. The only trace is an ERROR line in the process log.
* **Test evidence:** probe `test_s6_a_crashing_detector_leaves_a_clean_looking_verification` (passes by asserting the silent behaviour).
  No existing test covers a detector exception: `test_monitoring` covers a failing *event*, not a failing *rule*.
* **Recommended correction:** make `analyse` return the drafts **and** the names of rules that failed; if any failed, store a
  `detector_failed` record (audit log + event `last_error` + `settings.last_error`), set the event to `failed` so it retries with back-off,
  and after the maximum attempts move it to `dead` (which already raises the admin alert and the "degraded" status). Add a test per
  detector class.

## P1-02 — A detector crash at approval time resolves a genuine duplicate (High)

* **File / function:** `services/proposals.py::approve_proposal` (line 327) → `_duplicate_still_holds` (line 403) and `_verify` (line 410), both of which call `engine.analyse` and treat its result as truth.
* **Actual implementation:** `_duplicate_still_holds` returns `finding.dedupe_key in {keys from analyse()}`; if the duplicate detector
  crashes, the set is empty, the answer is "no longer a duplicate", the proposal is marked `STALE` and **the finding is set `RESOLVED`**
  with the note "No longer a duplicate: the other copy was cancelled". `_verify` would equally report "the issue is no longer detected".
* **Expected behaviour:** when verification cannot run, refuse to decide: leave the proposal pending and the finding open, and tell the
  approver that the re-check failed.
* **Reproduction:** build the duplicate finding and its proposal, make `check_duplicates` raise, approve as a second administrator.
  Observed: HTTP 409 "This voucher is no longer a duplicate (its other copy was already cancelled)", proposal `STALE`, finding `RESOLVED` — although neither copy was cancelled.
* **Test evidence:** probe `test_approval_time_detector_crash_marks_the_duplicate_as_no_longer_a_duplicate`.
* **Recommended correction:** share the P1-01 mechanism (a result object that carries the failed-rule list) and make both callers raise/return "could not verify" when it is non-empty.

## P1-03 — A failing compliance check resolves its own open findings (High)

* **File / function:** `legal/compliance.py::run_scan` (lines 1187-1208) and `::auto_resolve` (line 1252); caller `worker.py::scan_due`.
* **Actual implementation:** each check runs in a savepoint; a failing one is logged and its name goes into `failed_checks`. The scan then
  stores the drafts of the checks that ran and calls `auto_resolve`, which closes every open `SCAN:` finding **not** in the live set —
  including all findings that belong to the check that failed. The scan is recorded as `compliance_scan` (so the next one is a day away);
  `failed_checks` appears only inside that audit-log row's JSON and in the response of a manually requested scan (`routes/legal.py:609`); `grep` finds no other use in the backend or the Flutter app, so the daily scan's failures are not shown anywhere.
* **Expected behaviour:** findings of a check that did not run must stay as they were; the scan must be reported as **partial** on the
  dashboard and in a notification; and it should be retried soon, not in 24 hours.
* **Reproduction:** run a scan that raises 5 findings; make every check raise; scan again. Observed: open findings 5 → 0, all
  "No longer detected by the compliance scan"; `failed_checks == ['boom']`.
* **Test evidence:** probe `test_s6_a_crashing_compliance_check_resolves_its_open_findings`. `test_legal_compliance` has no failing-check test.
* **Recommended correction:** record which rule codes each check owns; exclude the failed checks' keys from `auto_resolve`; store a scan
  status (`complete` / `partial`), expose it in `/status`, notify admins, and let `scan_due` re-run a partial scan after about an hour.

## P1-04 — False "confirmed" finding on advance receipts and set-offs (Medium)

* **File / function:** `services/rules.py::check_subledgers` (line 124; the rule at line 146).
* **Actual implementation:** `R-SUB-02` (class `confirmed_validation_failure`, MEDIUM, confidence 0.95) fires for any line that
  carries a flat on a ledger other than Members' Dues. The billing module legitimately tags the **Advance Maintenance** ledger with the
  flat: `postings.py::_post_member_receipt` (unapplied part of a payment) and `post_advance_allocation`.
* **Expected behaviour:** a posting the application itself makes through the standard hooks must not be reported as an error.
* **Reproduction:** real API flow: pay ₹6,000 against ₹5,000 due (₹1,000 advance), issue the next cycle (the advance is set off). Both
  vouchers (`online_payment`, `advance_allocation`) raise `R-SUB-02`; the six bill vouchers raise nothing.
* **Test evidence:** probe 2 (`test_real_flow_vouchers_raise_no_false_confirmed_findings`). By code (not run): because the class is "confirmed", `proposals.auto_prepare` would also prepare a `source_review` proposal and send a "correction ready" notification for each — alert fatigue on a normal operation.
* **Recommended correction:** allow a flat tag on the Advance Maintenance ledger (and on any other ledger the postings hooks tag by design); add a regression test using the billing flow above.

## P1-05 — Source-document verification covers only some source types (Medium)

* **File / function:** `services/rules.py::SOURCE_MODELS` (line 22) used by `check_integrity` (line 183).
* **Actual implementation:** `R-SRC-02/03` (source missing / foreign) run only for types in the map: bill, receipt, online payment, vendor
  invoice/payment, share, payroll run, staff advance/waiver, FD. `advance_allocation`, `amenity_deposit`, `amenity_deposit_refund`,
  `parking_violation`, `payroll_payment` and the developer-advance sources are posted automatically but never re-checked against their document.
* **Expected behaviour:** every automatic voucher can be traced to a live source in the same society.
* **Reproduction:** a voucher with `source_type="advance_allocation"` and a random `source_id`: no finding. The same voucher as
  `maintenance_bill`: `R-SRC-02`.
* **Test evidence:** probe `test_s2_source_document_checks_R_SRC`.
* **Recommended correction:** add the missing models (`payroll_payment` has a derived id and needs a different check — e.g. verify its run);
  make the rule list the posting-hook sources from one table so a new hook cannot be forgotten.

## P1-06 — Missing vendor sub-ledger is not detected (Medium)

* **File / function:** `services/rules.py::check_subledgers`.
* **Actual implementation:** the rules check a flat on Members' Dues (`R-SUB-01`) and a vendor on the wrong ledger (`R-SUB-04`), but nothing
  requires a **vendor** on a Sundry Creditors line.
* **Expected behaviour:** the Sundry Creditors control ledger must reconcile to vendors; a line without one breaks the vendor sub-ledger.
* **Reproduction:** manual payment Dr Sundry Creditors / Cr Bank, no vendor: no finding of any rule.
* **Test evidence:** probe `test_s4_missing_subledger_sundry_creditors_without_vendor`.
* **Recommended correction:** add `R-SUB-05` (Sundry Creditors line without a vendor), as `R-SUB-01` does for flats.

## P1-07 — 17 deterministic rule codes have no test (Medium)

* **File / function:** `backend/tests/accounts_agent/` (all files).
* **Actual implementation:** `grep -r` finds no reference to R-BAL-02, R-ACC-01/02, R-SUB-01/02/03/04, R-VND-02/03, R-FY-01/02,
  R-SRC-01/02/03, R-REV-01/02/04 in any test. The suite therefore stayed green while P1-04 existed.
* **Expected behaviour:** each rule has at least one positive and one negative test (and, for the ones that use posting hooks, a real-flow negative test).
* **Test evidence:** grep; the audit probes fire 15 of them as designed.
* **Recommended correction:** adopt the probe files as tests (after review) and add the negative real-flow case from P1-04.

## P1-08 — `R-REV-01` is unreachable (Low)

* **File / function:** `services/rules.py::check_reversal`.
* **Actual implementation:** `R-REV-01` fires when `reversal_of_id` points at a voucher that does not exist; `vouchers.reversal_of_id` is a foreign key, so the database refuses that state.
* **Expected behaviour:** no dead rules; or the rule documented as defence in depth.
* **Reproduction:** setting `reversal_of_id` to a random uuid → `IntegrityError: FOREIGN KEY constraint failed`.
* **Test evidence:** probe (`test_s4_reversal_rules`, the failed first attempt and its correction).
* **Recommended correction:** keep as defence in depth and say so in its text, or remove.

## P1-09 — A duplicate in a closed year cannot be corrected by the agent (Low)

* **File / function:** `services/proposals.py::approve_proposal` (calls `cancel_manual_voucher`); `accounts/services/accounts_service.py::cancel_manual_voucher` (line 908, `assert_open`) vs `::void` (line 901, reverses in a closed year).
* **Actual implementation:** approving the cancellation of a manual duplicate whose year is closed ends with HTTP 409, proposal `FAILED`, `proposal_failed` audited; the voucher is untouched. The books' own `void()` can reverse in the open year, but the agent does not use it.
* **Expected behaviour:** either an explicit "reverse in the open year" proposal type, or the proposal text says clearly that a closed-year duplicate needs the reopen/reversal route.
* **Test evidence:** probe `test_approval_in_a_closed_year_fails_and_is_audited`.
* **Recommended correction:** a `reverse_voucher` action using `AccountsService.reverse`, still maker–checker approved.

## P1-10 — Maker–checker gap for human proposals (Low)

* **File / function:** `services/proposals.py::assert_maker_checker` (line 304).
* **Actual implementation:** the "voucher's own maker may not approve" check (`_assert_not_voucher_maker`) applies only when the agent prepared the proposal (`created_by is None`). If a person asks for the correction, only "proposer ≠ approver" is enforced, so the person who created the voucher may approve the correction of their own voucher.
* **Expected behaviour:** the same rule for both paths.
* **Evidence:** code read; not run.
* **Recommended correction:** call `_assert_not_voucher_maker` in both branches.

## P1-11 — No notification fallback (Low)

* **File / function:** `services/notify.py::recipients` (line 20), `::_send` (line 30).
* **Actual implementation:** recipients are active users holding the `admin_committee` permission. With none, nothing is sent and nothing is recorded — including `notify_job_failure`.
* **Expected behaviour:** a recorded "nobody to notify" on the dashboard, or a fall-back to the society's primary admin / platform operations.
* **Evidence:** code read; not run. (Normal societies always have an admin; the dashboard's "degraded" status still shows dead events.)
* **Recommended correction:** write an audit row and show it in `/status` when a notification had no recipient.

## P1-12 — Misleading log after a notification error (Low)

* **File / function:** `worker.py::scan_due` (lines 223-231).
* **Actual implementation:** `notify.notify_findings` is inside the same `try` as the scan; if it raises after the scan has committed, the message is "compliance scan failed" and the transaction is rolled back (nothing new to roll back).
* **Expected behaviour:** a notification failure is reported as such.
* **Evidence:** code read; not run.
* **Recommended correction:** move the notification into its own `try`.

---

## What worked (no defect found)

Outbox atomic with the voucher and idempotent; agent failure cannot stop a posting; society isolation on every read, on the worker and
in every proposal path (PostgreSQL scenarios: society B saw 0 findings; cross-society approval → 404); leases, retry with back-off,
dead-letter, requeue/acknowledge and the "degraded/operational" status; heartbeat; one-shot approval; stale-voucher protection; proposals
never touch generated vouchers; every approval step audited; draft entries always pending and balanced; PostgreSQL migrations build the
whole schema to a single head.

## Suggested order if you approve any fixing (not started)

1. P1-01, P1-02, P1-03 together (one "verification result" object; the High items; mostly worker/engine code and tests).
2. P1-04 (one-line rule exemption + real-flow regression test) with P1-07 (tests for the other 16 rule codes).
3. P1-05, P1-06 (rules).
4. P1-09 to P1-12 (design/polish).

Nothing above has been implemented. **Waiting for your approval** — say which items to take (all, or a subset), and whether the three High
items should be one change or three.
