import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:ar_society_app/features/maintenance_billing/presentation/screens/flat_charges_tab.dart';
import 'package:ar_society_app/features/society_structure/data/models/structure_models.dart';
import 'package:ar_society_app/features/society_structure/presentation/providers/structure_providers.dart';

FlatModel _flat(String id, String number, String occupancy, {bool active = true}) => FlatModel(
    id: id, flatNumber: number, wingId: 'w', wingName: 'A', occupancyStatus: occupancy, isActive: active);

class _Flats extends FlatsBySocietyNotifier {
  @override
  Future<List<FlatModel>> build() async => [
        _flat('1', '101', 'owner_occupied'),
        _flat('2', '102', 'tenant_occupied'),
        _flat('3', '201', 'vacant'),
        _flat('4', '999', 'vacant', active: false),
      ];
}

void main() {
  testWidgets('choosing flats offers every active flat, rented or not, with select all', (tester) async {
    tester.view.physicalSize = const Size(800, 2400);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    await tester.pumpWidget(ProviderScope(
      overrides: [flatsBySocietyProvider.overrideWith(_Flats.new)],
      child: MaterialApp(
        home: Scaffold(
          body: Builder(
              builder: (context) =>
                  TextButton(onPressed: () => showBulkFlatChargeSheet(context, 's1'), child: const Text('open'))),
        ),
      ),
    ));
    await tester.tap(find.text('open'));
    await tester.pumpAndSettle();
    expect(find.text('Non-occupancy charges'), findsOneWidget);

    await tester.tap(find.text('Choose flats'));
    await tester.pumpAndSettle();
    expect(find.text('Non-occupancy charges'), findsNothing);       // not the title for an owner's flat

    await tester.tap(find.byKey(const ValueKey('bulk-choose-flats')));
    await tester.pumpAndSettle();
    expect(find.text('A / 101'), findsOneWidget);
    expect(find.text('A / 102'), findsOneWidget);
    expect(find.text('A / 201'), findsOneWidget);
    expect(find.text('A / 999'), findsNothing);
    expect(find.text('Rented'), findsOneWidget);

    await tester.tap(find.byKey(const ValueKey('bulk-select-all')));
    await tester.pumpAndSettle();
    await tester.tap(find.text('A / 201'));                          // and untick one
    await tester.pumpAndSettle();
    await tester.tap(find.text('Done'));
    await tester.pumpAndSettle();
    expect(find.text('2 flats chosen'), findsOneWidget);
  });
}
