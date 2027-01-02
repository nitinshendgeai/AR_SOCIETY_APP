// Credit notes: what is waiting is listed first with Approve and Reject; only the computer gets "New credit note".
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:go_router/go_router.dart';

import 'package:ar_society_app/features/auth/domain/entities/user_entity.dart';
import 'package:ar_society_app/features/auth/presentation/providers/auth_provider.dart';
import 'package:ar_society_app/features/maintenance_billing/data/maintenance_billing_api.dart';
import 'package:ar_society_app/features/maintenance_billing/presentation/providers/maintenance_billing_providers.dart';
import 'package:ar_society_app/features/maintenance_billing/presentation/screens/credit_notes_screen.dart';

CreditNote _note(String id, String status, {bool canApprove = false, String? blocked}) => CreditNote.fromJson({
      'id': id,
      'number': 'CN-000$id',
      'wing_name': 'B Wing',
      'flat_number': '1204',
      'head': 'Parking Charges',
      'amount': '500.00',
      'remaining': status == 'approved' ? '300.00' : '0.00',
      'reason': 'Charged by mistake',
      'status': status,
      'can_approve': canApprove,
      'approve_blocked': blocked,
      'created_by_name': 'Office',
      'adjustments': status == 'approved'
          ? [
              {'invoice_number': 'INV-1', 'amount': '200.00'}
            ]
          : [],
    });

class _Api implements MaintenanceBillingApi {
  final approved = <String>[];

  @override
  Future<List<CreditNote>> listCreditNotes(String societyId) async =>
      [_note('1', 'approved'), _note('2', 'pending', canApprove: true)];

  @override
  Future<void> approveCreditNote(String id) async => approved.add(id);

  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}

Future<_Api> _open(WidgetTester tester, Size size) async {
  tester.view.physicalSize = size;
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.reset);
  final api = _Api();
  await tester.pumpWidget(ProviderScope(
    overrides: [
      maintenanceBillingApiProvider.overrideWithValue(api),
      currentUserProvider.overrideWithValue(const UserEntity(
          id: 'u', email: 'a@b.c', fullName: 'Admin', roles: ['Society Admin'], societyId: 's')),
    ],
    child: MaterialApp.router(
        routerConfig: GoRouter(routes: [GoRoute(path: '/', builder: (_, __) => const CreditNotesScreen())])),
  ));
  await tester.pumpAndSettle();
  return api;
}

void main() {
  testWidgets('phone: approve the waiting one; no create button', (tester) async {
    final api = await _open(tester, const Size(390, 844));
    expect(find.byKey(const Key('new-credit-note')), findsNothing);
    expect(tester.getTopLeft(find.text('CN-0002 · B Wing / 1204')).dy,
        lessThan(tester.getTopLeft(find.text('CN-0001 · B Wing / 1204')).dy));
    await tester.tap(find.widgetWithText(FilledButton, 'Approve'));
    await tester.pumpAndSettle(const Duration(seconds: 5));
    expect(api.approved, ['2']);
  });

  testWidgets('computer: can raise one, and sees what came off which bill', (tester) async {
    await _open(tester, const Size(1440, 900));
    expect(find.byKey(const Key('new-credit-note')), findsOneWidget);
    expect(find.text('₹200.00 off bill INV-1'), findsOneWidget);
  });
}
