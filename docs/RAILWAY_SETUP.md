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

## Accounts Agent AI assistant (optional, API service only)

Off unless **both** are set on the **web/API service** (not needed on the worker, never in Flutter or any public build config):
`ACCOUNTS_AGENT_AI_ENABLED=true` and `OPENAI_API_KEY=<secret>`. `OPENAI_MODEL` (default `gpt-5.4-mini`) and the timeout/limit variables are listed in
`docs/ACCOUNTS_AGENT_ASSISTANT.md`. Check `GET /api/v1/accounts-agent/chat/status` while signed in. Monitoring, findings and alerts work without it.
