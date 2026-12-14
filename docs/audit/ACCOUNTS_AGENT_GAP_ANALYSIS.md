# Accounts Agent — Gap Analysis (findings register)

**Audit date:** 14 Dec 2026 · audit only: **no fix has been implemented** and no production code, schema, migration or posting was changed.
Companion documents: `ACCOUNTS_AGENT_CURRENT_STATE_AUDIT.md`, `ACCOUNTS_AGENT_ACCOUNTING_TEST_MATRIX.md`,
`ACCOUNTS_AGENT_BYELAW_COMPLIANCE_MATRIX.md`, `ACCOUNTS_AGENT_REMEDIATION_ROADMAP.md`.

**Severity scale** — *Critical:* corrupts books, leaks another society's data or bypasses an approval · *High:* the agent silently does not
do its main job, or a control can be bypassed in normal use · *Medium:* a real control or detection is missing · *Low:* narrow or advisory ·
*Info:* a limit of this audit or a design observation.

**Result of looking for Critical defects:** none found. Cross-society access was refused in every case tried (PG-E2E S2, S5; suites).

Reproduction commands assume the test setup in the current-state audit §3 (`PROBE` = `docs/audit/accounts_agent_probes/test_audit_probes.py`,
copied into `backend/tests/accounts_agent/` to run; `PG-E2E` = `docs/audit/accounts_agent_probes/e2e_pg.py` against a throw-away PostgreSQL 16 database).

## Summary

| ID | Severity | Gap | Status of the capability |
|---|---|---|---|
| AA-01 | **High** | The monitoring worker is not started by the repository's deployment configuration (production not checked) | Implemented, deployment unverified |
| AA-02 | Medium | No worker heartbeat: an idle society with a dead worker reads "operational" | Partially implemented |
| AA-03 | Medium | No cash-payment / cheque-threshold control (bye-law 145 topic) | Not implemented |
| AA-04 | Medium | Opening balances are never examined | Not implemented |
| AA-05 | Medium | Journal credits to Members' Dues (waivers, write-offs) need no authority and are only indirectly flagged | Partially implemented |
| AA-06 | Low | Duplicate manual member receipts (different references) are not flagged | Partially implemented |
| AA-07 | Low | Manual receipts/payments with no reference or narration raise no "missing support" finding | Partially implemented |
| AA-08 | Medium | The society's adopted bye-laws are not loaded; no rule is bound to an adopted clause number | Not implemented / unverified |
| AA-09 | Medium | Agent-prepared corrections skip maker–checker: the voucher's own maker can approve the cancellation of it | Partially implemented |
| AA-10 | Medium | No automatic posting for payroll, levy, share capital, FD register, parking fines; depreciation is manual — the agent cannot see them | Not implemented |
| AA-11 | Low | 35 of 107 rule codes are never named in any test | Implemented but not verified |
| AA-12 | Medium | Year-end finalisation, Reserve-Fund appropriation and write-off approval are not checked (clauses 146, 148, 149–150) | Not implemented |
| AA-13 | Low | The emergency-repair exemption is not modelled (possible false "approval missing") | Partially implemented |
| AA-14 | Info | Flutter tests and analysis could not be run in this environment | Verification limit |

---

## AA-01 — Monitoring worker is not started by the deployment configuration · **High**
* **Files / function:** `Procfile` (root), `railway.json`, `start.sh`, `backend/Procfile`; `backend/app/modules/accounts_agent/worker.py::main`
* **Evidence:** the root `Procfile` is `web: bash /app/start.sh`; `railway.json` `startCommand` is `bash /app/start.sh`; `start.sh` only runs migrations and `uvicorn … --workers 1`.
  The only place the worker is declared is `backend/Procfile` (`accounts_agent_worker: python -m app.modules.accounts_agent.worker`), but the build
  is `nixpacks.toml` at the repository root and `start.sh` does `cd /app/backend`, i.e. the service root is the repo root, so `backend/Procfile` is not the file in use.
  Nothing in `backend/app` imports the worker (the in-process scheduler `automation/scheduler.py` does not call it).
