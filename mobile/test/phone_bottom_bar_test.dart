import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:ar_society_app/core/layout/phone_bottom_bar.dart';
import 'package:ar_society_app/core/navigation/app_menu.dart';
import 'package:ar_society_app/core/router/app_router.dart';
import 'package:ar_society_app/core/theme/app_theme.dart';
import 'package:ar_society_app/shared/widgets/dux_logo.dart';
import 'package:ar_society_app/features/auth/domain/entities/user_entity.dart';
import 'package:ar_society_app/features/visitor/presentation/providers/visitor_providers.dart';
import 'dart:io';
import 'package:ar_society_app/shared/widgets/premium.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:ar_society_app/core/l10n/app_locale.dart';
import 'package:dio/dio.dart';
import 'package:ar_society_app/features/auth/data/datasources/auth_remote_datasource.dart';
import 'package:ar_society_app/features/auth/data/repositories/auth_repository.dart';
import 'package:ar_society_app/features/auth/presentation/providers/auth_provider.dart';

UserEntity _user(String role, {String? societyId}) =>
    UserEntity(id: 'u', email: 'u@t.com', fullName: 'U', roles: [role], societyId: societyId);

const _everything = {
  'visitors', 'complaints', 'notices', 'maintenance_billing', 'my_bills', 'residents', 'amenities',
};

