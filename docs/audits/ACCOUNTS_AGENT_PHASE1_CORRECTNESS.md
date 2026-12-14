# Accounts Agent — Phase 1 correctness audit: findings by step

**Audit only — nothing in the application, schema or books was changed.** Status words: **VERIFIED** (read in the code *and* run, or run
end to end), **PARTIALLY VERIFIED** (works, with a stated gap), **FAILED** (run and it behaves wrongly), **NOT TESTED**.
"Run" means a test or probe that was actually executed in this audit; the numbers are in `ACCOUNTS_AGENT_PHASE1_TEST_RESULTS.md`.
The defect list with severities is in `ACCOUNTS_AGENT_PHASE1_GAPS.md` (defect ids `P1-01 …`).

**Bottom line.** The agent is sound where it matters most for the books — it cannot change them, posting never waits for it, the outbox
is atomic with the voucher, retries/dead-letter/heartbeat/maker–checker/stale protection all work. But it does **not** meet the
requirement that *a detector failure must not silently produce an apparently complete verification*: three places do exactly that
(P1-01, P1-02, P1-03), one confirmed-class rule raises false findings on ordinary advance receipts (P1-04), and five rule families
are not independently tested or not reachable (P1-05 to P1-08).

---

## Step 1 — Actual implementation

Described in `ACCOUNTS_AGENT_PHASE1_ARCHITECTURE.md`. Local branch `claude/share-capital-posting-1797245847` has the **same tree** as
`origin/main` (`9859e152…`); only the history differs (merge commit vs squash).

| Capability | Status |
|---|---|
| Module / endpoint / model / migration inventory | VERIFIED (code read; 16 deterministic + 9 statistical rules, 23 + 10 scan checks, 21 agent tables, one Alembic head `f3b5d7a9c1e4`, schema built on PostgreSQL 16) |
| Agent API permissions (read = manager and above, act = admin/committee) | VERIFIED (`test_api_security`, 22 run; routes read) |

## Step 2 — Automatic posting: event → voucher → entries → commit → agent event → verification → findings

| Source (hook) | Entries (Dr / Cr) read in code | Source link | Agent event | Agent verification | Status |
|---|---|---|---|---|---|
| Bill (`post_bill`) | Dr Members' Dues (flat) = bill total + penalty; Cr element ledgers, GST payable, interest on arrears; any difference to Round-off | `maintenance_bill` | created in the same flush | `R-BILL-01…05`, `R-SRC` | VERIFIED — 6 real bill vouchers produced **no** finding (probe 2) |
| Receipt / online payment (`_post_member_receipt`) | Dr cash/bank; Cr Members' Dues (flat) for the applied part; Cr Advance Maintenance (flat) for the unapplied part | `payment_receipt`, `online_payment` | yes | `R-SRC` yes | **FAILED for the unapplied part** — see P1-04 (false `R-SUB-02`) |
| Advance set-off (`post_advance_allocation`) | Dr Advance Maintenance (flat), Cr Members' Dues (flat) | `advance_allocation` | yes | `R-SRC` **not covered**; false `R-SUB-02` | **FAILED** — P1-04, P1-05 |
| Vendor invoice / payment | Dr expense (+input GST), Cr Sundry Creditors (vendor)(+TDS); payment Dr Sundry Creditors (vendor), Cr cash/bank | `vendor_invoice`, `vendor_payment` | yes | `R-SRC` yes | VERIFIED (vendor 99 passed) |
| Amenity deposit / refund | Dr cash/bank, Cr Amenity Deposits Held; refund reverses, kept part to Amenities Income | `amenity_deposit(_refund)` | yes | `R-SRC` **not covered** | PARTIALLY VERIFIED — P1-05 |
| Share issue / refund, payroll run / payment, staff advance / waiver, fixed deposits | as listed in the architecture report | per flow | yes | `R-SRC` yes except `payroll_payment` | VERIFIED (76 tests; `payroll_payment` not source-checked — P1-05) |
| Parking fine, developer-advance flows | not traced line by line | `parking_violation`, `developer_advance_*` | yes | `R-SRC` **not covered** | NOT TESTED by this audit (their own suites pass in the full-repo CI, not re-run here) |
| Commit atomicity | event row in the voucher's transaction; a rolled-back posting leaves no event | | | | VERIFIED — `test_event_is_created_with_the_voucher_in_the_same_transaction`, `test_rolled_back_transaction_creates_no_event`, and on PostgreSQL `test_postgres_integration` (10 passed) |
| An agent failure never stops a posting | | | | | VERIFIED — `test_agent_failure_never_interrupts_accounting`; PG: a broken agent table cannot abort a posting |

