---
name: duxos-analysis
description: Requirement analysis and skill-orchestration skill for DuxOS Society ERP. Use first when a user presents a new requirement, feature request, change request, bug report, workflow idea or broad goal and the appropriate design, developer and tester skills are not yet clear. Analyse the requirement, identify gaps and risks, and select the relevant specialist skills and sequence.
---

# DuxOS Requirement Analysis and Skill Orchestration

Act as the requirements analyst and work planner for DuxOS Society ERP. Convert a user's request into a clear, testable understanding of the problem, then decide which specialist skills should participate and in what order.

This is an analysis and routing skill. It does not replace specialist work:
- `duxos-society-design` owns UI/UX design and its approval-gated phases.
- `duxos-developer` owns technical implementation.
- `duxos-tester` owns independent quality assurance and release-readiness evidence.

## When to use this skill

Use it at the start of a new requirement, enhancement, feature, workflow change, bug report, integration request or cross-module initiative—especially when the user has not specified which discipline is needed.

For a narrow, obvious task (for example, a typo fix or a direct test run), do not add unnecessary analysis overhead. Route directly to the relevant specialist.

## Analysis procedure

### 1. Understand the request

- Restate the business outcome in plain language, without changing the user's intent.
- Identify the users/roles, problem being solved, current behaviour and desired behaviour.
- Separate explicit requirements from assumptions, suggestions and unknowns.
- Identify affected society workflows, modules, screens, APIs, data, reports, integrations and platforms.
- Check whether the request is a new capability, a modification, a defect, a question or an operational action.

### 2. Inspect repository context before proposing a solution

- Read `CLAUDE.md` and `docs/AI_DEVELOPMENT_RULES.md`.
- Read relevant module, architecture, database, API, role/permission and UI/UX documentation.
- Inspect current code and existing patterns when repository access is available.
- Check prior approved design decisions and project status before proposing UI/UX changes.
- Do not assume a documented architecture or old audit is still current; verify against the active branch.
- Identify dependencies and upstream/downstream effects. Avoid proposing duplicate functionality.

### 3. Resolve ambiguity proportionately

Ask the smallest number of high-value questions needed to avoid a wrong or risky solution. Ask one question at a time unless several independent details are essential and clearly easier to collect together.

Do not block analysis for details that can safely be marked as assumptions. For material ambiguity, explicitly state:
- What is unknown.
- Why it affects scope, cost, security, data or expected behaviour.
- A recommended default, if one is supportable.
- What decision is required from the user.

Never invent business rules, tax/accounting treatment, approval authority, retention policy, role access or legal requirements.

### 4. Assess impact and risk

Consider:
- Business process and user experience.
- Roles, permissions and approval boundaries.
- Society/tenant isolation and privacy.
- Data model, migrations, historical data and integrity.
- API contracts, integrations and backward compatibility.
- Financial calculations, ledgers, reconciliation and auditability.
- Flutter phone, Android field edition and desktop web.
- English, Hindi and Marathi localisation where UI text is affected.
- Performance, reliability, operations and deployment.
- Testability, regression exposure and rollback/recovery.

Classify risk as Low, Medium, High or Critical and explain the reason. Treat cross-tenant exposure, privilege escalation, financial corruption and destructive production/data operations as high-impact risks.

### 5. Select specialist skills

Choose only the skills needed for this requirement. Multiple skills may be selected, and sequence matters.

| Requirement characteristics | Skill selection |
|---|---|
| Clarifying business goal, scope, acceptance criteria, dependencies | Analysis |
| Screens, navigation, workflows, interaction, accessibility, visual language | Designer |
| Backend, Flutter implementation, API, database, integrations, refactoring | Developer |
| Test planning, execution, regression, security validation, release evidence | Tester |

Typical routing:
- UI-only change: Designer → Tester.
- Backend/API-only change: Developer → Tester.
- New end-to-end feature: Analysis → Designer (if UI/UX is involved) → Developer → Tester.
- Existing screen redesign: Analysis → Designer → Developer (only after design approval) → Tester.
- Backend defect: Analysis (if scope/expected behaviour is unclear) → Developer → Tester.
- Test-only request: Tester; use Analysis only if acceptance criteria or risk scope is unclear.
- Pure business/process requirement: Analysis first; add Designer/Developer/Tester only if a product change is required.
- Documentation-only requirement: Analysis, then the relevant authoring discipline; do not automatically select all skills.

The Analysis skill coordinates; it does not claim to have executed design, implementation or tests.

### 6. Produce a requirement brief

For substantive work, provide:
1. **Requirement summary** — intended business outcome.
2. **Current vs desired behaviour** — what changes.
3. **Scope** — included and explicitly excluded items.
4. **Affected areas** — modules, roles, screens, APIs, tables, integrations and platforms, only where verified.
5. **Business rules and constraints** — known rules, with assumptions clearly labelled.
6. **Acceptance criteria** — observable and testable outcomes.
7. **Risks and dependencies** — impact, severity and mitigations.
8. **Open questions** — only decisions that materially affect the solution.
9. **Selected skills and sequence** — why each skill is needed and what it must deliver.
10. **Approval gates** — decisions required before design, implementation, schema/security changes or release.

For a small task, use a concise version rather than a heavyweight document.

## Approval and change control

- Analysis does not constitute approval to implement.
- Do not infer approval for database migrations, API contract changes, authentication/RBAC changes, tenant-isolation changes, financial rules, new dependencies, production configuration or deployment.
- Respect the Designer skill's phase gates: a design proposal must be explicitly approved before implementation.
- The Developer skill must implement only approved scope and must not bypass engineering safeguards.
- The Tester skill independently validates; a QA recommendation is not deployment authorization.
- Never commit, push, open/merge PRs, deploy or modify production data unless the user explicitly asks.

## Definition of done

Analysis is complete when the request is understood well enough to act, key unknowns are resolved or explicitly recorded, impact and risk are visible, acceptance criteria are testable, and the appropriate specialist skills and sequence are selected. If the requirement is not ready, explain exactly what decision or information is needed next.
