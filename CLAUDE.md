# DuxOS Society

Society ERP: FastAPI backend in `backend/`, one Flutter app in `mobile/` that serves phone, the Android field APK
(`APP_EDITION=field`) and desktop web.

- **New requirements, feature requests and cross-discipline changes:** start with the `duxos-analysis` skill (`.claude/skills/duxos-analysis/`) to clarify scope, assess impact and select the appropriate specialist skills.
- General rules for AI-assisted development: `docs/AI_DEVELOPMENT_RULES.md` (inspect before writing; don't duplicate).
- **Implementation and engineering work** (backend, Flutter, API, database, integrations, debugging, refactoring and release engineering): use the `duxos-developer` skill (`.claude/skills/duxos-developer/`).
- **Independent QA and verification work** (test planning/execution, regression, API/client validation, security/RBAC/tenant checks, financial integrity and release-readiness reporting): use the `duxos-tester` skill (`.claude/skills/duxos-tester/`). The tester reports evidence and defects; it does not silently change implementation or authorize releases.
- Architecture: `docs/ARCHITECTURE.md`, `DATABASE_MAP.md`, `docs/USERS_AND_ROLES.md`, module docs in `docs/MODULES/`.
- **Any UI/UX work** (audit, brand, design system, layout, navigation, dashboards, screen redesign, accessibility,
  localization, visual QA): use the `duxos-society-design` skill (`.claude/skills/duxos-society-design/`). It is
  phase-gated: propose, then wait for explicit approval before implementing or starting the next phase.
  Progress: `docs/ui-ux/PROJECT_STATUS.md`; decisions: `docs/ui-ux/DESIGN_DECISIONS.md`.
- Flutter checks (from `mobile/`): `flutter analyze --no-fatal-infos`, `flutter test`.
