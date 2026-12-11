# Role-aware design

Design follows who uses a screen and on what device. Access is decided by the backend and the existing client
guards; a redesign never widens or narrows it.

## How access works (verify in code before each phase)

1. **Backend** is the authority: every endpoint returns 403 for unauthorised roles
   (`backend/app/core/rbac_seed.py`, `docs/USERS_AND_ROLES.md`, `docs/RBAC_MATRIX.md`).
2. **Form codes:** `GET /roles/forms/mine` → `myFormCodesProvider`. The menu (`appMenuCategories` in
   `core/navigation/app_menu.dart`) shows only items whose form code is granted; empty categories disappear.
   Admins regrant forms per role at runtime (Forms Matrix), so **never hardcode visibility by role name** in UI.
3. **Route guard:** `core/navigation/route_access.dart` `_prefixToForm` bounces typed URLs for management screens
   without a grant. Resident/staff screens are intentionally not guarded there.
4. **Field edition:** `core/config/edition.dart`. `APP_EDITION=field` (Android APK) keeps only
   `AppEdition.fieldFormCodes` (visitors, parcels, domestic_help, complaints, notices, amenities, meetings, polls,
   documents, certificates, my_bills, edit_my_info, lights_check, gym_desk, staff) and only `fieldRoles` (Resident,
   Tenant, Security Staff, Security Supervisor, Technical Staff, Technical Supervisor, Gym Trainer). Admin, committee,
   manager and platform-admin users are told to use the web app.

## Landing page by role (`userRoleHome` in `app_router.dart`)

| Role(s) | Home | Primary profile |
|---|---|---|
| Platform Admin | Platform console | Desktop |
| Admin / Society Admin | Admin dashboard | Desktop (phone via full web build) |
| Committee (Chairman, Secretary, Treasurer, Member) | Committee dashboard | Desktop and phone |
| Manager | Manager dashboard | Desktop |
| Security Supervisor | Security dashboard | Phone |
| Other Supervisors (Housekeeping, Technical) | Supervisor dashboard | Phone |
| Staff, Gym Trainer, Technical Staff | Staff home | Phone |
| Security | Security dashboard | Phone |
| Resident, Tenant (default) | Resident dashboard | Phone |

Order of checks matters (e.g. Security Supervisor before generic Supervisor); read the function, don't infer.

## Phone tabs by role (`_tabPreference`, `phoneTabsFor`)

- Admin / committee / manager: Home + Operations, Finance, People hubs.
- Security: Visitors, Notices, Complaints.
- Resident: Bills, Visitors, Notices, Complaints.
- Field staff: Gym, Notices, Complaints, Visitors (first three granted).

## Screen brief (required before any redesign)

```markdown
### <Screen name>
- Route / file: `AppRoutes.x` → features/<module>/presentation/screens/<file>.dart
- Form code(s): <code> (menu) / <prefix → code> (guard) / none (resident/staff screen)
- Roles that reach it: <from grants + dashboards linking to it>
- Menu group / hub / tab: <category> / <hub> / <tab or none>
- Field APK: yes / no
- Primary profile: phone-first | desktop-first | both
- Main jobs per role: <role → task>
- Current pattern: AppPage | raw Scaffold | table+cards | …
- States today: loading / empty / error / denied / success / offline
- Tests: <files>
```

## Design guidance per audience

- **Residents and tenants** (phone, field APK): warm, simple, few choices. Dues and visitor approvals first. Large
  type for amounts. Every action reversible or confirmed.
- **Security at the gate** (phone, often outdoors, gloves, glare): highest contrast, biggest targets, fewest steps
  to log/approve a visitor; works with flaky connectivity (`ConnectionBanner`, retry); the visitor alert ring must
  stay intact (`core/push/visitor_alert.dart`).
- **Field staff** (phone): attendance, duties, checklists; checkbox-heavy, offline-tolerant; geo attendance flows.
- **Managers, committee, admins** (desktop first): dense tables, filters, bulk actions, exports, keyboard entry for
  accounts; phone access for approvals and quick looks.
- **Platform admin** (desktop): console only; no society bottom bar.

## Rules

- Never bypass or weaken backend authorization, the route guard, form-code filtering or the field edition.
- Don't show controls a user can't use: derive visibility from granted form codes (or existing role helpers such as
  `user.isAdminOrCommittee` where the code already does so), and still handle a 403 gracefully.
- A **permission-denied** state is a designed state: explain plainly, offer the way home; no raw error text.
- When a role sees a screen in a reduced form (e.g. "My Complaints" vs. all complaints), design both variants.
- Changes to roles, form codes, menu placement or hubs are routing/permission changes: they need explicit approval
  and are normally out of scope for a design phase.
