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
import 'package:ar_society_app/features/levy/data/levy_api.dart';
import 'package:ar_society_app/features/maintenance_billing/data/maintenance_billing_api.dart';
import 'package:ar_society_app/features/maintenance_billing/presentation/providers/maintenance_billing_providers.dart';
import 'package:ar_society_app/features/maintenance_billing/presentation/screens/cycle_preview_screen.dart';
import 'package:ar_society_app/features/maintenance_billing/presentation/screens/maintenance_billing_screen.dart';
import 'package:ar_society_app/features/maintenance_billing/presentation/widgets/credit_ledger_field.dart';
import 'package:ar_society_app/features/parking/presentation/providers/parking_providers.dart';
import 'package:ar_society_app/shared/widgets/app_form.dart';

const _admin = UserEntity(id: 'u', email: 'u@t.com', fullName: 'U', roles: ['Society Admin'], societyId: 's1');

class _FakeBilling extends MaintenanceBillingApi {
  _FakeBilling({this.blockers = const []}) : super(dio: Dio());
  final List<String> blockers;
  List<ChargeHead> heads = [];
  List<FlatCharge> charges = [];
  Map<String, dynamic>? updated;
  Map<String, Object?>? created;
  (String, String)? chosen;

  @override
  Future<List<BillingCycle>> listCycles(String societyId) async => [];
  @override
  Future<List<ChargeHead>> listChargeHeads(String societyId) async => heads;
  @override
  Future<List<MaintenanceElement>> listElements(String societyId, {bool includeInactive = false}) async => [];
  @override
  Future<MaintenanceRules> getRules(String societyId) async => throw DioException(requestOptions: RequestOptions());
  @override
  Future<List<FlatCharge>> listFlatCharges(String societyId, {String? status}) async => charges;
  @override
  Future<List<InterestWaiver>> listInterestWaivers(String societyId, {String status = 'active'}) async => [];

  @override
  Future<ChargeHead> updateChargeHead(String id, Map<String, dynamic> changes) async {
    updated = changes;
    return heads.first;
  }

  @override
  Future<ChargeHead> createChargeHead({
      String? categoryId,
    required String societyId,
    String? elementId,
    required String chargeType,
    required String name,
    required String amount,
    required String basis,
    required bool isServiceCharge,
    required bool gstApplicable,
    String taxPercent = '0',
    bool autoFromExpenses = false,
    int expenseMonths = 12,
    String expenseMode = 'trailing',
    String? twoWheelerRate,
    String? parkingZoneId,
    DateTime? effectiveFrom,
    DateTime? effectiveTo,
    String? creditLedgerId,
  }) async {
    created = {'from': effectiveFrom, 'to': effectiveTo, 'ledger': creditLedgerId};
    return ChargeHead(id: 'n', chargeType: chargeType, name: name);
  }

  @override
  Future<FlatCharge> setFlatChargeLedger(String id, String ledgerId) async {
    chosen = (id, ledgerId);
    return charges.first;
  }

  @override
  Future<CyclePreview> previewCycle(String cycleId) async => CyclePreview.fromJson({
        'months': 1, 'flats_count': 2, 'total': '2000.00', 'warnings': [], 'flats': [], 'heads': [], 'blockers': blockers,
      });

  @override
  Future<List<CreditLedger>> creditLedgers(String societyId) async => const [
        CreditLedger(id: 'f', name: 'Sinking Fund', kind: 'fund'),
        CreditLedger(id: 'i', name: 'Service Charges', kind: 'income'),
      ];
}

Future<void> _show(WidgetTester t, Widget home, _FakeBilling api) async {
  t.view.physicalSize = const Size(390, 1600);
  t.view.devicePixelRatio = 1.0;
  addTearDown(t.view.resetPhysicalSize);
  addTearDown(t.view.resetDevicePixelRatio);
  await t.pumpWidget(ProviderScope(
    overrides: [currentUserProvider.overrideWithValue(_admin), maintenanceBillingApiProvider.overrideWithValue(api)],
    child: MaterialApp(theme: AppTheme.lightTheme, home: home),
  ));
  await t.pumpAndSettle();
}

