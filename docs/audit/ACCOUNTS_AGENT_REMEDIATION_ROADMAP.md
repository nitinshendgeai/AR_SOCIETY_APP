# Accounts Agent — Remediation Roadmap

**Audit date:** 14 Dec 2026 · **Nothing in this roadmap has been implemented.** It waits for explicit approval, item by item or phase by phase.
Finding IDs (AA-xx) refer to `ACCOUNTS_AGENT_GAP_ANALYSIS.md`. Effort figures are rough engineering days for one developer including tests.

**Ground rules for every phase (carried over from how the agent is built today):**
* no change to the accounting engine's posting rules; corrections still go only through `AccountsService`;
* a finding that depends on an unverified source stays *potential*, never *confirmed*;
* statistical or suspected findings never create an executable correction;
* every new rule ships with a positive test, a negative test and a society-isolation test, and is listed in the test matrix;
* each phase is its own draft PR, CI green before review.

## Phase 0 — Things only you can do (no code) · before anything else
| # | Action | Why | Finding |
|---|---|---|---|
| 0.1 | In Railway, confirm a **second service** runs `python -m app.modules.accounts_agent.worker` (same image and `DATABASE_URL`). If it does not exist, create it. Tell me the result (I do not touch production). | Without it nothing is analysed or scanned automatically | AA-01 |
| 0.2 | Upload the society's **registered bye-laws and approved amendments** (PDF) in *Legal Library*, then have an authorised person verify them. | The bye-law matrix cannot be completed without the adopted wording; no bye-law rule should be built on model text | AA-08, AA-12 |
| 0.3 | Decide, per money flow, whether payroll, levy, share capital, FD register and parking fines should post to the books automatically. | Product decision, not an agent change | AA-10 |

## Phase 1 — Control and health fixes · small, high value · about 3–4 days
| # | Change | Acceptance test | Finding | Effort |
|---|---|---|---|---|
| 1.1 | **Maker–checker for agent-prepared corrections:** refuse approval when the approver is the voucher's own maker/approver; keep the audit record and the clear message; optional audited override for single-admin societies | PG-E2E S6 turns from `EXECUTED` into a 403; a second admin can approve | AA-09 | 1 d |
| 1.2 | **Worker heartbeat:** the worker records "last seen" every pass; `status()` reports `worker: healthy/stale/never_seen`; the dashboard shows it; admins are told once when stale | with no worker the dashboard shows *worker not running* even with an empty outbox | AA-02 (supports AA-01) | 1.5 d |
| 1.3 | Document the two-service deployment in `docs/RAILWAY_SETUP.md` (and, if wanted, a `worker` entry the platform can use) | doc review | AA-01 | 0.5 d |

## Phase 2 — Detection gaps that need no bye-law text · about 5–6 days
| # | Rule | Class (never confirmed) | Notes | Finding | Effort |
|---|---|---|---|---|---|
| 2.1 | Opening-balance integrity: change after postings exist; control opening vs sum of sub-ledger openings; opening vs previous closing | suspected / advisory | Needs a Postgres-and-SQLite test; read-only | AA-04 | 2 d |
| 2.2 | Duplicate manual member receipts (same flat, amount, date window) | suspected, low confidence when references differ | Tune to avoid noise on genuine split payments | AA-06 | 1 d |
| 2.3 | Missing support on manual receipts/payments above a society-set amount | informational | Setting in *Learning & settings* | AA-07 | 1 d |
| 2.4 | Journals crediting Members' Dues: ask for the authority reference; separate interest waivers (already in billing) from principal write-offs | potential non-compliance | Authority text comes from Phase 3 | AA-05 | 1–2 d |

## Phase 3 — Bye-law rules · starts only after Phase 0.2 · about 8–10 days
Each rule is written from the **verified adopted wording**, quoted in the rule record with clause number and page. Items needing legal
interpretation are flagged for professional verification before they can leave *potential*.

| # | Clauses (as numbered in the brief) | Rule | Finding |
|---|---|---|---|
| 3.1 | 145 | Cash-payment / cheque-threshold check, society-configured from the verified figure | AA-03 |
| 3.2 | 144 | Tie the petty-cash limit and float to the clause; warn when the configured limit exceeds it | bye-law matrix |
| 3.3 | 146, 148 | Year-end finalisation timing; Reserve-Fund appropriation present in the closing | AA-12 |
| 3.4 | 149–150 | Write-off authority and ageing | AA-05, AA-12 |
| 3.5 | 157–160 | Re-map the expenditure limits to the adopted numbers and slabs; model the emergency exemption (explicit flag + later ratification); insurance-cover tracking if the clause requires it | AA-13 |
| 3.6 | 141–143, 147, 154–156 | Registers/records and employee-security checks, only if the clauses create a measurable obligation | bye-law matrix |
| 3.7 | — | Re-run the bye-law compliance matrix against the adopted document and publish the updated version | AA-08 |

## Phase 4 — Coverage and verification · about 4–5 days (can run in parallel with Phase 2)
| # | Change | Finding | Effort |
|---|---|---|---|
| 4.1 | A positive and a negative test for each of the 35 unreferenced rule codes, correction-gating rules first (`R-FY-02`, `R-SRC-*`, `R-SUB-*`, `R-VND-*`, `A-RCP-DUP-01`) | AA-11 | 3 d |
| 4.2 | Turn the audit probes and PG scenario into permanent regression tests (probes P01–P07 assert *today's* behaviour and must be inverted as each gap is fixed) | all | 1 d |
| 4.3 | End-to-end test of a correction proposal against a closed financial year | test matrix §5 | 0.5 d |
| 4.4 | "Not yet posted" reconciliation findings for the flows chosen in 0.3 | AA-10 | 2–5 d, depending on 0.3 |

## Suggested order and approvals needed
1. **Approve Phase 0** (your actions) and tell me the worker result.
2. **Approve Phase 1** (smallest, closes the only High finding's visibility gap and the one control gap).
3. **Approve Phase 2** (independent of the bye-laws).
4. **Phase 3 waits** for the verified adopted bye-laws.
5. Phase 4 alongside, per item.

Not recommended: any change to `AccountsService`, to the posting hooks, or auto-execution of anything beyond today's confirmed-validation-failure class.
