import 'dart:io';

import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:go_router/go_router.dart';
import 'package:ar_society_app/core/layout/app_shell.dart';
import 'package:ar_society_app/core/layout/phone_bottom_bar.dart';
import 'package:ar_society_app/core/router/app_router.dart';
import 'package:ar_society_app/core/theme/app_theme.dart';
import 'package:ar_society_app/features/auth/data/datasources/auth_remote_datasource.dart';
import 'package:ar_society_app/features/auth/data/repositories/auth_repository.dart';
import 'package:ar_society_app/features/auth/domain/entities/user_entity.dart';
import 'package:ar_society_app/features/auth/presentation/providers/auth_provider.dart';
import 'package:ar_society_app/features/complaint/presentation/providers/complaint_providers.dart';
import 'package:ar_society_app/features/dashboard/role_dashboards.dart';
import 'package:ar_society_app/features/notices/presentation/providers/notices_providers.dart';
import 'package:ar_society_app/features/staff/data/checklist_forms_api.dart';
import 'package:ar_society_app/features/staff/data/daily_checklist_api.dart';
import 'package:ar_society_app/features/staff/presentation/providers/staff_providers.dart';
import 'package:ar_society_app/features/staff/presentation/screens/staff_home_screen.dart';
import 'package:ar_society_app/features/users/presentation/providers/user_providers.dart';
import 'package:ar_society_app/features/visitor/domain/entities/visitor_entities.dart';
import 'package:ar_society_app/features/visitor/presentation/providers/visitor_providers.dart';
import 'package:ar_society_app/shared/widgets/dux_logo.dart';

/// A home screen with a filled daily checklist on it, inside the real shell: the checklist must not disturb the
/// phone header, the bottom bar or either way of signing out (Phase 4). The checklist's own behaviour is tested in
/// `daily_checklist_card_test.dart`.
///
/// The checklist comes from a fake API. No server can be reached: the app's HTTP client is never initialised here, so
/// anything else a screen asks for fails inside its own provider.

const _checklist = DailyChecklist(id: 'c1', name: 'Morning round of the common areas and the water pumps', items: [
  DailyItem(id: 'i1', title: 'Check the overhead tank level', done: true),
  DailyItem(id: 'i2', title: 'Look at the lift, the staircase lights and the fire extinguishers on every floor',
      description: 'Note anything broken for the manager before ten.'),
  DailyItem(id: 'i3', title: 'Water the garden', isRequired: false),
]);

class _Checklists extends DailyChecklistApi {
  int asked = 0;
  _Checklists() : super(dio: Dio());
  @override
  Future<List<DailyChecklist>> mine({DateTime? day}) async {
    asked++;
    return const [_checklist];
  }
}

class _Signouts {
  int logouts = 0;
}

class _CountingAuth extends AuthNotifier {
  final _Signouts count;
  _CountingAuth(Ref ref, UserEntity user, this.count) : super(AuthRepository(remote: AuthRemoteDataSource(dio: Dio())), ref) {
    state = AuthAuthenticated(user);
  }
  @override
  Future<void> logout() async => count.logouts++;
}

/// The shipped fonts, so that an overflow means the app's text does not fit, not the test font's square letters.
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

Future<(_Signouts, _Checklists)> _open(WidgetTester t, String role, Widget screen) async {
  await _loadAppFonts();
  t.view.physicalSize = const Size(390, 844);
  t.view.devicePixelRatio = 1;
  addTearDown(t.view.reset);

  final user = UserEntity(id: 'u1', email: 'u@example.com', fullName: 'Test User', roles: [role], societyId: 's1',
      termsAccepted: true, enabledServices: const ['complaints', 'visitors', 'staff']);
  final signouts = _Signouts();
  final checklists = _Checklists();
  final home = userRoleHome(user);
  final router = GoRouter(initialLocation: home, routes: [
    ShellRoute(
      builder: (_, state, child) => AppShell(location: state.uri.path, child: child),
      routes: [GoRoute(path: home, builder: (_, __) => screen)],
    ),
  ]);
  await t.pumpWidget(ProviderScope(
    overrides: [
      authProvider.overrideWith((ref) => _CountingAuth(ref, user, signouts)),
      myFormCodesProvider.overrideWith((ref) async => const ['visitors', 'complaints', 'notices', 'staff']),
      dailyChecklistApiProvider.overrideWithValue(checklists),
      checklistFormsProvider.overrideWith((ref, societyId) async => const [
            ChecklistFormInfo(templateId: 'f1', name: 'Washroom check', scope: 'common', department: 'Housekeeping', itemCount: 4),
          ]),
      currentStaffProvider.overrideWith((ref) async => null),
      myOpenComplaintsCountProvider.overrideWith((ref) async => 2),
      pendingVisitorApprovalsProvider.overrideWith((ref) => Stream.value(const <VisitorEntity>[])),
      activeAlertsProvider.overrideWith((ref) => Stream.value(const [])),
    ],
    child: MaterialApp.router(theme: AppTheme.lightTheme, routerConfig: router),
  ));
  await t.pump();
  await t.pump(const Duration(milliseconds: 50));
  await t.pump(const Duration(seconds: 2)); // the dashboard's sections arrive one after another
  await t.pumpAndSettle();
  return (signouts, checklists);
}

