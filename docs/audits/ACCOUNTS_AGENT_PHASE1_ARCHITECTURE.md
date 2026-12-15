# Accounts Agent — Phase 1 correctness audit: architecture and execution flow

**Audit only.** No application code, migration, accounting entry or configuration was changed. Everything below is what the code
on `main` does today, read from the source and, where stated, observed by running it on throw-away databases.

| | |
|---|---|
| Audited tree | local branch `claude/share-capital-posting-1797245847` at `032415e`; its tree is **identical** to `origin/main` (`c132084`, "auto-post share capital and payroll (#404)"): `git rev-parse HEAD^{tree}` equals `origin/main^{tree}` (`9859e152…`). The local branch differs from `main` only by branch history (a merge commit instead of the squash). |
| Working tree | clean when the audit started; the only files this audit adds are the four reports in `docs/audits/` (uncommitted). Three probe test files were copied into `backend/tests/accounts_agent/` for a run and deleted afterwards. |
| Method | read the code; ran the existing suites; ran new read-only probes ([§ 6](#6-what-was-run)); ran a throw-away PostgreSQL 16 |

---

## 1. Modules and their jobs

```
backend/app/modules/
├─ accounts/            the books. AccountsService (the ONLY place a Voucher is built), chart of accounts,
│                       AccountPostings (automatic postings from other modules), reports, year closing
├─ billing/             maintenance bills, receipts, online payments, advance allocations → vouchers via AccountPostings
├─ vendor/              vendor invoices and payments → vouchers via AccountPostings
├─ shares/ payroll/ fd_register/ amenity/ parking/ …   other sources that post (share capital, payroll, FDs, deposits, fines)
└─ accounts_agent/      the agent (read-only on the books)
   ├─ models/agent.py        accounts_agent_{settings, learning_runs, patterns, events, findings, proposals, audit_logs,
   │                          ai_usage, ai_answers, worker_heartbeats}   (+ platform_ai_plans)
   ├─ legal/models.py        accounts_agent_{legal_profiles, legal_documents, legal_clauses, legal_rules, legal_reviews,
   │                          resolutions, budget_lines, compliance_items, vendor_bank_records, contract_reviews}
   ├─ services/outbox.py     SQLAlchemy after_flush listener → writes an event row in the SAME transaction as the voucher
   ├─ worker.py              separate process: claim → analyse → store findings → notify
   ├─ services/engine.py     Engine A (per voucher): DETERMINISTIC (16 validators) + STATISTICAL (9 detectors)
   ├─ legal/compliance.py    Engine B (society-wide daily scan): 23 CHECKS + 10 residential checks
   ├─ services/proposals.py  correction proposals, maker–checker, approval, stale protection, post-correction re-check
   ├─ services/notify.py     notifications through the app's NotificationService
   ├─ services/learning.py   learned history ("profile") that the statistical detectors use
   ├─ assist/                accounting skill (entry drafting), bye-law answers, notices, AI token guard
   └─ routes/                /api/v1/accounts-agent/* (status, findings, proposals, events, audit-logs, settings, learning)
                             + legal.py, assist.py, contracts.py
```

Counts taken from the running code: 16 deterministic validators, 9 statistical detectors, 23 + 10 compliance checks, 21 agent tables,
158 Alembic revisions of which 9 touch agent tables; one Alembic head. The agent API is registered in `app/api/__init__.py` (lines 47-50, 103-106).

## 2. End-to-end execution flow

```
 ┌────────────────────────── API process (FastAPI) ──────────────────────────┐        ┌──── worker process ────┐
 │ business event (bill issued, receipt, vendor payment, FD, payroll, manual  │        │ python -m …worker      │
 │ voucher, voucher edit/cancel/approve)                                      │        │                        │
 │      │                                                                     │        │                        │
 │      ▼   AccountPostings.run(hook, obj)  (savepoint; never fails caller)   │        │                        │
 │ AccountsService.build_voucher  → Voucher + VoucherEntry rows (flushed)     │        │                        │
 │      │                                                                     │        │                        │
 │      ▼   after_flush listener  (outbox.py, own SAVEPOINT, ON CONFLICT      │        │                        │
 │      │   DO NOTHING on idempotency_key, every error logged and swallowed)  │        │                        │
 │ accounts_agent_events row  status=pending  (voucher.created/edited/        │        │                        │
 │      │                                      cancelled/approval_changed/    │        │                        │
 │      ▼                                      reversed)                      │        │                        │
 │ COMMIT  → voucher + event durable together; ROLLBACK → both vanish         │        │                        │
 └────────────────────────────────────────────────────────────────────────────┘        │                        │
                                                                                        │ beat()  heartbeat row  │
 accounts_agent_events ───────────────────────────────────────────────────────────────▶ │ due_societies → learn  │
                                                                                        │ claim_batch (lease     │
                                                                                        │  120 s, SKIP LOCKED    │
                                                                                        │  on PostgreSQL, max 50)│
                                                                                        │      │                 │
                                                                                        │      ▼ process_event   │
                                                                                        │  load_voucher(society) │
                                                                                        │  analyse():            │
                                                                                        │   16 DETERMINISTIC     │
                                                                                        │   9  STATISTICAL       │
                                                                                        │   (each in try/except; │
                                                                                        │    a crash is logged   │
                                                                                        │    and SKIPPED)        │
                                                                                        │  store_findings()      │
                                                                                        │   unique dedupe key    │
                                                                                        │  event → done          │
                                                                                        │ error → _fail():       │
                                                                                        │  backoff 30 s·2ⁿ ≤ 1 h │
                                                                                        │  6 attempts → dead +   │
                                                                                        │  notify admins         │
                                                                                        │      ▼                 │
                                                                                        │ auto_prepare(): certain│
                                                                                        │  findings get a        │
                                                                                        │  proposal (nothing is  │
                                                                                        │  changed)              │
                                                                                        │ notify_findings()      │
                                                                                        │ hourly: maintenance(), │
                                                                                        │  scan_due()  (Engine B,│
                                                                                        │  once per society/24h) │
                                                                                        └────────────────────────┘
 Person (admin / committee) ── GET findings ── POST /findings/{id}/proposals ── POST /proposals/{id}/approve
        approve_proposal(): lock proposal → status PENDING? → maker–checker → lock voucher → fingerprint unchanged?
        → (cancel only) duplicate still holds? → AccountsService.cancel_manual_voucher / update_manual_voucher
        (closed-year lock, voucher revision, accounting audit) → commit → _verify(): re-run detectors, record result,
        notify. Every step writes accounts_agent_audit_logs.
```

## 3. Components in detail

| Component | File | Behaviour that matters for correctness |
|---|---|---|
| Outbox | `services/outbox.py` | Events: `voucher.created` (new Voucher), `.cancelled`, `.approval_changed`, `.edited` (`edited_at` changed), `.reversed`. Idempotency key `type:voucher:token`. Insert is in a savepoint so an agent-table problem can never abort a posting. |
| Claiming | `worker.claim_batch` | `status in (pending, failed)` and `next_attempt_at <= now`, or `processing` with an expired lease. `attempts` is incremented at **claim** time; more than 6 → `dead`. PostgreSQL uses `FOR UPDATE SKIP LOCKED`. |
| Processing | `engine.process_event` | Disabled monitoring → `skipped`. Voucher not found in **this society** → `skipped`. `voucher.cancelled` → closes the voucher's open findings and any twin duplicate finding. `voucher.created/edited/approval_changed` (not when rejected) → `analyse` + `store_findings`; an edit also resolves findings that no longer fire and re-checks the duplicate partner. `voucher.reversed` is not analysed (the reversal is itself a new voucher with its own `created` event). |
| Retry / dead letter | `worker._fail`, `event_recovery.py` | Exponential back-off; `dead` after 6 attempts, admins notified; an admin can requeue (max 3 times per event) or acknowledge with a note; both audited. |
| Heartbeat | `worker.beat`, `queries.worker_health` | Row per worker, written at the start of each pass; the dashboard shows healthy / stale (> 5 min) / never seen. |
| Engine A | `services/rules.py`, `phase2_checks.py`, `byelaw_checks.py`, `bill_checks.py`, `anomaly.py` | Deterministic validators raise *confirmed* or *suspected* findings; statistical detectors raise *informational* findings and run only when the learned history is sufficient. |
| Engine B | `legal/compliance.py::run_scan`, `legal/phase2_scan.py`, `legal/byelaw_scan.py` | Society-wide checks (budget, bye-laws, funds, GST/TDS dates, AGM, residential rules…), each in its own savepoint; results stored under the `SCAN:` key prefix; open scan findings that are not re-detected are auto-resolved. |
| Proposals | `services/proposals.py` | `cancel_voucher` (duplicates), `edit_voucher` (re-map a ledger), `source_review` (generated vouchers — acknowledge only), `remediation` (scan findings — acknowledge only, never executes). |
| Notifications | `services/notify.py` | Recipients = active users of the society holding the `admin_committee` permission; grouped; de-duplicated while an unread one exists; push for critical findings. |
| Accounting entry assistant | `assist/entries.py`, `assist/accounting_skill.py` | Drafts a voucher from a description; a saved draft is **always pending approval** (`keep_pending=True`). |

## 4. Automatic-posting map (business event → voucher)

`AccountPostings` hooks (file `accounts/services/postings.py`); each posts through `build_voucher`, carries `source_type`+`source_id`
(idempotent via `active_voucher`), is reversible, and records failures in `AccountingPostingErrorService`.

| Source | Hook | Voucher | Dr | Cr | `source_type` | Re-verified by `R-SRC` |
|---|---|---|---|---|---|---|
| Maintenance bill | `post_bill` | bill | Members' Dues (flat) | element ledgers, GST payable, interest on arrears, round-off | `maintenance_bill` | yes |
| Receipt | `post_receipt` | receipt | cash/bank | Members' Dues (flat) | `payment_receipt` | yes |
| Online payment | `post_online_payment` | receipt | cash/bank | Members' Dues (flat) + Advance Maintenance (flat) for the unapplied part | `online_payment` | yes |
| Advance set-off | `post_advance_allocation` | journal | Advance Maintenance (flat) | Members' Dues (flat) | `advance_allocation` | **no** |
| Amenity deposit / refund | `post_amenity_deposit*` | receipt / payment | cash/bank ↔ Amenity Deposits Held (and Amenities Income for the part kept) | | `amenity_deposit`, `amenity_deposit_refund` | **no** |
| Vendor invoice | `post_vendor_invoice` | purchase | expense (+ input GST) | Sundry Creditors (vendor) (+ TDS payable) | `vendor_invoice` | yes |
| Vendor payment | `post_vendor_payment` | payment | Sundry Creditors (vendor) | cash/bank | `vendor_payment` | yes |
| Share issue / refund | `post_share_issue/refund` | receipt / payment | cash/bank ↔ Share Capital | | `share_issue`, `share_refund` | yes |
| Payroll run / payment | `post_payroll_run`, `post_payroll_payment` | journal / payment | Salaries (+ employer PF/ESI) ↔ Salary/PF/ESI/TDS payable; Salary Payable ↔ cash/bank | | `payroll_run`, `payroll_payment` | run: yes; payment: **no** |
| Staff advance / waiver | `post_staff_advance*` | payment / journal | Advances ↔ bank; Salaries ↔ Advances | | `staff_advance`, `staff_advance_waiver` | yes |
| Fixed deposit | `post_fd`, `post_fd_interest`, `post_fd_close` | payment / receipt | FD ↔ bank; bank/TDS ↔ FD + interest | | `fd_principal`, `fd_interest`, `fd_close` | yes |
| Parking violation, developer-advance flows | various | | | | `parking_violation`, developer-advance sources | **no** |

## 5. Database

* Agent tables are listed in § 1. `accounts_agent_events` has a unique `idempotency_key`; `accounts_agent_findings` a unique
  `(society, dedupe_key)` style key (`dedupe_key`), so a retried or duplicated delivery cannot create a second finding.
* Foreign keys are enforced on SQLite in the test configuration (a probe tried to point a reversal at a non-existent voucher and the
  database refused: rule `R-REV-01` is therefore unreachable on a healthy database).
* PostgreSQL: `alembic upgrade head` from an empty database produced the schema without error (see the test-results report).

## 6. What was run

See `ACCOUNTS_AGENT_PHASE1_TEST_RESULTS.md` for the exact commands and numbers. The probes added by this audit
(`test_phase1_probes*.py`, kept in the scratchpad, not committed) cover every deterministic rule that the existing suite never references
by code, the worker failure modes, and the approval path.
