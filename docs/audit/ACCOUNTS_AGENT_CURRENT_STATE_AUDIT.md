# Accounts Agent — Current State Audit

**Audit date:** 14 Dec 2026 · **Code audited:** `main` at `481985e` (the audit branch adds only files under `docs/audit/`) ·
**Type:** audit only — no production code, schema, migration, posting or existing behaviour was changed, and **no production data was read or altered**.
**Builds on:** `docs/ACCOUNTS_AGENT_FUNCTIONAL_AUDIT.md` (20 Nov 2026) and `docs/ACCOUNTS_AGENT_REMEDIATION_REPORT.md`; this audit re-tests the current code rather than trusting either.

Companion documents (same folder): `ACCOUNTS_AGENT_ACCOUNTING_TEST_MATRIX.md`, `ACCOUNTS_AGENT_BYELAW_COMPLIANCE_MATRIX.md`,
`ACCOUNTS_AGENT_GAP_ANALYSIS.md` (the findings register, AA-01 … AA-14), `ACCOUNTS_AGENT_REMEDIATION_ROADMAP.md`.

## 1. Executive summary

* **The agent is real, safe by design and well tested.** On PostgreSQL 16 I watched an exact duplicate payment travel
  voucher → outbox → worker → finding (`R-DUP-02`, HIGH, confirmed) → auto-prepared correction → approval by a second person → cancellation → re-check → finding resolved,
  with a full audit trail. A stale voucher, a second approval and a cross-society approval were each refused (409, 409, 404). No Critical defect was found.
* **The one High item is operational, not code:** the repository's deployment files start the web server only. The monitoring worker
  (`python -m app.modules.accounts_agent.worker`) is declared only in `backend/Procfile`, which the root-based deploy does not use. If no separate worker service exists in
  Railway, nothing is analysed or scanned automatically (AA-01). I could not check production, so this is **unverified**, and the dashboard has no worker heartbeat that would reveal it (AA-02).
* **One control gap:** corrections the agent prepares itself skip maker–checker, so the person who entered a duplicate voucher can approve its cancellation (AA-09, shown live in scenario S6).
* **Detection gaps (Medium/Low), each reproduced:** large cash payments (AA-03), opening-balance changes (AA-04), journal credits to Members' Dues such as waivers (AA-05), duplicate manual receipts (AA-06), receipts without any reference (AA-07).
* **The bye-law matrix could not be completed against the adopted bye-laws, because that document is not available** to the app, the repository or this session (AA-08). I did not substitute the model bye-laws. Of the 10 clause groups you listed, 6 have no agent rule, 3 are partial and 1 (repair expenditure limits, 157) has working logic on an unverified figure.
* **Tests actually executed here:** see §6. Flutter tests and analysis could **not** be run here (no Flutter SDK); the only Flutter evidence is CI on `main`.

Capability classification used throughout: **IV** implemented and verified · **INV** implemented, not verified · **PI** partially implemented · **NI** not implemented · **NA** not applicable.

## 2. Architecture inventory

### 2.1 Entry points (69 HTTP endpoints, all under `/accounts-agent`)
| Router file | Endpoints | Purpose | Guard |
|---|---|---|---|
| `routes/accounts_agent.py` | 23 | status, dashboard, settings (get/put), AI usage, monitoring toggle, learning (status/run/history), findings (list/detail/review/history), proposals (create/list/detail/approve/reject), dead events (list/requeue/acknowledge), audit logs | read: `require_manager_above`; decide/change: `require_admin_committee` |
| `routes/legal.py` | 36 | legal profile, documents (upload/verify/clauses/file), rule registry (list/create/version/verify/applicable), legal reviews, resolutions, budgets, compliance scan/overview/calendar, recovery, assistant, ledger map | admin/committee; jurisdiction-wide law writable only by `require_platform_admin` |
| `routes/assist.py` | 5 | bye-law Q&A, entry treatments, **entry draft**, **entry record**, notice draft | manager-and-above (notices: admin/committee) |
| `routes/contracts.py` | 5 | contract/document review (upload, list, detail, PDF, delete) | admin/committee |

