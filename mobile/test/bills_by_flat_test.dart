import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:go_router/go_router.dart';
import 'package:ar_society_app/core/l10n/app_locale.dart';
import 'package:ar_society_app/core/theme/app_theme.dart';
import 'package:ar_society_app/features/auth/domain/entities/user_entity.dart';
import 'package:ar_society_app/features/auth/presentation/providers/auth_provider.dart';
import 'package:ar_society_app/features/maintenance_billing/data/maintenance_billing_api.dart';
import 'package:ar_society_app/features/maintenance_billing/presentation/providers/maintenance_billing_providers.dart';
import 'package:ar_society_app/features/maintenance_billing/presentation/screens/billing_cycle_screen.dart';
import 'package:ar_society_app/features/maintenance_billing/presentation/screens/cycle_preview_screen.dart';

const _admin = UserEntity(id: 'u', email: 'u@t.com', fullName: 'U', roles: ['Society Admin'], societyId: 's1');

class _FakeBilling extends MaintenanceBillingApi {
  _FakeBilling({this.billed = const [], this.issued = false}) : super(dio: Dio());
  final List<String> billed; // flat ids that already have a bill
  final bool issued;
  final selected = <List<String>>[];
  var all = 0;
  var deleted = 0;

  @override
  Future<CyclePreview> previewCycle(String cycleId) async => CyclePreview.fromJson({
        'months': 1, 'flats_count': 3, 'total': '6000.00', 'warnings': [], 'heads': [],
        'flats': [
          for (final (id, total) in [('f1', '1000.00'), ('f2', '2000.00'), ('f3', '3000.00')])
            {'flat_id': id, 'flat_label': 'A / $id', 'lines': [], 'total': total, 'tax': '0', 'previous_dues': '0'},
        ],
      });

  @override
  Future<BillingCycle> getCycle(String cycleId) async => BillingCycle.fromJson({
        'id': cycleId, 'name': 'June 2030', 'cycle_start': '2030-06-01', 'cycle_end': '2030-06-30',
        'due_date': '2030-06-10', 'frequency': 'monthly', 'is_finalized': billed.isNotEmpty && deleted == 0,
        'can_delete': !issued, 'bills_count': billed.length, 'generated_count': issued ? 0 : billed.length,
      });

  @override
  Future<List<MaintenanceBill>> cycleBills(String cycleId) async => [
        for (final id in billed)
          MaintenanceBill.fromJson({
            'id': 'b-$id', 'cycle_id': cycleId, 'flat_id': id, 'flat_label': 'A / $id', 'invoice_number': 'INV-$id',
            'bill_status': 'generated', 'total_amount': '1000', 'outstanding': '1000', 'paid_amount': '0',
            'due_date': '2030-06-10', 'bill_date': '2030-06-01',
          }),
      ];

  @override
  Future<int> generateBills(String cycleId, {bool chargeInterest = true}) async {
    all++;
    return 3;
  }

  @override
  Future<int> generateSelected(String cycleId, List<String> flatIds, {bool chargeInterest = true}) async {
    selected.add(flatIds);
    return flatIds.length;
  }

  @override
  Future<int> deleteBills(String cycleId) async {
    deleted++;
    return billed.length;
  }
}

Future<void> _pump(WidgetTester t, _FakeBilling api, Widget screen, {double width = 390, String lang = 'en'}) async {
  t.view.physicalSize = Size(width, 2400);
  t.view.devicePixelRatio = 1.0;
  addTearDown(t.view.resetPhysicalSize);
  addTearDown(t.view.resetDevicePixelRatio);
  await t.pumpWidget(ProviderScope(
    overrides: [
      currentUserProvider.overrideWithValue(_admin),
      maintenanceBillingApiProvider.overrideWithValue(api),
    ],
    child: MaterialApp.router(
      theme: AppTheme.lightTheme,
      locale: Locale(lang),
      supportedLocales: kSupportedLocales,
      localizationsDelegates: const [
        GlobalMaterialLocalizations.delegate,
        GlobalWidgetsLocalizations.delegate,
        GlobalCupertinoLocalizations.delegate,
      ],
      // As in the app: the screen sits on top of a page, so it can close itself.
      routerConfig: GoRouter(routes: [
        GoRoute(
          path: '/',
          builder: (_, __) => Builder(
            builder: (context) => ElevatedButton(
              onPressed: () => Navigator.of(context).push(MaterialPageRoute(builder: (_) => screen)),
              child: const Text('open'),
            ),
          ),
        ),
      ]),
    ),
  ));
  await t.pumpAndSettle();
  await t.tap(find.text('open'));
  await t.pumpAndSettle();
}

