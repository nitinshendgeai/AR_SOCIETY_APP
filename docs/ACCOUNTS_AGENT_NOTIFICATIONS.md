# Accounts Agent notifications — Treasurer first

Code: `backend/app/modules/accounts_agent/services/notify.py` (what is sent) and `notify_routing.py` (who gets it). Delivery uses the
app's existing `NotificationService` (in-app row + optional push) and the existing de-duplication; no new table, role system or queue.

## How the Treasurer is represented
The standard role **"Committee Treasurer"** (`roles.name`, held through `user_roles`, `core/rbac_seed.py`). It carries `admin_committee`, which every
agent review/approval screen already needs. There is **no** separate "acting Treasurer" designation in the app; the one recognised is a role
**named "Acting Treasurer"** that a society creates in its own role list. It counts only if it also carries `admin_committee`.
Routing never grants access: a recipient must be an active user (`is_active` and `status = active`) of the same society who already holds `admin_committee`.

## Recipient resolution (first tier with an eligible person wins; one notification per person)
1. Committee Treasurer  2. Acting Treasurer  3. Society Admin  4. Committee Chairman  5. Committee Secretary  
6. last resort only: every other `admin_committee` holder of the society (the previous behaviour, kept so a society is never left unreached).

People who cannot act on the item are skipped (maker-checker: for a correction that changes the books, its proposer and the voucher's
maker/submitter/approver/editor), and the next tier takes over. Every query is filtered by `society_id`; another society's Treasurer is never considered.
Why the Treasurer was not the route is recorded in the notification (`extra_data.route`, `fallback_reason`: `no_treasurer`, `treasurer_inactive`,
`treasurer_not_authorised`, `treasurer_cannot_act`, `delivery_failed`) and once a day per alert in the agent audit log (`notification_fallback`).
With nobody eligible at all the existing `alert_undeliverable` audit row and `no_alert_recipients` status apply.

## Priority (stored in `extra_data.priority`; push only for critical)
| Priority | Events |
|---|---|
| critical | CRITICAL finding; a correction that failed (`correction-failed`) |
| high | HIGH finding; correction awaiting approval; automatic correction blocked (needs approval); stale proposal withdrawn by the system; failed or incomplete verification; monitoring job failing; compliance scan incomplete/parked |
| normal | other findings at or above the society's threshold; proposal approved/rejected (the decider is not told); correction verified; automatic correction applied; learning completed |

Finding priority is taken from the finding's own severity; none is invented. A critical finding is never held back by the society's threshold.
Not notified: ordinary monitoring, finding reviews, settings changes, remarks, audit rows. The text is short: society name, reference, severity,
status, next step, link; no amounts, bank or payment details (those stay behind the screens' own permissions).

## Preferences
The existing preference is the society's `notify_min_severity` (Learning & settings). There is no per-user opt-out in the app, none was added, and
critical items always pass the threshold.

## Delivery, retry, escalation
There is no notification queue in the app (the agent's outbox retries *analysis*, not messages). Each recipient gets up to `DELIVERY_ATTEMPTS = 3` tries;
a failed try rolls back by itself. If a recipient still cannot be reached: audit `notification_delivery_failed`; nobody else is told, **except** one explicit rule:
a **critical** item for which *no* intended recipient was reached goes once to the fallback tier from Society Admin down (audit `notification_escalated`).
No time-based escalation exists (it would need a scheduler and a configured delay; not invented here).

## De-duplication
One unread notification per recipient per key (`finding:<id>`, `proposal:<id>`, `auto-blocked:<id>`, `verified:<id>`, …); steps run once per state change,
and a blocked automatic correction notifies only when its (idempotent) remark is first written, so reprocessing adds nothing.
Notifications written inside the worker's transaction (system-withdrawn proposals) use a savepoint and never commit the worker's work.

## Tests
`tests/accounts_agent/test_treasurer_notifications.py`. Two older tests were updated for the new routing (`test_auto_correction.py`).