Future<void> _screen(WidgetTester t, _FakeBilling api,
    {Locale locale = const Locale('en'), Size size = const Size(390, 2600), UserEntity user = _admin}) async {
  t.view.physicalSize = size;
  t.view.devicePixelRatio = 1.0;
  addTearDown(t.view.resetPhysicalSize);
  addTearDown(t.view.resetDevicePixelRatio);
  await t.pumpWidget(ProviderScope(
    overrides: [
      currentUserProvider.overrideWithValue(user),
      maintenanceBillingApiProvider.overrideWithValue(api),
      parkingZonesProvider.overrideWith((ref, id) async => const []),
    ],
    child: MaterialApp.router(
      theme: AppTheme.lightTheme,
      locale: locale,
      supportedLocales: kSupportedLocales,
      localizationsDelegates: const [
        GlobalMaterialLocalizations.delegate,
        GlobalWidgetsLocalizations.delegate,
        GlobalCupertinoLocalizations.delegate,
      ],
      routerConfig: GoRouter(routes: [GoRoute(path: '/', builder: (_, __) => const MaintenanceBillingScreen())]),
    ),
  ));
  await t.pumpAndSettle();
}

ElevatedButton _generate(WidgetTester t) =>
    t.widget<ElevatedButton>(find.ancestor(of: find.text('Generate 2 Bills'), matching: find.bySubtype<ElevatedButton>()));

