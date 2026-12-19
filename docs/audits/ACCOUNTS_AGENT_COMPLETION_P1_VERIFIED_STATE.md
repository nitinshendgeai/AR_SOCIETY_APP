# Accounts Agent completion — Prompt 1: verified current state

Branch `feature/accounts-agent-completion`, base `f7f10109`, 19 Dec 2026. Method: read the 20 audit documents, then checked their
claims against source and ran the tests. **No source code was changed in this prompt**: no foundational defect was found that blocks
Prompts 2–6, and no migration is needed.

## 1. What the earlier documents get wrong or leave stale
* `ACCOUNTS_AGENT_GAP_ANALYSIS.md` (14 Dec) is superseded for AA-02 (heartbeat exists), AA-09 (maker–checker applies to both agent and
  human proposals, Phase 4 P1-10) and AA-11 (all rule codes have tests, Phase 3). Its AA-01 conclusion (worker not started by the repo's
  config) is still true of `Procfile`/`railway.json`/`start.sh`; the worker is documented as a **second Railway service** in
  `docs/RAILWAY_SETUP.md:48-56`.
* The brief names **OpenAI**. The code has **no OpenAI integration**: the only model client is Anthropic
  (`assist/claude.py`, `ANTHROPIC_API_KEY`, model `claude-opus-5-5`). This needs a decision before Prompt 5/6 (see §4).

## 2. Verified gap matrix
Status: COMPLETE / PARTIAL / DEFECT / MISSING / BLOCKED. "Evidence" is a file read or a test run in this session.

| Area | Existing implementation | Actual gap | Evidence | Required action | Priority | Status |
|---|---|---|---|---|---|---|
| Background worker, outbox, retry, dead-letter | `worker.py` (`claim_batch`, `_fail`, `backoff`, `drain`), `services/outbox.py`, `event_recovery.py` | None in code | `test_phase2_reliability*`, `test_monitoring` pass (SQLite and PostgreSQL) | Keep | — | COMPLETE |
| Worker heartbeat / health | `worker.beat`, `WorkerHeartbeat`, `queries.worker_health` (healthy / stale / never_seen, 5 min) | None | `queries.py:20,47`; tests pass | Keep | — | COMPLETE |
| Worker is actually deployed | Second service documented, not started by `start.sh` | Cannot be confirmed from the repo | `start.sh`, `railway.json`, `RAILWAY_SETUP.md:48` | Owner confirms in Railway; dashboard already shows "not running" | High | BLOCKED (external) |
| Learning (3 months) | `services/learning.py`, `AgentLearningRun`, `AgentPattern` | None found | tests pass | Keep | — | COMPLETE |
| Deterministic rules + findings | `rules.py`, `bill_checks.py`, `phase2_checks.py`, `anomaly.py`, `AgentFinding` (title, explanation, expected/actual, evidence, recommended_action) | None; every rule code has a positive and a negative test | `test_phase3_rule_coverage` and the rest pass | Keep | — | COMPLETE |
| Detector failure handling | failed rule → event `failed` → retry → dead, partial findings kept | None | Phase 2 tests pass (PG too) | Keep | — | COMPLETE |
| Correction proposals + maker–checker | `proposals.py` (`cancel_voucher`, `reverse_voucher`, `edit_voucher`), stale check, duplicate re-check, 409/503 paths, audit | None | proposal and security tests pass | Keep | — | COMPLETE |
| Auto-preparation of corrections | `auto_prepare` only for class `confirmed_validation_failure`, creates a **PENDING proposal**, never executes; society can turn it off | No *auto-execute* path exists, and no allowlist of low-risk operations | `proposals.py:211-247`, `EXECUTABLE_ACTIONS` | Prompt 3: define the allowlist (non-financial fields only) and an execution path with audit | Medium | MISSING (controlled automation) |
| Voucher posting controls | Agent cannot post; corrections go through `AccountsService` | None | Phase 5 posting tests pass | Keep | — | COMPLETE |
| Bye-law / Legal Library | `legal/` (registry, documents, OCR, compliance scan, contract review), `assist/bylaws.py`, bundled model bye-laws | None in code; adopted bye-laws still need to be uploaded and verified by the society | tests pass except 4 that need poppler/tesseract (§3) | Society action | Medium | COMPLETE (code) / BLOCKED (data) |
| AI entitlement and usage | `assist/entitlement.py`, `token_guard.py`, `PlatformAiPlan`, `AgentAiUsage`; platform admin sets plans; key stays server-side | None | `test_ai_subscription`, `test_token_guard` pass | Reuse for any new AI call | — | COMPLETE |
| AI provider | Anthropic only; model gets text only, no DB session, output schema-validated | **No OpenAI client at all**; no conversational endpoint | `assist/claude.py:1-40`; grep for `openai` in `backend/app` finds nothing | Decision: OpenAI as the brief says, or keep Anthropic (§4) | High | BLOCKED (decision) |
| AI remarks on findings | `explanation`, `expected_behaviour`, `actual_behaviour`, `recommended_action`, `evidence` | Proposals and completed corrections carry only title/note; no uniform "agent remark" | `models/agent.py:131-195` | Prompt 2/3: derive remarks from existing fields; add a column only if unavoidable | Medium | PARTIAL |
| Treasurer as primary recipient | `notify.recipients` = every active user holding `admin_committee` (Chairman, Secretary, Treasurer, Member, admins) | Treasurer is not singled out; no "completed correction" notification | `notify.py:20-27`, `rbac_seed.py:53,64` | Prompt 4: prefer "Committee Treasurer", fall back to current list (keeps P1-11 behaviour) | High | PARTIAL |
| Notification infrastructure | `NotificationService`, de-duplication, grouping, undeliverable audit | None | tests pass | Reuse | — | COMPLETE |
| Audit history | `AgentAuditLog`, `audit.record` on every step | None | tests pass | Reuse | — | COMPLETE |
| Society isolation | Every query filters `society_id`; cross-society approval → 404 | None | `test_api_security`, `test_legal_api_security`, PG isolation tests pass | Keep | — | COMPLETE |
| Knowledge base from Markdown docs | Legal Library records only; no loader for `docs/` Markdown | Not present | grep of `accounts_agent/` | Prompt 5: read-only loader reusing the existing retrieval | Medium | MISSING |
| Flutter: agent dashboard, assist, legal | `mobile/lib/features/accounts_agent/` | Not run here (see §3) | files present | Prompts 2–6 | — | UNVERIFIED |
| Test date flake `TODAY` at import | Several test files compute the date at import | Can fail across midnight in the society's time zone | `PHASE6_OPEN_ITEMS.md` | Optional | Low | DEFECT (tests only) |