void main() {
  group('phoneTabsFor', () {
    test('a resident gets Home, Bills, Visitors, Notices', () {
      final tabs = phoneTabsFor(_user('Resident'), _everything);
      expect(tabs.map((t) => t.label), ['Home', 'Bills', 'Visitors', 'Notices']);
      expect(tabs.first.route, AppRoutes.residentHome);
    });

    test('the admin gets Operations, Finance and People hubs', () {
      final tabs = phoneTabsFor(_user('Society Admin', societyId: 's1'), _everything);
      expect(tabs.map((t) => t.label), ['Home', 'Operations', 'Finance', 'People']);
      expect(tabs.map((t) => t.route), [AppRoutes.adminHome, '/hub/operations', '/hub/finance', '/hub/people']);
    });

    test('a hub leads to the society-wide lists, not the "my" lists', () {
      final tabs = phoneTabsFor(_user('Society Admin', societyId: 's1'), _everything);
      final operations = tabs[1].alsoRoutes;
      expect(operations, contains(AppRoutes.visitorsSociety.replaceFirst(':societyId', 's1')));
      expect(operations, contains(AppRoutes.complaintsSociety.replaceFirst(':societyId', 's1')));
      expect(operations, isNot(contains(AppRoutes.visitorsMy)));
    });

    test('committee and managers get the hubs too; a resident, security and field staff keep their own tabs', () {
      for (final role in ['Committee Treasurer', 'Manager']) {
        expect(phoneTabsFor(_user(role, societyId: 's1'), _everything).map((t) => t.label),
            ['Home', 'Operations', 'Finance', 'People'], reason: role);
      }
      expect(phoneTabsFor(_user('Resident'), _everything).map((t) => t.label), ['Home', 'Bills', 'Visitors', 'Notices']);
      expect(phoneTabsFor(_user('Security Staff', societyId: 's1'), _everything).map((t) => t.label),
          ['Home', 'Visitors', 'Notices', 'Complaints']);
    });

    test('the bar calls Vendor Bills "Vendor Bill"; the menu keeps the full name, route and form code (DD-032)', () {
      final user = _user('Accounts Entry', societyId: 's1');
      const codes = {'accounts', 'vendor_bills', 'notices'};
      final tabs = phoneTabsFor(user, codes);
      expect(tabs.map((t) => t.label), ['Home', 'Accounts', 'Vendor Bill', 'Notices']);
      expect(tabs[2].route, AppRoutes.vendorBills);
      final items = [for (final c in visibleMenuCategories(codes, user: user)) ...c.items];
      final item = items.singleWhere((i) => i.formCode == 'vendor_bills');
      expect((item.label, item.route), ('Vendor Bills', AppRoutes.vendorBills));
    });

    test('only hubs holding a screen the person may open are offered', () {
      final tabs = phoneTabsFor(_user('Society Admin', societyId: 's1'), {'visitors', 'notices'});
      expect(tabs.map((t) => t.label), ['Home', 'Operations']);
      final money = phoneTabsFor(_user('Committee Treasurer', societyId: 's1'), {'maintenance_billing'});
      expect(money.map((t) => t.label), ['Home', 'Finance']);
    });

    test('with nothing granted there is still Home', () {
      expect(phoneTabsFor(_user('Resident'), const {}).map((t) => t.label), ['Home']);
    });
  });

  group('searchMenu', () {
    final admin = _user('Society Admin', societyId: 's1');
    final menu = visibleMenuCategories(_everything, user: admin);

    test('an empty query matches nothing, so the grouped menu shows', () {
      expect(searchMenu(menu, ''), isEmpty);
      expect(searchMenu(menu, '   '), isEmpty);
    });

    test('matches a screen by name, ignoring case', () {
      final hits = searchMenu(menu, 'AMEN').map((h) => h.$2.label);
      expect(hits, contains('Amenities'));
      expect(hits, isNot(contains('Residents')));
    });

    test('matches every screen of a group by the group name', () {
      final hits = searchMenu(menu, 'people').map((h) => h.$2.label);
      expect(hits, contains('Residents'));
    });

    test('also matches the translated name', () {
      String mr(String s) => s == 'Amenities' ? 'सुविधा' : s;
      expect(searchMenu(menu, 'सुविधा', translate: mr).map((h) => h.$2.label), contains('Amenities'));
      expect(searchMenu(menu, 'सुविधा'), isEmpty);
    });

    test('never offers a screen the person was not granted', () {
      final narrow = visibleMenuCategories({'notices'}, user: admin);
      expect(searchMenu(narrow, 'residents'), isEmpty);
      expect(searchMenu(narrow, 'notices').map((h) => h.$2.label), ['Notices']);
    });
  });

  group('which pages show the bar', () {
    final admin = _user('Society Admin', societyId: 's1');
    final tabs = phoneTabsFor(admin, _everything);
    final menu = visibleMenuCategories(_everything, user: admin);

    test('tabs and menu pages show it; records and forms do not', () {
      expect(showsPhoneBar(tabs, menu, AppRoutes.adminHome), isTrue);
      expect(showsPhoneBar(tabs, menu, AppRoutes.residentsList), isTrue);
      expect(showsPhoneBar(tabs, menu, '/residents/detail'), isFalse);
      expect(showsPhoneBar(tabs, menu, '/complaints/create'), isFalse);
    });

    test('a page belongs to the tab whose route, or whose hub screens, it sits under', () {
      final complaints = AppRoutes.complaintsSociety.replaceFirst(':societyId', 's1');
      expect(activePhoneTab(tabs, '/hub/operations'), 1);
      expect(activePhoneTab(tabs, complaints), 1);                            // a screen reached from the Operations hub
      expect(activePhoneTab(tabs, '$complaints/123'), 1);
      expect(activePhoneTab(tabs, AppRoutes.residentsList), 3);               // People
      expect(activePhoneTab(tabs, AppRoutes.maintenanceBilling), 2);          // Finance
      expect(activePhoneTab(tabs, AppRoutes.helpAssistant), isNull);          // not under any hub: More lights
    });
  });

  group('the bar', () {
    Widget wrap(UserEntity user, String location) {
      final tabs = phoneTabsFor(user, _everything);
      final menu = visibleMenuCategories(_everything, user: user);
      return ProviderScope(
        overrides: [pendingVisitorApprovalsProvider.overrideWith((ref) => Stream.value(const []))],
        child: MaterialApp(
          theme: AppTheme.lightTheme,
          home: Scaffold(
            bottomNavigationBar: PhoneBottomBar(location: location, user: user, tabs: tabs, menu: menu),
          ),
        ),
      );
    }

    testWidgets('shows the tabs and More; More opens the whole menu', (t) async {
      await t.pumpWidget(wrap(_user('Society Admin', societyId: 's1'), AppRoutes.adminHome));
      await t.pumpAndSettle();
      for (final label in ['Home', 'Operations', 'Finance', 'People', 'More']) {
        expect(find.text(label), findsWidgets);
      }
      await t.tap(find.text('More'));
      await t.pumpAndSettle();
      expect(find.text('People & Residents'), findsOneWidget);
      expect(find.text('Residents'), findsOneWidget);
    });

    testWidgets('More lists one group at a time; a group bubble switches it', (t) async {
      await t.pumpWidget(wrap(_user('Society Admin', societyId: 's1'), '/residents'));
      await t.pumpAndSettle();
      await t.tap(find.text('More'));
      await t.pumpAndSettle();
      expect(find.text('Residents'), findsOneWidget);
      expect(find.text('Amenities'), findsNothing);    // another group's screen is not listed yet
      await t.tap(find.text('Community & Services'));
      await t.pumpAndSettle();
      expect(find.text('Amenities'), findsOneWidget);
      expect(find.text('Residents'), findsNothing);
    });

    testWidgets('typing in More search lists matching screens across groups, clearing returns to groups', (t) async {
      await t.pumpWidget(wrap(_user('Society Admin', societyId: 's1'), '/residents'));
      await t.pumpAndSettle();
      await t.tap(find.text('More'));
      await t.pumpAndSettle();
      await t.enterText(find.byKey(const ValueKey('more-search')), 'amen');
      await t.pumpAndSettle();
      expect(find.text('Amenities'), findsOneWidget);
      expect(find.text('Residents'), findsNothing);
      await t.enterText(find.byKey(const ValueKey('more-search')), 'zzzz');
      await t.pumpAndSettle();
      expect(find.text('No screen matches'), findsOneWidget);
      await t.enterText(find.byKey(const ValueKey('more-search')), '');
      await t.pumpAndSettle();
      expect(find.text('Residents'), findsOneWidget);       // back to the group the person was on
    });

    testWidgets('More opens with who is signed in, then the menu, and ends with the account actions', (t) async {
      await t.pumpWidget(wrap(_user('Society Admin', societyId: 's1'), '/residents'));
      await t.pumpAndSettle();
      await t.tap(find.text('More'));
      await t.pumpAndSettle();
      expect(find.text('U'), findsOneWidget);                         // the signed-in person, at the top
      expect(find.byType(DuxWordmark), findsOneWidget);                // the product, as the text wordmark (DD-013)
      expect(find.byType(DuxLogo), findsNothing);
      // The account actions come last, under the menu.
      await t.dragUntilVisible(find.text('Sign out'), find.byType(ListView), const Offset(0, -300));
      expect(find.text('Signed-in devices'), findsOneWidget);
      expect(t.getTopLeft(find.text('Sign out')).dy, greaterThan(t.getTopLeft(find.text('Residents')).dy));
    });

    group('sign out from More (the shared dialog)', () {
      tearDown(() => AppTheme.look = AppLook.light);

      Future<_Signouts> openMore(WidgetTester t, UserEntity user, {String? location, String language = 'en', double textScale = 1}) async {
        t.view.physicalSize = const Size(390, 844);
        t.view.devicePixelRatio = 1;
        addTearDown(t.view.reset);
        final tabs = phoneTabsFor(user, _everything);
        final menu = visibleMenuCategories(_everything, user: user);
        final auth = _Signouts();
        await t.pumpWidget(ProviderScope(
          overrides: [
            pendingVisitorApprovalsProvider.overrideWith((ref) => Stream.value(const [])),
            authProvider.overrideWith((ref) => _CountingAuth(ref, user, auth)),
          ],
          child: MaterialApp(
            theme: AppTheme.lightTheme,
            locale: Locale(language),
            supportedLocales: kSupportedLocales,
            localizationsDelegates: GlobalMaterialLocalizations.delegates,
            builder: (c, child) => MediaQuery(data: MediaQuery.of(c).copyWith(textScaler: TextScaler.linear(textScale)), child: child!),
            home: Scaffold(
              bottomNavigationBar: PhoneBottomBar(location: location ?? userRoleHome(user), user: user, tabs: tabs, menu: menu),
            ),
          ),
        ));
        await t.pumpAndSettle();
        await t.tap(find.text(translate('More', language)));
        await t.pumpAndSettle();
        return auth;
      }

      Future<void> tapSignOutRow(WidgetTester t, String language) async {
        final row = find.text(translate('Sign out', language));
        await t.dragUntilVisible(row, find.byType(ListView), const Offset(0, -300));
        await t.ensureVisible(row);
        await t.pumpAndSettle();
        await t.tap(row);
        await t.pumpAndSettle();
      }

      Finder inDialog(Finder f) => find.descendant(of: find.byType(AlertDialog), matching: f);

      for (final look in AppLook.values) {
        testWidgets('Cancel keeps the session; confirming signs out once (${look.name})', (t) async {
          AppTheme.look = look;
          final user = _user('Society Admin', societyId: 's1');
          final auth = await openMore(t, user);
          await tapSignOutRow(t, 'en');
          expect(inDialog(find.text('Sign out?')), findsOneWidget);
          expect(inDialog(find.text('You will be returned to the login screen.')), findsOneWidget);
          final confirm = inDialog(find.widgetWithText(FilledButton, 'Sign out'));
          expect(confirm, findsOneWidget);
          expect(t.widget<FilledButton>(confirm).style!.backgroundColor!.resolve({}), AppTheme.error);
          await t.tap(inDialog(find.text('Cancel')));
          await t.pumpAndSettle();
          expect(auth.logouts, 0);
          expect(find.byType(AlertDialog), findsNothing);

          await t.tap(find.text('More'));
          await t.pumpAndSettle();
          await tapSignOutRow(t, 'en');
          await t.tap(confirm);
          await t.pumpAndSettle();
          expect(auth.logouts, 1);
        });
      }

      for (final language in ['hi', 'mr']) {
        testWidgets('the dialog is in $language and fits a phone at 1.3x text', (t) async {
          await openMore(t, _user('Society Admin', societyId: 's1'), language: language, textScale: 1.3);
          await tapSignOutRow(t, language);
          for (final english in ['Sign out?', 'You will be returned to the login screen.', 'Cancel', 'Sign out']) {
            expect(translate(english, language), isNot(english), reason: english);
            expect(inDialog(find.text(translate(english, language))), findsWidgets, reason: english);
            expect(inDialog(find.text(english)), findsNothing, reason: english);
          }
          expect(t.takeException(), isNull);
        });
      }

      // Every role that lands on a phone page: the bar is there and More leads to Sign out (AC-7).
      for (final role in [
        'Resident', 'Security Staff', 'Housekeeping Staff', 'Security Supervisor', 'Housekeeping Supervisor',
        'Committee Member', 'Manager', 'Society Admin', 'Accounts Entry',
      ]) {
        testWidgets('$role: the home page shows the bar and More offers Sign out', (t) async {
          final user = _user(role, societyId: 's1');
          final tabs = phoneTabsFor(user, _everything);
          expect(showsPhoneBar(tabs, visibleMenuCategories(_everything, user: user), userRoleHome(user)), isTrue);
          await openMore(t, user);
          await tapSignOutRow(t, 'en');
          expect(inDialog(find.text('Sign out?')), findsOneWidget);
        });
      }

      for (final look in AppLook.values) {
        testWidgets('More sheet: service accents, the error tile and the type roles (${look.name})', (t) async {
          AppTheme.look = look;
          await openMore(t, _user('Society Admin', societyId: 's1'));
          final theme = Theme.of(t.element(find.byType(NavigationBar))).textTheme;
          final name = t.widget<Text>(find.text('U')).style!;
          expect((name.fontSize, name.fontWeight), (theme.bodyMedium!.fontSize, FontWeight.w700));
          expect(t.widget<Text>(find.text('Society Admin')).style, theme.bodySmall);

          await t.dragUntilVisible(find.text('Sign out'), find.byType(ListView), const Offset(0, -300));
          await t.pumpAndSettle();
          expect(t.widget<Text>(find.text('Account')).style, theme.labelSmall);
          AccentBadge badge(String row) =>
              t.widget(find.descendant(of: find.widgetWithText(ListTile, row), matching: find.byType(AccentBadge)));
          for (final row in ['Appearance', 'Help']) {
            expect(badge(row).accent, accentFor(row), reason: row);
            for (final status in [kAccents[3], kAccents[5], kAccents[7]]) {
              expect(badge(row).accent, isNot(status), reason: row);
            }
          }
          final signOut = find.widgetWithText(ListTile, 'Sign out');
          expect(find.descendant(of: signOut, matching: find.byType(AccentBadge)), findsNothing);
          final tile = t.widget<Container>(find.descendant(of: signOut, matching: find.byType(Container)).first);
          expect((tile.decoration as BoxDecoration).color, AppTheme.errorSoft);
          final icon = t.widget<Icon>(find.descendant(of: signOut, matching: find.byIcon(Icons.logout_rounded)));
          expect(icon.color, AppTheme.error);
          expect(_contrast(icon.color!, Color.alphaBlend(AppTheme.errorSoft, _onBackdrop(AppTheme.cardBg))), greaterThanOrEqualTo(3.0));
          expect(t.widget<Text>(find.text('Sign out')).style!.color, AppTheme.error);
        });

        testWidgets('bar labels come from labelSmall and are readable (${look.name})', (t) async {
          AppTheme.look = look;
          await t.pumpWidget(wrap(_user('Society Admin', societyId: 's1'), AppRoutes.adminHome));
          await t.pumpAndSettle();
          final bar = t.widget<NavigationBar>(find.byType(NavigationBar));
          final role = Theme.of(t.element(find.byType(NavigationBar))).textTheme.labelSmall!;
          final selected = bar.labelTextStyle!.resolve({WidgetState.selected})!;
          final unselected = bar.labelTextStyle!.resolve({})!;
          for (final style in [selected, unselected]) {
            expect((style.fontSize, style.height, style.letterSpacing), (role.fontSize, role.height, role.letterSpacing));
            expect(style.fontSize, greaterThanOrEqualTo(12));
            expect(_contrast(style.color!, _onBackdrop(AppTheme.cardBg)), greaterThanOrEqualTo(4.5));
          }
          expect((selected.fontWeight, selected.color), (FontWeight.w600, AppTheme.primaryText));
          expect((unselected.fontWeight, unselected.color), (FontWeight.w500, AppTheme.textSecondary));

          // The selected icon's colour is Flutter's default: measured against the indicator it sits on, and reported.
          final iconColor = IconTheme.of(t.element(find.byIcon(Icons.home_rounded))).color!;
          final under = Color.alphaBlend(bar.indicatorColor!, _onBackdrop(AppTheme.cardBg));
          final ratio = _contrast(Color.alphaBlend(iconColor, under), under);
          debugPrint('MEASURED selected bar icon (${look.name}): $iconColor on $under = ${ratio.toStringAsFixed(2)}:1');
          expect(ratio, greaterThanOrEqualTo(3.0));
        });
      }

      testWidgets('on screen the tab says "Vendor Bill" and More still lists "Vendor Bills"', (t) async {
      final user = _user('Accounts Entry', societyId: 's1');
      const codes = {'accounts', 'vendor_bills', 'notices'};
      final menu = visibleMenuCategories(codes, user: user);
      await t.pumpWidget(ProviderScope(
        overrides: [pendingVisitorApprovalsProvider.overrideWith((ref) => Stream.value(const []))],
        child: MaterialApp(
          theme: AppTheme.lightTheme,
          home: Scaffold(
            bottomNavigationBar:
                PhoneBottomBar(location: AppRoutes.officeHome, user: user, tabs: phoneTabsFor(user, codes), menu: menu),
          ),
        ),
      ));
      await t.pumpAndSettle();
      expect(find.text('Vendor Bill'), findsOneWidget);
      expect(find.text('Vendor Bills'), findsNothing);
      await t.tap(find.text('More'));
      await t.pumpAndSettle();
      await t.enterText(find.byKey(const ValueKey('more-search')), 'vendor b');
      await t.pumpAndSettle();
      expect(find.text('Vendor Bills'), findsOneWidget);
    });

    test('the bar file has no literal text size left', () {
        final source = File('lib/core/layout/phone_bottom_bar.dart').readAsStringSync();
        expect(RegExp(r'TextStyle\([^)]*fontSize').hasMatch(source), isFalse);
      });
    });
  });
}

double _contrast(Color a, Color b) {
  final x = a.computeLuminance(), y = b.computeLuminance();
  return (x > y ? x + 0.05 : y + 0.05) / (x > y ? y + 0.05 : x + 0.05);
}

/// What shows where a (possibly translucent) surface sits on the deck's backdrop; an opaque Light surface is itself.
Color _onBackdrop(Color c) => Color.alphaBlend(c, AppTheme.isDeck ? const Color(0xFF03050C) : AppTheme.cardBg);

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
