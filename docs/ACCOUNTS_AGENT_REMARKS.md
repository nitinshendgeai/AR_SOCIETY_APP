# Accounts Agent remarks

A **remark** is the readable explanation of one thing that happened to a finding or a correction. `accounts_agent_audit_logs`
stays the technical trail; remarks point at the same finding/proposal and say what happened, why, what was done and what to do next.

## Structure (`accounts_agent_remarks`, model `AgentRemark`)
| Field | Meaning |
|---|---|
| `society_id` | Owner society (every read filters on it) |
| `finding_id`, `proposal_id` | What it is about (a proposal's remarks also carry its finding) |
| `event_type` | Category, see below |
| `source` | `agent` (monitoring/verification), `user` (a person's decision or request), `correction` (the execution) |
| `actor_id` | The person, or null when it is not a person |
| `text` | The remark |
| `details` (JSON) | Evidence, recommended/actual action, outcome, verification, before/after summary, execution reference, `further_action_required` |
| `generated_by` | Always `deterministic`. No LLM writes remarks. |
| `dedupe_key` | Names the event; unique per society |

## Event types and when each is written
| Event | Written when | Where |
|---|---|---|
| `finding_detected` | a finding is stored (voucher rules and compliance scan) | `engine.store_findings`, `compliance` scan |
| `finding_reopened`, `finding_auto_resolved` | the scan re-detects it / the agent closes it (edit, voucher or twin cancelled, scan) | engine, compliance |
| `finding_reviewed` | a person changes its status (their comment is kept) | `proposals.review_finding` |
| `proposal_created` | a proposal is made, by the agent or a person: why, which finding, what, ledgers, approval need, limits | `proposals` |
| `proposal_approved` / `proposal_acknowledged` / `proposal_rejected` | a decision: actor, time, comment | `proposals` |
| `approval_refused` | maker-checker refused the approver (nothing changed) | `proposals` |
| `verification_unavailable` | the agent could not re-check before applying (HTTP 503, nothing applied) | `proposals` |
| `proposal_stale` | the voucher changed, the finding closed, or the duplicate no longer holds | `proposals`, engine |
| `correction_executed` | the accounting service applied the change | `proposals.approve_proposal` |
| `correction_failed` | execution failed: reason, `books_changed: false`, next step | `proposals.approve_proposal` |
| `correction_verified` | the agent re-checked: `verified`, `still_detected` or `verification_incomplete` | `proposals._verify` |

## Lifecycle of a correction
`proposal_created` → (`approval_refused`)* → `proposal_approved` + `correction_executed` → `correction_verified`;
or `proposal_rejected`; or `proposal_stale`; or `proposal_approved` + `correction_failed`.
`correction_executed` is added to the session just before the accounting call, so the service's own commit stores it with the change and a failure
rolls it back. It says only that the change was applied; whether the issue is gone is stated by `correction_verified`, never assumed from approval.
A retry after a failure is a new proposal, so the failure remark stays and the success gets its own.

## Integrity
* **Append-only:** ORM `before_update`/`before_delete` listeners refuse changes; there is no API to create, edit or delete a remark. (Removing a society
  or finding removes its remarks through the existing cascade/purge, as for every other agent table.)
* **Idempotent:** the dedupe key combines the entity id, event type and the event's own timestamp (`decided_at`), so a repeated step writes nothing new.
* **Never blocks work:** a remark is written in a savepoint; if that fails it is logged and skipped, and the monitoring step or approval continues.
* **Isolation / permissions:** reads go through the existing `require_manager_above` + society scope; another society's finding or proposal is a 404.
* **No accounting effect:** remarks read findings/proposals and write only `accounts_agent_remarks`.

## API
`GET /api/v1/accounts-agent/findings/{id}/remarks` (oldest first); `remarks` in `GET /findings/{id}` and `GET /proposals/{id}`.

## Limits
Remarks exist from this release onward; existing findings and proposals have none. The Flutter app does not show them yet. `finding_reviewed` stores the reviewer's comment as typed.
