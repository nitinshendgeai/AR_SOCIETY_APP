import 'dart:io';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter/rendering.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:ar_society_app/core/layout/phone_bottom_bar.dart';
import 'package:ar_society_app/core/navigation/app_menu.dart';
import 'package:ar_society_app/core/theme/app_theme.dart';
import 'package:ar_society_app/features/auth/domain/entities/user_entity.dart';
import 'package:ar_society_app/features/visitor/presentation/providers/visitor_providers.dart';
import 'package:ar_society_app/shared/widgets/app_widgets.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:ar_society_app/core/l10n/app_locale.dart';

const _resident = UserEntity(id: 'u', email: 'u@t.com', fullName: 'U', roles: ['Resident'], societyId: 's1');

/// A real phone: 411 dp wide, with the text set larger (as in the screenshots that showed "Complain / ts").
Widget _phone(Widget child, {double textScale = 1.3}) => MediaQuery(
      data: MediaQueryData(size: const Size(411, 860), textScaler: TextScaler.linear(textScale)),
      child: child,
    );

/// The app's own font. Without it the test draws every letter as a wide square and labels wrap that never would.
Future<void> _loadInter() async {
  final loader = FontLoader('Inter')
    ..addFont(Future.value(ByteData.sublistView(File('assets/fonts/Inter-Variable.ttf').readAsBytesSync())));
  await loader.load();
  final devanagari = FontLoader('NotoSansDevanagari');
  for (final weight in ['Regular', 'SemiBold']) {
    devanagari.addFont(Future.value(ByteData.sublistView(File('assets/fonts/NotoSansDevanagari-$weight.ttf').readAsBytesSync())));
  }
  await devanagari.load();
}

