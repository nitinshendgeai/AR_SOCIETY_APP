import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:go_router/go_router.dart';
import 'package:ar_society_app/core/theme/app_theme.dart';
import 'package:ar_society_app/shared/widgets/app_data_table.dart' show HeaderActionButton;
import 'package:ar_society_app/shared/widgets/app_form.dart';

Widget _page({required VoidCallback onSubmit, bool saving = false, GlobalKey<FormState>? key}) => MaterialApp(
      theme: AppTheme.lightTheme,
      home: AppFormPage(
        title: 'Add Thing',
        subtitle: 'A thing for the society',
        formKey: key,
        submitLabel: 'Save thing',
        saving: saving,
        onSubmit: onSubmit,
        children: [
          FormSection(title: 'Basics', description: 'The main details.', children: [
            FormFieldBox(
              label: 'Name',
              required: true,
              child: TextFormField(validator: (v) => (v ?? '').isEmpty ? 'Name is required' : null),
            ),
            FormFieldBox(label: 'Code', helper: 'Leave blank for automatic', child: const TextField()),
            const FormFull(child: FormSwitchTile(title: 'Active', subtitle: 'Shown in lists', value: true)),
          ]),
          const FormSection(title: 'Second', children: [Text('second section body')]),
        ],
      ),
    );

void main() {
  appPageEdgeTests();
  testWidgets('a wide screen shows the header, the sections in two columns and the action bar', (tester) async {
    tester.view.physicalSize = const Size(1440, 900);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    var saved = 0;
    await tester.pumpWidget(_page(onSubmit: () => saved++));
    await tester.pumpAndSettle();

    expect(find.text('Add Thing'), findsOneWidget);
    expect(find.text('A thing for the society'), findsOneWidget);
    expect(find.text('Basics'), findsOneWidget);
    expect(find.text('The main details.'), findsOneWidget);
    // Two fields share a row: same top edge, different left edges.
    final name = tester.getTopLeft(find.byType(TextFormField));
    final code = tester.getTopLeft(find.byType(TextField).last);
    expect(code.dy, name.dy);
    expect(code.dx, greaterThan(name.dx));
    // Header, cards and bar share one left edge.
    expect(find.text('Fields marked * are required'), findsOneWidget);

    await tester.tap(find.text('Save thing'));
    await tester.pump();
    expect(saved, 1);
  });

  testWidgets('a narrow screen keeps the app bar, stacks the fields and gives a full-width button', (tester) async {
    tester.view.physicalSize = const Size(390, 844);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    await tester.pumpWidget(_page(onSubmit: () {}));
    await tester.pumpAndSettle();

    expect(find.byType(AppBar), findsOneWidget);
    final name = tester.getTopLeft(find.byType(TextFormField));
    final code = tester.getTopLeft(find.byType(TextField).last);
    expect(code.dx, name.dx);
    expect(code.dy, greaterThan(name.dy));
    expect(find.text('Cancel'), findsNothing);
  });

  testWidgets('the form checks every field, including ones scrolled out of view', (tester) async {
    tester.view.physicalSize = const Size(390, 500);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    final key = GlobalKey<FormState>();
    await tester.pumpWidget(_page(onSubmit: () {}, key: key));
    await tester.pumpAndSettle();
    expect(key.currentState!.validate(), isFalse);
    await tester.pump();
    expect(find.text('Name is required'), findsOneWidget);
  });

  testWidgets('while saving the buttons cannot be pressed twice', (tester) async {
    tester.view.physicalSize = const Size(1440, 900);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    var saved = 0;
    await tester.pumpWidget(_page(onSubmit: () => saved++, saving: true));
    await tester.pump(const Duration(milliseconds: 300));
    await tester.tap(find.byType(ElevatedButton));
    await tester.pump();
    expect(saved, 0);
    expect(tester.widget<OutlinedButton>(find.widgetWithText(OutlinedButton, 'Cancel')).onPressed, isNull);
  });
}

// ── AppPage: header, buttons and body on one set of edges ────────────────────

Widget _appPage() => MaterialApp(
      theme: AppTheme.lightTheme,
      home: AppPage(
        title: 'Cash in Hand',
        showBack: false,
        actions: [
          HeaderActionButton(icon: Icons.download_rounded, label: 'Download PDF', onPressed: () {}),
          // A leftover from a phone app bar: it must not push the button off the edge.
          const SizedBox(width: 8),
        ],
        bottom: const TabBar(tabs: [Tab(text: 'One'), Tab(text: 'Two')], controller: null),
        body: ListView(padding: const EdgeInsets.all(16), children: const [
          Card(child: SizedBox(height: 80, child: Center(child: Text('the card')))),
        ]),
      ),
    );

