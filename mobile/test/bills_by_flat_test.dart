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
  final dates = <DateTime?>[];
  bool regenerable = false;

  @override
  Future<int> regenerateBills(String cycleId, {bool chargeInterest = true, DateTime? billDate}) async {
    dates.add(billDate);
    return billed.length;
  }

  @override
  Future<CyclePreview> previewCycle(String cycleId) async => CyclePreview.fromJson({
        'cycle_start': '2025-06-01', 'due_date': '2099-01-01', 'months': 1, 'flats_count': 3, 'total': '6000.00', 'warnings': [], 'heads': [],
        'flats': [
          for (final (id, total) in [('f1', '1000.00'), ('f2', '2000.00'), ('f3', '3000.00')])
            {'flat_id': id, 'flat_label': 'A / $id', 'lines': [], 'total': total, 'tax': '0', 'previous_dues': '0'},
        ],
      });

  @override
  Future<BillingCycle> getCycle(String cycleId) async => BillingCycle.fromJson({
        'id': cycleId, 'name': 'June 2030', 'cycle_start': '2030-06-01', 'cycle_end': '2030-06-30',
        'due_date': '2030-06-10', 'frequency': 'monthly', 'is_finalized': billed.isNotEmpty && deleted == 0,
        'can_delete': !issued, 'can_regenerate': regenerable, 'bills_count': billed.length, 'generated_count': issued ? 0 : billed.length,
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
  Future<int> generateBills(String cycleId, {bool chargeInterest = true, DateTime? billDate}) async {
    dates.add(billDate);
    all++;
    return 3;
  }

  @override
  Future<int> generateSelected(String cycleId, List<String> flatIds,
      {bool chargeInterest = true, DateTime? billDate}) async {
    dates.add(billDate);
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

void main() {
  _wingTests();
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

  testWidgets('a chosen bill date is sent; without one the server decides', (t) async {
    final api = _FakeBilling();
    await _pump(t, api, _preview);
    expect(find.text(formatBillDate(DateTime(2025, 6, 1))), findsOneWidget);                 // the default: the cycle's start
    await t.tap(find.byKey(const Key('bill-date')));
    await t.pumpAndSettle();
    await t.tap(find.text('10').last);
    await t.tap(find.text('OK'));
    await t.pumpAndSettle();
    await t.tap(find.text('Generate 3 Bills'));
    await t.pumpAndSettle();
    await _confirmGenerate(t);
    expect(api.dates, [DateTime(2025, 6, 10)]);
  });

  testWidgets('regenerating keeps the date the unissued bills carry', (t) async {
    final api = _FakeBilling(billed: ['f1'])..regenerable = true;
    await _pump(t, api, _cycleScreen, width: 1440);
    await t.tap(find.byKey(const Key('cycle-more')));
    await t.pumpAndSettle();
    await t.tap(find.byKey(const Key('regenerate-bills')));
    await t.pumpAndSettle();
    expect(find.byKey(const Key('bill-date')), findsOneWidget);
    await t.tap(find.widgetWithText(ElevatedButton, 'Regenerate'));
    await t.pumpAndSettle();
    expect(api.dates, [DateTime(2030, 6, 1).isAfter(DateTime.now()) ? DateUtils.dateOnly(DateTime.now()) : DateTime(2030, 6, 1)]);
    await t.pump(const Duration(seconds: 5));
  });

  for (final width in [1280.0, 1440.0]) {
    testWidgets('desktop $width: the header fits and the other actions are under More', (t) async {
      await _pump(t, _FakeBilling(billed: ['f1', 'f2']), _cycleScreen, width: width);
      expect(t.takeException(), isNull);
      await t.tap(find.byKey(const Key('cycle-more')));
      await t.pumpAndSettle();
      for (final k in ['bills-zip', 'bills-excel', 'bill-receipts-toggle', 'cycle-due-date', 'cycle-edit', 'cycle-delete']) {
        expect(find.byKey(Key(k)), findsOneWidget, reason: k);
      }
    });
  }

  testWidgets('phone: the Excel button is under the summary and at least 48 px tall', (t) async {
    await _pump(t, _FakeBilling(billed: ['f1', 'f2']), _cycleScreen, width: 390);
    expect(find.text('Download Excel'), findsOneWidget);
    expect(t.getSize(find.byKey(const Key('bills-excel'))).height, greaterThanOrEqualTo(48));
    expect(t.takeException(), isNull);
  });

  testWidgets('a cycle with no bills offers no Excel download', (t) async {
    await _pump(t, _FakeBilling(), _cycleScreen, width: 390);
    expect(find.byKey(const Key('bills-excel')), findsNothing);
  });

  testWidgets('the phone buttons are Marathi and at least 48 px tall', (t) async {
    await _pump(t, _FakeBilling(billed: ['f1']), _cycleScreen, lang: 'mr');
    for (final k in ['delete-bills', 'bill-other-flats']) {
      expect(t.getSize(find.byKey(Key(k))).height, greaterThanOrEqualTo(48));
    }
    expect(find.text('बिले हटवा'), findsOneWidget);
    expect(t.takeException(), isNull);
  });
}

/// Flats f1 and f2 are in A Wing, f3 in B Wing.
class _TwoWings extends _FakeBilling {
  _TwoWings({super.billed});
  final issuedWings = <String?>[];
  static const _wing = {'f1': 'A Wing', 'f2': 'A Wing', 'f3': 'B Wing'};

  @override
  Future<CyclePreview> previewCycle(String cycleId) async => CyclePreview.fromJson({
        'cycle_start': '2025-06-01', 'due_date': '2099-01-01', 'months': 1, 'flats_count': 3, 'total': '6000.00',
        'warnings': [], 'heads': [],
        'flats': [
          for (final e in _wing.entries)
            {'flat_id': e.key, 'flat_label': '${e.value} / ${e.key}', 'lines': [], 'total': '2000.00', 'tax': '0',
             'previous_dues': '0'},
        ],
      });

  @override
  Future<List<MaintenanceBill>> cycleBills(String cycleId) async => [
        for (final id in billed)
          MaintenanceBill.fromJson({
            'id': 'b-$id', 'cycle_id': cycleId, 'flat_id': id, 'wing_id': 'w-${_wing[id]}', 'wing_name': _wing[id],
            'flat_number': id, 'invoice_number': 'INV-$id', 'bill_status': 'generated', 'total_amount': '1000',
            'outstanding': '1000', 'paid_amount': '0', 'due_date': '2030-06-10', 'bill_date': '2030-06-01',
          }),
      ];

  @override
  Future<int> issueAll(String cycleId, {String? wingId}) async {
    issuedWings.add(wingId);
    return 1;
  }
}

Future<void> _pickWing(WidgetTester t, String wing) async {
  await t.tap(find.byKey(const Key('wing-filter')));
  await t.pumpAndSettle();
  await t.tap(find.text(wing).last);
  await t.pumpAndSettle();
}

void _wingTests() {
  testWidgets('generating for one wing names only that wing\'s flats', (t) async {
    final api = _TwoWings();
    await _pump(t, api, _preview);
    await _pickWing(t, 'B Wing');
    expect(find.text('A Wing / f1'), findsNothing);
    await t.tap(find.text('Generate 1 Bills'));
    await t.pumpAndSettle();
    expect(find.text('Generate 1 bills of B Wing?'), findsOneWidget);
    await _confirmGenerate(t);
    expect(api.selected, [['f3']]);
    expect(api.all, 0);
  });

  for (final (name, width) in [('phone', 390.0), ('desktop', 1440.0)]) {
    testWidgets('$name: the wing filter narrows the bills and issues that wing only', (t) async {
      final api = _TwoWings(billed: ['f1', 'f2', 'f3']);
      await _pump(t, api, _cycleScreen, width: width);
      expect(find.text('Issue 3 Bills to Residents'), findsOneWidget);
      await _pickWing(t, 'A Wing');
      expect(find.textContaining('f3'), findsNothing);
      await t.tap(find.text('Issue 2 bills of A Wing'));
      await t.pumpAndSettle();
      expect(find.text('Issue 2 bills of A Wing?'), findsOneWidget);
      await t.tap(find.text('Issue All'));
      await t.pumpAndSettle();
      expect(api.issuedWings, ['w-A Wing']);
      expect(t.takeException(), isNull);
      await t.pump(const Duration(seconds: 5));
    });
  }

  testWidgets('one wing only: no filter', (t) async {
    await _pump(t, _FakeBilling(billed: ['f1']), _cycleScreen);
    expect(find.byKey(const Key('wing-filter')), findsNothing);
  });
}