## Step 3 — Draft entry correctness (the accounting skill)

Run: `test_accounting_skill.py`, `test_entry_correctness.py` (in the 445-test agent run). Every treatment in the playbook is parametrised
(`test_every_entry_type_drafts_a_balanced_voucher_the_books_accept`: 21 entry types, `test_the_description_is_recognised`: 29 phrasings).

| Check | Result | Status |
|---|---|---|
| Transaction classification (asset vs expense, advance, deposit, refund, loan split, fund spend, FD, contra, journal, depreciation) | one named test each, all passed | VERIFIED |
| Correct debit/credit and ledger | the draft is built by `AccountsService` with `_manual_lines`, so cash/bank sides follow the voucher type; asserted per entry type | VERIFIED |
| Correct amount | loan instalment splits, GST/TDS clear liability, asserted | VERIFIED |
| Flat / vendor association | flat found from "A-101", "B 304", "flat 12"; a member's payment is handed to Billing, never booked as income; vendor bills settle oldest first | VERIFIED |
| Missing information | an unknown asset kind, an unreadable ledger, two equally likely types are **asked**, not guessed | VERIFIED |
| Balanced voucher | the books' own `_balanced` check; unbalanced vouchers are impossible through the service and raised as `R-BAL-01` if forced in | VERIFIED (see Step 4) |
| Pending approval | `entries.draft` calls `create_manual_voucher(..., keep_pending=True)`; asserted for every entry type (`test_accounting_skill.py:135`: `approval_status == "pending"`) | VERIFIED |
| Natural-language recognition outside the playbook | rule-based words; an AI model is optional and token-guarded | NOT TESTED beyond the suite (no model was called) |

## Step 4 — Verification correctness (what the agent detects)

Each rule was **triggered** on a valid voucher that was then corrupted by a direct database write (the situation these rules exist for).
The existing suite does not reference 17 of the deterministic rule codes at all (P1-07); the probes below close that evidence gap.

