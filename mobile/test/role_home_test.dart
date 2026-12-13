import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:go_router/go_router.dart';
import 'package:ar_society_app/core/router/app_router.dart';
import 'package:ar_society_app/core/theme/app_theme.dart';
import 'package:ar_society_app/features/auth/domain/entities/user_entity.dart';
import 'package:ar_society_app/features/auth/presentation/providers/auth_provider.dart';
import 'package:ar_society_app/features/staff/presentation/providers/staff_providers.dart';
import 'package:ar_society_app/features/staff/presentation/screens/staff_home_screen.dart';
import 'package:ar_society_app/features/users/presentation/providers/user_providers.dart';
import 'package:ar_society_app/features/dashboard/role_dashboards.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:ar_society_app/core/l10n/app_locale.dart';
import 'dart:io';
import 'package:flutter/services.dart';
import 'package:dio/dio.dart';
import 'package:ar_society_app/features/auth/data/datasources/auth_remote_datasource.dart';
import 'package:ar_society_app/features/auth/data/repositories/auth_repository.dart';

UserEntity _u(List<String> roles, {String? societyId = 's1', List<String>? services}) => UserEntity(
      id: 'u1', email: 'u@example.com', fullName: 'Test User', roles: roles, societyId: societyId, enabledServices: services);

