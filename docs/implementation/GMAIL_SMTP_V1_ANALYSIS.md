# Gmail SMTP for maintenance bills (V1): analysis

**Status:** analysis only, awaiting review. No source, schema or configuration has been changed.
**Date:** 27 December 2026. **Alembic head at analysis:** `f1b8d3a5c7e9`.
**Confirmed:** the Railway service is on the **Pro** plan. V1 uses each society's own Gmail account over SMTP with an App Password.

## 0. Summary

The feature fits the current architecture with **two new tables, no new runtime package, one new server secret** and no
change to how bills are calculated, issued or printed. Bill PDFs and an SMTP sender already exist.

| # | Required before approving or releasing | Effect |
|---|---|---|
| 1 | **TLS certificate verification comes first.** `EmailService` must verify the server's certificate and host name. | **Mandatory gate:** in place, tested and deployed before any society credential is stored or used. |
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
| Tenancy | `core/tenant_scope.assert_society_access` (platform admin has `society_id = None` and passes). Suspended societies are refused in `core/society_gate.py`, but only on API requests. |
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
| SMTP transport | `EmailService` | Per-society credentials, attachments, verified TLS, errors returned to the caller |
| Secret encryption | `cryptography` (already pinned through `python-jose[cryptography]`) | Nothing encrypts data today |
| Background processing | Lease and back-off pattern of `notify_outbox`; thread start-up pattern of `scheduler` | A bill email queue |
| Bill PDF | `BillingService.generate_bill_pdf` | None |
| Audit | `AuditService.log(commit=False)` | None |
| Errors | `utils/exceptions.py` (validation replies carry messages, not submitted values) | Plain-language mapping of SMTP errors |
| Email history | None. `notifications` requires a `user_id` and many residents have no login | New log table |

## 4. Missing functionality

Society-level mail settings; encrypted App Password; connection test; recipient resolution; single and bulk send; PDF
attachment; delivery log; retry; duplicate protection; daily cap; screens for all of these.

## 5. Proposed design

### 5.1 Flow

```
Manager: Email bill(s) → API checks society, role, bill status, recipient
   → rows in bill_email_logs (status queued)          ← the request returns here
Sender thread: claim one → re-check bill → build PDF → decrypt password
   → smtp.gmail.com:587 STARTTLS (verified) → sent / failed / unconfirmed
```

### 5.2 Database (one migration, `down_revision = f1b8d3a5c7e9`)

Existing tables cannot hold this: `societies` is widely serialised (a secret there could leak into a response), and
`notifications` cannot address a resident without a login.

**`society_email_settings`** (one row per society)

| Column | Why |
|---|---|
| `society_id` unique, FK cascade | Isolation; one account per society |
| `gmail_address`, `sender_name`, `reply_to` | What residents see and where replies go |
| `app_password_encrypted` | Ciphertext only |
| `is_enabled`, `daily_limit` | Turn off without deleting; stay under Gmail's cap |
| `last_test_at`, `last_test_ok`, `last_test_error` | Show whether the setup works |
| `updated_by` | Accountability |

**`bill_email_logs`** (one row per send of one bill; it is both the queue and the history)

| Column | Why |
|---|---|
| `society_id`, `bill_id` (FK, `SET NULL`), `resident_id` | Scoping and history that survives deletion |
| `recipient_email`, `subject`, `invoice_number` | What actually went out |
| `status`: `queued`, `sending`, `sent`, `failed`, `unconfirmed`, `skipped` | Lifecycle |
| `attempts`, `next_attempt_at`, `locked_until`, `locked_by` | Retry and safe claiming |
| `error_code`, `error_message` | Why it failed, in plain words |
| `batch_id`, `requested_by`, `sent_at` | Bulk progress and accountability; no batch table needed |

Indexes: `(society_id, status, next_attempt_at)`, `(bill_id)`, `(batch_id)`, and a **unique partial index on `bill_id`
where status is `queued` or `sending`** (declared on the model too, so SQLite tests enforce it).
`society_purge` already picks up any table with `society_id`.

### 5.3 API (`/api/v1`)

| Method and path | Access | Purpose |
|---|---|---|
| `GET /billing/email-settings/{society_id}` | manager and above | Settings with `has_password`; **never the password** |
| `PUT /billing/email-settings/{society_id}` | admin | Save; an omitted password keeps the stored one |
| `DELETE /billing/email-settings/{society_id}` | admin | Remove the credential, cancel queued mail |
| `POST /billing/email-settings/{society_id}/test` | admin | Log in, then send a test mail to the caller only |
| `POST /billing/bills/{bill_id}/email?resend=false` | manager and above | Queue one bill |
| `GET /billing/cycles/{cycle_id}/email-preview` | manager and above | Counts: to send, no address, already sent, over today's limit |
| `POST /billing/cycles/{cycle_id}/email` | manager and above | Queue the cycle (optional `wing_id`, `bill_ids`) |
| `GET /billing/cycles/{cycle_id}/email-log` | manager and above | Status per bill and progress |
| `POST /billing/email-logs/{log_id}/retry` and `POST /billing/cycles/{cycle_id}/email/retry-failed` | manager and above | Retry |

All are additive. Existing endpoints and responses do not change.

### 5.4 Behaviour rules (recommended defaults)