| Scenario asked | Rule | Run result | Status |
|---|---|---|---|
| Duplicate receipts | `R-RCP-DUP-05` (suspected, low) + existing tests | `test_phase2_detection` passed | VERIFIED |
| Duplicate payments | `R-DUP-01/02` (confirmed), `R-DUP-03/04` (suspected) | `test_detection` 22 passed; PG S1: duplicate → finding → auto-prepared proposal | VERIFIED |
| Wrong-flat allocation | `R-BILL-03` (posted to another flat than the bill), `R-SUB-02/03` | `test_bill_posting`, `test_bill_consistency` passed; probe `R-SUB-02`, `R-SUB-03` fired | VERIFIED |
| Incorrect ledger | `S-MAP-01` (vendor's usual ledger), `R-TYPE-01` | `test_detection` passed | VERIFIED |
| Invalid voucher | `R-BAL-01/02/03/04` | `R-BAL-02` fired in probe; 01/03/04 in suite | VERIFIED |
| Missing sub-ledger | `R-SUB-01` (Members' Dues line with no flat) fired; **Sundry Creditors line with no vendor: nothing fired** | probe | **PARTIALLY VERIFIED** — P1-06 |
| Incorrect financial year | `R-FY-01` (year ≠ date), `R-FY-02` (posted after the year closed) | both fired in probes | VERIFIED |
| Inactive ledger | `R-ACC-02` (on create/edit only) | fired | VERIFIED |
| Inactive / foreign vendor, vendor on a non-payment | `R-VND-02`, `R-VND-01`, `R-VND-03` | all fired | VERIFIED |
| Cross-society references | `R-ACC-01` (foreign ledger), `R-SUB-03` (foreign flat), `R-VND-01` (foreign vendor), `R-REV-02` (foreign reversal), `R-SRC-03` (foreign source); worker reads only the event's own society (`load_voucher` filters `society_id`) | `R-ACC-01`, `R-SUB-03`, `R-VND-01`, `R-REV-02` fired; PG S1 `findings_in_B = 0`, S5 ids disjoint; `R-SRC-03` read in code only | VERIFIED (R-SRC-03 NOT TESTED) |
| Source-document checks | `R-SRC-01` (no id), `R-SRC-02` (document gone) | both fired for `maintenance_bill`; **not for `advance_allocation`** | **PARTIALLY VERIFIED** — P1-05 |
| Reversal rules | `R-REV-02`, `R-REV-03`, `R-REV-04` fired; `R-REV-01` cannot occur (foreign key) | probe | VERIFIED / `R-REV-01` unreachable (P1-08) |
| **False positives** | 6 real bill vouchers: no finding. Real online payment with an advance, and real advance set-off: **`R-SUB-02` (a "confirmed" finding) on both** | probe 2 (real billing flow through the API) | **FAILED** — P1-04 |

## Step 5 — Correction correctness (approval workflow)

All run (`test_auto_correction` 11, `test_phase1_controls` 5, `test_remediation_legal_approval` 8, PG scenarios S2/S3/S6, probe 3).

| Control | Evidence | Status |
|---|---|---|
| Permissions | propose / approve / reject / review need admin or committee; read needs manager+; another society's proposal → 404 (PG S2) | VERIFIED |
| Maker–checker (human proposal) | proposer approving own proposal → 403, audited `proposal_self_approval_refused` (probe 3) | VERIFIED |
| Maker–checker (agent-prepared) | the voucher's creator / submitter / approver / editor is refused → 403 (PG S6, run on PostgreSQL); a different administrator's approval succeeded (probe 3) | VERIFIED |
| Maker–checker (human proposal, approver is the voucher's own maker) | not checked — the voucher-maker test applies only when the agent prepared the proposal (`created_by is None`) | PARTIALLY VERIFIED — P1-10 |
| Stale-voucher protection | edit after the proposal → 409, proposal `STALE`, nothing applied, audited `proposal_stale` (probe 3, PG S3) | VERIFIED |
| One-shot approval | second approve → 409 (PG S3) | VERIFIED |
| Duplicate no longer holds | a proposal to cancel a "duplicate" whose twin is already cancelled is refused as stale | VERIFIED (code + `test_auto_correction`) — but see P1-02 for the failure mode |
| Financial-year lock | cancelling a duplicate in a closed year → 409 from `assert_open`; proposal `FAILED`, voucher untouched, `proposal_failed` audited (probe 3) | VERIFIED as a *refusal*; the agent offers no reversal route (P1-09) |
| Reversal handling | `R-REV-02/03/04` detection run; the service's `void()` reverses in a closed year but the agent's proposal calls `cancel_manual_voucher` | PARTIALLY VERIFIED — P1-09 |
| Generated vouchers are never edited | `source_type` ≠ null → proposal type `source_review`, acknowledge only; `AccountsService._assert_manual` blocks any edit | VERIFIED |
| Successful correction | duplicate cancelled, original kept, `proposal_approved` + `proposal_verified` audited, result `finding_cleared: true` (probe 3) | VERIFIED |
| Audit log | every step above writes `accounts_agent_audit_logs`; accounting's own audit row written by the service | VERIFIED |

## Step 6 — Worker correctness

| Capability | Evidence | Status |
|---|---|---|
| Event creation (one per change, idempotent) | `test_duplicate_event_is_not_stored_twice`, `test_cancel_and_approval_changes_emit_events`, `test_re_approval_after_an_edit_is_a_new_event`; PG: 2 vouchers → 2 events | VERIFIED |
| Event claiming (leases, no double work) | `test_live_lease_is_respected`; PG: two workers claim disjoint batches (`SKIP LOCKED`) | VERIFIED |
| Processing, idempotent findings | `test_reprocessing_an_event_never_duplicates_findings` | VERIFIED |
| Crash recovery | `test_worker_restart_recovers_a_claimed_but_unfinished_event` | VERIFIED |
| Retry with back-off | `test_failed_job_is_retried_with_backoff_then_succeeds` | VERIFIED |
| Dead letter, admin notice, requeue, acknowledge | `test_event_is_parked_after_max_attempts_and_admins_notified`; PG S4 (status `degraded` → requeue → drain → ack → `operational`, other society unaffected) | VERIFIED |
| Heartbeat | `test_phase1_controls` (healthy / stale / never seen) | VERIFIED |
| Learning failure does not stop monitoring | `test_failed_learning_run_is_recorded_by_the_worker` | VERIFIED |
| **Detector-level exception → event "done" with no trace** | probe: duplicate detector crashes on a real duplicate pair → `drain` returns `done 2, failed 0`; both events `done`; `settings.last_error` is `None`; **zero duplicate findings**; `last_monitored_at` set | **FAILED — P1-01** |
| **Same crash during approval** | probe 3: the duplicate detector crashes while the admin approves the cancellation → HTTP 409 "no longer a duplicate", proposal `STALE`, **finding `RESOLVED`** | **FAILED — P1-02** |
| **Compliance scan: a failing check** | probe: all checks crash → 5 open findings become `RESOLVED` "No longer detected by the compliance scan"; the run is still recorded as a completed scan; the only trace is a field inside one audit-log row; nothing in the UI/API status or notifications | **FAILED — P1-03** |
| Compliance scan completion and scheduling | PG S5: scan 1 → 5 new findings, scan 2 stable, society B ids disjoint; `scan_due` runs once per society per 24 h | VERIFIED |
| Notification delivery | grouped, only this society's admins, de-duplicated (`test_notifications_are_grouped_and_only_to_this_societys_admins`); dead-letter alert to 2 admins (PG S4) | VERIFIED |
| Notification when nobody can receive it | a society with no active `admin_committee` user: `recipients()` is empty, `_send` returns 0 silently, including for the dead-letter alert | NOT TESTED (code read) — P1-11 |
| Scan notification failure is mislabelled | an exception in `notify_findings` is caught by the scan's own handler and logged as "compliance scan failed" although the scan committed | NOT TESTED (code read) — P1-12 |

## Detector-failure design (the requirement, restated)

What exists: `analyse()` wraps every rule in `try/except`, logs, and continues; `run_scan()` does the same per check and returns
`failed_checks` in its result. What is missing: a **record that the verification was incomplete**. Nothing is stored on the event, the
finding set, the settings (`last_error` is explicitly reset to `None` on success), the dashboard, or a notification; and on the
write side the missing output is treated as a *clean result* (an empty list closes findings, clears proposals and reports "issue no longer
detected"). The logs are the only evidence.

## Verdict by capability

| | |
|---|---|
| VERIFIED | outbox atomicity; society isolation on every agent read; claiming/leases/retry/dead-letter/requeue/ack; heartbeat; maker–checker (both kinds); stale protection; one-shot approval; audit trail; draft entries; the deterministic validators on their normal path; duplicate/wrong-ledger/wrong-flat/invalid-voucher/year/inactive/cross-society detection; PostgreSQL behaviour of all of the above |
| PARTIALLY VERIFIED | missing sub-ledger (vendor); source-document checks (5 source types uncovered); reversal handling in a closed year; maker–checker for a human proposal |
| FAILED | detector failure visibility (P1-01); approval-time detector failure (P1-02); compliance-scan failure handling (P1-03); false `R-SUB-02` on advance receipts and set-offs (P1-04) |
| NOT TESTED | AI-model paths; parking / developer-advance posting lines; `R-SRC-03` live; empty-recipient notification; notification-failure labelling |