* **Consequence (if no second service exists):** outbox events are written but never processed — no per-voucher findings, no auto-prepared corrections, no
  notifications, no daily compliance scan and no learning refresh. Manual "Scan now" and the assistant/entry features keep working, which hides the problem.
* **Not verified:** whether a second Railway service already runs the worker. **Production was not inspected** (restriction of this audit).
* **Reproduce:** `grep -n worker Procfile railway.json start.sh nixpacks.toml` → no match; `cat backend/Procfile`.
  Prove the behaviour on a test DB: post a voucher with no worker running, `select status,count(*) from accounts_agent_events group by 1` → `pending` forever; `python -m app.modules.accounts_agent.worker --once` then processes it (PG-E2E CLI run: `drained`, exit 0).
* **Recommended fix:** confirm in Railway that a second service with start command `python -m app.modules.accounts_agent.worker` (same image, same `DATABASE_URL`) exists and is healthy; if not, create it. Record it in `docs/RAILWAY_SETUP.md`. Add the heartbeat in AA-02 so this can never be silent again.

## AA-02 — No worker heartbeat; "operational" can mean "nothing is running" · **Medium**
* **File / function:** `services/queries.py::status` (`DELAY_AFTER = 5 min`)
* **Evidence:** state is derived only from events: `disabled` / `degraded` (unacknowledged dead events) / `delayed` (oldest pending older than 5 min) / `operational`.
  There is no record of when a worker last polled, and `settings.last_monitored_at` only changes when something is processed. With no pending events the state is `operational` whether or not a worker exists.
* **Reproduce:** with no worker, `GET /accounts-agent/status` on a society with no recent vouchers → `operational`; post one voucher and wait 5 minutes → `delayed`.
* **Fix:** add a `last_seen_at` row/column written by the worker loop each pass and by `drain`; report `worker: stale|healthy|never_seen` and show it on the dashboard; alert admins (once) when stale for > N minutes.

## AA-03 — No cash-payment or cheque-threshold control (clause 145 topic) · **Medium**
* **Files:** `services/rules.py` (no rule), `legal/compliance.py::CHECKS` (no check)
* **Evidence:** **PROBE P01** — a ₹1,50,000 payment credited to *Cash in Hand* produced only `R-AMT-LIM-01` (generic young-society size advisory); the compliance scan produced no cash/cheque finding.
* **Reproduce:** `pytest tests/accounts_agent/test_audit_probes.py::test_p01_large_cash_payment_raises_nothing -s`.
* **Fix:** after the adopted clause is loaded and verified (AA-08), add a society-configured threshold (value and wording from the verified clause) and a check on payments above it made from Cash in Hand or without a bank instrument. Classify as *potential non-compliance*, never confirmed; allow documented exceptions.

## AA-04 — Opening balances are not examined · **Medium**
* **Files:** `accounts/services/accounts_service.py::update_account/_check_opening` (the only guard); no agent rule
* **Evidence:** **PROBE P05** — the Members' Dues control ledger's opening balance was changed from 0.00 to 9,87,654.00; the next scan raised no new finding.
* **Fix:** an Engine B check that (a) flags a change to an opening balance after the books have postings, (b) compares the Members' Dues control opening with the sum of the flats' sub-ledger openings, (c) flags opening balances that do not agree with the previous year's closing.

## AA-05 — Waivers / write-offs: journal credits to Members' Dues need no authority · **Medium**
* **Files:** `services/rules.py` (no rule), `legal/residential_checks.py` (`A-MAR-01` only)
* **Evidence:** **PROBE P02** — a ₹5,000 journal crediting a flat's Members' Dues produced nothing in Engine A. The scan raised `A-MAR-01` ("ledger credit that billing does not explain", *suspected*), which would read the same for a legitimate approved waiver and a wrongful one.
* **Fix:** a rule on journals crediting Members' Dues that asks for the approving resolution / authority reference (from the adopted write-off clause, AA-12), separates "waiver of interest" (billing already has interest waivers) from "write-off of principal", and links to `SocietyResolution`.