- **Which bills:** `ISSUED`, `PARTIALLY_PAID`, `OVERDUE` in bulk; `PAID` only one at a time. Never `GENERATED` or `CANCELLED`. Status is re-checked just before sending.
- **Recipient:** the bill's resident; if they have no usable address, the flat's other active owner or co-owner (decision 6). Skip placeholder `@duxos.local` and invalid addresses and report them.
- **Issue and email stay separate actions.** Issue All never sends mail by itself.
- **Duplicates:** the unique index blocks a second queued copy; a bill already `sent` is skipped unless `resend=true`, which is confirmed in the app and audited.
- **Retry:** automatic with back-off (up to 3) only for failures before Gmail accepted the message (network, temporary 4xx). Wrong password pauses the society's queue at once. A quota refusal defers the rest to the next day. A bad recipient fails without retry. A stale `sending` row, or a connection lost after the message was handed over, becomes `unconfirmed`. It is never retried automatically or by "Retry failed"; only a person can resend it, after confirming, and that is audited.
- **Pacing:** one mail every few seconds per society, 400 per rolling 24 hours by default (configurable), so one society's run does not starve another.
- **Sender:** one daemon thread in the web process, woken on enqueue, also polling about once a minute. The 600 s automation loop is too slow, and the Accounts Agent worker is optional in deployment.

### 5.5 This is not a second notification system

In-app and push stay in `NotificationService`. SMTP stays in `EmailService`, which gains per-society delivery while
`send()` and `_deliver()` keep their signatures, so platform notices and their tests are unaffected. The new table holds
bill mail state only. The `accounts_agent` tables are not reused (their meaning is agent alerts).

## 6. Files to change

| File | Change and reason |
|---|---|
| `backend/app/services/email_service.py` | Add a method taking explicit SMTP credentials and attachments, with verified TLS and raised errors. Require certificate verification |
| `backend/app/core/config.py`, `backend/.env.example` | `EMAIL_CREDENTIALS_KEY` |
| `backend/app/models/__init__.py` | Register the two models |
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
- **Bill detail:** "Email bill", with last sent time or failure reason; a confirmation before resending.
- **Cycle screen:** "Email bills" opens a summary (will send, no address, already sent, today's remaining limit), then progress and "Retry failed". The missing-address list tells the office which resident records to fix.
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
| Who may change the account | Admin only (the credential can send mail as the society). Sending: manager and above, as for billing today |
| Suspended or cancelled society | The sender checks account status itself; the API gate does not cover background work |
| Mail header injection | Validate addresses and strip line breaks from names and subjects |
| Privacy | One recipient per message, one bill per attachment, no CC or BCC lists |
| Audit | Settings save, delete, test, each queue action and each resend |
| Test abuse | Rate-limit the test endpoint |

## 9. Testing

- **Settings:** password absent from every response, log and audit row; stored value is not the plain text; omitted password is kept; missing key refused.
- **Access:** each route with another society's ids (refused), and with resident, manager and admin roles.
- **Recipients:** primary, fallback, placeholder, missing, invalid.
- **Sending** (fake SMTP, no real mail): the attachment is that bill's PDF; wrong password, quota, temporary and permanent errors; TLS context is passed.
- **Duplicates and recovery:** double click, two requests at once and two senders (PostgreSQL); stale `sending` becomes `unconfirmed`; cancelled after queueing is skipped.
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
| 0 | Decisions in section 11 (done: approved) | They shape the schema and screens |
| 1 | TLS certificate verification in `EmailService`, with tests; deploy | **Gate:** nothing below may store or use a society credential until this is live |
| 2 | Encryption helper, models, migration | Everything depends on them |
| 3 | Settings API and connection test; run the first three checks of 9.1 on Railway | Proves connectivity before building more |
| 4 | Single bill send and log, with duplicate block and `unconfirmed` handling; complete check 9.1 | Smallest end-to-end path |
| 5 | Queue, sender, bulk, retry, limits | Builds on 4 |
| 6 | Design approval, then Flutter | Design gate |
| 7 | Independent QA with `duxos-tester`, repeat 9.1 on the release build, then release | Release evidence |

Billing generation, issuing and PDF code are called, never edited. Deployment: set `EMAIL_CREDENTIALS_KEY`, run the
migration, ship the backend before the app. Rollback: disable the feature per society or stop the sender.

## 11. Decisions (all six approved)

The recommended default was approved for each. This settles the design choices; it does not by itself start implementation.

| # | Question | Recommended default | If you choose otherwise | Status |
|---|---|---|---|---|
| 1 | Who may save or remove a society's Gmail account? | Society admin only | Committee members could also send mail as the society | **Approved** |
| 2 | Should `comm_preference` limit bill email? | No, ignore it for bills in V1 | It defaults to `app_only`, so nearly every resident would be skipped | **Approved** |
| 3 | Should tenants also receive the bill? | No, owners only | Needs tenant recipient rules and a second log row per bill | **Approved** |
| 4 | Email automatically when a bill is issued? | No, sending stays a separate action | A mistaken issue would reach residents at once | **Approved** |
| 5 | May a platform admin set or test a society's Gmail account? | Yes, audited | Societies must do all setup and troubleshooting themselves | **Approved** |
| 6 | If the bill's resident has no usable email, send to another active owner or co-owner of the flat? | Yes, and record who received it | Those flats get no email until the office adds an address | **Approved** |

The hosting plan question is closed (Pro, confirmed).

## 12. Out of scope for V1

OAuth and Gmail API, other providers, receipts or reminder emails, editable templates, scheduled sending, open or bounce
tracking. A bounce arrives in the society's Gmail inbox; "sent" means Gmail accepted the message, not that it was delivered.