void main() {
  // Every role the backend seeds (backend/app/core/rbac_seed.py), and where its holder lands after sign-in.
  group('userRoleHome: every canonical role lands on its intended home', () {
    const expected = <String, String>{
      'Platform Admin': AppRoutes.platformHome,
      'Society Admin': AppRoutes.adminHome,
      'Committee Chairman': AppRoutes.committeeHome,
      'Committee Secretary': AppRoutes.committeeHome,
      'Committee Treasurer': AppRoutes.committeeHome,
      'Committee Member': AppRoutes.committeeHome,
      'Manager': AppRoutes.managerHome,
      'Security Supervisor': AppRoutes.securityHome,       // runs the gate: was sent to the generic supervisor page
      'Housekeeping Supervisor': AppRoutes.supervisorHome,
      'Technical Supervisor': AppRoutes.supervisorHome,
      'Security Staff': AppRoutes.staffHome,
      'Housekeeping Staff': AppRoutes.staffHome,
      'Technical Staff': AppRoutes.staffHome,
      'Gym Trainer': AppRoutes.staffHome,
      'Resident': AppRoutes.residentHome,
      'Tenant': AppRoutes.residentHome,
      'Accounts Entry': AppRoutes.officeHome,      // works in the society, has no flat: no flat dashboard
    };
    expected.forEach((role, home) {
      test(role, () => expect(userRoleHome(_u([role])), home));
    });

    test('a custom role named like "Security" reaches the Security dashboard', () {
      expect(userRoleHome(_u(['Security'])), AppRoutes.securityHome);
    });

    test('every canonical role is covered by the table above', () {
      // A new role added to the backend seed must be given a home here on purpose.
      expect(expected.length, 17);
    });

    test('only a person with a flat gets the flat dashboard; every other role gets the office home', () {
      expect(userRoleHome(_u(['Accountant'])), AppRoutes.officeHome);
      expect(userRoleHome(_u(['Some Custom Role'])), AppRoutes.officeHome);
      expect(userRoleHome(_u(const [])), AppRoutes.officeHome);
      expect(userRoleHome(_u(['Resident', 'Accounts Entry'])), AppRoutes.residentHome);
      expect(_u(['Accountant']).hasFlat, isFalse);
      expect(_u(['Tenant']).hasFlat, isTrue);
    });

    test('a non-flat role is not labelled "Resident"', () {
      expect(_u(['Accountant']).roleLabel, 'Accountant');
      expect(_u(['Resident']).roleLabel, 'Resident');
    });

    test('admin wins over any other role the person holds', () {
      expect(userRoleHome(_u(['Security Supervisor', 'Society Admin'])), AppRoutes.adminHome);
      expect(userRoleHome(_u(['Resident', 'Committee Member'])), AppRoutes.committeeHome);
    });

    test('each landing page is a real route', () {
      for (final home in expected.values) {
        expect(home, startsWith('/'));
      }
    });
  });

  group('Security Staff reach the gate from their Staff Portal', () {
    Widget app(UserEntity user) => ProviderScope(
          overrides: [
            currentUserProvider.overrideWithValue(user),
            myFormCodesProvider.overrideWith((ref) async => const []),
            currentStaffProvider.overrideWith((ref) async => null),
          ],
          child: MaterialApp(
            theme: AppTheme.lightTheme,
            // The test font is wider than the app's; scale it down so tiles are judged on layout.
            builder: (context, child) => MediaQuery(
              data: MediaQuery.of(context).copyWith(textScaler: const TextScaler.linear(0.75)),
              child: child!,
            ),
            home: const StaffHomeScreen(),
          ),
        );

    void tall(WidgetTester t) {
      t.view.physicalSize = const Size(420, 2400);
      t.view.devicePixelRatio = 1.0;
      addTearDown(t.view.resetPhysicalSize);
      addTearDown(t.view.resetDevicePixelRatio);
    }

    testWidgets('Visitor Log and Vehicle Gate are offered to Security Staff', (t) async {
      tall(t);
      await t.pumpWidget(app(_u(['Security Staff'])));
      await t.pump();
      expect(find.text('Visitor Log'), findsOneWidget);
      expect(find.text('Vehicle Gate'), findsOneWidget);
    });

    testWidgets('a service the platform owner switched off is not offered', (t) async {
      tall(t);
      await t.pumpWidget(app(_u(['Security Staff'], services: const ['staff'])));
      await t.pump();
      expect(find.text('Visitor Log'), findsNothing);
      expect(find.text('Vehicle Gate'), findsNothing);
    });

    testWidgets('Security Staff get the Gate panel on top of their Staff Portal', (t) async {
      tall(t);
      await t.pumpWidget(app(_u(['Security Staff'])));
      await t.pump();
      // No server in this test, so the gate figures are unavailable (shown as --, never 0); the buttons are there.
      expect(find.text('--'), findsNWidgets(3));
      expect(find.text('Log visitor'), findsOneWidget);
      expect(find.text('Verify code'), findsOneWidget);
    });

    testWidgets('other staff do not get the Gate panel', (t) async {
      tall(t);
      await t.pumpWidget(app(_u(['Housekeeping Staff'])));
      await t.pump();
      expect(find.text('--'), findsNothing);
      expect(find.text('Log visitor'), findsNothing);
    });

    testWidgets('other staff do not get gate tiles', (t) async {
      tall(t);
      await t.pumpWidget(app(_u(['Housekeeping Staff'])));
      await t.pump();
      expect(find.text('Visitor Log'), findsNothing);
      expect(find.text('Vehicle Gate'), findsNothing);
    });
  });

  group('Security dashboard carries the supervisor\'s team shortcuts', () {
    Widget app(UserEntity user) => ProviderScope(
          overrides: [
            currentUserProvider.overrideWithValue(user),
            myFormCodesProvider.overrideWith((ref) async => const []),
          ],
          child: MaterialApp(theme: AppTheme.lightTheme, home: const SecurityDashboardScreen()),
        );

    testWidgets('a Security Supervisor sees My Team, a custom Security role does not', (t) async {
      t.view.physicalSize = const Size(420, 2800);
      t.view.devicePixelRatio = 1.0;
      addTearDown(t.view.resetPhysicalSize);
      addTearDown(t.view.resetDevicePixelRatio);

      await t.pumpWidget(app(_u(['Security Supervisor'])));
      await t.pump(const Duration(seconds: 2));
      expect(find.text('My Team'), findsWidgets);
      expect(find.text('Assign Duty'), findsOneWidget);

      await t.pumpWidget(app(_u(['Security'])));
      await t.pump(const Duration(seconds: 2));
      expect(find.text('Assign Duty'), findsNothing);
    });
  });

  group('Staff Portal sign out (phone header)', () {
    tearDown(() => AppTheme.look = AppLook.light);

    Future<_Signouts> open(WidgetTester t, {String language = 'en', double width = 420}) async {
      t.view.physicalSize = Size(width, 2400);
      t.view.devicePixelRatio = 1.0;
      addTearDown(t.view.reset);
      final user = _u(['Security Staff']);
      // The shipped fonts: the test font's square letters are not the widths the app draws.
      await _loadAppFonts();
      final auth = _Signouts();
      await t.pumpWidget(ProviderScope(
        overrides: [
          authProvider.overrideWith((ref) => _CountingAuth(ref, user, auth)),
          myFormCodesProvider.overrideWith((ref) async => const []),
          currentStaffProvider.overrideWith((ref) async => null),
        ],
        // AppPage's desktop header asks the router whether it can go back.
        child: MaterialApp.router(
          theme: AppTheme.lightTheme,
          locale: Locale(language),
          supportedLocales: kSupportedLocales,
          localizationsDelegates: GlobalMaterialLocalizations.delegates,
          routerConfig: GoRouter(routes: [GoRoute(path: '/', builder: (_, __) => const StaffHomeScreen())]),
        ),
      ));
      await t.pump();
      return auth;
    }

    for (final look in AppLook.values) {
      for (final language in ['en', 'hi', 'mr']) {
        testWidgets('translated tooltip and shared dialog ($language, ${look.name})', (t) async {
          AppTheme.look = look;
          final auth = await open(t, language: language);
          final icon = find.byTooltip(translate('Sign out', language));
          expect(icon, findsOneWidget);
          await t.tap(icon);
          await t.pumpAndSettle();
          expect(find.text(translate('Sign out?', language)), findsOneWidget);
          await t.tap(find.text(translate('Cancel', language)));
          await t.pumpAndSettle();
          expect(auth.logouts, 0);
          await t.tap(icon);
          await t.pumpAndSettle();
          await t.tap(find.widgetWithText(FilledButton, translate('Sign out', language)));
          await t.pumpAndSettle();
          expect(auth.logouts, 1);
        });
      }
    }

    testWidgets('the icon is there at 1023 and left to the account menu from 1024', (t) async {
      await open(t, width: 1023);
      expect(find.byTooltip('Sign out'), findsOneWidget);
      for (final width in [1024.0, 1440.0]) {
        t.view.physicalSize = Size(width, 2400);
        await t.pump();
        expect(find.byTooltip('Sign out'), findsNothing, reason: '$width');
      }
    });
  });
}

/// A signed-in session that only counts sign-outs: nothing is sent anywhere.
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
