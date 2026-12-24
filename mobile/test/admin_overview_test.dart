import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:ar_society_app/core/theme/app_theme.dart';
import 'package:ar_society_app/features/dashboard/admin_overview.dart';

Map<String, dynamic> _json({bool collection = true, List<Map<String, dynamic>> attention = const []}) => {
      'as_of': '2026-10-09',
      'collection': collection
          ? {
              'cycle_name': 'October 2026',
              'due_date': '2026-10-20',
              'billed': '58500.00',
              'collected': '13025.00',
              'outstanding': '45475.00',
              'percent': 22,
              'bills': 5,
              'paid_bills': 1,
              'overdue_bills': 0,
              'trend': [
                {'name': 'September 2026', 'billed': '58500.00', 'collected': '39075.00'},
                {'name': 'October 2026', 'billed': '58500.00', 'collected': '13025.00'},
              ],
            }
          : null,
      'money': {
        'cash': '1000', 'bank': '5000', 'members_dues': '200', 'creditors': '0',
        'fy': '2026-27', 'fy_income': '9000', 'fy_expense': '4000',
      },
      'occupancy': {'flats': 5, 'occupied': 3, 'vacant': 2, 'residents': 4},
      'today': {'visitors_today': 1, 'visitors_inside': 1},
      'staff': {'active': 2},
      'attention': attention,
    };

Widget _wrap(Future<DashboardOverview> Function() load) => ProviderScope(
      overrides: [dashboardOverviewProvider('s1').overrideWith((ref) => load())],
      child: MaterialApp(
        theme: AppTheme.lightTheme,
        // The test font is wider and taller than the app's; scale it down so
        // fixed-height tiles are judged on layout, not on the font.
        builder: (context, child) => MediaQuery(
          data: MediaQuery.of(context).copyWith(textScaler: const TextScaler.linear(0.7)),
          child: child!,
        ),
        home: const Scaffold(body: SingleChildScrollView(child: AdminOverview(societyId: 's1'))),
      ),
    );