/// The card is filled, not the empty state: its name, its progress and its lines are on screen, inside the width.
void _expectFilledChecklist(WidgetTester t, _Checklists api) {
  expect(api.asked, greaterThan(0));
  final card = find.byKey(const Key('daily-checklist-c1'));
  expect(card, findsOneWidget);
  for (final text in [_checklist.name, '1 / 3', 'Check the overhead tank level', 'Water the garden (optional)',
      'Note anything broken for the manager before ten.']) {
    expect(find.descendant(of: card, matching: find.text(text)), findsOneWidget, reason: text);
  }
  expect(find.descendant(of: card, matching: find.byType(CheckboxListTile)), findsNWidgets(3));
  final box = t.getRect(card);
  expect(box.left, greaterThanOrEqualTo(0));
  expect(box.right, lessThanOrEqualTo(390));
  expect(t.takeException(), isNull);
}

/// The dialog of the shared helper: Cancel keeps the session, confirming signs out once.
Future<void> _expectSharedSignOut(WidgetTester t, Future<void> Function() ask, _Signouts signouts) async {
  Finder inDialog(Finder f) => find.descendant(of: find.byType(AlertDialog), matching: f);
  await ask();
  expect(inDialog(find.text('Sign out?')), findsOneWidget);
  expect(inDialog(find.text('You will be returned to the login screen.')), findsOneWidget);
  await t.tap(inDialog(find.text('Cancel')));
  await t.pumpAndSettle();
  expect(find.byType(AlertDialog), findsNothing);
  expect(signouts.logouts, 0);
  await ask();
  await t.tap(inDialog(find.widgetWithText(FilledButton, 'Sign out')));
  await t.pumpAndSettle();
  expect(signouts.logouts, 1);
}

Future<void> _signOutFromMore(WidgetTester t) async {
  await t.tap(find.text('More'));
  await t.pumpAndSettle();
  final row = find.text('Sign out');
  await t.dragUntilVisible(row, find.byType(ListView).last, const Offset(0, -300));
  await t.ensureVisible(row);
  await t.pumpAndSettle();
  await t.tap(row);
  await t.pumpAndSettle();
}

void main() {
  tearDown(() => AppTheme.look = AppLook.light);

  for (final look in AppLook.values) {
    testWidgets('resident dashboard with a filled checklist: title only in the header, sign out from More (${look.name})',
        (t) async {
      AppTheme.look = look;
      final (signouts, api) = await _open(t, 'Resident', const ResidentDashboardScreen());
      _expectFilledChecklist(t, api);

      final header = find.byType(AppBar);
      expect(find.descendant(of: header, matching: find.text('Resident Dashboard')), findsOneWidget);
      expect(find.descendant(of: header, matching: find.byType(IconButton)), findsNothing);
      expect(find.descendant(of: header, matching: find.byIcon(Icons.logout_rounded)), findsNothing);
      expect(find.byType(DuxWordmark), findsNothing);
      expect(find.byTooltip('Sign out'), findsNothing);

      expect(find.byType(PhoneBottomBar), findsOneWidget);
      await _expectSharedSignOut(t, () => _signOutFromMore(t), signouts);
    });

    // Staff Home is not a dashboard shell: it hosts the card in its own list and keeps the header's sign-out icon.
    testWidgets('Staff Home with a filled checklist keeps its sign-out icon and the shared dialog (${look.name})', (t) async {
      AppTheme.look = look;
      final (signouts, api) = await _open(t, 'Housekeeping Staff', const StaffHomeScreen());
      _expectFilledChecklist(t, api);
      expect(find.text('Washroom check'), findsOneWidget);

      final header = find.byType(AppBar);
      expect(find.descendant(of: header, matching: find.text('Staff Portal')), findsOneWidget);
      final icon = find.descendant(of: header, matching: find.byTooltip('Sign out'));
      expect(icon, findsOneWidget);
      expect(find.byType(DuxWordmark), findsNothing);

      expect(find.byType(PhoneBottomBar), findsOneWidget);
      await _expectSharedSignOut(t, () async {
        await t.tap(icon);
        await t.pumpAndSettle();
      }, signouts);
    });
  }
}
