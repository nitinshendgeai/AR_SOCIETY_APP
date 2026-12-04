import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:go_router/go_router.dart';
import 'package:ar_society_app/core/theme/app_theme.dart';
import 'package:ar_society_app/features/auth/domain/entities/user_entity.dart';
import 'package:ar_society_app/features/auth/presentation/providers/auth_provider.dart';
import 'package:ar_society_app/features/maintenance_billing/data/maintenance_billing_api.dart';
import 'package:ar_society_app/features/maintenance_billing/presentation/providers/maintenance_billing_providers.dart';
import 'package:ar_society_app/features/maintenance_billing/presentation/screens/payment_check_screen.dart';

const _admin = UserEntity(id: 'u', email: 'u@t.com', fullName: 'U', roles: ['Society Admin'], societyId: 's1');

Map<String, dynamic> _row(String id, String flat, String reason, String text,
        {String paid = '0.00', String received = '0.00', String notSetOff = '0.00', String outstanding = '3400.00'}) =>
    {
      'bill_id': id, 'invoice_number': 'INV-$id', 'flat_id': id, 'flat_label': flat, 'member_name': 'Member $flat',
      'bill_status': 'issued', 'total': '3400.00', 'paid': paid, 'outstanding': outstanding,
      'received_on_flat': received, 'not_set_off': notSetOff, 'reason': reason, 'reason_text': text,
    };

class _FakeBilling extends MaintenanceBillingApi {
  _FakeBilling() : super(dio: Dio());

  @override
  Future<PaymentCheck> paymentCheck(String cycleId) async => PaymentCheck.fromJson({
        'cycle_id': cycleId,
        'summary': {
          'bills': 333, 'paid': 305, 'owing': 3, 'not_set_off_amount': '6000.00',
          'by_reason': [
            {'reason': 'not_set_off', 'text': 'Money recorded, not set off', 'count': 1, 'outstanding': '3400.00'},
            {'reason': 'advance_short', 'text': 'Advance falls short', 'count': 1, 'outstanding': '1500.00'},
            {'reason': 'nothing_received', 'text': 'Nothing recorded', 'count': 1, 'outstanding': '3400.00'},
          ],
        },
        'bills': [
          _row('1', 'A / 101', 'not_set_off', 'Money recorded, not set off', received: '6000.00', notSetOff: '6000.00'),
          _row('2', 'A / 102', 'advance_short', 'Advance falls short', paid: '1900.00', received: '1900.00', outstanding: '1500.00'),
          _row('3', 'A / 103', 'nothing_received', 'Nothing recorded'),
        ],
      });
}

void main() {
  testWidgets('every bill that owes something is listed under its reason, and money not set off can be applied', (t) async {
    t.view.physicalSize = const Size(900, 3000);
    t.view.devicePixelRatio = 1.0;
    addTearDown(t.view.resetPhysicalSize);
    addTearDown(t.view.resetDevicePixelRatio);
    await t.pumpWidget(ProviderScope(
      overrides: [
        currentUserProvider.overrideWithValue(_admin),
        maintenanceBillingApiProvider.overrideWithValue(_FakeBilling()),
      ],
      child: MaterialApp.router(
        theme: AppTheme.lightTheme,
        routerConfig: GoRouter(routes: [
          GoRoute(
              path: '/',
              builder: (_, __) => const PaymentCheckScreen(cycleId: 'c1', cycleName: 'September 2026', societyId: 's1')),
        ]),
      ),
    ));
    await t.pumpAndSettle();

    expect(find.text('305 of 333 bills are paid · 3 still owe something'), findsOneWidget);
    expect(find.byKey(const Key('check-group-not_set_off')), findsOneWidget);
    expect(find.byKey(const Key('check-group-advance_short')), findsOneWidget);
    expect(find.byKey(const Key('check-group-nothing_received')), findsOneWidget);
    expect(find.text('A / 101'), findsOneWidget);
    expect(find.text('Member A / 102'), findsOneWidget);
    expect(find.textContaining('₹6,000.00 is recorded as paid but not set off'), findsOneWidget);
    expect(find.byKey(const Key('check-apply')), findsOneWidget);                 // the one thing a click can fix
  });
}
