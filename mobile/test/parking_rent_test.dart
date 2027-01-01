import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:ar_society_app/core/api/api_client.dart';
import 'package:ar_society_app/features/parking/data/parking_rent_api.dart';
import 'package:ar_society_app/features/parking/presentation/screens/parking_rent_tab.dart';

ParkingRent _row(String id, String status, String owner) => ParkingRent.fromJson({
      'id': id, 'owner_flat_id': 'f1', 'owner_wing': 'A', 'owner_flat': owner, 'owner_name': 'Sample Owner',
      'renter_flat_id': 'f2', 'renter_wing': 'B', 'renter_flat': '202', 'renter_name': 'Sample Renter',
      'parking_number': 'P-7', 'monthly_rent': 1500.0, 'start_date': '2026-01-01', 'end_date': null, 'status': status,
    });

class _Api extends ParkingRentApi {
  final removed = <String>[];

  @override
  Future<List<ParkingRent>> register(String societyId) async =>
      [_row('r1', 'active', '101'), _row('r2', 'ended', '103')];

  @override
  Future<void> remove(String id) async => removed.add(id);
}

void main() {
  setUp(ApiClient.initialize);

  testWidgets('the register shows running entries first, and removes only after asking', (tester) async {
    tester.view.physicalSize = const Size(360, 800);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    final api = _Api();
    await tester.pumpWidget(ProviderScope(
      overrides: [parkingRentApiProvider.overrideWithValue(api)],
      child: const MaterialApp(home: Scaffold(body: ParkingRentTab(societyId: 's'))),
    ));
    await tester.pumpAndSettle();

    expect(find.text('A - 101'), findsOneWidget);
    expect(find.text('B - 202'), findsOneWidget);
    expect(find.text('A - 103'), findsNothing);
    expect(find.textContaining('₹1,500 per month'), findsOneWidget);
    expect(tester.takeException(), isNull);

    await tester.tap(find.widgetWithText(ChoiceChip, 'All'));
    await tester.pumpAndSettle();
    expect(find.text('A - 103'), findsOneWidget);

    await tester.tap(find.text('Remove').first);
    await tester.pumpAndSettle();
    expect(api.removed, isEmpty);
    await tester.tap(find.descendant(of: find.byType(AlertDialog), matching: find.text('Remove')));
    await tester.pumpAndSettle();
    expect(api.removed, ['r1']);
  });
}
