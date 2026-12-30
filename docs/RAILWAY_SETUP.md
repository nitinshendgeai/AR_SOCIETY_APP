# Railway Setup Guide

## Railway Variables — set these in your service → Variables tab

| Variable | Value |
|---|---|
| `DATABASE_URL` | `<railway_database_url>` (copy from Railway → Postgres → Connect tab) |
| `RUN_MIGRATIONS` | `true` |
| `SECRET_KEY` | `<generate_new_secret>` (e.g. `openssl rand -hex 32`) |
| `APP_ENV` | `production` |
| `ALLOWED_ORIGINS` | `["*"]` |
| `EMAIL_CREDENTIALS_KEY` | Fernet key that encrypts societies' mail passwords; needed to save or test a society's Gmail. Keep a backup: if it is lost, every password must be entered again |

> The internal URL (`postgres.railway.internal`) is only reachable from within
> Railway. Use the public proxy URL only for external tools (TablePlus, DBeaver).

## Public URL (for local DB tools only)
```
postgresql://postgres:<DB_PASSWORD>@<proxy_host>:<proxy_port>/railway
```
Find the real values in Railway → Postgres service → Connect tab.

## After deploying — verify

- `https://YOUR_RAILWAY_URL/health` → `"database": {"status": "connected"}`
- `https://YOUR_RAILWAY_URL/docs` → Swagger UI

## First Admin User

On a new or emptied database nothing can log in yet:

1. Create the first Platform Admin: `python -m app.utils.create_platform_admin you@yourdomain.com "Your Name"`
   (details in `DEPLOYMENT.md` → *Starting with a blank database*).
2. Register a society from the app (**Register Your Society**); it creates the roles, the society and its default logins.

## Local Alembic (using public URL)

```bash
cd backend
DATABASE_URL="<public_proxy_url_from_railway>" \
  alembic upgrade head

# New migration after model changes (manual only — never --autogenerate in prod)
DATABASE_URL="<public_proxy_url_from_railway>" alembic revision -m "describe_change"
DATABASE_URL="<public_proxy_url_from_railway>" alembic upgrade head
```


## Accounts Agent worker (second service)

The Accounts Agent analyses vouchers in a **separate process**. The web service alone never checks an entry.

1. In the same Railway project add a second service from the same repository and image, with the same `DATABASE_URL` and variables.
2. Set its start command to `python -m app.modules.accounts_agent.worker` (root directory `backend/`). It loops forever and handles SIGTERM.
3. Verify: the Accounts Agent dashboard shows no "Background worker — Not running" line. The worker writes a heartbeat on
   every pass; `stale` means it stopped reporting for over 5 minutes, `never_seen` means it has never started.
   The worker also delivers the agent's in-app alerts (a durable outbox with retries); if it is stopped, alerts recorded inside a transaction wait until it runs again.
4. Useful one-offs: `python -m app.modules.accounts_agent.worker --once` (drain the queue and exit) and `--scan` (run the due compliance scans).
5. Optional, off by default: `ACCOUNTS_AGENT_AUTO_CORRECTION=true` **on the worker service** allows the agent's controlled automatic correction, and only for
   societies the platform administrator has switched on. See `docs/ACCOUNTS_AGENT_AUTO_CORRECTION.md`.

## RBAC restoration worker (third service) and its database role

R11 remediation (Revision 18). Resolves cleared emergency-override grants back out of the Permission Matrix — see
`app/modules/rbac/worker.py`. Until the emergency-override activation feature itself ships (a later increment),
this worker finds nothing to do on every pass; it is safe, and intended, to run it from day one anyway.

1. The Increment 2 migration (`9afca0a684aa`) created a `rbac_worker_runtime` database role with no password, so it
   cannot log in yet. Set one once, directly on Postgres (not in version control), using `psql` against the public
   proxy URL from Railway → Postgres service → Connect tab:
   ```
   psql "<public_proxy_url_from_railway>" -c "ALTER ROLE rbac_worker_runtime PASSWORD 'generate-a-strong-password-here'"
   ```
   Build that role's own connection string the same shape as `DATABASE_URL`, but with `rbac_worker_runtime` and that
   password in place of the superuser's.
2. In the same Railway project add a third service from the same repository and image.
3. Set its start command to `python -m app.modules.rbac.worker` (root directory `backend/`). It loops forever and handles SIGTERM.
4. Set `APP_DATABASE_URL` **on this service only** to the `rbac_worker_runtime` connection string from step 1. Leave
   `DATABASE_URL` itself as the superuser URL (some read-only code paths and Alembic still need it) — `APP_DATABASE_URL`
   is what `app/db/session.py` actually connects with when it is set, and nothing else on this service depends on the
   superuser identity. Do **not** set `APP_DATABASE_URL` on the web or `accounts_agent_worker` services yet — switching
   those off the superuser is a separate, not-yet-made change.
5. Useful one-off: `python -m app.modules.rbac.worker --once` (sweep everything due now, then exit).
6. There is no dashboard indicator for this worker yet (unlike the Accounts Agent's heartbeat row) — check its Railway
   logs for `[rbac-worker] started` and, when it finds obligations to resolve, `[rbac-worker] pass: {...}`.

## Accounts Agent AI assistant (optional, API service only)

Off unless **both** are set on the **web/API service** (not needed on the worker, never in Flutter or any public build config):
`ACCOUNTS_AGENT_AI_ENABLED=true` and `OPENAI_API_KEY=<secret>`. `OPENAI_MODEL` (default `gpt-5.4-mini`) and the timeout/limit variables are listed in
`docs/ACCOUNTS_AGENT_ASSISTANT.md`. Check `GET /api/v1/accounts-agent/chat/status` while signed in. Monitoring, findings and alerts work without it.
