import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:go_router/go_router.dart';
import 'package:ar_society_app/features/auth/domain/entities/user_entity.dart';
import 'package:ar_society_app/features/auth/presentation/providers/auth_provider.dart';
import 'package:ar_society_app/features/parking/data/datasources/parking_remote_datasource.dart';
import 'package:ar_society_app/features/parking/data/repositories/parking_repository.dart';
import 'package:ar_society_app/features/parking/presentation/providers/parking_providers.dart';
import 'package:ar_society_app/features/parking/presentation/screens/parking_management_screen.dart';
import 'package:ar_society_app/features/resident_master/data/models/resident_master_models.dart';
import 'package:ar_society_app/features/resident_master/presentation/providers/resident_master_providers.dart';
import 'package:ar_society_app/features/society_structure/data/models/structure_models.dart';
import 'package:ar_society_app/features/society_structure/presentation/providers/structure_providers.dart';

class _Flats extends FlatsBySocietyNotifier {
  @override
  Future<List<FlatModel>> build() async =>
      [const FlatModel(id: 'f1', flatNumber: '101', wingId: 'w1', wingName: 'A', isActive: true)];
}

class _Cars extends VehiclesByFlatNotifier {
  @override
  Future<List<VehicleModel>> build(String flatId) async => const [];
}

/// One allotted slot with no vehicle and a charge of 500, and one free slot.
Dio _server(List<RequestOptions> seen) {
  const alloc = <String, dynamic>{
    'id': 'a1', 'society_id': 's1', 'slot_id': 'p1', 'flat_id': 'f1', 'allocation_type': 'resident',
    'status': 'active', 'start_date': '2026-11-01', 'slot_number': 'T-1', 'flat_number': '101',
    'wing_name': 'A', 'monthly_charge': 500,
  };
  return Dio()
    ..interceptors.add(InterceptorsWrapper(onRequest: (o, h) {
      seen.add(o);
      Object data = <dynamic>[];
      if (o.method == 'GET' && o.path.startsWith('/parking/allocations/')) data = [alloc];
      if (o.path.startsWith('/parking/zones/')) {
        data = [<String, dynamic>{'id': 'z', 'society_id': 's1', 'name': 'Tower Parking', 'total_slots': 1}];
      }
      if (o.path.startsWith('/parking/slots/society/')) {
        data = [
          <String, dynamic>{'id': 'p1', 'society_id': 's1', 'zone_id': 'z', 'slot_number': 'T-1',
            'slot_type': 'resident', 'status': 'occupied'}
        ];
      }
      if (o.path.startsWith('/parking/slots/available/')) {
        data = [
          <String, dynamic>{'id': 'p2', 'society_id': 's1', 'zone_id': 'z', 'slot_number': 'T-2',
            'slot_type': 'resident', 'status': 'available'}
        ];
      }
      if (o.method != 'GET') data = alloc;
      h.resolve(Response(requestOptions: o, statusCode: 200, data: data));
    }));
}

Future<List<RequestOptions>> _open(WidgetTester t, double width) async {
  t.view.physicalSize = Size(width, 900);
  t.view.devicePixelRatio = 1;
  addTearDown(t.view.reset);
  final seen = <RequestOptions>[];
  await t.pumpWidget(ProviderScope(
    overrides: [
      currentUserProvider.overrideWithValue(const UserEntity(
          id: 'u1', email: 'a@b.c', fullName: 'Admin', roles: ['Society Admin'], societyId: 's1')),
      parkingRepositoryProvider.overrideWithValue(
          ParkingRepository(ds: ParkingRemoteDataSource(dio: _server(seen)))),
      flatsBySocietyProvider.overrideWith(_Flats.new),
      vehiclesByFlatProvider.overrideWith(_Cars.new),
    ],
    child: MaterialApp.router(
        routerConfig: GoRouter(routes: [GoRoute(path: '/', builder: (_, __) => const ParkingManagementScreen())])),
  ));
  await t.pumpAndSettle();
  await t.tap(find.text('Allocations'));
  await t.pumpAndSettle();
  return seen;
}

void main() {
  testWidgets('every active allocation is asked for, not a first page', (t) async {
    final seen = await _open(t, 390);
    final list = seen.firstWhere((o) => o.method == 'GET' && o.path.startsWith('/parking/allocations/'));
    expect(list.queryParameters, {'active_only': true});
  });

  for (final width in [390.0, 1440.0]) {
    testWidgets('at $width: an allotted slot box shows its flat', (t) async {
      await _open(t, width);
      await t.tap(find.text('Slots'));
      await t.pumpAndSettle();
      final chip = find.byKey(const ValueKey('slot-chip-p1'));
      expect(find.descendant(of: chip, matching: find.text('A-101')), findsOneWidget);
      expect(find.descendant(of: chip, matching: find.text('Occupied')), findsNothing);
    });
  }

  testWidgets('release asks first', (t) async {
    final seen = await _open(t, 390);
    await t.tap(find.byKey(const Key('release-allocation-a1')));
    await t.pumpAndSettle();
    expect(find.text('Release slot T-1?'), findsOneWidget);
    await t.tap(find.text('Keep it'));
    await t.pumpAndSettle();
    expect(seen.where((o) => o.method == 'POST'), isEmpty);
    await t.tap(find.byKey(const Key('release-allocation-a1')));
    await t.pumpAndSettle();
    await t.tap(find.widgetWithText(FilledButton, 'Release'));
    await t.pumpAndSettle();
    expect(seen.singleWhere((o) => o.method == 'POST').path, '/parking/allocations/a1/release');
  });

  for (final width in [390.0, 1440.0]) {
    testWidgets('at $width: edit starts filled and saves the change', (t) async {
      final seen = await _open(t, width);
      await t.tap(find.byKey(const Key('edit-allocation-a1')));
      await t.pumpAndSettle();
      expect(find.text('A — 101'), findsWidgets);
      expect(find.text('T-1'), findsWidgets);
      await t.tap(find.byKey(const Key('edit-slot')));
      await t.pumpAndSettle();
      await t.tap(find.text('T-2').last);
      await t.pumpAndSettle();
      await t.enterText(find.byKey(const Key('edit-charge')), '');
      await t.ensureVisible(find.text('Save'));
      await t.tap(find.text('Save'));
      await t.pumpAndSettle();
      final patch = seen.singleWhere((o) => o.method == 'PATCH');
      expect(patch.path, '/parking/allocations/a1');
      expect(patch.data, {'slot_id': 'p2', 'flat_id': 'f1', 'vehicle_id': null, 'monthly_charge': null});
      expect(t.takeException(), isNull);
    });
  }
}
