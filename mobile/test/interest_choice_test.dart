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
import 'package:ar_society_app/features/maintenance_billing/presentation/screens/cycle_preview_screen.dart';

const _admin = UserEntity(id: 'u', email: 'u@t.com', fullName: 'U', roles: ['Society Admin'], societyId: 's1');

class _FakeBilling extends MaintenanceBillingApi {
  _FakeBilling(this.interest) : super(dio: Dio());
  final Map<String, dynamic>? interest;
  final generated = <bool>[];

  @override
  Future<CyclePreview> previewCycle(String cycleId) async => CyclePreview.fromJson({
        'months': 1, 'flats_count': 12, 'total': '40000.00', 'warnings': [], 'flats': [], 'heads': [],
        if (interest != null) 'interest': interest,
      });

  @override
  Future<int> generateBills(String cycleId, {bool chargeInterest = true, DateTime? billDate}) async {
    generated.add(chargeInterest);
    return 12;
  }
}

Future<_FakeBilling> _open(WidgetTester t, Map<String, dynamic>? interest) async {
  t.view.physicalSize = const Size(900, 3000);
  t.view.devicePixelRatio = 1.0;
  addTearDown(t.view.resetPhysicalSize);
  addTearDown(t.view.resetDevicePixelRatio);
  final api = _FakeBilling(interest);
  await t.pumpWidget(ProviderScope(
    overrides: [
      currentUserProvider.overrideWithValue(_admin),
      maintenanceBillingApiProvider.overrideWithValue(api),
    ],
    child: MaterialApp.router(
      theme: AppTheme.lightTheme,
      routerConfig: GoRouter(routes: [
        GoRoute(
          path: '/',
          builder: (_, __) => Scaffold(
            body: Builder(
              builder: (context) => ElevatedButton(
                onPressed: () => Navigator.of(context).push(MaterialPageRoute(
                    builder: (_) => const CyclePreviewScreen(cycleId: 'c1', cycleName: 'September 2026'))),
                child: const Text('open preview'),
              ),
            ),
          ),
        ),
      ]),
    ),
  ));
  await t.pumpAndSettle();
  await t.tap(find.text('open preview'));                  // as the cycle screen opens it: the preview sits on a page
  await t.pumpAndSettle();
  return api;
}

Future<void> _generate(WidgetTester t) async {
  await t.tap(find.text('Generate 12 Bills'));
  await t.pumpAndSettle();
  await t.tap(find.text('Generate'));                       // the first confirmation
  await t.pumpAndSettle();
}

void main() {
  final withInterest = {'total': '1660.00', 'flats': 28, 'rate_pct': '21'};

  testWidgets('interest is not charged on its own: the person is asked, with the amount, and can say no', (t) async {
    final api = await _open(t, withInterest);
    await _generate(t);
    expect(find.text('Charge interest on arrears?'), findsOneWidget);
    expect(find.textContaining('₹1,660.00 of interest at 21% a year'), findsOneWidget);
    expect(find.textContaining('28 flats'), findsOneWidget);
    expect(api.generated, isEmpty);                                    // nothing is made until they answer
    await t.tap(find.byKey(const Key('interest-no')));
    await t.pumpAndSettle();
    expect(api.generated, [false]);
  });

  testWidgets('yes charges it, and cancelling makes no bills', (t) async {
    final api = await _open(t, withInterest);
    await _generate(t);
    await t.tap(find.byKey(const Key('interest-yes')));
    await t.pumpAndSettle();
    expect(api.generated, [true]);

    final api2 = await _open(t, withInterest);
    await _generate(t);
    await t.tap(find.byKey(const Key('interest-cancel')));
    await t.pumpAndSettle();
    expect(api2.generated, isEmpty);
  });

  testWidgets('with no interest to charge there is nothing to ask', (t) async {
    final api = await _open(t, {'total': '0.00', 'flats': 0, 'rate_pct': '21'});
    await _generate(t);
    expect(find.text('Charge interest on arrears?'), findsNothing);
    expect(api.generated, [true]);
  });
}
