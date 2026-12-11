# Demo society (for client presentations)

One command creates **AR Society Demo** (code `ARSDEMO`) with ready-made logins and sample data.

```bash
cd backend
DATABASE_URL="<target database>" SECRET_KEY="<secret>" python -m app.utils.seed_demo
```

Safe to run again (adds only what is missing). If someone changed a demo password during a demo:

```bash
python -m app.utils.seed_demo --reset-passwords
```

## Logins (all use password `Demo@12345`)

| Role | Login |
|------|-------|
| Society Admin | admin@arsdemo.com |
| Chairman | chairman@arsdemo.com |
| Secretary | secretary@arsdemo.com |
| Treasurer | treasurer@arsdemo.com |
| Manager | manager@arsdemo.com |
| Accounts Entry | accounts@arsdemo.com |
| Security | security@arsdemo.com |
| Resident (flat A101) | resident@arsdemo.com |

## What is in it
Built through the same path as a real registration (roles, screens, chart of accounts, maintenance elements,
designations, shifts), so every module opens normally. On top: 3 wings, 24 flats, 8 residents, 8 vehicles, 4 staff.

## Notes
- The society is ACTIVE with a 10-year subscription: it never shows a trial countdown or expires.
- Logins do not ask for a password change. The password is public, so **never put real data in this society**.
- It is a separate tenant: its logins cannot see any other society's data.