void _appPageEdgesTest(String name, Size size) {
  testWidgets('AppPage keeps the title, the button and the card on the same edges ($name)', (tester) async {
    tester.view.physicalSize = size;
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    await tester.pumpWidget(DefaultTabController(length: 2, child: _appPage()));
    await tester.pumpAndSettle();

    final title = tester.getTopLeft(find.text('Cash in Hand')).dx;
    final cardRect = tester.getRect(find.byType(Card));
    expect(title, cardRect.left, reason: 'the title lines up with the card at its left');
    final buttonRight = tester.getRect(find.byType(FilledButton)).right;
    expect(buttonRight, cardRect.right, reason: 'the button ends where the card ends');
  });
}

void appPageEdgeTests() {
  _appPageEdgesTest('1280 wide', const Size(1280, 800));
  _appPageEdgesTest('2560 wide, content column centred', const Size(2560, 1300));

  for (final width in [1023.5, 1024.0]) {
    testWidgets('pages, sheets and header buttons take the ${width < 1024 ? 'phone' : 'desktop'} profile at $width', (t) async {
      t.view.physicalSize = Size(width, 900);
      t.view.devicePixelRatio = 1;
      addTearDown(t.view.reset);
      final desktop = width >= 1024;
      Future<void> pump(Widget home) async {
        await t.pumpWidget(const SizedBox());
        final router = GoRouter(routes: [GoRoute(path: '/', builder: (_, __) => home)]);
        await t.pumpWidget(MaterialApp.router(theme: AppTheme.lightTheme, routerConfig: router));
        await t.pumpAndSettle();
      }

      await pump(const AppPage(title: 'Page', body: SizedBox()));
      expect(find.byType(AppBar), desktop ? findsNothing : findsOneWidget);

      await pump(const AppFormPage(title: 'Form', submitLabel: 'Save', onSubmit: null, children: [Text('body')]));
      expect(find.byType(AppBar), desktop ? findsNothing : findsOneWidget);

      await pump(const Scaffold(body: AppSheetFrame(title: 'Sheet', child: Text('body'))));
      final sheetPadding = desktop ? const EdgeInsets.fromLTRB(28, 24, 64, 16) : const EdgeInsets.fromLTRB(20, 6, 20, 16);
      expect(find.byWidgetPredicate((w) => w is Padding && w.padding == sheetPadding), findsOneWidget);

      await pump(const Scaffold(body: SettingsColumn(children: [Text('setting')])));
      final gutter = desktop ? 32.0 : 16.0;
      expect(t.widget<SingleChildScrollView>(find.byType(SingleChildScrollView)).padding,
          EdgeInsets.fromLTRB(gutter, 20, gutter, 32));

      await pump(const Scaffold(body: HeaderActionButton(icon: Icons.add, label: 'Add')));
      final edge = EdgeInsets.only(left: 8, right: desktop ? 0 : 24);
      expect(find.byWidgetPredicate((w) => w is Padding && w.padding == edge), findsOneWidget);
    });
  }

  testWidgets('a form section in a 520 panel puts its heading above the fields even on a 1440 window', (t) async {
    t.view.physicalSize = const Size(1440, 900);
    t.view.devicePixelRatio = 1;
    addTearDown(t.view.reset);
    await t.pumpWidget(MaterialApp(
      theme: AppTheme.lightTheme,
      home: const Scaffold(
        body: Center(child: SizedBox(width: 520, child: FormSection(title: 'Heading', children: [Text('field')]))),
      ),
    ));
    await t.pumpAndSettle();
    expect(t.getTopLeft(find.text('Heading')).dy, lessThan(t.getTopLeft(find.text('field')).dy));
    expect((t.getTopLeft(find.text('field')).dx - t.getTopLeft(find.text('Heading')).dx).abs(), lessThan(100));
  });

  testWidgets('a form grid in a narrow panel stacks its fields even on a 1440 window', (t) async {
    t.view.physicalSize = const Size(1440, 900);
    t.view.devicePixelRatio = 1;
    addTearDown(t.view.reset);
    for (final (panel, sameRow) in [(520.0, true), (519.0, false)]) {
      await t.pumpWidget(MaterialApp(
        theme: AppTheme.lightTheme,
        home: Scaffold(
          body: Center(child: SizedBox(width: panel, child: const FormGrid(children: [Text('first'), Text('second')]))),
        ),
      ));
      await t.pumpAndSettle();
      expect(t.getTopLeft(find.text('first')).dy == t.getTopLeft(find.text('second')).dy, sameRow, reason: '$panel');
    }
  });
}
