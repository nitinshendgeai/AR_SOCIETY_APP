import 'package:flutter/material.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:ar_society_app/core/theme/app_theme.dart';
import 'package:ar_society_app/features/maintenance_billing/data/maintenance_billing_api.dart';
import 'package:ar_society_app/features/maintenance_billing/presentation/providers/maintenance_billing_providers.dart';
import 'package:ar_society_app/features/maintenance_billing/presentation/screens/maintenance_bill_detail_screen.dart';

final _bill = MaintenanceBill(
  id: 'b1', cycleId: 'c1', flatId: 'f1', flatNumber: '1003', wingName: 'A', invoiceNumber: 'INV-2026-27-01596',
  status: 'issued', billDate: DateTime(2026, 12, 1), dueDate: DateTime(2026, 12, 15),
  totalAmount: '4440.00', paidAmount: '0.00', outstanding: '4440.00', lineItems: const [], payments: const [],
);

void main() {
  test('the PDF is named Wing_Flat_Cycle, or by invoice number when a part is unknown', () {
    MaintenanceBill bill({String? cycle}) => MaintenanceBill.fromJson({
          'id': 'b1', 'cycle_id': 'c1', 'flat_id': 'f1', 'flat_number': '2305', 'wing_name': 'B Wing',
          'cycle_name': cycle, 'invoice_number': 'INV-2026-27-00139', 'bill_status': 'issued',
          'bill_date': '2026-09-01', 'due_date': '2026-12-31',
        });
    expect(billPdfName(bill(cycle: 'Sept 2026 To Nov 2026')), 'B-Wing_2305_Sept-2026-To-Nov-2026.pdf');
    expect(billPdfName(bill()), 'INV-2026-27-00139.pdf');
  });

  advanceTests();
  testWidgets('a bill offers view/print, download and WhatsApp share, by name, on a phone', (t) async {
    t.view.physicalSize = const Size(390, 1600);
    t.view.devicePixelRatio = 1.0;
    addTearDown(t.view.resetPhysicalSize);
    addTearDown(t.view.resetDevicePixelRatio);
    await t.pumpWidget(ProviderScope(
      overrides: [maintenanceBillProvider('b1').overrideWith((ref) async => _bill)],
      child: MaterialApp(theme: AppTheme.lightTheme, home: const MaintenanceBillDetailScreen(billId: 'b1')),
    ));
    await t.pumpAndSettle();
    for (final label in ['View / Print', 'Download', 'WhatsApp / Share']) {
      expect(find.text(label), findsOneWidget);
    }
    expect(t.takeException(), isNull);
  });
}

// The advance on a bill: which bills each receipt was adjusted in, their total and the balance.
void advanceTests() {
  testWidgets('a bill lists the bills its advance was adjusted in, in Marathi on a phone', (t) async {
    t.view.physicalSize = const Size(360, 2200);
    t.view.devicePixelRatio = 1.0;
    addTearDown(t.view.resetPhysicalSize);
    addTearDown(t.view.resetDevicePixelRatio);
    final advance = BillAdvance.fromJson(const {
      'projected': false,
      'receipts': [
        {
          'reference': 'RCP-00001', 'paid_on': '2026-10-05', 'received': '10000.00', 'adjusted': '2500.00',
          'balance': '5000.00',
          'bills': [
            {'invoice_number': 'INV-2026-27-00012', 'month': 'Oct 2026', 'amount': '2500.00', 'this_bill': false},
            {'invoice_number': 'INV-2026-27-00045', 'month': 'Nov 2026', 'amount': '2500.00', 'this_bill': true},
          ],
        }
      ],
    });
    await t.pumpWidget(MaterialApp(
      theme: AppTheme.lightTheme,
      locale: const Locale('mr'),
      supportedLocales: const [Locale('en'), Locale('mr')],
      localizationsDelegates: GlobalMaterialLocalizations.delegates,
      home: Scaffold(body: SingleChildScrollView(child: BillAdvanceSection(advance: advance))),
    ));
    await t.pumpAndSettle();
    expect(find.text('एकूण बिले: 2'), findsOneWidget);
    expect(find.textContaining('INV-2026-27-00045'), findsOneWidget);
    expect(find.text('आगाऊ शिल्लक'), findsOneWidget);
    expect(t.takeException(), isNull);
  });
}