void main() {
  ChargeHead head({String? from, String? to, String? elementId}) => ChargeHead.fromJson({
        'id': 'h1', 'charge_type': 'other', 'name': 'Terrace', 'default_amount': '100', 'element_id': elementId,
        'effective_from': from, 'effective_to': to,
      });

  Future<void> openHead(WidgetTester t, _FakeBilling api, {Locale locale = const Locale('en'), Size size = const Size(390, 2600)}) async {
    await _screen(t, api, locale: locale, size: size);
    await t.ensureVisible(find.byType(Tab).at(1));
    await t.pumpAndSettle();
    await t.tap(find.byType(Tab).at(1));
    await t.pumpAndSettle();
    await t.tap(find.text('Terrace').first);
    await t.pumpAndSettle();
  }

  Future<void> save(WidgetTester t, String label) async {
    final button = find.widgetWithText(ElevatedButton, label);
    await t.ensureVisible(button);
    await t.pumpAndSettle();
    await t.tap(button);
    await t.pumpAndSettle();
  }

  testWidgets('a charge head shows its dates and saves only what changed', (t) async {
    final api = _FakeBilling()..heads = [head(from: '2026-04-01', to: '2027-03-31')];
    await openHead(t, api);
    expect(find.byType(FormDateField), findsNWidgets(2));
    expect(find.text('Credit to'), findsOneWidget);                  // typed by hand, so it has its own ledger
    final clearEnd = find.descendant(of: find.byKey(const ValueKey('head-ends')), matching: find.byType(IconButton));
    await t.ensureVisible(clearEnd);
    await t.tap(clearEnd);
    await t.pumpAndSettle();
    await save(t, 'Save Changes');
    expect(api.updated!.containsKey('effective_to'), isTrue);
    expect(api.updated!['effective_to'], isNull);
    expect(api.updated!.containsKey('effective_from'), isFalse);
    expect(api.updated!.containsKey('credit_ledger_id'), isFalse);
  });

  testWidgets('a date picked on the form is sent as the day itself', (t) async {
    final api = _FakeBilling()..heads = [head()];
    await openHead(t, api);
    await t.ensureVisible(find.byKey(const ValueKey('head-starts')));
    await t.tap(find.byKey(const ValueKey('head-starts')));
    await t.pumpAndSettle();
    await t.tap(find.text('OK'));                                    // today
    await t.pumpAndSettle();
    await save(t, 'Save Changes');
    final now = DateTime.now();
    expect(api.updated!['effective_from'],
        '${now.year}-${now.month.toString().padLeft(2, '0')}-${now.day.toString().padLeft(2, '0')}');
  });

  testWidgets('an end date before the start date is not saved', (t) async {
    final api = _FakeBilling()..heads = [head(from: '2026-05-01', to: '2026-04-30')];
    await openHead(t, api);
    await save(t, 'Save Changes');
    expect(find.text('The end date is before the start date'), findsOneWidget);
    expect(api.updated, isNull);
  });

  testWidgets('a head made from an element has dates but no ledger of its own', (t) async {
    final api = _FakeBilling()..heads = [head(elementId: 'e1')];
    await openHead(t, api);
    expect(find.byType(FormDateField), findsNWidgets(2));
    expect(find.byType(CreditLedgerField), findsNothing);
  });

  testWidgets('the charge head form fits a phone and a computer in Marathi', (t) async {
    for (final size in const [Size(390, 2600), Size(1440, 1800)]) {
      await openHead(t, _FakeBilling()..heads = [head(from: '2026-04-01')], locale: const Locale('mr'), size: size);
      expect(find.text('सुरू होण्याची तारीख'), findsOneWidget);
      expect(find.text('समाप्तीची तारीख'), findsOneWidget);
      expect(t.takeException(), isNull);
      await t.pumpWidget(const SizedBox());
    }
  });

  testWidgets('an additional charge that nothing classifies is given a ledger from the list', (t) async {
    FlatCharge charge(bool needs) => FlatCharge.fromJson({
          'id': needs ? 'fc1' : 'fc2', 'flat_id': 'f1', 'flat_number': '101', 'kind': 'extra', 'title': 'Terrace',
          'amount': '500', 'effective_date': '2026-12-01', 'status': 'active', 'needs_ledger': needs,
        });
    final api = _FakeBilling()..charges = [charge(true), charge(false)];
    // A manager: for an admin the older "Waive interest" button further down does not lay out on a phone
    await _screen(t, api,
        user: const UserEntity(id: 'm', email: 'm@t.com', fullName: 'M', roles: ['Manager'], societyId: 's1'));
    await t.ensureVisible(find.byType(Tab).at(3));
    await t.pumpAndSettle();
    await t.tap(find.byType(Tab).at(3));
    await t.pumpAndSettle();
    expect(find.byKey(const ValueKey('choose-ledger-fc2')), findsNothing);
    await t.tap(find.byKey(const ValueKey('choose-ledger-fc1')));
    await t.pumpAndSettle();
    await t.tap(find.text('Save'));                                  // nothing chosen yet
    await t.pumpAndSettle();
    expect(api.chosen, isNull);
    await t.tap(find.byType(DropdownButtonFormField<String>));
    await t.pumpAndSettle();
    await t.tap(find.text('Fund · Sinking Fund').last);
    await t.pumpAndSettle();
    await t.tap(find.text('Save'));
    await t.pumpAndSettle();
    expect(api.chosen, ('fc1', 'f'));
    await t.pump(const Duration(seconds: 5));                        // let the toast go
  });

  const screen = CyclePreviewScreen(cycleId: 'c1', cycleName: 'May');

  testWidgets('a blocked preview says why and cannot generate', (t) async {
    await _show(t, screen, _FakeBilling(blockers: ['Lift Replacement: no fund ledger is chosen']));
    expect(find.text('Bills can\'t be generated yet'), findsOneWidget);
    expect(find.text('Lift Replacement: no fund ledger is chosen'), findsOneWidget);
    expect(_generate(t).onPressed, isNull);
  });

  testWidgets('a preview with nothing wrong can generate', (t) async {
    await _show(t, screen, _FakeBilling());
    expect(find.byKey(const ValueKey('preview-blockers')), findsNothing);
    expect(_generate(t).onPressed, isNotNull);
  });

  testWidgets('each ledger is named as a fund or income, and a required choice is asked for', (t) async {
    final form = GlobalKey<FormState>();
    String? chosen;
    await _show(
        t,
        Scaffold(
          body: Form(
            key: form,
            child: CreditLedgerField(societyId: 's1', value: null, required: true, onChanged: (v) => chosen = v),
          ),
        ),
        _FakeBilling());
    expect(form.currentState!.validate(), isFalse);
    await t.pumpAndSettle();
    expect(find.text('Choose what this is for'), findsOneWidget);
    await t.tap(find.byType(DropdownButtonFormField<String>));
    await t.pumpAndSettle();
    expect(find.text('Income · Service Charges'), findsWidgets);
    await t.tap(find.text('Fund · Sinking Fund').last);
    await t.pumpAndSettle();
    expect(chosen, 'f');
    expect(form.currentState!.validate(), isTrue);
  });

  testWidgets('only the asked kind of ledger is offered', (t) async {
    await _show(t, Scaffold(body: CreditLedgerField(societyId: 's1', value: null, kind: 'fund', onChanged: (_) {})), _FakeBilling());
    await t.tap(find.byType(DropdownButtonFormField<String>));
    await t.pumpAndSettle();
    expect(find.text('Fund · Sinking Fund'), findsWidgets);
    expect(find.text('Income · Service Charges'), findsNothing);
  });

  test('a levy sends its ledger only when one is chosen', () {
    Map<String, dynamic> body(String? ledger) => planBody(
        title: 'T', worksCost: '1', basis: 'equal', instalmentCount: 1, firstDueOn: DateTime(2026, 12, 1), creditLedgerId: ledger);
    expect(body('f')['credit_ledger_id'], 'f');
    expect(body(null).containsKey('credit_ledger_id'), isFalse);
  });
}