## AA-06 — Duplicate manual member receipts are not flagged · **Low**
* **Files:** `services/rules.py::check_duplicates`, `legal/compliance.py::chk_duplicate_receipts` (reads `PaymentReceipt` with a non-empty `transaction_ref` only)
* **Evidence:** **PROBE P03** — two ₹3,000 manual receipts on the same flat and date with references CHQ-1001 / CHQ-1002: the second returned `[]`.
* **Note:** two genuine payments can look the same, so this should be *suspected*, not confirmed.
* **Fix:** a suspected-duplicate rule for member receipts (same flat, amount, date within a short window), explaining the check to make (bank statement), lower confidence when references differ.

## AA-07 — No "missing support" finding for manual receipts or payments · **Low**
* **Files:** `legal/compliance.py::chk_vendor_invoices` (`A-VEN-DOC-01` — vendor invoices only), `services/rules.py::check_integrity` (`R-SRC-*` — auto-posted vouchers only)
* **Evidence:** **PROBE P04** — a manual receipt with no narration and no reference raised nothing.
* **Fix:** an informational rule for manual vouchers above a society-set amount with no reference and no attachment/narration.

## AA-08 — The society's adopted bye-laws are not loaded; rules are bound to model numbering · **Medium**
* **Files:** `legal/seed.py::RULE_PACK` (lines 315, 447–448 note that the model clause is 156(a) / 158(a), not "157"), `legal/compliance.py::chk_legal_sources`
* **Evidence:** no adopted copy exists in the repository, the session uploads or the test DBs; none of the seeded rules is marked verified (all are `UNVERIFIED`, model-reference or draft); `L-SRC-BYL-01` ("no bye-laws loaded") is raised on every probe scan; the bye-law compliance matrix could not be completed with adopted wording.
* **Reproduce:** run any probe; `select rule_code,status from accounts_agent_findings where rule_code='L-SRC-BYL-01'`.
* **Fix:** upload and verify the registered bye-laws (and amendments); re-map each seeded rule to the adopted clause number and page; verify the rule figures; re-run the bye-law matrix. Until then keep every bye-law finding at *potential*.

## AA-09 — Agent-prepared corrections skip maker–checker · **Medium**
* **File / function:** `services/proposals.py::assert_maker_checker` (returns early when `p.created_by is None`), `auto_prepare` / `create_proposal(auto=True)` (creates proposals with `created_by=None`)
* **Evidence:** **PG-E2E S6** — the admin entered two identical vouchers (reference SELF-1) and approved both; the agent prepared a `cancel_voucher` proposal (`created_by` NULL); **the same admin approved it and it went `EXECUTED`**, cancelling his own voucher. For *person-made* proposals the proposer is refused (suite, D-09). Nothing relates the approver to the voucher's maker.
* **Mitigations present:** only admin/committee can approve; the correction is a cancel/edit of a *manual* voucher the same person could already cancel; it is audited and verified afterwards.
* **Fix:** in `assert_maker_checker`, also refuse when `user.id` equals the voucher's creator (`created_by`/`approved_by`) for executable proposals; keep the current wording and audit record; consider a society setting for single-admin societies with an explicit, audited override.

## AA-10 — Several money flows never reach the books automatically · **Medium**
* **Files:** `payroll/`, `staff/`, `levy/`, `shares/`, `fd_register/`, `parking/` (no voucher or `AccountPostings` reference); `accounts/services/depreciation.py` (computes; the Treasurer enters the voucher)
* **Evidence:** `grep -rli voucher backend/app/modules/{payroll,staff,levy,shares,fd_register,parking}` → 0 files each; `AccountPostings.run` hooks cover bills, receipts, online payments, advance allocation, amenity deposits, vendor invoices and vendor payments only.
* **Consequence:** the agent can only verify what is in the books; unposted salary, levy, share, FD or fine receipts are invisible to it and to the member ledger.
* **Fix:** product decision per flow (post automatically, or add a "not yet posted" reconciliation finding). Out of the agent's scope to post; in scope to *detect* the missing posting.