void main() {
  void phone(WidgetTester t) {
    t.view.physicalSize = const Size(420, 2400);
    t.view.devicePixelRatio = 1.0;
    addTearDown(t.view.resetPhysicalSize);
    addTearDown(t.view.resetDevicePixelRatio);
  }

  testWidgets('shows collection, the things waiting on the office, money and today', (t) async {
    phone(t);
    await t.pumpWidget(_wrap(() async => DashboardOverview.fromJson(_json(attention: [
          {'key': 'overdue_bills', 'count': 2, 'severity': 'high', 'amount': '51650', 'months': 3},
          {'key': 'complaints_open', 'count': 1, 'severity': 'info'},
          {'key': 'something_new_from_a_newer_server', 'count': 9, 'severity': 'high'},
        ]))));
    await t.pumpAndSettle();

    expect(find.text('Maintenance collection'), findsOneWidget);
    expect(find.text('₹13,025'), findsOneWidget);
    expect(find.text('22%'), findsOneWidget);
    expect(find.text('Oct 26'), findsOneWidget);                      // short cycle label
    expect(find.text('2 flats have maintenance dues outstanding over 3 months (₹51,650)'), findsOneWidget);
    expect(find.text('1 open complaint'), findsOneWidget);
    expect(find.textContaining('newer_server'), findsNothing);        // unknown keys are skipped, not shown
    expect(find.text('Needs attention'), findsOneWidget);
    expect(find.text('3 of 5 flats occupied'), findsOneWidget);
    expect(find.text('Active staff'), findsOneWidget);
    // The number in the Active staff tile is the server's count (other tiles and counters may also read 2).
    final staffTile = find.ancestor(of: find.text('Active staff'), matching: find.byType(Column)).first;
    expect(find.descendant(of: staffTile, matching: find.text('2')), findsOneWidget);
  });

  testWidgets('bills made but not issued are said to be left out of the collection figures', (t) async {
    phone(t);
    final j = _json();
    (j['collection'] as Map<String, dynamic>)['draft_bills'] = 2;
    await t.pumpWidget(_wrap(() async => DashboardOverview.fromJson(j)));
    await t.pumpAndSettle();
    expect(find.text('2 bills are generated but not issued yet, so not counted here.'), findsOneWidget);
  });

  testWidgets('with every bill issued there is no "not issued yet" note', (t) async {
    phone(t);
    await t.pumpWidget(_wrap(() async => DashboardOverview.fromJson(_json())));
    await t.pumpAndSettle();
    expect(find.textContaining('not issued yet'), findsNothing);
  });

  testWidgets("Members' dues is the books' balance, and says when it is a net advance", (t) async {
    phone(t);
    await t.pumpWidget(_wrap(() async => DashboardOverview.fromJson(_json())));
    await t.pumpAndSettle();
    expect(find.text("Members' dues"), findsOneWidget);
    expect(find.text('Receivable'), findsOneWidget);
  });

  testWidgets("a credit Members' dues balance reads as a net advance received", (t) async {
    phone(t);
    final j = _json();
    (j['money'] as Map<String, dynamic>)['members_dues_type'] = 'Cr';
    await t.pumpWidget(_wrap(() async => DashboardOverview.fromJson(j)));
    await t.pumpAndSettle();
    expect(find.text('Net advance received'), findsOneWidget);
  });

  testWidgets('no billing cycle and nothing waiting', (t) async {
    phone(t);
    await t.pumpWidget(_wrap(() async => DashboardOverview.fromJson(_json(collection: false))));
    await t.pumpAndSettle();

    expect(find.text('No billing cycle yet.'), findsOneWidget);
    expect(find.textContaining('All clear'), findsOneWidget);
  });

  testWidgets('a failed load says so and offers to try again', (t) async {
    phone(t);
    await t.pumpWidget(_wrap(() async => throw Exception('offline')));
    await t.pumpAndSettle();

    expect(find.text('The overview could not be loaded.'), findsOneWidget);
    expect(find.text('Try again'), findsOneWidget);
  });

  testWidgets('a block the server could not compute is never drawn as "all clear" or "no billing cycle"', (t) async {
    phone(t);
    final j = _json(collection: false)
      ..['attention'] = <Map<String, dynamic>>[]
      ..['money'] = null
      ..['errors'] = ['collection', 'attention', 'money'];
    await t.pumpWidget(_wrap(() async => DashboardOverview.fromJson(j)));
    await t.pumpAndSettle();

    expect(find.textContaining('All clear'), findsNothing);
    expect(find.text('No billing cycle yet.'), findsNothing);
    expect(find.text('This could not be loaded just now.'), findsNWidgets(3));
    expect(find.text('Try again'), findsNWidgets(3));
  });

  testWidgets('occupancy or visitor figures that failed are announced, not shown as zero', (t) async {
    phone(t);
    final j = _json()
      ..['occupancy'] = null
      ..['today'] = null
      ..['errors'] = ['occupancy', 'today'];
    await t.pumpWidget(_wrap(() async => DashboardOverview.fromJson(j)));
    await t.pumpAndSettle();

    expect(find.text('Occupancy and visitor figures could not be loaded.'), findsOneWidget);
    expect(find.textContaining('0 of 0 flats'), findsNothing);
    expect(find.text('Visitors today'), findsNothing);
  });

  testWidgets('Try again on a failed section asks the server again', (t) async {
    phone(t);
    var calls = 0;
    await t.pumpWidget(_wrap(() async {
      calls++;
      final j = _json()..['errors'] = calls == 1 ? ['attention'] : <String>[];
      if (calls == 1) j['attention'] = <Map<String, dynamic>>[];
      return DashboardOverview.fromJson(j);
    }));
    await t.pumpAndSettle();
    expect(find.text('This could not be loaded just now.'), findsOneWidget);

    await t.tap(find.text('Try again'));
    await t.pumpAndSettle();
    expect(calls, 2);
    expect(find.text('This could not be loaded just now.'), findsNothing);
    expect(find.textContaining('All clear'), findsOneWidget);       // now a genuine result
  });

  testWidgets('a cycle with nothing billed says so instead of drawing zeros', (t) async {
    phone(t);
    final j = _json();
    final c = j['collection'] as Map<String, dynamic>;
    c..['cycle_name'] = 'December 2026 Maintenance'..['bills'] = 0..['billed'] = '0'..['collected'] = '0'..['percent'] = 0;
    c['trend'] = [
      {'name': 'November 2026 Maintenance', 'billed': '58500.00', 'collected': '39075.00'},
      {'name': 'December 2026 Maintenance', 'billed': '0', 'collected': '0'},
    ];
    await t.pumpWidget(_wrap(() async => DashboardOverview.fromJson(j)));
    await t.pumpAndSettle();
    expect(find.text('Bills not generated yet'), findsOneWidget);
    expect(find.text('Open billing'), findsOneWidget);
    expect(find.text('0%'), findsNothing);
    expect(find.text('Nov 26'), findsOneWidget);
    expect(find.text('Dec 26'), findsNothing);
  });

  for (final (width, moneyFirst) in const [(420.0, false), (1440.0, true)]) {
    testWidgets('at ${width.toInt()} px the money cards come ${moneyFirst ? 'before' : 'after'} the collection', (t) async {
      t.view.physicalSize = Size(width, 2400);
      t.view.devicePixelRatio = 1.0;
      addTearDown(t.view.resetPhysicalSize);
      addTearDown(t.view.resetDevicePixelRatio);
      await t.pumpWidget(_wrap(() async => DashboardOverview.fromJson(_json())));
      await t.pumpAndSettle();
      final money = t.getTopLeft(find.text('Cash and bank')).dy;
      final collection = t.getTopLeft(find.text('Maintenance collection')).dy;
      expect(money < collection, moneyFirst);
    });
  }

  testWidgets('on a computer the collection has its figures, a rupee scale and no rings', (t) async {
    t.view.physicalSize = const Size(1440, 2400);
    t.view.devicePixelRatio = 1.0;
    addTearDown(t.view.resetPhysicalSize);
    addTearDown(t.view.resetDevicePixelRatio);
    await t.pumpWidget(_wrap(() async => DashboardOverview.fromJson(_json(attention: [
          {'key': 'complaints_open', 'count': 3, 'severity': 'info'},
        ]))));
    await t.pumpAndSettle();
    expect(find.text('Collection rate'), findsOneWidget);
    expect(find.text('₹58,500'), findsOneWidget);
    expect(find.text('₹60K'), findsOneWidget);                 // top of the axis for ₹58,500
    expect(find.text('Open complaints'), findsOneWidget);       // the number is in the badge, not repeated
    expect(find.text('3'), findsOneWidget);
    expect(find.byKey(const Key('status-donut')), findsNothing);
  });

  testWidgets('the header of a computer offers the billing cycle and the way into billing', (t) async {
    t.view.physicalSize = const Size(1440, 900);
    t.view.devicePixelRatio = 1.0;
    addTearDown(t.view.resetPhysicalSize);
    addTearDown(t.view.resetDevicePixelRatio);
    final j = _json()
      ..['cycles'] = [
        {'id': 'c2', 'name': 'October 2026', 'is_current': true},
      ]
      ..['selected_cycle_id'] = 'c2';
    await t.pumpWidget(ProviderScope(
      overrides: [dashboardOverviewProvider('s1').overrideWith((ref) async => DashboardOverview.fromJson(j))],
      child: MaterialApp(
          theme: AppTheme.lightTheme,
          home: const Scaffold(body: Align(alignment: Alignment.topRight, child: OverviewHeaderActions(societyId: 's1')))),
    ));
    await t.pumpAndSettle();
    expect(find.text('October 2026 · Current'), findsOneWidget);
    expect(find.text('Open billing'), findsOneWidget);
  });

  group('billing cycle selector', () {
    Map<String, dynamic> withCycles() => _json()
      ..['cycles'] = [
        {'id': 'c2', 'name': 'October 2026', 'cycle_start': '2026-10-01', 'cycle_end': '2026-10-31', 'is_current': true},
        {'id': 'c1', 'name': 'September 2026', 'cycle_start': '2026-09-01', 'cycle_end': '2026-09-30', 'is_current': false},
      ]
      ..['selected_cycle_id'] = 'c2';

    testWidgets('opens on the current cycle and lists the others', (t) async {
      phone(t);
      await t.pumpWidget(_wrap(() async => DashboardOverview.fromJson(withCycles())));
      await t.pumpAndSettle();
      expect(find.text('Billing cycle'), findsOneWidget);
      expect(find.text('October 2026 · Current'), findsOneWidget);
      await t.tap(find.text('Billing cycle'));
      await t.pumpAndSettle();
      expect(find.text('September 2026'), findsWidgets);
    });

    testWidgets('picking an older cycle asks the server for it; picking the current one goes back to default', (t) async {
      phone(t);
      late ProviderContainer c;
      await t.pumpWidget(_wrap(() async => DashboardOverview.fromJson(withCycles())));
      await t.pumpAndSettle();
      c = ProviderScope.containerOf(t.element(find.byType(AdminOverview)));
      // The overridden overview does not watch the pick, so hold it open (it is autoDispose).
      final keep = c.listen(dashboardCycleProvider('s1'), (_, __) {});
      addTearDown(keep.close);
      expect(c.read(dashboardCycleProvider('s1')), isNull);
      await t.tap(find.text('Billing cycle'));
      await t.pumpAndSettle();
      await t.tap(find.text('September 2026').last);
      await t.pumpAndSettle();
      expect(c.read(dashboardCycleProvider('s1')), 'c1');
      await t.tap(find.text('Billing cycle'));
      await t.pumpAndSettle();
      await t.tap(find.text('October 2026').last);
      await t.pumpAndSettle();
      expect(c.read(dashboardCycleProvider('s1')), isNull);
    });

    testWidgets('no selector when the society has no billing cycle yet', (t) async {
      phone(t);
      await t.pumpWidget(_wrap(() async => DashboardOverview.fromJson(_json(collection: false))));
      await t.pumpAndSettle();
      expect(find.text('Billing cycle'), findsNothing);
    });
  });

  test('an older server that sends no errors list is read as "nothing failed"', () {
    final j = _json()..remove('errors');
    expect(DashboardOverview.fromJson(j).errors, isEmpty);
  });
}
