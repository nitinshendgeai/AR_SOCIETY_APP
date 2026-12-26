import 'package:flutter/material.dart';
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
