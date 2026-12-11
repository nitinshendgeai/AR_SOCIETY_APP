# DuxOS Society

Society ERP: FastAPI backend in `backend/`, one Flutter app in `mobile/` that serves phone, the Android field APK
(`APP_EDITION=field`) and desktop web.

- General rules for AI-assisted development: `docs/AI_DEVELOPMENT_RULES.md` (inspect before writing; don't duplicate).
- Architecture: `docs/ARCHITECTURE.md`, `DATABASE_MAP.md`, `docs/USERS_AND_ROLES.md`, module docs in `docs/MODULES/`.
- **Any UI/UX work** (audit, brand, design system, layout, navigation, dashboards, screen redesign, accessibility,
  localization, visual QA): use the `duxos-society-design` skill (`.claude/skills/duxos-society-design/`). It is
  phase-gated: propose, then wait for explicit approval before implementing or starting the next phase.
  Progress: `docs/ui-ux/PROJECT_STATUS.md`; decisions: `docs/ui-ux/DESIGN_DECISIONS.md`.
- Flutter checks (from `mobile/`): `flutter analyze --no-fatal-infos`, `flutter test`.
