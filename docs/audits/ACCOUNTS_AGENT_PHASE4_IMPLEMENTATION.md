# Accounts Agent — Phase 4: remaining defects

Approved scope (your answers): the safe fixes (P1-12, P1-11, P2-01, P1-08), P2-02, P1-10 and P1-09. P3-01 and P3-03 proposed only.
Agent-side only: no migration, no Flutter, no posting logic, no change to any accounting module.

## Defects: before → after

| Id | Before | After | Where |
|---|---|---|---|
| P1-12 | A notification error after a committed scan was logged as "compliance scan failed" | The scan and its notifications have separate `try` blocks; the error is logged as "compliance scan completed but notifying failed"; the scan result is kept | `worker.py::scan_due` |
| P1-11 | A society with nobody who can receive alerts lost every alert silently | Recorded in the audit trail (`alert_undeliverable`, once a day per alert) and logged; `GET /status` has `no_alert_recipients` | `services/notify.py`, `services/queries.py` |
| P2-01 | One dead-event alert **per parked event** | One unread alert per society (`job-failed:<society>`) | `services/notify.py` |
| P1-08 | `R-REV-01` cannot fire on a healthy database | **Accepted, no change.** The foreign key already prevents the condition; the rule is the second line if the key is ever dropped. It is tested in memory (Phase 3) | — |
| P2-02 | A partial scan paused auto-resolve for *every* finding | Each scan stores which check produced which rule (in its audit row). In a partial scan a finding is resolved only if its rule has a known owner and **no failed check can own it**; everything else is kept. With no earlier scan (owners unknown) nothing is resolved, as before | `legal/compliance.py` |
| P1-10 | A human-proposed correction could be approved by the voucher's own maker/approver | Refused (403, audited) like an agent-prepared one; a person who is neither proposer nor voucher maker can approve | `services/proposals.py::assert_maker_checker` |
| P1-09 | A duplicate in a closed year: approval failed, no route | The proposal is `reverse_voucher`: on approval the existing `AccountsService.reverse` posts the exact mirror journal in the open year, the original is marked reversed and stays in its closed year. Maker-checker, stale check and duplicate re-check apply; the finding resolves after the re-check | `services/proposals.py`, `models/agent.py` (action list), `services/queries.py` |

## Design notes

* P1-09 reuses `AccountsService.reverse` (the books' own closed-year route); no accounting code was changed. `proposal.action_type`
  is `String(20)`, `reverse_voucher` fits, so no migration.
* P2-02 stores owners in the existing audit JSON (`owners`), no new column. A rule produced by several checks is protected if any
  of them failed. Unknown owner = protected.
* P1-10 changes behaviour for two-person societies: the person who entered or approved a voucher cannot be the one who approves
  its agent-proposed correction. The refusal message names the reason.

## Not done
* P3-01 / P3-03 — see `ACCOUNTS_AGENT_PHASE4_POSTING_CHANGE_PROPOSALS.md`.
* The Flutter app does not know the `reverse_voucher` action label or `no_alert_recipients` (Flutter out of scope); an unknown
  action is shown with its raw name and title.

## Changed files
`backend/app/modules/accounts_agent/{worker.py, legal/compliance.py, models/agent.py, services/notify.py, services/proposals.py,
services/queries.py}`, `.github/workflows/backend-ci.yml` (new PostgreSQL test file), tests `test_phase4_remaining.py` and
`test_phase4_remaining_pg.py`, `docs/CHANGELOG.md`, `docs/audits/ACCOUNTS_AGENT_PHASE4_*.md`.