void main() {
  setUpAll(_loadInter);

  testWidgets('five bottom-bar labels, including Complaints, stay on one line at large text', (t) async {
    t.view.physicalSize = const Size(411, 860);
    t.view.devicePixelRatio = 1;
    addTearDown(t.view.resetPhysicalSize);
    addTearDown(t.view.resetDevicePixelRatio);
    const tabs = [
      PhoneTab('Home', Icons.home_rounded, '/home'),
      PhoneTab('Bills', Icons.description_rounded, '/bills'),
      PhoneTab('Visitors', Icons.meeting_room_rounded, '/visitors'),
      PhoneTab('Complaints', Icons.report_problem_rounded, '/complaints'),
    ];
    for (final scale in [1.0, 1.3, 1.6]) {
      await t.pumpWidget(ProviderScope(
        overrides: [pendingVisitorApprovalsProvider.overrideWith((ref) => Stream.value(const []))],
        child: _phone(
          MaterialApp(
            theme: AppTheme.lightTheme,
            home: const Scaffold(
              bottomNavigationBar:
                  PhoneBottomBar(location: '/home', user: _resident, tabs: tabs, menu: <AppMenuCategory>[]),
            ),
          ),
          textScale: scale,
        ),
      ));
      await t.pumpAndSettle();
      // "Home" cannot wrap, so its height is one line; a label as tall as two lines of it has wrapped.
      final oneLine = t.renderObject<RenderParagraph>(find.text('Home')).size.height;
      for (final label in ['Bills', 'Visitors', 'Complaints', 'More']) {
        final height = t.renderObject<RenderParagraph>(find.text(label)).size.height;
        expect(height, lessThan(oneLine * 1.5), reason: '"$label" wrapped at text scale $scale');
      }
      // One line of label means the bar keeps its intended height instead of growing.
      expect(t.getSize(find.byType(NavigationBar)).height, lessThanOrEqualTo(90), reason: 'text scale $scale');
    }
  });

  testWidgets('the Summary tiles are not taller than their content needs when none has a note', (t) async {
    t.view.physicalSize = const Size(411, 860);
    t.view.devicePixelRatio = 1;
    addTearDown(t.view.resetPhysicalSize);
    addTearDown(t.view.resetDevicePixelRatio);
    await t.pumpWidget(MaterialApp(
      theme: AppTheme.lightTheme,
      home: const Scaffold(
        body: KpiGrid(cards: [
          KpiCard(icon: Icons.report, label: 'Open Complaints', value: '0', color: Colors.red),
          KpiCard(icon: Icons.person, label: 'Visitors Waiting', value: '0', color: Colors.blue),
        ]),
      ),
    ));
    await t.pumpAndSettle();
    expect(t.getSize(find.byType(KpiCard).first).height, lessThan(130));
  });

  for (final (language, look) in [
    for (final language in ['en', 'hi', 'mr'])
      for (final look in AppLook.values) (language, look),
  ]) {
    testWidgets('the five labels stay on one line in $language at large text (${look.name})', (t) async {
      AppTheme.look = look;
      addTearDown(() => AppTheme.look = AppLook.light);
      t.view.physicalSize = const Size(411, 860);
      t.view.devicePixelRatio = 1;
      addTearDown(t.view.reset);
      const tabs = [
        PhoneTab('Home', Icons.home_rounded, '/home'),
        PhoneTab('Bills', Icons.description_rounded, '/bills'),
        PhoneTab('Visitors', Icons.meeting_room_rounded, '/visitors'),
        PhoneTab('Complaints', Icons.report_problem_rounded, '/complaints'),
      ];
      for (final scale in [1.0, 1.3, 1.6]) {
        await t.pumpWidget(ProviderScope(
          overrides: [pendingVisitorApprovalsProvider.overrideWith((ref) => Stream.value(const []))],
          child: MaterialApp(
            theme: AppTheme.lightTheme,
            locale: Locale(language),
            supportedLocales: kSupportedLocales,
            localizationsDelegates: GlobalMaterialLocalizations.delegates,
            builder: (c, child) => MediaQuery(data: MediaQuery.of(c).copyWith(textScaler: TextScaler.linear(scale)), child: child!),
            home: const Scaffold(
              bottomNavigationBar: PhoneBottomBar(location: '/home', user: _resident, tabs: tabs, menu: <AppMenuCategory>[]),
            ),
          ),
        ));
        await t.pumpAndSettle();
        final oneLine = t.renderObject<RenderParagraph>(find.text(translate('Home', language))).size.height;
        for (final english in ['Bills', 'Visitors', 'Complaints', 'More']) {
          final label = translate(english, language);
          final paragraph = t.renderObject<RenderParagraph>(find.text(label));
          expect(paragraph.size.height, lessThan(oneLine * 1.5), reason: '"$label" wrapped at text scale $scale');
          // The bar's own cap: never more than 1.15x, whatever the phone asks for.
          expect(paragraph.textScaler.scale(100), lessThanOrEqualTo(115.01), reason: 'text scale $scale');
        }
        expect(t.getSize(find.byType(NavigationBar)).height, lessThanOrEqualTo(90), reason: 'text scale $scale');
      }
    });
  }

  // Not only the labels above: the tabs every role really gets, the managers' hubs included.
  for (final (language, look) in [
    for (final language in ['en', 'hi', 'mr'])
      for (final look in AppLook.values) (language, look),
  ]) {
    testWidgets('every role\'s own tabs stay on one line in $language (${look.name})', (t) async {
      AppTheme.look = look;
      addTearDown(() => AppTheme.look = AppLook.light);
      t.view.devicePixelRatio = 1;
      addTearDown(t.view.reset);
      final codes = {for (final c in appMenuCategories) for (final i in c.items) i.formCode};
      final seen = <String>{};
      for (final role in [
        'Society Admin', 'Committee Member', 'Manager', 'Security Supervisor', 'Housekeeping Supervisor', 'Technical Supervisor',
        'Security Staff', 'Housekeeping Staff', 'Technical Staff', 'Gym Trainer', 'Resident', 'Tenant', 'Accounts Entry',
      ]) {
        final user = UserEntity(id: 'u', email: 'u@t.com', fullName: 'U', roles: [role], societyId: 's1');
        final tabs = phoneTabsFor(user, codes);
        if (!seen.add(tabs.map((tab) => tab.label).join('|'))) continue;
        // A narrow phone (390) and the common one (411).
        for (final (width, scale) in [
          for (final width in [390.0, 411.0])
            for (final scale in [1.0, 1.3, 1.6]) (width, scale),
        ]) {
          final at = '$role at $width px, text scale $scale';
          t.view.physicalSize = Size(width, 860);
          await t.pumpWidget(const SizedBox());
          await t.pumpWidget(ProviderScope(
            overrides: [pendingVisitorApprovalsProvider.overrideWith((ref) => Stream.value(const []))],
            child: MaterialApp(
              theme: AppTheme.lightTheme,
              locale: Locale(language),
              supportedLocales: kSupportedLocales,
              localizationsDelegates: GlobalMaterialLocalizations.delegates,
              builder: (c, child) => MediaQuery(data: MediaQuery.of(c).copyWith(textScaler: TextScaler.linear(scale)), child: child!),
              home: Scaffold(bottomNavigationBar: PhoneBottomBar(location: tabs.first.route, user: user, tabs: tabs, menu: const [])),
            ),
          ));
          await t.pumpAndSettle();
          expect(t.takeException(), isNull, reason: at);
          expect(t.getSize(find.byType(NavigationBar)).width, width, reason: at);
          final role12 = Theme.of(t.element(find.byType(NavigationBar))).textTheme.labelSmall!;
          final oneLine = t.renderObject<RenderParagraph>(find.text(translate('Home', language))).size.height;
          for (final english in [...tabs.map((tab) => tab.label), 'More']) {
            final paragraph = t.renderObject<RenderParagraph>(find.text(translate(english, language)));
            expect(paragraph.size.height, lessThan(oneLine * 1.5), reason: '"$english" wrapped: $at');
            expect(paragraph.text.style!.fontSize, role12.fontSize, reason: '"$english": $at');
            expect(paragraph.textScaler.scale(100), lessThanOrEqualTo(115.01), reason: '"$english": $at');
            // Inside its own tab, so nothing is cut off or runs into the next one.
            expect(paragraph.size.width, lessThanOrEqualTo(width / (tabs.length + 1)), reason: '"$english": $at');
          }
          expect(t.getSize(find.byType(NavigationBar)).height, lessThanOrEqualTo(90), reason: at);
        }
      }
      expect(seen.length, greaterThanOrEqualTo(3), reason: '$seen');
      // The set with the longest label was among them, with the bar's short name (DD-032).
      expect(seen, contains('Home|Accounts|Vendor Bill|Notices'));
    });
  }
}
