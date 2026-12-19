# Accounts Agent — controlled automatic correction

The agent may apply a correction **by itself** only when it is on a short, code-defined allowlist, is non-financial, reversible and
idempotent, and every switch is on. Everything else uses the existing proposal and maker-checker approval, unchanged.
Code: `backend/app/modules/accounts_agent/services/auto_correction.py`. Eligibility is plain deterministic code: no LLM and no
confidence score takes part.

## Eligibility matrix (every proposal type that exists)
| Type | Category | Automatic? | Why |
|---|---|---|---|
| `requeue_event` | **A** | **Yes**, if every gate passes | Re-runs the agent's own monitoring of one voucher after the job was parked as dead. Writes only `accounts_agent_events`; no accounting record is changed; reversible (acknowledge / park again); idempotent |
| `cancel_voucher` | B | Never | Removes a voucher's effect from the books |
| `reverse_voucher` | B | Never | Posts a reversing journal |
| `edit_voucher` | B | Never | Changes debit/credit lines or ledger mapping |
| `source_review` | B | Never | Records a person's review; cannot be done on their behalf |
| `remediation` | B | Never | Records a committee decision on a compliance finding |
| anything else / unknown / misspelt | B | Never | Not on the allowlist; a financial impact cannot be ruled out |

Category B also covers, by construction, every journal, posting, balance, receivable/payable, bank item, bill, receipt, fund, tax,
vendor and ledger-mapping correction: none of them has an automatic type, and the allowlist has no wildcard. A new automatic type needs
a code change to `ALLOWLIST` (and a matching entry in this table), reviewed like any other change.

## Gates (all must pass; checked in this order at execution time)
1. type is allowlisted (`classify`) — else `blocked:not_allowlisted`
2. deployment switch `ACCOUNTS_AGENT_AUTO_CORRECTION` is `true/1/yes/on` (missing or anything else = off) — else `blocked:disabled_platform`
3. the **platform administrator** enabled it for this society (`accounts_agent_settings.auto_correction_enabled`, default false; the society cannot set it) — else `blocked:disabled_society`
4. the society's subscription is ACTIVE, or a TRIAL that has not ended — else `blocked:not_entitled`
5. the proposal is still `PENDING` (row locked `FOR UPDATE` on PostgreSQL) — else `skipped:<status>`, nothing happens
6. its monitoring event still exists in the same society, is still `dead`, unacknowledged and never requeued — else the proposal becomes `STALE`
7. the voucher it monitors still exists in the society — else `STALE`

A blocked proposal stays `PENDING` for a person (a person can approve it: the same re-queue, same verification; maker-checker, which guards the books, does not apply to it). It is retried automatically each worker pass while the switches are on.

## Lifecycle
`dead event` → finding `R-JOB-01` (LOW, informational) + proposal `requeue_event` → gates → event reset to `pending`, proposal `VERIFYING`
(audit `auto_correction_executed`, remark `auto_correction_executed`) → worker re-processes the event → `verify_pending`:
processed → proposal `EXECUTED`, finding `RESOLVED`, remark `correction_verified` (verified);
parked again or no result within 24 h → proposal `FAILED` (result says it was applied but not confirmed), finding back to `NEW`, remark `correction_verified` (`still_detected`).
It is never retried automatically a second time. Success is never reported before verification.

## Failure and rollback
The whole step (event reset, proposal status, audit, remark) is one transaction. Any exception rolls all of it back, then the proposal is
marked `FAILED` with a `correction_failed` remark and `books_changed: false`. Duplicate or concurrent execution is stopped by the row lock
and the `PENDING` check. Remarks use the Prompt 2 service, keyed by event, so retries add none (a repeated block adds neither a remark nor an audit row).

## Configuration
| Control | Where | Who | Default |
|---|---|---|---|
| `ACCOUNTS_AGENT_AUTO_CORRECTION` | environment of the **worker** service | operator | off |
| `auto_correction_enabled` | `PUT /api/v1/platform-admin/societies/{id}/auto-correction` `{"enabled": bool}` | platform administrator | off |
| allowlist | `ALLOWLIST` in code | code review | `requeue_event` |

Changes to the society switch are audited twice: agent audit `auto_correction_config_changed` (actor, old and new value, allowlist) and the platform audit log.
The worker is the service that acts, so the variable must be set on the worker service; setting it on the web service alone does nothing.

## Visibility
`GET /api/v1/accounts-agent/auto-corrections` (manager and above, own society): switches, `effective`, the matrix, and each automatic or blocked
correction with status, execution, verification, actor (`agent` or the approver), blocked reason and remarks. `proposal` responses carry
`automatic_correction` (the type's classification) and `executed_automatically`. Every proposal's creation remark states, for B types,
that automatic correction is not permitted and why.

## Tests
`tests/accounts_agent/test_controlled_auto_correction.py` (52, SQLite) and `test_controlled_auto_correction_pg.py` (2, PostgreSQL: four
concurrent workers apply once; a mid-step failure leaves nothing half-applied).

## Limits
Only one automatic type exists. A financial correction that is certain (an exact duplicate) is still only *prepared* by the agent and waits for a person.
The Flutter app does not show the new `VERIFYING` status, the `R-JOB-01` finding wording or the overview yet.
