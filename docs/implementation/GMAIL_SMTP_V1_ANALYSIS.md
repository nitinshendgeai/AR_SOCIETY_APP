# Gmail SMTP for maintenance bills (V1): analysis

**Status:** final analysis approved (decisions and clarifications in section 11). Steps 1 to 3 of section 10 are merged and deployed (28 December 2026); no bill is emailed yet. The Railway checks of section 9.1 have not been run.
**Analysis date:** 27 December 2026. **Alembic head at analysis:** `f1b8d3a5c7e9`.
**Confirmed:** the Railway service is on the **Pro** plan. V1 uses each society's own Gmail account over SMTP with an App Password.

## 0. Summary

The feature fits the current architecture with **two new tables, three new columns on `residents`, no new runtime package,
one new server secret** and no
change to how bills are calculated, issued or printed. Bill PDFs and an SMTP sender already exist.

| # | Required before approving or releasing | Effect |
|---|---|---|
| 1 | **TLS certificate verification is a prerequisite.** Mail delivery must verify the server's certificate and host name. | **Mandatory gate:** confirmed, tested and deployed before any society credential is stored or used. |
| 2 | **SMTP connectivity must be proven from the deployed Railway service.** The Pro plan [allows outbound SMTP](https://docs.railway.com/networking/outbound-networking), but that is not a test of this service. | **Mandatory gate before production.** See section 9.1. |
| 3 | **Gmail caps daily sending.** About [500 a day for a personal account](https://support.google.com/mail/answer/22839), about [2,000 for Workspace](https://knowledge.workspace.google.com/kb/google-workspace-gmail-sending-limits-000007292). | A large society needs sending spread over days. The design enforces a per-society cap. |
| 4 | **SMTP cannot promise exactly-once.** A crash between Gmail accepting a mail and the database saying so leaves the outcome unknown. | **Requirement:** such rows are "unconfirmed" and never resent automatically; duplicates are blocked. |

Risk rating: **High** (third-party credentials, resident financial documents leaving the system, tenant isolation).

## 1. Existing architecture

| Area | What is there |
|---|---|
| Flutter | One app in `mobile/` (phone, field APK, desktop web). `features/<name>/{data,domain,presentation}`, Riverpod, go_router, Dio. Menu access through `core/navigation/route_access.dart` and server "forms". Strings through `context.tr`. |
| FastAPI | `routes → services → repositories → models/schemas`. Feature modules in `app/modules/`, shared services in `app/services/`, routers registered in `app/api/__init__.py`. |
| Database | PostgreSQL, SQLAlchemy, hand-written Alembic migrations, `TimestampMixin`. Tenant tables carry `society_id`. Tests use SQLite, plus a PostgreSQL CI job for named files. |
| Auth and RBAC | JWT with device sessions. Database-driven tiers in `core/dependencies.py` (`require_admin`, `require_admin_committee`, `require_manager_above`, ...), seeded by `core/rbac_seed.py`. |
| Tenancy | `core/tenant_scope.assert_society_access` (platform admin has `society_id = None` and passes). Suspended societies are refused in `core/society_gate.py`. |
| Background work | No Celery or queue broker. A daemon thread (`modules/automation/scheduler.py`, every 600 s); a durable outbox with leases and `SKIP LOCKED` in `accounts_agent/services/notify_outbox.py`; a separate optional worker process for the Accounts Agent. Uvicorn runs one worker (`start.sh`). |

## 2. Existing billing functionality

- **Generation:** `BillingService.generate_bills_for_cycle` / `generate_selected_bills` create `GENERATED` bills. `issue_bill` / `issue_all_bills` move them to `ISSUED`, one locked transaction per bill, post to accounts and add in-app notifications. Routes are in `modules/billing/routes/billing.py`.
- **Who a bill belongs to:** `maintenance_bills.resident_id` is set at generation to the flat's primary active resident, otherwise another active resident. It can be empty.
- **Email addresses:** `residents.email` (nullable), `tenants.email` (nullable), `users.email` (required, but may be a `@duxos.local` placeholder). `residents.comm_preference` exists and defaults to `app_only`.
- **PDFs:** built on demand with reportlab by `BillingService.generate_bill_pdf(bill_id)`. **They are not stored.** Cycle-level combined PDF and ZIP downloads already exist.
- **Bulk:** generate, issue-all, `bills.pdf`, `bills.zip`. There is no bulk send.
- **Email:** `app/services/email_service.py` sends plain text through **one platform-wide** SMTP account from environment variables, on a daemon thread, with no attachments, no record and no retry. It is used only for new-society notices.
- **Notifications:** `NotificationService` handles in-app and push. Its `EMAIL` channel is a stub that logs and reports success.

## 3. Reuse map

| Need | Reuse | Gap |
|---|---|---|
| SMTP transport | `EmailService` | Per-society credentials, attachments, errors returned to the caller |
| Secret encryption | `cryptography` (already pinned through `python-jose[cryptography]`) | Nothing encrypts data today |
| Background processing | Lease and back-off pattern of `notify_outbox`; thread start-up pattern of `scheduler` | A bill email queue |
| Bill PDF | `BillingService.generate_bill_pdf` | None |
| Audit | `audit_logs` through `AuditService` | A strict mode: preference changes must fail if their audit entry cannot be written |
| Errors | `utils/exceptions.py` (validation replies carry messages, not submitted values) | Plain-language mapping of SMTP errors |
| Email history | None. `notifications` requires a `user_id` and many residents have no login | New log table |

## 4. Missing functionality

Society-level mail settings; encrypted App Password; connection test; recipient resolution; single and bulk send; PDF
attachment; delivery log; retry; duplicate protection; daily cap; an explicit email opt-out; an authorised billing
recipient marker; screens for all of these.

## 5. Proposed design

### 5.1 Flow

```
Manager: Email bill(s) → API checks society, role, bill status, recipient
   → rows in bill_email_logs (status queued)          ← the request returns here
Sender thread: claim one → re-check bill → build PDF → decrypt password
   → smtp.gmail.com:587 STARTTLS (verified) → sent / failed / unconfirmed
```

### 5.2 Database changes (migration `a9d2f4c6e8b1`, applied)

Existing tables cannot hold the settings or the history: `societies` is widely serialised (a secret there could leak into a
response), and `notifications` cannot address a resident without a login. Both new tables use `TimestampMixin`
(`id`, `created_at`, `updated_at`, `is_active`).

**New table `society_email_settings`**

| Column | Type | Rule | Why |
|---|---|---|---|
| `society_id` | UUID | not null, unique, FK `societies` cascade | One account per society |
| `gmail_address` | String(255) | not null | Sending account |
| `app_password_encrypted` | Text | not null | Ciphertext only |
| `sender_name` | String(120) | not null | What residents see |
| `reply_to` | String(255) | nullable | Where replies go |
| `is_enabled` | Boolean | not null, default false | Turn off without deleting |
| `daily_limit` | Integer | not null, default 400, > 0 | Stay under Gmail's cap |
| `last_test_at`, `last_test_ok`, `last_test_error` | DateTime, Boolean, String(300) | nullable | Whether the setup works |
| `updated_by` | UUID | nullable, FK `users` set null | Accountability |

Removing the settings deletes the row, so the credential does not linger; the audit log keeps the record.

**New table `bill_email_logs`** (queue and history: one row per send or skip of one bill)

| Column | Type | Rule | Why |
|---|---|---|---|
| `society_id` | UUID | not null, FK `societies` cascade | Isolation |
| `bill_id` | UUID | nullable, FK `maintenance_bills` set null | History survives deletion |
| `invoice_number` | String(30) | not null | Readable after deletion |
| `resident_id` | UUID | nullable, FK `residents` set null | Actual recipient |
| `recipient_email` | String(255) | nullable (skipped rows) | Address actually used |
| `recipient_basis` | String(20) | `primary_owner` or `authorised_alternate` | Why that person |
| `fallback_reason` | String(30) | `primary_opted_out` or `primary_no_email` | Why not the primary owner |
| `skip_reason` | String(40) | see 5.4 | Why nothing was sent |
| `subject` | String(255) | nullable | What went out |
| `status` | String(12) | `queued`, `sending`, `sent`, `failed`, `unconfirmed`, `skipped` | Lifecycle |
| `attempts` | Integer | not null, default 0 | Automatic retry count |
| `send_no` | Integer | null only for rows skipped before queueing; `1` first send, `n+1` each confirmed resend | Durable idempotency |
| `resend_of_id` | UUID | nullable, FK `bill_email_logs` set null | Which send this repeats |
| `resend_reason` | String(300) | required on a resend | Why it was repeated |
| `next_attempt_at`, `locked_until`, `locked_by`, `sent_at` | DateTime, DateTime, String(60), DateTime | nullable | Back-off and safe claiming |
| `error_code`, `error_message` | String(40), String(300) | nullable | Plain-language failure |
| `batch_id` | UUID | nullable | Bulk progress |
| `requested_by` | UUID | nullable, FK `users` set null | Accountability |

Constraints and indexes, all declared on the model too so SQLite tests enforce them:

- **`UNIQUE (bill_id, send_no)`, across every status.** This is the durable duplicate guard: it still holds after a send completes.
- Unique partial index on `bill_id` where `status in ('queued','sending')`: at most one send of a bill in flight.
- Check: `status` of `queued`, `sending`, `sent`, `failed` or `unconfirmed` requires `send_no`.
- Check: `send_no > 1` requires `resend_reason`.
- Indexes `(society_id, status, next_attempt_at)` and `(batch_id)`.

`society_purge` already picks up any table with `society_id`.

**Three new columns on `residents`** (existing rows get `false` or null, so nothing changes for them)

| Column | Type | Rule | Changed by |
|---|---|---|---|
| `bill_email_opt_out` | Boolean | not null, default false | The resident; office staff only if the resident has no app login |
| `bill_email_opt_out_by` | String(8) | null, `resident` or `office`: who recorded the current opt-out | Set by the server |
| `is_billing_recipient` | Boolean | not null, default false; check: only `owner` or `co_owner` | Society admin or committee |

Both are per resident record, so a person with two flats has one setting per flat. `comm_preference` is unchanged and not
consulted. If a resident is deactivated or stops being an owner or co-owner, the service clears `is_billing_recipient`.
No other table changes. Preference history uses the existing `audit_logs` table (section 5.6).

### 5.3 API (`/api/v1`)

| Method and path | Access | Purpose |
|---|---|---|
| `GET /billing/email-settings/{society_id}` | manager and above | Settings with `has_password`; **never the password** |
| `PUT /billing/email-settings/{society_id}` | Society Admin, Platform Admin | Save or configure; an omitted password keeps the stored one |
| `DELETE /billing/email-settings/{society_id}` | Society Admin | Remove the credential; queued mail becomes `failed` (`cancelled`) |
| `POST /billing/email-settings/{society_id}/test` | Society Admin, Platform Admin | Log in, then send a test mail to the caller only |
| `PUT /residents/{resident_id}/bill-email-preference` | the resident; office staff for a resident without a login | Record or withdraw the opt-out; office changes need a reason |
| `PUT /residents/{resident_id}/billing-recipient` | Society Admin, committee | Authorise or withdraw an alternate recipient |
| `POST /billing/bills/{bill_id}/email` | manager and above | First send, or with `{resend_of, reason, confirm: true}` a confirmed resend |
| `GET /billing/cycles/{cycle_id}/email-preview` | manager and above | Counts: to send, no address, already sent, over today's limit |
| `POST /billing/cycles/{cycle_id}/email` | manager and above | Queue the cycle (optional `wing_id`, `bill_ids`) |
| `GET /billing/cycles/{cycle_id}/email-log` | manager and above | Status per bill and progress |
| `POST /billing/email-logs/{log_id}/retry` and `POST /billing/cycles/{cycle_id}/email/retry-failed` | manager and above | Retry |

All are additive. The existing resident create, update, import and edit-request paths do not accept the two new fields; resident responses include them for the office and the person concerned.

### 5.4 Behaviour rules (recommended defaults)

- **Which bills:** `ISSUED`, `PARTIALLY_PAID`, `OVERDUE` in bulk; `PAID` only one at a time. Never `GENERATED` or `CANCELLED`. Status is re-checked just before sending.
- **Recipient (owners only):**
  1. No active primary owner recorded for the flat: skip (`no_primary_owner`) and report to the office, even if an authorised alternate exists.
  2. Primary owner has a usable email and has not opted out: send to them.
  3. Primary owner has opted out, or has no usable email: send to another active owner or co-owner who is an authorised billing recipient, has a usable email and has not opted out. One person per bill, the earliest registered.
  4. Nobody eligible: skip and record `primary_opted_out_no_alternate` or `no_email_no_alternate`.
  If the primary owner is both opted out and without an email, the reason recorded is the opt-out.
- **Never a recipient:** tenants, family members, dependents. The bill's `resident_id` is not used as the address, because generation can set it to a non-owner.
- **Opt-out, always respected:** an opted-out person is never emailed, by first send, retry or resend. No one, including an admin, can override it for one send. An address is also blocked if any resident record of the same flat, active or not, has it (compared without case) with an opt-out, so re-adding or duplicating a record does not undo it; opting back in clears all of those. Eligibility is checked again immediately before handover to Gmail; if the queued recipient is no longer eligible the row becomes `skipped` (`no_longer_eligible`) and is not redirected silently. An opt-out made after handover cannot recall the message.
- **Unusable address:** empty, invalid or a `@duxos.local` placeholder. `app_only`, the default preference, does not block bill email.
- **Office report:** the cycle preview and log list every skipped flat with its reason.
- **Issue and email stay separate manual actions.** Issuing a bill, singly or with Issue All, never sends mail.
- **Duplicates:** see 5.5.
- **Retry:** automatic with back-off (up to 3) only for failures before Gmail accepted the message (network, temporary 4xx). Wrong password pauses the society's queue at once. A quota refusal defers the rest to the next day. A bad recipient fails without retry. A stale `sending` row, or a connection lost after the message was handed over, becomes `unconfirmed`. It is never retried automatically or by "Retry failed"; only a confirmed resend (5.5) can send it again.
- **Pacing:** one mail every few seconds per society, 400 per rolling 24 hours by default (configurable), so one society's run does not starve another.
- **Sender:** one daemon thread in the web process, woken on enqueue, also polling about once a minute. The 600 s automation loop is too slow, and the Accounts Agent worker is optional in deployment.

### 5.5 Duplicate-send rules

A row in `bill_email_logs` is one **intent to send** a bill, identified durably by `(bill_id, send_no)`.

| Latest row for the bill | First-send or bulk send | Retry | Confirmed resend |
|---|---|---|---|
| None, or only `skipped` rows without a number | Creates `send_no = 1` | – | Refused |
| `queued` or `sending` | Returns that row; nothing new | – | Refused |
| `failed` (not handed to Gmail) | Not included in bulk | Reuses the same row and number | Refused: use retry |
| `skipped` with `send_no = 1` | Reuses the same row and number, rules applied afresh | – | Refused |
| `skipped` resend (`send_no > 1`) | Skipped: an earlier send exists | – | Reuses that row, after a new confirmation and reason |
| `sent` | Skipped as already sent | Refused | Creates `send_no + 1` |
| `unconfirmed` | Skipped, listed for review | Refused | Creates `send_no + 1`, warning that it may have arrived |

- **Bulk never repeats:** a bill with any `sent` or `unconfirmed` row is left out of bulk send, and "Retry failed" covers `send_no = 1` rows only. A failed resend is retried one at a time.
- **Confirmed resend:** one bill at a time, never in bulk. The request names the send it repeats (`resend_of`), which must be the latest, with `confirm: true` and a reason. The new row's number is that row's plus one, so a double click, a repeated request or two users acting together collide on the unique key and get the existing row back.
- **One worker per send:** a row is claimed by a conditional update from `queued`, and `sending` is committed before anything is handed to Gmail. A stale `sending` row becomes `unconfirmed`, never `queued` again.
- **Back to `queued` automatically** only when it is certain Gmail did not accept the message.
- **Reuse is audited:** requeueing a `failed` or `skipped` row records its previous reason.
- **Limit:** this stops DuxOS sending the same intent twice. SMTP cannot prove what Gmail did when a connection is lost, which is why `unconfirmed` exists.
- A cancelled bill that is billed again is a new `bill_id`, so it is a new send.

### 5.6 Preference audit

Every change to `bill_email_opt_out` or `is_billing_recipient`, by office staff, by the resident or by the system, writes one `audit_logs` row
**in the same transaction** as the change. If the row cannot be written, the change is rolled back.

| Required | Where |
|---|---|
| Actor | `user_id` and `user_email`; system changes name the action that caused them |
| Timestamp | `created_at` (UTC) |
| Resident | `entity_type = Resident`, `entity_id` |
| Change | `old_values`, `new_values`, including `society_id`, how it was made (`resident`, `office`, `system`) and the reason |

### 5.7 This is not a second notification system

In-app and push stay in `NotificationService`. SMTP stays in `EmailService`, which gains per-society delivery while
`send()` and `_deliver()` keep their signatures, so platform notices and their tests are unaffected. The new table holds
bill mail state only. The `accounts_agent` tables are not reused (their meaning is agent alerts).

## 6. Files to change

| File | Change and reason |
|---|---|
| `backend/app/services/email_service.py` | Add a method taking explicit SMTP credentials and attachments, with verified TLS and raised errors. |
| `backend/app/core/config.py`, `backend/.env.example` | `EMAIL_CREDENTIALS_KEY` |
| `backend/app/models/__init__.py` | Register the two models |
| `backend/app/services/audit_service.py` | Strict mode that raises instead of only logging a failed write; existing callers unchanged |
| `backend/app/models/resident.py`, `backend/app/schemas/resident.py`, `backend/app/services/resident_service.py` | The two new resident fields and their rules |
| `backend/app/api/routes/resident.py`, `backend/app/core/privacy.py` | The two new endpoints; hide the flags from neighbours |
| `mobile/lib/features/resident_master/...` (`resident_form_screen.dart`, `edit_my_profile_screen.dart`, models) | Billing recipient switch for the office; own opt-out switch for the resident |
| `backend/app/api/__init__.py` | Register the new router |
| `backend/app/main.py` | Start the sender thread, honouring a disable flag for tests |
| `backend/requirements.in` (and lock comment) | Declare `cryptography` as a direct dependency; already installed |
| `.github/workflows/backend-ci.yml` | Add the new PostgreSQL concurrency test to the named list |
| `mobile/lib/features/society_settings/...` | "Bill email" tab (admin), datasource, model, provider |
| `mobile/lib/features/maintenance_billing/data/maintenance_billing_api.dart` | New calls |
| `.../screens/maintenance_bill_detail_screen.dart` | "Email bill" and last status |
| `.../screens/billing_cycle_screen.dart` | "Email bills", progress, status column and filter, retry |
| `mobile/lib/core/l10n/translations.dart` | English, Hindi, Marathi strings |
| `docs/MODULES/BILLING.md`, `DATABASE_MAP.md`, `docs/RAILWAY_SETUP.md` | Document setup, tables, plan requirement |

`billing_service.py`, `bill_pdf.py` and the calculator are only called, not edited.

### New files

| File | Holds |
|---|---|
| `backend/app/core/secret_box.py` | Encrypt and decrypt with Fernet (reusable for later secrets) |
| `backend/app/modules/billing/models/email.py` | The two models |
| `backend/app/modules/billing/routes/bill_email.py` | Routes (`billing.py` is already about 2,000 lines) |
| `backend/app/modules/billing/services/bill_email.py` | Settings, recipients, queueing, retry rules |
| `backend/app/modules/billing/services/bill_email_sender.py` | Claim and deliver loop |
| `backend/alembic/versions/<new>_bill_email.py` | Migration |
| `backend/tests/billing/test_bill_email.py`, `test_bill_email_pg.py` | Tests |
| `mobile/test/bill_email_test.dart` | Tests |
| Flutter widgets for the settings tab and send sheet | Screens |

## 7. Flutter UI

- **Society Settings → Bill email:** Gmail address, sender name, reply-to, App Password (write-only, shows "saved", never prefilled), how to create an App Password, "Test connection", on/off.
- **Resident form (office):** "Authorised billing recipient" for owners and co-owners (Society Admin and committee); "Do not email bills" editable by office staff only for a resident without a login, with a reason, otherwise read-only.
- **My profile (resident):** "Do not email my bills", saved directly. The billing recipient flag is shown read-only.
- **Bill detail:** "Email bill", with last sent time or failure reason; "Resend" asks for confirmation and a reason.
- **Cycle screen:** "Email bills" opens a summary (will send, to whom, no usable address, opted out, already sent, today's remaining limit), then progress and "Retry failed". The missing-address list tells the office which resident records to fix.
- No new menu screen, so no new "form" or role-grant migration.
- These need a `duxos-society-design` proposal and approval before they are built.

## 8. Security

| Concern | Control |
|---|---|
| Cross-society access | `assert_society_access` on every route, using the society of the bill, cycle or log row. The sender takes settings by the row's `society_id` and checks the bill matches it |
| Credential at rest | Fernet with `EMAIL_CREDENTIALS_KEY`, separate from `SECRET_KEY` so rotating logins does not destroy stored passwords. No key configured: refuse to save. Losing the key means re-entering passwords |
| Credential exposure | `SecretStr` input; never in a response, log, audit entry or error text; decrypted only in the sender and the test call |
| Server-side request abuse | Host and port are fixed to `smtp.gmail.com:587`; not user-editable |
| Transport | `starttls(context=ssl.create_default_context())`: certificate and host name verified, and no unverified fallback. Required before any society credential is stored or used |
| Who may change the account | Save: Society Admin, or Platform Admin configuring. Remove: Society Admin. Test: both. Committee and managers cannot. A dedicated guard checks the role or platform-admin flag itself, because the `admin` permission can be granted to other roles in the Permission Matrix. Sending: manager and above |
| Platform admin actions | Every configure and test is audited with the acting user and the society |
| Recipient consent | Opt-out enforced at queueing and again at send; alternates only if registered |
| Suspended or cancelled society | The sender checks account status itself; the API gate does not cover background work |
| Mail header injection | Validate addresses and strip line breaks from names and subjects |
| Privacy | One recipient per message, one bill per attachment, no CC or BCC lists |
| Audit | Settings save, delete and test; each queue action, retry and resend; every preference change (5.6) |
| Test abuse | Rate-limit the test endpoint |

### 8.1 Permission matrix

| Action | Platform Admin | Society Admin | Committee | Manager | Resident (own record) | Others |
|---|---|---|---|---|---|---|
| View society Gmail settings (never the password) | Yes | Yes | Yes | Yes | No | No |
| Save settings | Yes, audited | Yes | No | No | No | No |
| Test connection | Yes, audited | Yes | No | No | No | No |
| Remove settings | **No** | Yes | No | No | No | No |
| Preview, send, retry, view email log | Yes | Yes | Yes | Yes | No | No |
| Change own bill email opt-out | n/a | n/a | n/a | n/a | **Yes** | No |
| Change opt-out of a resident **with** a login | No | No | No | No | No | No |
| Record an opt-out for a resident **without** a login | No | Yes | Yes | Yes | n/a | No |
| Withdraw an office-recorded opt-out (resident without login) | No | Yes | Yes | Yes | n/a | No |
| Withdraw an opt-out the resident recorded | No | No | No | No | Yes | No |
| Change billing recipient flag | No | Yes | Yes | No | **No** | No |
| See a resident's two flags | Yes | Yes | Yes | Yes | Own only | No |

- "Office staff" means Society Admin, committee and Manager. "Without a login" means the record has no linked active user, the same test as `resident_login_status`.
- "Committee" means Chairman, Secretary, Treasurer and Member. "Others" covers Accounts Entry, supervisors, staff, security and tenants.
- "Resident (own record)" means the signed-in user is the one linked to that resident record (`residents.user_id`) in that society. It applies whatever other role they hold.
- A committee member or admin who is also a resident cannot set the billing recipient flag on their own record; another must do it.
- Saving, testing, removing and the billing recipient flag use dedicated role checks, not the editable `admin` or `admin_committee` permissions.
- Society isolation applies to every row above.

## 9. Testing

- **Settings:** password absent from every response, log and audit row; stored value is not the plain text; omitted password is kept; missing key refused.
- **Access:** each route with another society's ids (refused), and with resident, manager and admin roles.
- **Recipients:** each of the four rules in 5.4; tenant, family and dependent never chosen; unregistered co-owner skipped; no primary owner skipped even with an authorised co-owner; actual recipient, basis, fallback and skip reasons recorded.
- **Opt-out:** opted-out primary falls back to an eligible authorised alternate; opted-out alternate never receives; opting out after queueing stops the send; `app_only` still receives.
- **Permissions:** every cell of 8.1, including: a resident cannot change another's opt-out or any billing recipient flag, including their own; the flags cannot be set through resident create, update, import or edit requests; a platform admin cannot remove settings or set the flag; a role granted `admin` through the Permission Matrix gains none of these.
- **Manual only:** issuing and Issue All create no email rows.
- **Sending** (fake SMTP, no real mail): the attachment is that bill's PDF; wrong password, quota, temporary and permanent errors; TLS context is passed.
- **Duplicates and recovery:** every cell of the 5.5 table; a second first-send after `sent` creates nothing; concurrent and repeated resends yield one new row (PostgreSQL); two senders claim once; stale `sending` becomes `unconfirmed`.
- **Preference audit:** actor, timestamp and resident on every change; a forced audit failure leaves the preference unchanged.
- **Office opt-out:** allowed only without a login; cannot withdraw a resident's own; survives deactivating and re-adding the record.
- **Limits:** daily cap defers the remainder.
- **TLS:** a certificate that is untrusted or for the wrong host is refused and no login is attempted.
- **Unconfirmed:** skipped by automatic and bulk retry; a manual resend needs confirmation and is audited.
- **Preservation:** bill amounts, statuses and PDF bytes for existing bills are unaffected by emailing; issuing sends no mail.
- **Regression:** existing billing, PDF and onboarding tests; migration up and down with a single head.
- **Flutter:** `flutter analyze --no-fatal-infos`, widget tests for the three surfaces, phone and desktop.

### 9.1 Mandatory pre-production check on Railway

Run from the deployed service, not from a developer machine. Redeploy first if the service was last deployed before the
move to Pro.

| Check | Passes when |
|---|---|
| Connect to `smtp.gmail.com:587` | Connection opens within the timeout |
| STARTTLS with certificate verification | Handshake succeeds with the deployed image's certificate store |
| Log in with a test Gmail account and App Password | Gmail accepts it |
| Send one test bill PDF to an address the team controls | It arrives and the attachment opens |

Record the date, environment and result. **Production use is not enabled for any society until all four pass.**

## 10. Implementation sequence

| Step | Work | Why this order |
|---|---|---|
| 0 | Design review (done: final analysis approved) | They shape the schema and screens |
| 1 | Enforce and test TLS certificate verification for mail delivery; deploy | **Gate:** nothing below may store or use a society credential until this is live |
| 2 | Encryption helper, two tables, three resident columns, migration | Everything depends on them |
| 3 | Settings API with the access guard and audit, and connection test; run the first three checks of 9.1 on Railway | Proves connectivity before building more |
| 4 | Resident opt-out and billing recipient endpoints with their permission tests; recipient rules; single bill send and log, with the 5.5 duplicate rules, preference audit and `unconfirmed` handling; complete check 9.1 | Smallest end-to-end path |
| 5 | Queue, sender, bulk, retry, limits | Builds on 4 |
| 6 | Design approval, then Flutter | Design gate |
| 7 | Independent QA with `duxos-tester`, repeat 9.1 on the release build, then release | Release evidence |

### 10.1 Progress

| Step | State | Where |
|---|---|---|
| 1 | Merged and deployed | PR 468 |
| 2 | Merged and deployed | PR 477 |
| 3 | Merged and deployed; the first three checks of 9.1 passed on Railway on 2026-12-28 with a test account | PR 479 |
| 4 | Merged and deployed; a bill emailed from the app arrived (2026-12-29) | PR 487 |
| 5 | Built locally: queue, sender, bulk, retry, daily limit; not merged | |
| 6 | Screens for steps 3 and 4 merged and deployed; bulk screens not started | PR 488, PR 489 |
| 7 | Not started | |

Settled while building Step 3: an App Password must be 16 letters or digits; a new Gmail address needs a new App
Password; one connection test a minute per society; the daily limit is 1 to 2000.

The database does not check that a log row's bill, resident, earlier send or user belongs to the same society; the
Step 4 service does. Step 5: the sender runs in the web process when `SCHEDULER_ENABLED` is on; without it a single send still
happens inside the request and bulk mail waits. A wrong App Password pauses the queue until someone asks to send again
or a test passes. A resident sharing an address with another record that has its own login cannot lift that
person's opt-out.

A rollback must not downgrade the database. The release before a migration cannot run `alembic upgrade head` against the
migrated database: revert behaviour and keep the migration and model files, or set `RUN_MIGRATIONS=false` before
deploying a full revert and set it back afterwards.

Billing generation, issuing and PDF code are called, never edited. Deployment: set `EMAIL_CREDENTIALS_KEY`, run the
migration, ship the backend before the app. Rollback: disable the feature per society or stop the sender.

## 11. Approved decisions

| # | Decision |
|---|---|
| 1 | Society admin only can save or remove society Gmail settings. |
| 2 | Default `app only` preference does not block bill emails, but an explicit email opt-out must be respected. |
| 3 | Only owners receive bills in V1. |
| 4 | Bill emailing remains a separate manual action, not automatic on bill issuance. |
| 5 | Platform admins may configure or test society Gmail, with audit logging. |
| 6 | If the primary owner has no usable email, another owner/co-owner may receive the bill only if registered as an authorised billing recipient. Record the actual recipient. |

### 11.1 Approved design points

| # | Decision |
|---|---|
| 1 | Platform admins may save and test society Gmail settings but cannot remove them. |
| 2 | If the primary owner opts out, do not email that owner. Check for another authorised owner/co-owner who has not opted out; send to that person if eligible, otherwise skip and record the reason. |
| 3 | Residents control their own bill email opt-out. Only authorised society admins or committee members change the authorised billing recipient flag. Residents cannot authorise themselves. |
| 4 | If no primary owner is recorded for a flat, skip it and report it to the office. |

### 11.2 Final clarifications

| # | Clarification |
|---|---|
| 1 | Authorised society office staff may record `bill_email_opt_out` for residents who do not have an app login. |
| 2 | Every administrative preference change records the actor, timestamp and resident. |
| 3 | Residents can manage their own opt-out. |
| 4 | Only authorised society admins or committee members can change `is_billing_recipient`. |
| 5 | An explicit opt-out is always respected. |
| 6 | Duplicate prevention is durable across completed sends, with explicitly confirmed manual resends (5.5). |

## 12. Out of scope for V1

OAuth and Gmail API, other providers, receipts or reminder emails, editable templates, scheduled sending, open or bounce
tracking. A bounce arrives in the society's Gmail inbox; "sent" means Gmail accepted the message, not that it was delivered.
