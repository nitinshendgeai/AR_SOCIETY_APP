import 'package:flutter/material.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:ar_society_app/core/l10n/app_locale.dart';
import 'package:ar_society_app/core/theme/app_theme.dart';
import 'package:ar_society_app/shared/widgets/app_widgets.dart';
import 'package:ar_society_app/core/layout/app_sheet.dart';

Widget _app(Widget body, {Locale? locale}) => ProviderScope(
      child: MaterialApp(
        theme: AppTheme.lightTheme,
        locale: locale,
        supportedLocales: kSupportedLocales,
        localizationsDelegates: GlobalMaterialLocalizations.delegates,
        home: Scaffold(body: body),
      ),
    );

void main() {
  testWidgets('the shared empty state, button, filter pill and error state follow the language', (t) async {
    await t.pumpWidget(_app(
      Column(children: [
        const AppEmptyState(icon: Icons.inbox_rounded, title: 'No visits recorded yet.', subtitle: 'Pay now'),
        AppPrimaryButton(label: 'Pay now', onPressed: () {}),
        AppFilterPill(label: 'Last 30 days', selected: false, onTap: () {}),
        AppErrorState(message: 'Could not load. Try again', onRetry: () {}),
      ]),
      locale: const Locale('mr'),
    ));
    await t.pumpAndSettle();
    expect(find.text('अजून कोणतीही भेट नोंदलेली नाही.'), findsOneWidget);
    expect(find.text('आता भरणा करा'), findsNWidgets(2));        // the empty state's subtitle and the button
    expect(find.text('गेले 30 दिवस'), findsOneWidget);
    expect(find.text('No visits recorded yet.'), findsNothing);
  });

  testWidgets('the same widgets stay in English when English is chosen', (t) async {
    await t.pumpWidget(_app(
      Column(children: [
        const AppEmptyState(icon: Icons.inbox_rounded, title: 'No visits recorded yet.'),
        AppPrimaryButton(label: 'Pay now', onPressed: () {}),
      ]),
    ));
    await t.pumpAndSettle();
    expect(find.text('No visits recorded yet.'), findsOneWidget);
    expect(find.text('Pay now'), findsOneWidget);
  });

  testWidgets('a toast message is translated; one with no translation (a server message) is left as it is', (t) async {
    late BuildContext ctx;
    await t.pumpWidget(_app(Builder(builder: (c) {
      ctx = c;
      return const SizedBox();
    }), locale: const Locale('hi')));
    AppToast.success(ctx, 'Complaint raised successfully');
    await t.pump();
    expect(find.text('शिकायत दर्ज हो गई'), findsOneWidget);
    AppToast.error(ctx, 'Flat 101 already has a tenant');
    await t.pump(const Duration(milliseconds: 400));
    expect(find.text('Flat 101 already has a tenant'), findsOneWidget);
  });

  for (final (language, close) in [('en', 'Close'), ('hi', 'बंद करें'), ('mr', 'बंद करा')]) {
    testWidgets('the side panel close button is named in $language; a phone sheet has none', (t) async {
      t.view.devicePixelRatio = 1;
      addTearDown(t.view.reset);
      for (final width in [1440.0, 390.0]) {
        t.view.physicalSize = Size(width, 900);
        late BuildContext ctx;
        await t.pumpWidget(_app(Builder(builder: (c) {
          ctx = c;
          return const SizedBox();
        }), locale: Locale(language)));
        await t.pumpAndSettle();
        showAppSheet<void>(context: ctx, builder: (_) => const SizedBox(height: 200, child: Text('sheet body')));
        await t.pumpAndSettle();
        expect(find.byTooltip(close), width >= 1024 ? findsOneWidget : findsNothing, reason: '$width');
        Navigator.of(ctx, rootNavigator: true).pop();
        await t.pumpAndSettle();
      }
    });
  }

  testWidgets('the side panel keeps its width and closes by its button or the barrier; a phone sheet by the barrier', (t) async {
    t.view.devicePixelRatio = 1;
    addTearDown(t.view.reset);
    late BuildContext ctx;
    Future<void> open(double width) async {
      t.view.physicalSize = Size(width, 900);
      await t.pumpWidget(const SizedBox());
      await t.pumpWidget(_app(Builder(builder: (c) {
        ctx = c;
        return const SizedBox();
      })));
      showAppSheet<void>(context: ctx, builder: (_) => const SizedBox(height: 200, child: Text('sheet body')));
      await t.pumpAndSettle();
    }

    await open(1440);
    final panel = t.getRect(find.ancestor(of: find.text('sheet body'), matching: find.byType(Material)).first);
    expect((panel.width, panel.right, panel.height), (520.0, 1440.0, 900.0));
    await t.tap(find.byTooltip('Close'));
    await t.pumpAndSettle();
    expect(find.text('sheet body'), findsNothing);

    await open(1440);
    await t.tapAt(const Offset(100, 450));
    await t.pumpAndSettle();
    expect(find.text('sheet body'), findsNothing);

    await open(390);
    expect(t.getRect(find.byType(BottomSheet)).bottom, 900);
    await t.tapAt(const Offset(195, 50));
    await t.pumpAndSettle();
    expect(find.text('sheet body'), findsNothing);
  });

  testWidgets('a full-screen sheet fills the desktop window with its body centred; a phone still gets the bottom sheet', (t) async {
    t.view.devicePixelRatio = 1;
    addTearDown(t.view.reset);
    late BuildContext ctx;
    Future<void> open(double width) async {
      t.view.physicalSize = Size(width, 900);
      await t.pumpWidget(const SizedBox());
      await t.pumpWidget(_app(Builder(builder: (c) {
        ctx = c;
        return const SizedBox();
      })));
      showAppSheet<void>(context: ctx, fullScreen: true, builder: (_) => const SizedBox(height: 200, child: Text('sheet body')));
      await t.pumpAndSettle();
    }

    await open(1440);
    final sheet = t.getRect(find.ancestor(of: find.text('sheet body'), matching: find.byType(Material)).first);
    expect(sheet, const Rect.fromLTWH(0, 0, 1440, 900));
    expect(t.getRect(find.text('sheet body')).center.dx, 720);
    await t.tap(find.byTooltip('Close'));
    await t.pumpAndSettle();
    expect(find.text('sheet body'), findsNothing);

    await open(390);
    expect(t.getRect(find.byType(BottomSheet)).bottom, 900);
  });
}
