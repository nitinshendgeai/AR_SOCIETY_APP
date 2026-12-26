import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:ar_society_app/core/theme/app_theme.dart';
import 'package:ar_society_app/features/auth/domain/entities/user_entity.dart';
import 'package:ar_society_app/features/auth/presentation/providers/auth_provider.dart';
import 'package:ar_society_app/features/parking/domain/entities/parking_entities.dart';
import 'package:ar_society_app/features/parking/presentation/providers/parking_providers.dart';
import 'package:ar_society_app/features/parking/presentation/screens/parking_management_screen.dart';

ParkingSlotEntity _slot(String id, String number, ParkingSlotStatus status) => ParkingSlotEntity(
    id: id, societyId: 's1', zoneId: 'z1', slotNumber: number, slotType: 'resident', status: status);

ParkingAllocationEntity _alloc(String slotId, String flat, {String status = 'active'}) => ParkingAllocationEntity(
    id: 'a-$slotId-$flat', societyId: 's1', slotId: slotId, allocationType: 'resident', status: status,
    startDate: DateTime(2026, 1, 1), wingName: 'A', flatNumber: flat);

Future<void> _pumpScreen(WidgetTester tester) async {
  await tester.pumpWidget(ProviderScope(
    overrides: [
      currentUserProvider.overrideWithValue(const UserEntity(
          id: 'u1', email: 'a@x.test', fullName: 'Admin', roles: ['Society Admin'], societyId: 's1')),
      parkingZonesProvider.overrideWith((ref, id) async =>
          const [ParkingZoneEntity(id: 'z1', societyId: 's1', name: 'Basement', totalSlots: 3)]),
      parkingSlotsProvider.overrideWith((ref, id) async => [
            _slot('p1', 'B-01', ParkingSlotStatus.occupied),
            _slot('p2', 'B-02', ParkingSlotStatus.available),
          ]),
      parkingAllocationsProvider.overrideWith((ref, id) async => [
            _alloc('p1', '101'),
            _alloc('p2', '202', status: 'released'),
          ]),
      parkingVehiclesProvider.overrideWith((ref, id) async => const [
            VehicleParkingEntity(
                id: 'v1', vehicleNumber: 'MH12AB0001', vehicleType: 'car', wingName: 'A', flatNumber: '101',
                category: 'resident', hasParking: false),
            VehicleParkingEntity(
                id: 'v2', vehicleNumber: 'MH12AB0002', vehicleType: 'car', wingName: 'B', flatNumber: '101',
                category: 'resident', hasParking: false),
          ]),
    ],
    child: MaterialApp(theme: AppTheme.lightTheme, home: const ParkingManagementScreen()),
  ));
  await tester.pumpAndSettle();
}

void main() {
  testWidgets('an allotted slot shows its wing and flat; a released allotment does not', (tester) async {
    await _pumpScreen(tester);
    expect(find.text('A-101'), findsOneWidget);
    expect(find.text('A-202'), findsNothing);
  });

  testWidgets('the vehicle search finds a flat by wing and number', (tester) async {
    await _pumpScreen(tester);
    await tester.tap(find.text('Vehicles'));
    await tester.pumpAndSettle();
    await tester.enterText(find.byType(TextField), 'a-101');
    await tester.pumpAndSettle();
    expect(find.text('MH12AB0001'), findsOneWidget);
    expect(find.text('MH12AB0002'), findsNothing);
  });

}
