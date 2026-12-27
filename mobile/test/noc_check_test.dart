import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:ar_society_app/features/maintenance_billing/presentation/screens/noc_check_sheet.dart';

Map<String, dynamic> _row(String flat, bool ok, String reason) =>
    {'flat': flat, 'tenant': 'T $flat', 'ok': ok, 'reason': reason, 'invoice_number': null, 'tenant_added': null};

void main() {
  testWidgets('lists each rented flat with its reason and searches by flat number', (tester) async {
    tester.view.physicalSize = const Size(800, 2400);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    await tester.pumpWidget(ProviderScope(
      overrides: [
        nocCheckProvider.overrideWith((ref, id) async => {
              'percentage': '10.00',
              'rows': [
                _row('A Wing 2305', false, 'No bill yet: it will be added when the bill is generated'),
                _row('B Wing 1005', true, 'Non-occupancy charge is on the bill'),
              ],
            }),
      ],
      child: MaterialApp(
        home: Scaffold(
          body: Builder(
              builder: (context) =>
                  TextButton(onPressed: () => showNocCheckSheet(context, 's1'), child: const Text('open'))),
        ),
      ),
    ));
    await tester.tap(find.text('open'));
    await tester.pumpAndSettle();
    expect(find.text('Rate in Rules: 10.00% · Rented flats: 2 · Without the charge: 1'), findsOneWidget);
    expect(find.text('No bill yet: it will be added when the bill is generated'), findsOneWidget);

    await tester.enterText(find.byKey(const ValueKey('noc-search')), '1005');
    await tester.pumpAndSettle();
    expect(find.text('B Wing 1005 · T B Wing 1005'), findsOneWidget);
    expect(find.text('A Wing 2305 · T A Wing 2305'), findsNothing);
  });
}
