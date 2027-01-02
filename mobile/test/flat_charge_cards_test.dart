import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:ar_society_app/features/auth/domain/entities/user_entity.dart';
import 'package:ar_society_app/features/auth/presentation/providers/auth_provider.dart';
import 'package:ar_society_app/features/maintenance_billing/data/maintenance_billing_api.dart';
import 'package:ar_society_app/features/maintenance_billing/presentation/providers/maintenance_billing_providers.dart';
import 'package:ar_society_app/features/maintenance_billing/presentation/screens/flat_charges_tab.dart';

FlatCharge _charge(String id, String status) => FlatCharge(
    id: id, flatId: 'f', flatNumber: '803', wingName: 'C Wing', kind: 'fine', title: 'Tanker $id', amount: '300.00',
    effectiveDate: DateTime(2026, 12, 26), status: status, billId: status == 'billed' ? 'b1' : null);

void main() {
  testWidgets('cards offer view, edit or open bill by status, and cancelled ones on request', (tester) async {
    tester.view.physicalSize = const Size(800, 2400);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    await tester.pumpWidget(ProviderScope(
      overrides: [
        currentUserProvider.overrideWithValue(
            const UserEntity(id: 'u', email: 'u@t.com', fullName: 'U', roles: ['Society Admin'], societyId: 's1')),
        flatChargesProvider.overrideWith(
            (ref, id) async => [_charge('w', 'active'), _charge('b', 'billed'), _charge('x', 'cancelled')]),
        interestWaiversProvider.overrideWith((ref, id) async => []),
      ],
      child: const MaterialApp(home: Scaffold(body: FlatChargesTab(societyId: 's1'))),
    ));
    await tester.pumpAndSettle();
    // above the charges, where it is seen without scrolling
    expect(tester.getTopLeft(find.byKey(const Key('open-credit-notes'))).dy,
        lessThan(tester.getTopLeft(find.byKey(const ValueKey('charge-w'))).dy));
    expect(find.byKey(const ValueKey('edit-w')), findsOneWidget);
    expect(find.byKey(const ValueKey('cancel-w')), findsOneWidget);
    expect(find.byKey(const ValueKey('edit-b')), findsNothing);
    expect(find.byKey(const ValueKey('open-bill-b')), findsOneWidget);
    expect(find.byKey(const ValueKey('charge-x')), findsNothing);

    await tester.tap(find.byKey(const ValueKey('show-cancelled-charges')));
    await tester.pumpAndSettle();
    expect(find.byKey(const ValueKey('charge-x')), findsOneWidget);
    expect(find.byKey(const ValueKey('edit-x')), findsNothing);

    await tester.tap(find.byKey(const ValueKey('charge-w')));
    await tester.pumpAndSettle();
    expect(find.text('Applies from'), findsOneWidget);

    await tester.tap(find.byKey(const ValueKey('edit-w')).last);
    await tester.pumpAndSettle();
    expect(find.text('Edit fine'), findsOneWidget);
    expect(find.text('Save changes'), findsOneWidget);
  });
}
