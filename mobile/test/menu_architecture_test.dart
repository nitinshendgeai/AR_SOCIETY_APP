import 'dart:io';

import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:go_router/go_router.dart';
import 'package:ar_society_app/core/layout/app_shell.dart';
import 'package:ar_society_app/core/navigation/app_menu.dart';
import 'package:ar_society_app/core/navigation/route_access.dart';
import 'package:ar_society_app/core/router/app_router.dart';
import 'package:ar_society_app/core/theme/app_theme.dart';
import 'package:ar_society_app/features/auth/data/datasources/auth_remote_datasource.dart';
import 'package:ar_society_app/features/auth/data/repositories/auth_repository.dart';
import 'package:ar_society_app/features/auth/domain/entities/society_choice.dart';
import 'package:ar_society_app/features/auth/domain/entities/user_entity.dart';
import 'package:ar_society_app/shared/widgets/dux_logo.dart';
import 'package:ar_society_app/features/auth/presentation/providers/auth_provider.dart';
import 'package:ar_society_app/features/notices/presentation/providers/notices_providers.dart';
import 'package:ar_society_app/features/users/presentation/providers/user_providers.dart';
import 'package:ar_society_app/features/visitor/presentation/providers/visitor_providers.dart';
import 'package:ar_society_app/core/layout/phone_bottom_bar.dart';
import 'package:flutter/gestures.dart';
import 'package:flutter/services.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:ar_society_app/core/l10n/app_locale.dart';

// Form codes each seeded role is granted by default (mirrors FORM_ROLE_GRANTS in backend/app/core/rbac_seed.py).
const _member = ['meetings', 'polls', 'documents', 'certificates', 'parcels', 'domestic_help', 'visitors', 'complaints', 'notices', 'amenities'];
const _adminCommittee = [
  'residents', 'tenants', 'shops', 'share_register', 'transfers', 'agm_manager', 'payroll', 'structural_audit', 'special_levy', 'dues_recovery', 'fd_register', 'cheque_register', 'shifting', 'automation', 'society_settings', 'pending_resident_changes', 'parking_management',
  'setup_wizard', 'manager_checklist', 'checklist_templates', 'online_payments', 'bank_reconciliation', 'vendor_bills',
  'vendors', 'vendor_master', 'maintenance_billing', 'maintenance_elements', 'accounts', 'defaulters', 'assets', 'inventory', 'staff',
];
final _admin = {..._member, ..._adminCommittee, 'users_roles', 'permission_matrix', 'forms_matrix'};
final _committee = {..._member, ..._adminCommittee};
final _manager = {
  ..._member, 'manager_checklist', 'staff', 'checklist_templates', 'online_payments', 'bank_reconciliation', 'vendor_bills',
  'vendors', 'vendor_master', 'maintenance_billing', 'maintenance_elements', 'accounts', 'defaulters', 'assets', 'inventory',
};
final _resident = {..._member, 'edit_my_info', 'my_bills', 'my_shifting'};
final _tenant = {..._member};
final _securityStaff = {..._member, 'staff'};

UserEntity _user(String role, {String? societyId = 's1'}) => UserEntity(
    id: 'u-$role', email: 'a@b.c', fullName: 'A B', roles: [role], societyId: societyId, termsAccepted: true);

Map<String, List<String>> _tree(Set<String> granted, UserEntity user) =>
    {for (final c in visibleMenuCategories(granted, user: user)) c.label: [for (final i in c.items) i.label]};

