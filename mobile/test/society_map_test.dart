import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:ar_society_app/core/theme/app_theme.dart';
import 'package:ar_society_app/features/dashboard/admin_overview.dart';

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
    testWidgets('the collection figures are shown on a $name, and no flat or wing is listed', (t) async {
      size(t, s);
      await t.pumpWidget(_wrap());
      await t.pumpAndSettle();
      expect(find.text('91%'), findsOneWidget);
      if (name == 'phone') {
        // Rings on a phone; a computer shows the same figures as one row and a chart.
        expect(find.byKey(const Key('ring-percent')), findsOneWidget);
        expect(find.byKey(const Key('status-donut')), findsOneWidget);
        expect(find.text('Paid 2'), findsOneWidget);
        expect(find.text('Owing 1'), findsOneWidget);
      } else {
        expect(find.text('Collection rate'), findsOneWidget);
        expect(find.text('Bills paid'), findsOneWidget);
        expect(find.byKey(const Key('status-donut')), findsNothing);
      }
      // counts only: no wing bar, no flat key, no flat number
      expect(find.textContaining('Wing'), findsNothing);
      for (final id in ['f1', 'f2', 'f3', 'f4', 'f5']) {
        expect(find.byKey(Key('map-flat-$id')), findsNothing, reason: id);
      }
      for (final n in ['101', '102', '103', '201', '202']) {
        expect(find.text(n), findsNothing, reason: 'flat $n must not be listed');
      }
    });
  }

  testWidgets('without a map (no cycle data) the plain collection card stays', (t) async {
    size(t, const Size(420, 3200));
    await t.pumpWidget(_wrap(withMap: false));
    await t.pumpAndSettle();
    expect(find.byKey(const Key('ring-percent')), findsNothing);
    expect(find.text('Maintenance collection'), findsOneWidget);
  });
}