Non-HTTP entry points: the **worker** (`worker.py`: event loop, `--once`, `--scan`), the **outbox listener** (`services/outbox.py::install_outbox_listener`, an SQLAlchemy `after_flush` hook that writes an event in the same transaction as every voucher change), and the **optional LLM** layer (`assist/claude.py`, token-guarded, off unless the society's admin and plan allow it; it never receives a database session).

### 2.2 Rules and validators
* **Engine A — per-voucher rules** (`services/rules.py`, `anomaly.py`, `bill_checks.py`): `R-BAL-01…04`, `R-ACC-01/02`, `R-TYPE-01`, `R-SUB-01…04`, `R-VND-01…03`, `R-FY-01/02`, `R-SRC-01…03`, `R-REV-01…04`, `R-JRN-01`, `R-DUP-01…04`, `R-AMT-LIM-01`, `R-BILL-01…06`, statistical `S-AMT-01/02`, `S-FREQ-01`, `S-MAP-01`, `S-NAT-01/02`, `S-PAIR-01`, `S-REC-01/02`, `S-VND-01`, `S-JRN-02`, `S-BILLMOM-01…03`. Only the *confirmed validation failure* class is certain; statistical classes are advisory.
* **Engine B — compliance scan** (`legal/compliance.py::run_scan`): **30 checks** (23 in `CHECKS` + residential/ledger checks) producing `L-*` (legal) and `A-*` (accounting) findings: charges (interest, non-occupancy, apportionment), funds (rates, minimum collection, utilisation, balances), bills (integrity, allocation, interest), receipts/vendor invoices, resolutions and work orders, repair payments, vendor concentration, borrowing, transfer premium, budget, legal sources, statutory calendar, recovery; plus member-ledger reconciliation (`A-MAR-01/02`), unadjusted advances (`A-ADV-01/02`), vendor bank-account changes, ownership hand-over, parking reconciliation, ledger map.
* **Rule registry** (`legal/registry.py`, `legal/seed.py`): 32 seeded rules (statute, model and 2026-draft versions, effective-dated). None is marked verified.
* Total distinct rule codes in the code: **107**.

### 2.3 Automatic voucher pathways
Twelve automatic business pathways (bills, receipts, online payments, advance allocation, amenity deposits, vendor invoices and payments and their reversals, developer advance, recurring expenses, petty cash, bank reconciliation, year-end closing) — all **outside** the agent, in `accounts/services/postings.py` — plus two agent-initiated pathways (`entries/draft` creates a *pending manual voucher*; `entries/record` calls the normal billing/vendor services). Full table: test matrix §1–§2. Six money flows have **no** automatic posting (AA-10).

### 2.4 Background workers and scheduled scans
| Component | What it does | Where it runs |
|---|---|---|
| `worker.main` loop | claims events (`FOR UPDATE SKIP LOCKED`, leases, 50 per batch), runs Engine A, retries with back-off (30 s doubling to 1 h, dead after 6 attempts), notifies admins of dead events, auto-prepares corrections | **separate process**, not started by the repo's deploy files (AA-01) |
| `worker.maintenance` (hourly) | compacts processed events older than 30 days, prepares corrections for older confirmed findings | same process |
| `worker.scan_due` (24 h per society) / `--scan` | compliance scan for every society that is due | same process; a manual "scan now" endpoint also exists |
| learning refresh (24 h per society) | rolling 3-month baseline for statistical rules | same process |
| `automation/scheduler.py` | the web app's own in-process scheduler (10-minute jobs for other modules) | web process; does **not** run any agent code |

### 2.5 Correction and approval pathways
Findings → `create_proposal` (person) or `auto_prepare` (agent, only for confirmed validation failures, switchable per society) → `approve_proposal` / `reject_proposal`.
Executable actions: `cancel_voucher`, `edit_voucher` on **manual** vouchers only; `source_review` for auto-posted vouchers and `remediation` for scan findings are **acknowledge-only**. Guards: confirmation flag, stale fingerprint under a row lock, duplicate re-check, closed-year lock, maker–checker (AA-09), audit log, post-correction verification.

### 2.6 Tables and migrations
Agent tables (20): `accounts_agent_legal_profiles`, `_legal_documents`, `_legal_clauses`, `_legal_rules`, `_legal_reviews`, `_resolutions`, `_budget_lines`, `_compliance_items`, `_vendor_bank_records`, `_contract_reviews`, `_settings`, `_learning_runs`, `_patterns`, `_events`, `_findings`, `_proposals`, `_audit_logs`, `_ai_usage`, `_ai_answers`, and `platform_ai_plans`.
Agent migrations (8): `a1d2e3f4b5c6` (core), `c8f1e2d3a4b9` (legal), `d4e6f8a0b2c4` (vendor bank records), `d4f6b8c0e2a4` (AI token usage), `e2a4c6e8b0d3` (contract reviews), `e5a7c9d1f3b5` (AI by plan), `e5f7a9b1c3d5` (dead-event recovery), `e8a9c1d3f5b7` (auto-prepare).
**Verified on PostgreSQL 16:** `alembic upgrade head` from an empty database ran to the single head (`d6f8b0c2e4a7`) in about 5 s and created **220 tables**; `alembic heads` shows one head.

### 2.7 Permissions and society isolation
* Every agent table that is society-owned carries `society_id` (19 columns in `models/agent.py`; jurisdiction-wide law rows use `society_id IS NULL` and are readable by all, writable only by a platform admin).
* The society always comes from the authenticated user (`_sid`); naming another society is refused with *"You can only view or act on your own society's Accounts Agent data."*
* **Verified:** PG-E2E S2 (approve another society's proposal → 404), S5 (finding id sets of two societies disjoint; each society's scan/dashboard independent), S1 (no finding in society B from society A's vouchers); suites `test_api_security.py`, `test_legal_api_security.py`, `test_residential_checks.py`.
* Notifications go only to the society's own admin/committee (`notify.recipients`; PG-E2E: 2 for society A, 1 for society B).

## 3. How this audit was run (so it can be repeated)

| Item | Detail |
|---|---|
| Database | **throw-away only**: SQLite temp files (as CI) and a local PostgreSQL 16.15 server started for this audit on port 54329 with databases `audit_e2e` (built by `alembic upgrade head`) and `agent_test`. No real society, no production URL, no Railway access. The server was removed at the end. |
| Backend suites | `DATABASE_URL=sqlite:///./test_audit_<suite>.db SECRET_KEY=… python -m pytest -q -p no:cacheprovider tests/<suite>` — **one at a time** (the suites share one SQLite file; my first attempt overlapped a probe run and produced spurious errors, so I stopped it, discarded it and re-ran every suite from the start). |
| PostgreSQL integration | `AGENT_TEST_PG_URL=postgresql://postgres@localhost:54329/agent_test python -m pytest tests/accounts_agent/test_postgres_integration.py` |
| Probes | `docs/audit/accounts_agent_probes/test_audit_probes.py` — copy into `backend/tests/accounts_agent/` and run with the command above (`-s` to see the printed observations). |
| PG end-to-end | `docs/audit/accounts_agent_probes/e2e_pg.py`, output `e2e_pg_output.json`; run after `alembic upgrade head` with `DATABASE_URL` set to the throw-away PostgreSQL database and `PYTHONPATH=backend`. |
| Worker as a process | `python -m app.modules.accounts_agent.worker --once` and `--scan` against `audit_e2e`. |

## 4. Live operational verification (PostgreSQL, throw-away)

| Check | Result |
|---|---|
| Migrations | Single head, 220 tables, ~5 s (above) |
| Outbox written with the voucher | 2 vouchers → 2 events (`pending`), 0 for a rolled-back voucher (suite + `test_postgres_integration`) |
| Worker as a process | `--once`: started, drained, stopped, exit 0; `--scan`: ran, "compliance scans run: 0" (already scanned) |
| Drain | S1: 3 events claimed, 3 done, 1 finding, in 2 passes |
| Retry and dead-letter (a processing failure was simulated) | S4: attempts reached 6 → status `dead`; society state `degraded`; **4 notification rows (2 admins × 2 dead events)**; requeue → processed (`done`); after acknowledge → `operational`; society B unaffected |
| Last successful scan / idempotency | S5: scan 1 → 30 checks, 5 detected, 7 findings in total; scan 2 → still 7 (no duplicates) |
| Dashboard accuracy | S5: `findings_open` = HIGH 1 / MEDIUM 3 / LOW 2, consistent with the findings table |
| API error handling | stale → 409 with a plain message; double approval → 409; cross-society → 404; maker–checker refusal → 403 (suite) |
| Worker deployment in the real environment | **Not verified** (no production access) — AA-01 |
| Transactional-outbox backlog in production | **Not verified** — would be `select status,count(*) from accounts_agent_events group by 1` in production, which I did not run |

## 5. Capability classification

| Capability | Class | Basis |
|---|---|---|
| Transactional outbox, leases, retry, dead letter, requeue/acknowledge | **IV** | PG-E2E S1/S4, `test_postgres_integration`, suites |
| Worker deployment | **INV** | declared, not started by repo deploy files; production unchecked (AA-01) |
| Worker health / heartbeat | **PI** | backlog-based only (AA-02) |
| Engine A per-voucher rules | **IV** for the 11 rule families that are named in tests; **INV** for 35 codes never named in a test (AA-11) | suites |
| Duplicate detection (vendor payments) | **IV** | PG-E2E S1, suites |
| Duplicate detection (member receipts) | **PI** | AA-06, `A-RCP-DUP-01` has no test |
| Wrong-flat receipt | **IV** (advisory, at scan) | `A-MAR-01` test D-04 |
| Statistical anomaly rules | **IV** (informational only) | suites |
| Compliance scan (30 checks) | **IV** | PG-E2E S5, suites |
| Fund use / balance | **IV** | probe P06, suites |
| Cash/cheque threshold, opening balances, waivers/write-offs, year-end appropriation | **NI** / **PI** | AA-03, 04, 05, 12 |
| Proposals: stale, double, cross-society, verification, audit | **IV** | PG-E2E S2/S3 |
| Proposals: maker–checker | **PI** | person-made only (AA-09) |
| Financial-year lock on corrections | **INV** (service guard read and suite-tested; not run through a proposal) | test matrix §5 |
| Automatic corrections limited to confirmed failures | **IV** | code + suites + S1 |
| Bye-law compliance against the **adopted** bye-laws | **NI** | document unavailable (AA-08) |
| Contract / document review | **IV** | `test_contract_review.py` (10) |
| Flutter screens | **INV** here, **IV** in CI | CI only (AA-14) |

## 6. Test execution record

All figures below were **produced in this session** unless marked *CI*. Counts are pytest's own summary lines.

| Run | Command (abridged) | Result |
|---|---|---|
| Accounts Agent backend (complete `tests/accounts_agent`) | `pytest -q tests/accounts_agent` | **427 passed, 10 skipped** in 5 m 48 s. The 10 skips are `test_postgres_integration.py` (no `AGENT_TEST_PG_URL`), run next. |
| PostgreSQL 16 integration | `AGENT_TEST_PG_URL=… pytest tests/accounts_agent/test_postgres_integration.py` | **10 passed** in 7.8 s (outbox atomic with the voucher, broken agent table cannot abort a posting, two workers claim disjoint batches, scan end to end, row lock on approval, duplicate with vendor tag removed, wrong-flat receipt, maker–checker, dead-letter retry, auto-prepared correction) |
| Accounting module | `pytest -q tests/accounts` | **220 passed** in 4 m 03 s |
| Billing | `pytest -q tests/billing` | **472 passed** in 5 m 09 s |
| Vendor | `pytest -q tests/vendor` | **99 passed** in 1 m 10 s |
| Audit probes | `pytest -s test_audit_probes.py` | **8 passed** (chart-key listing + P01–P07). My first draft of P01 asserted "no finding"; the observed `R-AMT-LIM-01` advisory made it fail, so I corrected the assertion to the observed behaviour and re-ran |
| PG end-to-end scenarios | `e2e_pg.py` | S1–S6 completed; every result is in `e2e_pg_output.json` |
| Flutter analysis / Flutter tests | not run here | **Not run: no Flutter/Dart SDK in this environment.** *CI on `main`, run 49133235694 (not by me):* analyze success (585 info items, none fatal), `flutter test` **1,243 passed**, web release build success. The agent has 5 test files in `mobile/test/`. |
| CI backend on `main` (*CI*, not by me) | — | 2,891 passed, 1 skipped (run 49133235702) |

## 7. Notes and limits of this audit
* **Production untouched and unread:** worker deployment, outbox backlog and the last real scan/notification are therefore *unverified*.
* **Adopted bye-laws unavailable:** the bye-law matrix records this explicitly rather than guessing.
* **Statutory requirements are not asserted.** Every legal point is labelled as needing professional verification where interpretation is involved.
* The earlier audit's defects D-01…D-20 were fixed; their regression tests passed in the accounts_agent run above.
* Probes assert *today's* behaviour so a later fix is visible; they are not requirements.

## 8. Files added by this audit (documentation only)
`docs/audit/ACCOUNTS_AGENT_*.md` (5 files) and `docs/audit/accounts_agent_probes/` (`test_audit_probes.py`, `e2e_pg.py`, `e2e_pg_output.json`, `README.md`). No file under `backend/app`, `backend/alembic` or `mobile/lib` was touched.