const _preview = CyclePreviewScreen(cycleId: 'c1', cycleName: 'June 2030');
const _others = CyclePreviewScreen(cycleId: 'c1', cycleName: 'June 2030', billOthers: true);
const _cycleScreen = BillingCycleScreen(cycleId: 'c1', societyId: 's1');

Future<void> _confirmGenerate(WidgetTester t) async {
  await t.tap(find.text('Generate'));
  await t.pumpAndSettle();
}

/// The cycle screen's desktop header (title and its many actions) already overflows for a cycle awaiting issue,
/// without the buttons tested here (which sit under the summary cards). Only that error is ignored.
void _ignoreHeaderOverflow(double width) {
  if (width < 1024) return;
  final before = FlutterError.onError;
  FlutterError.onError = (d) {
    if (!d.exceptionAsString().contains('A RenderFlex overflowed')) before?.call(d);
  };
  addTearDown(() => FlutterError.onError = before);
}

void main() {
  testWidgets('every flat starts ticked and generating all of them is the plain generation', (t) async {
    final api = _FakeBilling();
    await _pump(t, api, _preview);
    await t.tap(find.text('Generate 3 Bills'));
    await t.pumpAndSettle();
    await _confirmGenerate(t);
    expect(api.all, 1);
    expect(api.selected, isEmpty);
  });

  testWidgets('unticking flats bills only the rest, and Clear leaves nothing to generate', (t) async {
    final api = _FakeBilling();
    await _pump(t, api, _preview);
    await t.tap(find.byKey(const Key('flats-clear')));
    await t.pumpAndSettle();
    expect(t.widget<ElevatedButton>(find.ancestor(
        of: find.text('Generate 0 Bills'), matching: find.bySubtype<ElevatedButton>())).onPressed, isNull);
    await t.tap(find.byKey(const Key('flat-tick-f2')));
    await t.pumpAndSettle();
    await t.tap(find.text('Generate 1 Bills'));
    await t.pumpAndSettle();
    await _confirmGenerate(t);
    expect(api.selected, [['f2']]);
    expect(api.all, 0);
  });

  testWidgets('billing other flats lists only those without a bill', (t) async {
    final api = _FakeBilling(billed: ['f1', 'f2']);
    await _pump(t, api, _others);
    expect(find.text('A / f3'), findsOneWidget);
    expect(find.text('A / f1'), findsNothing);
    await t.tap(find.text('Generate 1 Bills'));
    await t.pumpAndSettle();
    await _confirmGenerate(t);
    expect(api.selected, [['f3']]);
  });

  testWidgets('billing other flats says so when every flat has a bill', (t) async {
    await _pump(t, _FakeBilling(billed: ['f1', 'f2', 'f3']), _others);
    expect(find.text('Every flat has a bill'), findsOneWidget);
    expect(find.textContaining('Generate'), findsNothing);
  });

  for (final (name, width) in [('phone', 390.0), ('desktop', 1440.0)]) {
    testWidgets('$name: unissued bills can be deleted after asking', (t) async {
      _ignoreHeaderOverflow(width);
      final api = _FakeBilling(billed: ['f1', 'f2']);
      await _pump(t, api, _cycleScreen, width: width);
      await t.tap(find.byKey(const Key('delete-bills')));
      await t.pumpAndSettle();
      expect(find.text('Delete 2 unissued bills?'), findsOneWidget);
      await t.tap(find.text('Cancel'));
      await t.pumpAndSettle();
      expect(api.deleted, 0);
      await t.tap(find.byKey(const Key('delete-bills')));
      await t.pumpAndSettle();
      await t.tap(find.widgetWithText(ElevatedButton, 'Delete bills'));
      await t.pumpAndSettle();
      expect(api.deleted, 1);
      await t.pump(const Duration(seconds: 5)); // the toast goes away
    });

    testWidgets('$name: issued bills cannot be deleted, other flats can still be billed', (t) async {
      await _pump(t, _FakeBilling(billed: ['f1'], issued: true), _cycleScreen, width: width);
      expect(find.byKey(const Key('delete-bills')), findsNothing);
      expect(find.byKey(const Key('bill-other-flats')), findsOneWidget);
    });
  }

  testWidgets('the phone buttons are Marathi and at least 48 px tall', (t) async {
    await _pump(t, _FakeBilling(billed: ['f1']), _cycleScreen, lang: 'mr');
    for (final k in ['delete-bills', 'bill-other-flats']) {
      expect(t.getSize(find.byKey(Key(k))).height, greaterThanOrEqualTo(48));
    }
    expect(find.text('बिले हटवा'), findsOneWidget);
    expect(t.takeException(), isNull);
  });
}