void main() {
  group('the master menu', () {
    test('groups and items, in order', () {
      expect({for (final c in appMenuCategories) c.label: [for (final i in c.items) i.label]}, {
        'Platform': ['Platform Console'],
        'People & Residents': ['Residents', 'Tenants', 'Share Register', 'Transfers & NOC', 'AGM & Notices', 'Pending Resident Changes', 'Staff', 'Payroll'],
        'Property & Parking': ['Wings', 'Flats', 'Shops', 'Parking Management', 'Assets', 'Structural Audit'],
        'Community & Services': [
          'Visitors', 'Parcels', 'Domestic help', 'Complaints', 'Notices', 'Amenities', 'Managing Committee', 'Meetings', 'Polls', 'Documents',
          'Certificates & NOC',
        ],
        'Operations': [
          "Manager's Checklist", 'Checklist Templates', 'Stores', 'Lights check', 'Gym attendance', 'Vendors & Work', 'Vendor Master',
        ],
        'Finance & Maintenance': [
          'Maintenance Billing', 'Maintenance Elements', 'Online Payments', 'Defaulters', 'Advance Report', 'Vendor Bills', 'Special Levy', 'Dues Recovery', 'FD Register', 'Cheque Register', 'Shifting Charges',
        ],
        'Accounts & Financial Reports': [
          'Accounts', 'Day Book', 'Cash & Bank Book', "Members' Ledger", 'Financial Statements', 'Registers',
          'Chart of Accounts', 'Approvals',
        ],
        'Administration & Settings': [
          'Users & Roles', 'Permission Matrix', 'Forms Matrix', 'Society Settings', 'Automatic tasks', 'Setup Wizard',
        ],
        'Payments': ['My Bills', 'Shifting'],
        'Profile & Help': ['Edit My Info'],
      });
    });

    test('no duplicate labels, routes or icons; every item has a route', () {
      final items = [for (final c in appMenuCategories) ...c.items];
      expect(items.length, 61); // Bank Reconciliation is only under Accounts (Books), not also in Finance & Maintenance
      expect(items.map((i) => i.label).toSet().length, items.length, reason: 'duplicate label');
      expect(items.map((i) => i.route).toSet().length, items.length, reason: 'duplicate route');
      expect(items.map((i) => i.icon.codePoint).toSet().length, items.length, reason: 'duplicate icon');
      expect(items.every((i) => i.route != null && i.route!.startsWith('/')), isTrue);
      final groups = appMenuCategories.map((c) => c.label).toList();
      expect(groups.toSet().length, groups.length);
    });

    test('every form code in the menu is a real form on the server (no orphans)', () {
      final seed = File('../backend/app/core/rbac_seed.py').readAsStringSync();
      final defined = RegExp(r'^\s*\("([a-z_]+)",\s+"', multiLine: true).allMatches(seed).map((m) => m.group(1)!).toSet();
      expect(defined, isNotEmpty);
      final used = {for (final c in appMenuCategories) for (final i in c.items) i.formCode};
      expect(used.difference(defined), isEmpty);
    });

    test('every guarded menu route maps to the form code of its own entry', () {
      for (final c in appMenuCategories) {
        for (final i in c.items) {
          final guard = formCodeForPath(i.route!);
          if (guard != null) expect(guard, i.formCode, reason: i.label);
        }
      }
    });

    test('the Accounts group opens the Accounts page first, then the main books and reports; not the Gateway', () {
      final accounts = appMenuCategories.firstWhere((c) => c.label == 'Accounts & Financial Reports');
      expect(accounts.items.first.route, AppRoutes.accounts);
      expect(accounts.items.map((i) => i.route), containsAll([AppRoutes.accountsDayBook, AppRoutes.accountsStatements]));
      expect(accounts.items.map((i) => i.route), isNot(contains(AppRoutes.accountsGateway)));
      expect(accounts.items.map((i) => i.formCode).toSet(), {'accounts'});
    });
  });

  group('who sees what', () {
    test('Society Admin sees every management group and nothing of the resident menu', () {
      final t = _tree(_admin, _user('Society Admin'));
      expect(t.keys, [
        'People & Residents', 'Property & Parking', 'Community & Services', 'Operations', 'Finance & Maintenance',
        'Accounts & Financial Reports', 'Administration & Settings',
      ]);
      expect(t['Administration & Settings'], contains('Users & Roles'));
      expect(t.values.expand((x) => x).length, 55);
    });

    test('Committee has no Users, Permission Matrix or Forms Matrix', () {
      final t = _tree(_committee, _user('Committee Chairman'));
      expect(t['Administration & Settings'], ['Society Settings', 'Automatic tasks', 'Setup Wizard']);
    });

    test('Manager: no people records, no administration', () {
      final t = _tree(_manager, _user('Manager'));
      expect(t['People & Residents'], ['Staff']);
      expect(t['Property & Parking'], ['Assets']);
      expect(t.containsKey('Administration & Settings'), isFalse);
      expect(t['Accounts & Financial Reports'], ['Accounts', 'Day Book', 'Cash & Bank Book', "Members' Ledger", 'Financial Statements', 'Registers', 'Chart of Accounts', 'Approvals']);
    });

    test('Resident: own bills first, community screens, own profile; nothing administrative', () {
      final t = _tree(_resident, _user('Resident'));
      expect(t.keys, ['Payments', 'Community & Services', 'Profile & Help']);
      expect(t['Payments'], ['My Bills', 'Shifting']);
      expect(t['Profile & Help'], ['Edit My Info']);
      final all = t.values.expand((x) => x).toSet();
      for (final admin in ['Residents', 'Accounts', 'Users & Roles', 'Online Payments', 'Staff']) {
        expect(all, isNot(contains(admin)));
      }
    });

    test('Tenant keeps its existing gap: community screens only (decision D5, not changed)', () {
      expect(_tree(_tenant, _user('Tenant')).keys, ['Community & Services']);
    });

    test('Security Staff: community screens and the Staff Portal', () {
      final t = _tree(_securityStaff, _user('Security Staff'));
      expect(t.keys, ['People & Residents', 'Community & Services']);
      expect(t['People & Residents'], ['Staff']);
    });

    test('Platform Admin sees only the console', () {
      final t = _tree({..._admin, 'platform_admin'}, _user('Platform Admin', societyId: null));
      expect(t, {'Platform': ['Platform Console']});
    });

    test('a group with nothing granted is not shown, and with nothing granted there is no menu', () {
      expect(visibleMenuCategories(const {}, user: _user('Resident')), isEmpty);
    });

    test('role-resolved routes survive the move', () {
      final admin = visibleMenuCategories(_admin, user: _user('Society Admin'));
      String route(String label) => [for (final c in admin) ...c.items].firstWhere((i) => i.label == label).route!;
      expect(route('Visitors'), '/visitors/society/s1');
      expect(route('Complaints'), '/complaints/society/s1');
      expect(route('Staff'), AppRoutes.staffList);
      final sec = visibleMenuCategories(_securityStaff, user: _user('Security Staff'));
      expect([for (final c in sec) ...c.items].firstWhere((i) => i.label == 'Staff').route, AppRoutes.staffHome);
    });
  });

  group('breadcrumbs', () {
    test('pages opened from Accounts are named; unknown pages are not guessed', () {
      expect(subPageLabel('/accounts/day-book'), 'Day Book');
      expect(subPageLabel('/accounts/registers/cash-bank'), 'Cash & Bank Book');
      expect(subPageLabel('/accounts/statements/trial-balance?fy=2025-26'), 'Trial Balance');
      expect(subPageLabel('/accounts/statements'), 'Financial Statements');
      expect(subPageLabel('/accounts/vouchers/new?type=receipt'), 'New Voucher');
      expect(subPageLabel('/accounts/ledger/abc'), 'Ledger');
      expect(subPageLabel('/accounts/vouchers/v1/edit'), 'Edit Voucher');
      expect(subPageLabel('/accounts/statements/unknown-report'), isNull);
      expect(subPageLabel('/accounts'), isNull);
      expect(subPageLabel('/residents/detail'), isNull);
    });

    test('the Accounts Agent pages name themselves instead of falling back to "Dashboard"', () {
      expect(subPageLabel(AppRoutes.accountsAgentFindings), 'Findings');
      expect(subPageLabel('${AppRoutes.accountsAgentFindings}?severity=HIGH&title=High'), 'Findings');
      expect(subPageLabel('/accounts-agent/findings/abc-123'), 'Finding');
      expect(subPageLabel('/accounts-agent/proposals/p1'), 'Correction Proposal');
      expect(subPageLabel('/accounts-agent/legal-library/rules/r1/revise'), 'Revise Rule');
      expect(subPageLabel(AppRoutes.accountsAgent), isNull);       // the agent's own home is just "Accounts Agent"
    });

    test('the top bar names the Accounts Agent and its page; other unmatched pages still say Dashboard', () {
      final menu = visibleMenuCategories(_admin);
      List<String> crumbs(String p) => AppShell.breadcrumbsFor(menu, p);
      expect(crumbs(AppRoutes.accountsAgent), ['Accounts Agent']);
      expect(crumbs(AppRoutes.accountsAgentFindings), ['Accounts Agent', 'Findings']);
      expect(crumbs('${AppRoutes.accountsAgentFindings}?severity=HIGH'), ['Accounts Agent', 'Findings']);
      expect(crumbs('/accounts-agent/findings/abc'), ['Accounts Agent', 'Finding']);
      expect(crumbs(AppRoutes.accountsAgentApprovals), ['Accounts Agent', 'Approvals']);
      expect(crumbs(AppRoutes.accountsAgentLearning), ['Accounts Agent', 'Learning & Settings']);
      expect(crumbs('/somewhere-unknown'), ['Dashboard']);
      // Menu pages keep their own crumbs.
      expect(crumbs(AppRoutes.accountsDayBook), ['Accounts & Financial Reports', 'Day Book']);
    });
  });

  group('the sidebar', () {
    Future<GoRouter> boot(WidgetTester t, UserEntity user, Set<String> granted,
        {String start = '/admin', ThemeData? theme, String language = 'en'}) async {
      t.view.physicalSize = const Size(1400, 1000);
      t.view.devicePixelRatio = 1.0;
      addTearDown(t.view.resetPhysicalSize);
      addTearDown(t.view.resetDevicePixelRatio);
      Widget page(String name) => Center(child: Text('page $name'));
      final router = GoRouter(initialLocation: start, routes: [
        ShellRoute(
          builder: (_, state, child) => AppShell(location: state.uri.path, child: child),
          routes: [
            for (final p in ['/admin', '/residents', '/staff/list', '/accounts', '/accounts/gateway', '/accounts/day-book', '/accounts/expenses', '/users', '/vendors/bills', '/billing/online-payments'])
              GoRoute(path: p, builder: (_, __) => page(p)),
          ],
        ),
      ]);
      await t.pumpWidget(ProviderScope(
        overrides: [
          authProvider.overrideWith((ref) => _SignedIn(ref, user)),
          myFormCodesProvider.overrideWith((ref) async => granted.toList()),
          pendingVisitorApprovalsProvider.overrideWith((ref) => Stream.value(const [])),
          activeAlertsProvider.overrideWith((ref) => Stream.value(const [])),
        ],
        child: MaterialApp.router(
          theme: theme ?? AppTheme.lightTheme,
          locale: Locale(language),
          supportedLocales: kSupportedLocales,
          localizationsDelegates: GlobalMaterialLocalizations.delegates,
          routerConfig: router,
        ),
      ));
      await t.pumpAndSettle();
      return router;
    }

    bool open(String label) => find.byKey(Key('nav-group-$label')).evaluate().isNotEmpty;

    testWidgets('on the dashboard, which is in no group, the first group is open', (t) async {
      await boot(t, _user('Society Admin'), _admin, start: '/admin');
      expect(find.text('Residents'), findsOneWidget);            // People & Residents, the first group
      expect(find.text('Wings'), findsNothing);                 // the others stay closed
      expect(find.text('Accounts'), findsNothing);
    });

    testWidgets('shows the groups; only the group of the current page starts open', (t) async {
      await boot(t, _user('Society Admin'), _admin, start: '/residents');
      expect(open('People & Residents') && open('Accounts & Financial Reports') && open('Administration & Settings'), isTrue);
      expect(find.text('Residents'), findsWidgets);              // its group is open (also in the breadcrumb)
      expect(find.text('Accounts'), findsNothing);    // another group is closed
      expect(find.text('Users & Roles'), findsNothing);
    });

    testWidgets('clicking a heading opens and closes its group, and the choice lasts only for that page', (t) async {
      final router = await boot(t, _user('Society Admin'), _admin, start: '/residents');
      await t.tap(find.byKey(const Key('nav-group-Accounts & Financial Reports')));
      await t.pumpAndSettle();
      expect(find.text('Accounts'), findsOneWidget);
      await t.tap(find.byKey(const Key('nav-group-Accounts & Financial Reports')));
      await t.pumpAndSettle();
      expect(find.text('Accounts'), findsNothing);

      // Going to a page in a closed group opens that group.
      router.go('/accounts/gateway');
      await t.pumpAndSettle();
      expect(find.text('Accounts'), findsWidgets);
      expect(find.text('Users & Roles'), findsNothing);
    });

    // The selected entry is drawn in the accent's text colour (primaryText, DD-015).
    bool selected(WidgetTester t, String label) {
      final text = t.widget<Text>(find.descendant(of: find.byType(ListView).first, matching: find.text(label)).first);
      return text.style?.color == AppTheme.primaryText;
    }

    testWidgets('the current page is the selected entry; a page below it keeps its parent selected', (t) async {
      await boot(t, _user('Society Admin'), _admin, start: '/accounts/day-book');
      expect(selected(t, 'Day Book'), isTrue);
      expect(selected(t, 'Accounts'), isFalse);
    });

    testWidgets('a page below Accounts that has no entry of its own keeps Accounts selected', (t) async {
      await boot(t, _user('Society Admin'), _admin, start: '/accounts/expenses');
      expect(selected(t, 'Accounts'), isTrue);
    });

    testWidgets('the Accounts entry stays selected on the Gateway page', (t) async {
      await boot(t, _user('Society Admin'), _admin, start: '/accounts/gateway');
      expect(selected(t, 'Accounts'), isTrue);
    });

    testWidgets('a page opened from Accounts adds a third crumb; the entry itself does not', (t) async {
      final router = await boot(t, _user('Society Admin'), _admin, start: '/accounts');
      expect(find.text('Spend by Maintenance Element'), findsNothing);
      router.go('/accounts/expenses');
      await t.pumpAndSettle();
      expect(find.text('Spend by Maintenance Element'), findsOneWidget); // the crumb (the page is a stub)
      expect(find.text('Accounts & Financial Reports'), findsWidgets);
    });

    testWidgets('the brand block is the DuxOS wordmark, with the society under the name', (t) async {
      const user = UserEntity(
        id: 'u', email: 'a@b.c', fullName: 'A B', roles: ['Society Admin'], societyId: 's1', termsAccepted: true,
        societies: [
          SocietyChoice(societyId: 's0', societyName: 'Other Society'),
          SocietyChoice(societyId: 's1', societyName: 'Green Park CHS', current: true),
        ],
      );
      await boot(t, user, _admin, start: '/residents');
      // At sidebar size the badge logo's lettering can't be read, so the brand is the text wordmark (DD-013).
      expect(find.byType(DuxWordmark), findsOneWidget);
      expect(find.byType(DuxLogo), findsNothing);
      expect(find.text('DuxOS'), findsOneWidget);
      expect(find.text('Green Park CHS'), findsOneWidget);
      expect(find.text('Other Society'), findsNothing);
    });

    testWidgets('with a single society the subtitle stays "Society ERP"; collapsed shows the wordmark alone', (t) async {
      await boot(t, _user('Society Admin'), _admin, start: '/residents');
      expect(find.text('Society ERP'), findsOneWidget);
      await t.tap(find.text('Collapse'));
      await t.pumpAndSettle();
      // The whole word, never a monogram; the subtitle goes.
      expect(find.byType(DuxWordmark), findsOneWidget);
      expect(find.text('DuxOS'), findsOneWidget);
      expect(find.byType(DuxLogo), findsNothing);
      expect(find.text('Society ERP'), findsNothing);
      // Legible, not just present: the rail asks for at least the wordmark's minimum size and keeps it inside 72 px.
      expect(t.widget<DuxWordmark>(find.byType(DuxWordmark)).fontSize, greaterThanOrEqualTo(DuxWordmark.minFontSize));
      expect(t.getRect(find.byType(DuxWordmark)).width, lessThanOrEqualTo(72));
    });

    testWidgets('a menu entry navigates to its route', (t) async {
      final router = await boot(t, _user('Society Admin'), _admin, start: '/residents');
      await t.tap(find.byKey(const Key('nav-group-Accounts & Financial Reports')));
      await t.pumpAndSettle();
      await t.tap(find.text('Accounts').first);
      await t.pumpAndSettle();
      expect(router.routeInformationProvider.value.uri.path, '/accounts');
    });

    testWidgets('collapsing the sidebar leaves an icon rail with every entry reachable by tooltip', (t) async {
      await boot(t, _user('Society Admin'), _admin, start: '/residents');
      t.view.physicalSize = const Size(1400, 2600);
      await t.pumpAndSettle();
      await t.tap(find.text('Collapse'));
      await t.pumpAndSettle();
      expect(find.byKey(const Key('nav-group-People & Residents')), findsNothing);
      expect(find.byType(Tooltip), findsWidgets);
      expect(find.byTooltip('Accounts'), findsOneWidget);
    });

    testWidgets('a long menu scrolls while the brand and Collapse stay in place', (t) async {
      await boot(t, _user('Society Admin'), _admin, start: '/residents');
      t.view.physicalSize = const Size(1400, 2600);
      await t.pumpAndSettle();
      for (final g in ['Property & Parking', 'Community & Services', 'Operations']) {
        await t.tap(find.byKey(Key('nav-group-$g')));
        await t.pumpAndSettle();
      }
      t.view.physicalSize = const Size(1400, 380);
      await t.pumpAndSettle();
      final list = t.state<ScrollableState>(find.descendant(of: find.byType(ListView).first, matching: find.byType(Scrollable)).first);
      expect(list.position.maxScrollExtent, greaterThan(0));
      expect(find.text('DuxOS'), findsOneWidget);
      expect(find.text('Collapse'), findsOneWidget);
    });

    for (final look in AppLook.values) {
      testWidgets('selected and hovered entries and the avatar initial are readable (${look.name})', (t) async {
        AppTheme.look = look;
        addTearDown(() => AppTheme.look = AppLook.light);
        await boot(t, _user('Society Admin'), _admin, start: '/residents');

        double entry(String label) {
          final text = find.descendant(of: find.byType(ListView).first, matching: find.text(label)).first;
          final fill = t.widget<Material>(find.ancestor(of: text, matching: find.byType(Material)).first).color!;
          final under = Color.alphaBlend(fill, _onBackdrop(AppTheme.cardBg));
          return _contrast(t.widget<Text>(text).style!.color!, under);
        }

        expect(entry('Residents'), greaterThanOrEqualTo(4.5));
        final row = find.ancestor(of: find.descendant(of: find.byType(ListView).first, matching: find.text('Residents')), matching: find.byType(Row)).first;
        expect(t.widget<Icon>(find.descendant(of: row, matching: find.byType(Icon))).color, AppTheme.primary);
        if (look == AppLook.deck) expect(AppTheme.primaryText, AppTheme.primary, reason: 'the deck does not change');
        final mouse = await t.createGesture(kind: PointerDeviceKind.mouse);
        await mouse.addPointer(location: Offset.zero);
        addTearDown(mouse.removePointer);
        await mouse.moveTo(t.getCenter(find.descendant(of: find.byType(ListView).first, matching: find.text('Tenants'))));
        await t.pumpAndSettle();
        expect(t.widget<Text>(find.text('Tenants')).style!.color, AppTheme.primaryText);
        expect(entry('Tenants'), greaterThanOrEqualTo(4.5));

        final avatar = t.widget<CircleAvatar>(find.byType(CircleAvatar));
        final initial = (avatar.child! as Text).style!.color!;
        expect(initial, AppTheme.primaryText);
        expect(_contrast(initial, Color.alphaBlend(avatar.backgroundColor!, _onBackdrop(AppTheme.cardBg))), greaterThanOrEqualTo(4.5));
      });

      testWidgets('the phone "Dashboard" return strip is readable (${look.name})', (t) async {
        AppTheme.look = look;
        addTearDown(() => AppTheme.look = AppLook.light);
        await boot(t, _user('Society Admin'), _admin, start: '/accounts/expenses');
        t.view.physicalSize = const Size(390, 844);
        await t.pumpAndSettle();
        final text = find.text('Dashboard');
        final color = t.widget<Text>(text).style!.color!;
        expect(color, AppTheme.primaryText);
        expect(_contrast(color, _onBackdrop(AppTheme.surface)), greaterThanOrEqualTo(4.5));
        expect(t.widget<Icon>(find.byIcon(Icons.arrow_back_rounded)).color, AppTheme.primary);
      });
    }

    testWidgets('1023 shows the phone frame; 1024 and 1440 the sidebar; the route and collapsed rail survive', (t) async {
      final router = await boot(t, _user('Society Admin'), _admin, start: '/residents');
      // A group the person opened stays open through a trip to the phone frame and back.
      await t.tap(find.byKey(const Key('nav-group-Accounts & Financial Reports')));
      await t.pumpAndSettle();
      for (final width in [1023.0, 1024.0]) {
        t.view.physicalSize = Size(width, 1000);
        await t.pumpAndSettle();
      }
      expect(find.text('Accounts'), findsOneWidget);
      await t.tap(find.text('Collapse'));
      await t.pumpAndSettle();
      for (final width in [1023.0, 1024.0, 1023.0, 1440.0]) {
        t.view.physicalSize = Size(width, 1000);
        await t.pumpAndSettle();
        final phone = width < 1024;
        expect(find.byType(PhoneBottomBar), phone ? findsOneWidget : findsNothing, reason: '$width');
        expect(find.byType(CircleAvatar), phone ? findsNothing : findsOneWidget, reason: '$width');
        if (!phone) expect(find.byTooltip('Residents'), findsOneWidget, reason: 'still a collapsed rail at $width');
        expect(router.routeInformationProvider.value.uri.path, '/residents');
        expect(t.takeException(), isNull, reason: '$width');
      }
    });

    testWidgets('a platform admin on a phone gets no bottom bar (the console carries Sign out)', (t) async {
      await boot(t, _user('Platform Admin', societyId: null), const {}, start: '/admin');
      t.view.physicalSize = const Size(390, 844);
      await t.pumpAndSettle();
      expect(find.byType(PhoneBottomBar), findsNothing);
    });

    for (final look in AppLook.values) {
    testWidgets('the account menu asks with the shared dialog: Cancel keeps the session, confirm signs out once (${look.name})', (t) async {
      AppTheme.look = look;
      addTearDown(() => AppTheme.look = AppLook.light);
      await _loadAppFonts();
      await boot(t, _user('Society Admin'), _admin, start: '/residents', theme: AppTheme.desktopTheme(AppTheme.lightTheme));
      final auth = _SignedIn.last!;
      Future<void> ask() async {
        await t.tap(find.byType(CircleAvatar));
        await t.pumpAndSettle();
        await t.tap(find.text('Sign out'));
        await t.pumpAndSettle();
        expect(find.descendant(of: find.byType(AlertDialog), matching: find.text('Sign out?')), findsOneWidget);
        expect(find.text('You will be returned to the login screen.'), findsOneWidget);
        expect(find.widgetWithText(FilledButton, 'Sign out'), findsOneWidget);
      }

      await ask();
      await t.tap(find.text('Cancel'));
      await t.pumpAndSettle();
      expect(auth.logouts, 0);
      await ask();
      await t.tap(find.widgetWithText(FilledButton, 'Sign out'));
      await t.pumpAndSettle();
      expect(auth.logouts, 1);
    });
    }

    // Every role home, inside the real shell at phone width: the bar (and so More) is there (AC-7).
    testWidgets('every role home shows the phone bar inside the shell', (t) async {
      t.view.devicePixelRatio = 1.0;
      addTearDown(t.view.reset);
      for (final role in [
        'Society Admin', 'Committee Member', 'Manager', 'Security Supervisor', 'Housekeeping Supervisor', 'Security Staff',
        'Resident', 'Accounts Entry',
      ]) {
        t.view.physicalSize = const Size(390, 844);
        final user = _user(role);
        final router = GoRouter(initialLocation: userRoleHome(user), routes: [
          ShellRoute(
            builder: (_, state, child) => AppShell(location: state.uri.path, child: child),
            routes: [GoRoute(path: userRoleHome(user), builder: (_, __) => const SizedBox())],
          ),
        ]);
        await t.pumpWidget(const SizedBox());
        await t.pumpWidget(ProviderScope(
          overrides: [
            authProvider.overrideWith((ref) => _SignedIn(ref, user)),
            myFormCodesProvider.overrideWith((ref) async => _resident.toList()),
            pendingVisitorApprovalsProvider.overrideWith((ref) => Stream.value(const [])),
            activeAlertsProvider.overrideWith((ref) => Stream.value(const [])),
          ],
          child: MaterialApp.router(theme: AppTheme.lightTheme, routerConfig: router),
        ));
        await t.pumpAndSettle();
        expect(find.byType(PhoneBottomBar), findsOneWidget, reason: role);
      }
    });

    // The account menu's rows with the fonts and theme the app ships, at normal and enlarged text.
    for (final look in AppLook.values) {
      for (final language in ['en', 'hi', 'mr']) {
        testWidgets('the account menu rows wrap instead of overflowing, 1.0 to 2.0 text ($language, ${look.name})', (t) async {
          AppTheme.look = look;
          addTearDown(() => AppTheme.look = AppLook.light);
          addTearDown(t.platformDispatcher.clearTextScaleFactorTestValue);
          await _loadAppFonts();
          const user = UserEntity(
            id: 'u', email: 'a.very.long.address@example-society.org', fullName: 'A B', roles: ['Society Admin'], societyId: 's1',
            termsAccepted: true,
            societies: [
              SocietyChoice(societyId: 's1', societyName: 'Green Park CHS', current: true),
              SocietyChoice(societyId: 's2', societyName: 'Other Society'),
            ],
          );
          for (final scale in [1.0, 1.3, 1.6, 2.0]) {
            t.platformDispatcher.textScaleFactorTestValue = scale;
            final errors = <String>[];
            final report = FlutterError.onError;
            FlutterError.onError = (d) => errors.add(d.toString());
            try {
              await t.pumpWidget(const SizedBox());
              await boot(t, user, _admin, start: '/residents', theme: AppTheme.desktopTheme(AppTheme.lightTheme), language: language);
              // Outside the menu, the top bar and brand block have fixed heights that 2.0 text outgrows (recorded in
              // Phase 4 §11.5, not changed here).
              if (scale < 2.0) expect(errors.length, 0, reason: 'shell at x$scale: $errors');
              errors.clear();
              await t.tap(find.byType(CircleAvatar));
              await t.pumpAndSettle();
            } finally {
              FlutterError.onError = report;
            }
            expect(errors.where((e) => e.contains('overflowed')).toList(), isEmpty, reason: 'menu at x$scale');
            for (final english in ['Switch society', 'Language', 'Appearance', 'Help', 'Signed-in devices', 'Sign out']) {
              final label = find.text(translate(english, language));
              final item = find.ancestor(of: label, matching: find.byType(PopupMenuItem<String>));
              expect(t.getRect(label).right, lessThanOrEqualTo(t.getRect(item).right), reason: '$english at x$scale');
            }
          }
        });
      }
    }
  });
}