## AA-11 — 35 of 107 rule codes are not named in any test · **Low**
* **Evidence (grep of `tests/` for each code):** `A-FND-INC-01 A-PRK-04 A-RCP-DUP-01 A-VEN-CON-01 L-BOR-01 L-EXP-REP-02 L-EXP-WO-01 L-FND-SNK-02 L-FND-SNK-03 L-FND-USE-02 L-REC-02 R-ACC-01 R-ACC-02 R-BAL-02 R-FY-01 R-FY-02 R-REV-01 R-REV-02 R-REV-04 R-SRC-01 R-SRC-02 R-SRC-03 R-SUB-01 R-SUB-02 R-SUB-03 R-SUB-04 R-VND-02 R-VND-03 S-AMT-02 S-JRN-02 S-NAT-01 S-NAT-02 S-PAIR-01 S-REC-02 S-VND-01`.
  Some may be exercised indirectly (a test can pass through a rule without naming it), so this is *not proven untested*, only *unreferenced*.
* **Reproduce:** `for r in $(grep -rhoE '"(R|S|A|L)-[A-Z]+-[A-Z0-9-]+"' backend/app/modules/accounts_agent --include=*.py | tr -d '"' | sort -u); do grep -rlq --include=*.py -- "$r" backend/tests || echo $r; done`
* **Fix:** one positive and one negative test per rule, starting with the rules that gate corrections (`R-FY-02`, `R-SRC-*`, `R-SUB-*`, `R-VND-*`) and `A-RCP-DUP-01`.

## AA-12 — Year-end finalisation, Reserve-Fund appropriation and write-off approval are not checked · **Medium**
* **Files:** none (`legal/calendar.py::_templates` has unverified due dates only; `accounts_service` has a year-closing voucher type `closing`)
* **Evidence:** no check names the Reserve Fund; `L-AUD-01` / `L-CAL-01` read calendar items only; probe P02 for write-offs.
* **Fix:** after AA-08, rules for (a) accounts finalised/closed by the clause's date, (b) closing voucher includes the appropriation the clause requires, (c) write-offs approved by the right body. **PV** for each.

## AA-13 — Emergency-repair exemption is not modelled · **Low**
* **Files:** `legal/seed.py` (`MH-DRAFT26-EXP-REPAIR-LIMIT` notes emergency repairs are exempt from prior approval — rule data only), `legal/compliance.py::chk_repair_payments`, `chk_work_orders`
* **Evidence:** CODE — no flag on a work order / payment marks it as an emergency, so an emergency repair above the committee limit is reported as needing approval.
* **Fix:** an explicit, reasoned "emergency" flag on the work order/voucher (with a required note and later ratification), which downgrades the finding to "ratification needed".

## AA-14 — Flutter tests and analysis could not be run here · **Info**
* **Evidence:** `flutter` and `dart` are not installed in this environment. The only Flutter evidence is CI on `main` (not run by me): *Flutter analyze and tests* success (analyze reported 585 info-level items, none fatal; **1,243 tests passed**), *Flutter web release build* success. The agent has 5 dedicated test files (`mobile/test/accounts_agent_*_test.dart`, `agent_entry_skill_test.dart`).
* **Fix:** none needed; re-run the Flutter job on the audit branch and on any remediation PR.

---

## Items from the November 2026 audit that were re-checked

D-01 … D-20 were fixed in the remediation PRs. The regression tests for them
(`test_remediation_detection.py`, `test_remediation_legal_approval.py`, `test_remediation_monitoring.py`, `test_remediation_presentation.py`) ran in this audit's accounts_agent suite (427 passed, 10 skipped — the 10 are the PostgreSQL integration tests, run separately, see the current-state audit §6).
The PG-E2E run reproduced the fixed behaviours live: dead-letter → degraded → requeue/acknowledge → operational (D-10), stale refusal (409), proposer ≠ approver for person-made proposals (D-09).
The one maker–checker residue is AA-09.
