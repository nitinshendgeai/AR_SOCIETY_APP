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

## Delivery: a durable outbox (Prompt 4A)
Code: `services/notify_outbox.py`; tables `accounts_agent_notification_jobs` and `accounts_agent_notification_deliveries` (migration `c6e8a0b2d4f3`).
This is **not** the monitoring outbox (`accounts_agent_events`, which carries voucher changes to analyse). It is a separate job type that
follows the same conventions: a lease (`locked_until`), `FOR UPDATE SKIP LOCKED` on PostgreSQL, exponential back-off (`worker.backoff`: 30 s, 60 s, 120 s, 240 s …,
capped at 1 h), `MAX_ATTEMPTS = 6`, a `dead` state, and retention in `worker.maintenance`.

Earlier text in this document (Prompt 4) described three immediate in-process tries as the retry mechanism. That was **not** durable: a crash lost the alert.
It is gone. Every alert is now a row first.

### Lifecycle
`pending → processing → sent`, or `processing → failed (retry at next_attempt_at, back-off) → … → dead`.
1. **Write.** Every `notify.*` function records a job. With `commit=False` (the caller is inside its own transaction) the job joins that transaction; with
   `commit=True` it is committed at once. After the caller's commit, `notify.deliver_pending(db)` delivers it immediately (best effort).
2. **Claim.** A worker leases due jobs (new, retry time reached, or `processing` with an expired lease). Two workers can never take the same job.
3. **Resolve once.** On the first pass the recipients are chosen by `notify_routing` (Treasurer-first, unchanged; the maker-checker `exclude` and the actor `skip` stored on the job)
   and written as one delivery row each. From then on the recipients are fixed, so a retry never re-chooses and never re-tells.
4. **Deliver each recipient on its own.** Per delivery, in ONE transaction: lock the delivery row, check the recipient is still an active member of **this** society,
   look for an existing notification of this job (`extra_data.job_id`), look for an unread one for the same item, else write the in-app notification and mark
   the delivery `sent`. The notification and its delivery record commit together.
5. **Settle.** All sent → job `sent`. Some still owed → job `failed` with `next_attempt_at` (only the unsent are retried). All unsent ones out of attempts → escalation (critical only) or `dead`.

### Where the job is written (transaction guarantees)
| Event | Job written | Same transaction as |
|---|---|---|
| New findings (monitoring) | `engine.process_event` | the findings and the event's `done` state |
| Findings of a compliance scan, scan incomplete | `worker.scan_due`, `/compliance/scan` | the scan |
| Proposal awaiting approval / correction ready | `proposals.create_proposal` | the proposal |
| Rejected, correction failed, verified, verification failed | `proposals.*` | the decision / failure / verification result |
| Stale proposal, blocked / applied / failed / verified automatic correction | `engine._tell_stale`, `auto_correction.*` | that state change |
| Monitoring job parked, learning completed | `worker._fail`, `claim_batch`, `_ensure_profile` | the dead state / learning run |

A rollback removes the job with the event; a commit makes both durable. Not covered: the manual "run learning" button (`POST /learning/run`) records its alert after the run has committed, so a crash in that
instant loses that one *informational* alert. Everything else above is atomic.
A finding's alert is born leased to the worker that processed the event (same lease as the event), so that worker prepares any correction first and delivers afterwards; if it dies, the lease expires and any worker delivers it.
Its wording is written at delivery from the findings, and a finding that has a prepared correction is announced through "correction ready" only (never twice).
One consequence: findings from the same monitoring event are announced together; findings from different events are announced separately (before, one batch per worker pass).

### Crash and failure cases
| Case | Result |
|---|---|
| A. Dies before the commit | the event and its job roll back together; the event is re-run by lease expiry |
| B. Dies after the commit, before delivery | the job is `pending` (or its lease expires); the next worker pass delivers it |
| C. Dies after the in-app write | the write and the delivery record are one commit, so there is nothing half-done; a notification of this job found without its record (older crash window) is adopted, never duplicated |
| D. One recipient fails, another succeeds | only the failed one is retried, with back-off |
| E. Out of attempts | job `dead`; reason in `last_error`; audit `notification_delivery_failed`; kept for the administrators |
| F. Critical, nobody reached | escalated once (below) |
| G. Worker lock expires | another worker re-claims the job; the previous owner's late write is refused (it no longer holds the lease) and the recipient's row lock prevents a double write |
| No eligible recipient | **never** a success: audit `alert_undeliverable`, job `failed`, retried with back-off, then `dead`; an administrator can requeue it after appointing someone |
| Recipient became inactive / changed society | that delivery is `dead` ("no longer an active member of this society"), nothing is written |

### Escalation (the single rule, unchanged in meaning)
A **critical** alert whose Treasurer-tier recipients all ran out of attempts, with nobody reached, goes **once** to the fallback tier from Society Admin down
(`stage = escalation`, `fallback_reason = delivery_failed`, audit `notification_escalated`). Normal and high alerts are only recorded as `dead`. No time-based escalation exists.

### Visibility and recovery (committee / admin of the same society)
* `GET /accounts-agent/status` → `notification_jobs`: `pending`, `failed`, `dead`, `oldest_pending_at`, `last_error`.
* `GET /accounts-agent/notification-jobs[?status=]` (default: failed and dead): id, kind, category, priority, status, attempts, last error, created / next-attempt / dead times, requeue count, recipient counts.
  It never returns the title, text, payload or who the recipients are.
* `POST /accounts-agent/notification-jobs/{id}/requeue`: only a dead job; audited (`notification_requeued`); idempotent (a second click changes nothing); at most 3 times; a delivered job cannot be requeued;
  people already told are never told again, the others are chosen afresh (Treasurer-first). Both endpoints use `require_admin_committee` and the caller's own society.

### Payload
Only what the in-app notification itself says (society name, voucher number, finding title, next step) plus ids. No amounts, bank or payment details.
Remarks (`AgentRemark`) are the explanation of a finding/proposal and are unchanged; delivery outcomes are recorded in the audit log, not as remarks.

### Operating notes
The worker service must be running (see `docs/RAILWAY_SETUP.md`): it delivers what the web process could not and everything recorded inside a transaction.
Push is sent after the in-app commit, for critical alerts only, best effort; a lost push never loses the in-app alert.
In-app is the only real channel (email / SMS stay stubs and are not part of this change). Delivered jobs are removed after 30 days; dead and waiting ones are kept.

## De-duplication
Unchanged rule: no second **unread** notification per recipient and key (`finding:<id>`, `proposal:<id>`, `auto-blocked:<id>`, `verified:<id>`, …); it is applied at delivery, so two jobs for
the same item produce one alert (the second delivery is recorded `duplicate`). A retried event names its own job (`findings:<event>:<attempt>`), so it cannot record its alert twice.

## Tests
* `test_treasurer_notifications.py`: routing, fallback, priorities, lifecycle (SQLite). Four delivery-failure tests were rewritten for durable retries.
* `outbox_cases.py` + `test_notification_outbox.py` (SQLite) + `test_notification_outbox_pg.py` (PostgreSQL, `AGENT_TEST_PG_URL`): the same cases on both; the PostgreSQL file adds atomicity between
  connections, rollback, `FOR UPDATE SKIP LOCKED` and racing workers. Registered in the CI "Accounts Agent PostgreSQL integration tests" step.