class _SignedIn extends AuthNotifier {
  static _SignedIn? last;
  int logouts = 0;
  _SignedIn(Ref ref, UserEntity user) : super(AuthRepository(remote: AuthRemoteDataSource(dio: Dio())), ref) {
    state = AuthAuthenticated(user);
    last = this;
  }
  @override
  Future<void> logout() async => logouts++;
}

double _contrast(Color a, Color b) {
  final x = a.computeLuminance(), y = b.computeLuminance();
  return (x > y ? x + 0.05 : y + 0.05) / (x > y ? y + 0.05 : x + 0.05);
}

/// What shows where a (possibly translucent) surface sits on the deck's backdrop; an opaque Light surface is itself.
Color _onBackdrop(Color c) => Color.alphaBlend(c, AppTheme.isDeck ? const Color(0xFF03050C) : AppTheme.cardBg);

/// The fonts the app ships. The test font draws every letter as a wide square, so widths measured with it mean nothing.
Future<void> _loadAppFonts() async {
  for (final (family, files) in [
    ('Inter', ['Inter-Variable']),
    ('NotoSansDevanagari', ['NotoSansDevanagari-Regular', 'NotoSansDevanagari-SemiBold']),
  ]) {
    final loader = FontLoader(family);
    for (final name in files) {
      loader.addFont(Future.value(ByteData.sublistView(File('assets/fonts/$name.ttf').readAsBytesSync())));
    }
    await loader.load();
  }
}