## 3. Tests actually executed
Environment: the repository's own `test_venv` is broken (`pydantic_core` native module missing), so a fresh Python 3.12 venv was built
from `backend/requirements.txt` + `requirements-dev.txt` in the scratchpad. Nothing was installed into the repository.

| Run | Result |
|---|---|
| `tests/accounts_agent` (SQLite) | **535 passed, 32 skipped, 4 failed** |
| the 32 skipped (PostgreSQL), with `AGENT_TEST_PG_URL` pointing at a throwaway cluster started for this run and then stopped | **32 passed** |
| `tests/accounts tests/billing tests/notifications tests/platform_admin tests/rbac` | **891 passed, 21 skipped, 0 failed** (the skips were not inspected) |

The 4 failures are environmental, not code defects: `pdftotext`, `pdftoppm` and `tesseract` are not installed on this machine, so
`test_contract_review::test_pdf_pages_are_tracked_and_the_marked_up_pdf_is_a_real_pdf_with_the_quotes` and three tests in
`test_model_byelaws_fallback.py` (which cut the bundled PDF into 170 bye-laws) get no text. CI installs those tools
(`.github/workflows/backend-ci.yml:63`). They were **not** re-run with the tools installed, so they are unconfirmed passes.

**Not executed:** Flutter analyze/test (not run in this prompt); the 21 skipped tests outside `accounts_agent`; the rest of the backend suite;
any test against Railway or a real OpenAI/Anthropic call.
No code changed, so "before" and "after" runs are the same.

## 4. Decisions needed from you before later prompts
1. **OpenAI vs Anthropic.** The brief says OpenAI; the code and the existing token/entitlement controls are built around Anthropic. Options:
   keep Anthropic behind the existing guard (least work), or add an OpenAI client beside `claude.py` using the same guard, entitlement and
   "text in, schema out, no DB access" boundary.
2. Confirm the worker service exists in Railway.

## 5. Remaining work by prompt (suggested)
* **2** — uniform AI remarks on findings/proposals/completed corrections; use existing fields.
* **3** — allowlisted low-risk auto-correction with audit; financial changes stay on proposals.
* **4** — Treasurer-first notifications, including completed corrections.
* **5** — read-only knowledge loader for `docs/` Markdown reusing Legal Library retrieval.
* **6** — conversational assistant over authorised services; Flutter work; final verification.

## 6. Database
No migration. No source file other than this document changed.
