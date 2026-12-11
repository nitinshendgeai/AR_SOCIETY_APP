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
designations, shifts), so every module opens normally. On top:

- **Structure:** 3 wings, 24 flats, 8 residents, 8 vehicles, 4 staff.
- **Complaints (10):** open to closed, plus one rejected. Two are filed by `resident@arsdemo.com` (flat A101), so the
  resident sees them in their own list. Complaints are auto-assigned to the Manager and the Manager works them.
- **Notices (7):** 6 published (AGM, water shutdown, dues reminder, New Year event, lift maintenance, parking rules;
  two ask for acknowledgement) and 1 draft.
- **Billing:** 4 charge heads (maintenance, sinking fund, repair fund, water), 3 monthly cycles (this month and the 2
  before it), 72 bills issued, with receipts recorded through the normal payment path: the oldest month is mostly
  collected, the current one barely started, one bill in seven part-paid. Unpaid bills show in dues and defaulters and
  carry arrears and interest into later bills, and the receipts are posted to the books.

Dates are relative to the day the seed is run, so run it shortly before a demo for the freshest picture.
Complaints, notices and billing are only created the first time; to rebuild them, clean the society's data from the
Platform Console and run the seed again.

## Notes
- The society is ACTIVE with a 10-year subscription: it never shows a trial countdown or expires.
- Logins do not ask for a password change. The password is public, so **never put real data in this society**.
- It is a separate tenant: its logins cannot see any other society's data.
