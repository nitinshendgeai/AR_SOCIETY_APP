# Responsive guidelines

One codebase, two layout profiles, switched by width at `kDesktopBreakpoint = 1024`
(`mobile/lib/core/layout/app_shell.dart`). Use `isDesktopLayout(context)`; it re-evaluates as a browser window
resizes. A phone build never sees the desktop profile in practice, but a narrow browser window sees the phone profile,
so both profiles must work on web.

## How the shell decides

- `main.dart` `builder`: at ≥ 1024 wraps the app in `AppTheme.desktopTheme` (denser type, outlined controls).
- Every signed-in route renders inside `AppShell` (one `ShellRoute` in `app_router.dart`):
  - **≥ 1024:** `_Sidebar` (256 px, collapses to 72 via `sidebarCollapsedProvider`; groups expand for the active page),
    `_TopBar` (breadcrumbs from the active menu item, user menu, society switcher, language, look), then
    `EmergencyBanner`, `ConnectionBanner`, content centred at max `kContentMaxWidth = 1600`.
  - **< 1024:** `_PhoneFrame`: `PhoneBottomBar` on the main pages (role tabs and menu pages, `showsPhoneBar`), or a
    "← Dashboard" strip on pages without their own back, plus the same banners. Platform admins get no bar.
- Pages built with `AppPage` / `AppFormPage` already adapt (header placement, gutters, tabs at left on desktop,
  full-width submit on phone).

## Phone profile (< 1024 px)

- **Touch:** every tappable ≥ 48×48 (`AppSpacing.minTouch`), including icon buttons in dense rows and chips.
- **Navigation:** keep the existing conventions. Bottom bar = Home + up to 3 role tabs (`phoneTabsFor`,
  `_tabPreference`); admin/committee/manager get the Operations, Finance and People hubs (`MenuHub`,
  `/hub/<slug>`); the full menu is reached via More. Records and forms opened from a list rely on their own back.
  Bar labels are capped at 1.15× text scale: keep tab labels short (`_tabLabels`).
- **Primary action:** in thumb reach: bottom action bar (`AppFormPage` does this) or a FAB on lists. One primary per
  screen.
- **Lists:** cards, not tables. Key fact (amount, status, flat) top-right or as the title; secondary detail quiet.
- **Forms:** single column; `FormSection` stacks; dates via `FormDateField`; pickers in sheets (`showAppSheet`).
- **Gutters:** 16 (`AppSpacing.pageGutter`). Respect safe areas and the keyboard (`viewInsets`).
- **Orientation:** native builds are portrait-locked in `main.dart`; don't design landscape-only flows.
- **Performance:** the field APK runs on modest Android phones; keep the Command deck backdrop and heavy effects
  out of scrolling lists.
- **Test width:** ~390 (existing tests also use 411×860).

## Desktop web profile (≥ 1024 px)

- **Shell:** never add a second navigation inside a page; the sidebar and breadcrumbs are the navigation. Page header
  carries title, subtitle and actions (`AppPage.actions`, `HeaderActionButton`).
- **Density:** rely on `desktopTheme`; don't re-inflate sizes for desktop.
- **Lists:** `AppDataTable` with search (`TableSearchField`), sortable columns, `StatusPill`, row click to open.
  Use the established "table on desktop, cards on phone" switch:
  `isDesktopLayout(context) ? AppDataTable(...) : ListView(cards)`.
- **Forms:** `FormSection` gives title+explanation left and two field columns right; use `columns: 1` for long
  fields. Content width of forms is 1080 inside the 1600 shell.
- **Pointer and keyboard:** visible hover (`AppTheme.hoverFill`) and focus rings on every interactive element; logical
  tab order; Enter submits and Esc cancels where `AppFormPage`'s shortcut scope applies; mouse-drag scrolling is on
  (`AppScrollBehavior`).
- **Width:** content ≤ 1600; dashboards use multi-column `KpiGrid` / card grids rather than stretched single columns.
- **Web specifics:** pages can be opened by URL or reloaded: a page that needs `extra` must fall back (the router's
  `backToListWithoutRecord` / `sessionSocietyId`). Downloads use `shared/utils/file_saver.dart`.
- **Test width:** ~1440 (anything ≥ 1024 hits the desktop profile).

## Breakpoints

- The only app-level breakpoint is 1024. Do **not** introduce new breakpoints without architectural approval.
- Inside a component, adapting to the space it's given with `LayoutBuilder` (e.g. KPI columns) is fine when it uses an
  existing threshold from that component; prefer reusing the component.
- Known drift (record, don't fix outside an approved phase): local widths 430, 480, 520, 600, 720, 860, 900, 980 and
  `ResponsiveBody` 840/720.

## Dashboards

- One dashboard per role (`role_dashboards.dart`, `admin_overview.dart`); the same widget serves both profiles.
- Phone: hero greeting → the one thing to act on → short list of shortcuts → recent items. Desktop: KPIs row, then a
  two- or three-column grid of work queues and recent activity.
- Real data only: no placeholder metrics (see `docs/audit/PHASE_3_DASHBOARD_UX_AUDIT.md`). Every tile has loading,
  empty, error and no-access states.

## Checklist per screen

- [ ] Works at 390 and 1440, and at 1024 exactly (the switch point) and ~1023.
- [ ] No horizontal overflow on phone in Marathi at 1.3× text scale.
- [ ] Phone: primary action reachable, targets ≥ 48.
- [ ] Desktop: table, hover and focus present; no duplicate navigation.
- [ ] Both looks.
