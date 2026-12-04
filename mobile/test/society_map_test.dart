import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:ar_society_app/core/theme/app_theme.dart';
import 'package:ar_society_app/features/dashboard/admin_overview.dart';
import 'package:ar_society_app/features/dashboard/society_map.dart';

Map<String, dynamic> _flat(String id, String number, String status, {String? bill, String? owes}) =>
    {'id': id, 'number': number, 'status': status, 'bill_id': bill, 'outstanding': owes};

Map<String, dynamic> _json({bool withMap = true}) => {
      'as_of': '2026-10-09',
      'collection': {
        'cycle_name': 'September 2026', 'due_date': '2026-10-05', 'billed': '1128603.00', 'collected': '1033709.00',
        'outstanding': '94894.00', 'percent': 91, 'bills': 333, 'paid_bills': 305, 'overdue_bills': 28,
        'trend': [
          {'name': 'August 2026', 'billed': '1100000.00', 'collected': '1050000.00'},
          {'name': 'September 2026', 'billed': '1128603.00', 'collected': '1033709.00'},
        ],
      },
      if (withMap)
        'map': {
          'cycle_name': 'September 2026',
          'counts': {'paid': 2, 'partial': 1, 'unpaid': 1, 'not_issued': 0, 'none': 1},
          'wings': [
            {
              'name': 'A Wing',
              'flats': [
                _flat('f1', '101', 'paid', bill: 'b1'),
                _flat('f2', '102', 'paid', bill: 'b2'),
                _flat('f3', '103', 'partial', bill: 'b3', owes: '1500.00'),
              ],
            },
            {
              'name': 'B Wing',
              'flats': [_flat('f4', '201', 'unpaid', bill: 'b4', owes: '3400.00'), _flat('f5', '202', 'none')],
            },
          ],
        },
      'money': {
        'cash': '1000', 'bank': '5000', 'members_dues': '200', 'creditors': '0',
        'fy': '2026-27', 'fy_income': '9000', 'fy_expense': '4000',
      },
      'occupancy': {'flats': 5, 'occupied': 3, 'vacant': 2, 'residents': 4},
      'today': {'visitors_today': 1, 'visitors_inside': 1},
      'staff': {'active': 2},
      'attention': [],
    };

Widget _wrap({bool withMap = true}) => ProviderScope(
      overrides: [
        dashboardOverviewProvider('s1').overrideWith((ref) async => DashboardOverview.fromJson(_json(withMap: withMap))),
      ],
      child: MaterialApp(
        theme: AppTheme.lightTheme,
        builder: (context, child) => MediaQuery(
          data: MediaQuery.of(context).copyWith(textScaler: const TextScaler.linear(0.7)),
          child: child!,
        ),
        home: const Scaffold(body: SingleChildScrollView(child: AdminOverview(societyId: 's1'))),
      ),
    );

void main() {
  void size(WidgetTester t, Size s) {
    t.view.physicalSize = s;
    t.view.devicePixelRatio = 1.0;
    addTearDown(t.view.resetPhysicalSize);
    addTearDown(t.view.resetDevicePixelRatio);
  }

  for (final (name, s) in [('phone', const Size(420, 3200)), ('desktop', const Size(1400, 2400))]) {
    testWidgets('the ring and the map of every flat are shown on a $name', (t) async {
      size(t, s);
      await t.pumpWidget(_wrap());
      await t.pumpAndSettle();
      expect(find.byKey(const Key('ring-percent')), findsOneWidget);
      expect(find.text('91%'), findsOneWidget);
      expect(find.text('A Wing'), findsOneWidget);
      expect(find.text('B Wing'), findsOneWidget);
      expect(find.text('2 of 3 paid'), findsOneWidget);
      for (final id in ['f1', 'f2', 'f3', 'f4', 'f5']) {
        expect(find.byKey(Key('map-flat-$id')), findsOneWidget, reason: id);
      }
      expect(find.text('Paid 2'), findsOneWidget);
      expect(find.text('Owing 1'), findsOneWidget);
    });
  }

  testWidgets('without a map (no cycle data) the plain collection card stays', (t) async {
    size(t, const Size(420, 3200));
    await t.pumpWidget(_wrap(withMap: false));
    await t.pumpAndSettle();
    expect(find.byKey(const Key('ring-percent')), findsNothing);
    expect(find.text('Maintenance collection'), findsOneWidget);
  });

  testWidgets('a legend chip picks one status out and tapping a flat reports it', (t) async {
    size(t, const Size(420, 800));
    final tapped = <String>[];
    final block = FlatMapBlock.fromJson(_json()['map'] as Map<String, dynamic>);
    await t.pumpWidget(MaterialApp(
      theme: AppTheme.lightTheme,
      home: Scaffold(body: SingleChildScrollView(child: SocietyMap(map: block, onTapFlat: (f) => tapped.add(f.id)))),
    ));
    await t.pumpAndSettle();
    double opacityOf(String id) =>
        t.widget<Opacity>(find.descendant(of: find.byKey(Key('map-flat-$id')), matching: find.byType(Opacity))).opacity;
    expect(opacityOf('f4'), 1.0);
    await t.tap(find.byKey(const Key('map-legend-paid')));
    await t.pumpAndSettle();
    expect(opacityOf('f1'), 1.0);                       // the paid flats stay
    expect(opacityOf('f4'), lessThan(0.5));             // the others fade
    await t.tap(find.byKey(const Key('map-legend-paid')));
    await t.pumpAndSettle();
    expect(opacityOf('f4'), 1.0);                       // tapping it again shows everyone
    await t.tap(find.byKey(const Key('map-flat-f3')));
    expect(tapped, ['f3']);
  });
}
