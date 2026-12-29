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
import 'package:ar_society_app/features/maintenance_billing/data/bill_email_api.dart';
import 'package:ar_society_app/features/maintenance_billing/data/maintenance_billing_api.dart';
import 'package:ar_society_app/features/maintenance_billing/presentation/providers/maintenance_billing_providers.dart';
import 'package:ar_society_app/features/maintenance_billing/presentation/screens/billing_cycle_screen.dart';
import 'package:ar_society_app/features/maintenance_billing/presentation/widgets/bill_email_card.dart';
import 'package:ar_society_app/features/resident_master/data/models/resident_master_models.dart';
import 'package:ar_society_app/features/resident_master/presentation/widgets/bill_email_section.dart';
import 'package:ar_society_app/features/society_settings/presentation/bill_email_tab.dart';

class _Api extends BillEmailApi {
  BillEmailSettings account = const BillEmailSettings(
      configured: true, isEnabled: true, gmailAddress: 'office@example.com', senderName: 'Green Park CHS');
  List<BillEmailLog> log = [];
  final calls = <String>[];

  @override
  Future<BillEmailSettings> settings(String societyId) async => account;
  @override
  Future<void> saveSettings(String societyId,
      {required String gmailAddress,
      required String senderName,
      required String replyTo,
      required String appPassword,
      required bool isEnabled}) async {
    calls.add('save $gmailAddress password=$appPassword on=$isEnabled');
  }

  @override
  Future<void> removeSettings(String societyId) async => calls.add('remove');
  @override
  Future<({bool ok, String message})> testSettings(String societyId) async {
    calls.add('test');
    return (ok: true, message: 'Test message sent.');
  }

  @override
  Future<List<BillEmailLog>> cycleLog(String cycleId) async => log;
  @override
  Future<BillEmailLog> send(String billId, {String? resendOf, String? reason}) async {
    calls.add('send $billId $resendOf $reason');
    return const BillEmailLog(id: 'new', status: 'sent', recipientName: 'R. Patil', sendNo: 1);
  }

  @override
  Future<BillEmailLog> retry(String logId) async {
    calls.add('retry $logId');
    return const BillEmailLog(id: 'l', status: 'sent', sendNo: 1);
  }

  @override
  Future<bool> setOptOut(String residentId, bool optOut, {String? reason}) async {
    calls.add('optout $residentId $optOut $reason');
    return false;
  }

  @override
  Future<void> setBillingRecipient(String residentId, bool value) async => calls.add('recipient $residentId $value');

  BulkEmailPreview bulk = const BulkEmailPreview(
      toSend: 2, sent: 1, skipped: [(flatLabel: 'B Wing / 204', reason: 'no_primary_owner')]);
  @override
  Future<BulkEmailPreview> preview(String cycleId, {String? wingId}) async {
    calls.add('preview $wingId');
    return bulk;
  }

  @override
  Future<int> sendCycle(String cycleId, {String? wingId}) async {
    calls.add('bulk $wingId');
    return 2;
  }

  @override
  Future<int> retryFailed(String cycleId, {String? wingId}) async {
    calls.add('retry-failed $wingId');
    return 1;
  }
}

/// A cycle of two wings: A has [aStatuses] bills, B one issued bill.
class _Billing extends MaintenanceBillingApi {
  _Billing([this.aStatuses = const ['issued', 'issued']]) : super(dio: Dio());
  final List<String> aStatuses;

  @override
  Future<BillingCycle> getCycle(String cycleId) async => BillingCycle.fromJson({
        'id': cycleId, 'name': 'June 2030', 'cycle_start': '2030-06-01', 'cycle_end': '2030-06-30',
        'due_date': '2030-06-10', 'frequency': 'monthly', 'is_finalized': true, 'can_delete': false,
        'can_regenerate': false, 'bills_count': aStatuses.length + 1,
        'generated_count': aStatuses.where((s) => s == 'generated').length,
      });

  @override
  Future<List<MaintenanceBill>> cycleBills(String cycleId) async => [
        for (final (i, status) in aStatuses.indexed) _wingBill('b${i + 1}', 'A', status),
        _wingBill('bb', 'B', 'issued'),
      ];

  MaintenanceBill _wingBill(String id, String wing, String status) => MaintenanceBill.fromJson({
        'id': id, 'cycle_id': 'c1', 'flat_id': id, 'wing_id': 'w$wing', 'wing_name': '$wing Wing', 'flat_number': id,
        'flat_label': '$wing Wing / $id', 'invoice_number': 'INV-$id', 'bill_status': status,
        'total_amount': '10', 'outstanding': '10', 'paid_amount': '0', 'due_date': '2030-06-10',
        'bill_date': '2030-06-01',
      });
}

Future<_Api> _pumpCycle(WidgetTester t, {_Api? api, _Billing? billing, double width = 390, String lang = 'en'}) async {
  t.view.physicalSize = Size(width, 2400);
  t.view.devicePixelRatio = 1;
  addTearDown(t.view.reset);
  final fake = api ?? _Api();
  await t.pumpWidget(ProviderScope(
    overrides: [
      currentUserProvider.overrideWithValue(_user('Society Admin')),
      billEmailApiProvider.overrideWithValue(fake),
      maintenanceBillingApiProvider.overrideWithValue(billing ?? _Billing()),
    ],
    child: MaterialApp.router(
      theme: width >= 1024 ? AppTheme.desktopTheme(AppTheme.lightTheme) : AppTheme.lightTheme,
      locale: Locale(lang),
      supportedLocales: kSupportedLocales,
      localizationsDelegates: GlobalMaterialLocalizations.delegates,
      routerConfig: GoRouter(routes: [
        GoRoute(path: '/', builder: (_, __) => const BillingCycleScreen(cycleId: 'c1', societyId: 's1')),
      ]),
    ),
  ));
  await t.pumpAndSettle();
  return fake;
}

Future<void> _chooseWing(WidgetTester t, String wing) async {
  await t.tap(find.byKey(const Key('wing-filter')));
  await t.pumpAndSettle();
  await t.tap(find.text(wing).last);
  await t.pumpAndSettle();
}

UserEntity _user(String role) =>
    UserEntity(id: 'u', email: 'a@b.c', fullName: 'A', roles: [role], societyId: 's1');

Future<_Api> _pump(WidgetTester t, Widget child,
    {String role = 'Society Admin', _Api? api, String lang = 'en', double width = 390}) async {
  t.view.physicalSize = Size(width, 2600);
  t.view.devicePixelRatio = 1;
  addTearDown(t.view.reset);
  final fake = api ?? _Api();
  await t.pumpWidget(ProviderScope(
    overrides: [currentUserProvider.overrideWithValue(_user(role)), billEmailApiProvider.overrideWithValue(fake)],
    child: MaterialApp(
      theme: AppTheme.lightTheme,
      locale: Locale(lang),
      supportedLocales: kSupportedLocales,
      localizationsDelegates: GlobalMaterialLocalizations.delegates,
      home: Scaffold(body: SingleChildScrollView(child: SizedBox(height: 2500, child: child))),
    ),
  ));
  await t.pumpAndSettle();
  return fake;
}

MaintenanceBill _bill([String status = 'issued']) => MaintenanceBill.fromJson({
      'id': 'b1', 'cycle_id': 'c1', 'flat_id': 'f', 'invoice_number': 'INV-1', 'bill_status': status,
      'bill_date': '2030-12-01', 'due_date': '2030-12-10', 'subtotal': '10', 'tax_amount': '0', 'penalty_amount': '0',
      'discount_amount': '0', 'total_amount': '10', 'paid_amount': '0', 'outstanding': '10',
    });

Widget _card() => Column(children: [
      BillEmailButton(bill: _bill(), societyId: 's1'),
      BillEmailCard(bill: _bill(), societyId: 's1'),
    ]);

BillEmailLog _row(String status, {int? sendNo = 1, String? skip, String id = 'l1'}) =>
    BillEmailLog(id: id, billId: 'b1', status: status, sendNo: sendNo, skipReason: skip);

ResidentModel _resident({String? userId, bool optOut = false, String? by, ResidentType type = ResidentType.coOwner}) =>
    ResidentModel(
        id: 'r1', flatId: 'f', userId: userId, fullName: 'R. Patil', residentType: type, isPrimary: false,
        billEmailOptOut: optOut, billEmailOptOutBy: by, isBillingRecipient: false);

Future<void> _tap(WidgetTester t, String key) async {
  await t.tap(find.byKey(Key(key)));
  await t.pumpAndSettle();
}

bool _enabled(WidgetTester t, String key) =>
    t.widget<Switch>(find.descendant(of: find.byKey(Key(key)), matching: find.byType(Switch))).onChanged != null;

void main() {
  group('billing cycle', () {
    for (final width in [390.0, 1440.0]) {
      testWidgets('one wing is emailed after showing the counts ($width)', (t) async {
        final api = await _pumpCycle(t, width: width);
        expect(find.text('Email all bills'), findsOneWidget);
        expect(find.byKey(const Key('bulk-email-progress')), findsNothing);
        await _chooseWing(t, 'B Wing');
        await t.tap(find.text('Email B Wing bills'));
        await t.pumpAndSettle();
        expect(api.calls, ['preview wB']);
        await _tap(t, 'bulk-email-see-flats');
        expect(find.textContaining('B Wing / 204'), findsOneWidget);
        await _tap(t, 'bulk-email-confirm');
        expect(api.calls, ['preview wB', 'bulk wB']);
        expect(find.text('2 bills queued to be emailed'), findsOneWidget);
      });
    }

    testWidgets('nothing to send: the confirmation cannot be accepted', (t) async {
      final api = await _pumpCycle(t, api: _Api()..bulk = const BulkEmailPreview(sent: 3));
      await t.tap(find.text('Email all bills'));
      await t.pumpAndSettle();
      expect(t.widget<TextButton>(find.byKey(const Key('bulk-email-confirm'))).onPressed, isNull);
      expect(api.calls, ['preview null']);
    });

    testWidgets('progress counts the shown wing, retries the failed and lists who was missed', (t) async {
      final api = await _pumpCycle(t, api: _Api()
        ..log = [
          const BillEmailLog(id: '1', billId: 'b1', status: 'sent', sendNo: 1),
          const BillEmailLog(id: '2', billId: 'b2', status: 'failed', sendNo: 1, errorMessage: 'Gmail refused it'),
          const BillEmailLog(id: '3', billId: 'bb', status: 'skipped', sendNo: 1, skipReason: 'no_primary_owner'),
        ]);
      expect(find.text('Sent 1 of 2'), findsOneWidget);
      expect(find.text('1 failed · 1 skipped'), findsOneWidget);
      await _tap(t, 'bulk-email-retry');
      expect(api.calls, ['retry-failed null']);
      await _tap(t, 'bulk-email-missed');
      expect(find.text('Gmail refused it'), findsOneWidget);
      expect(find.text('No primary owner is recorded for this flat'), findsOneWidget);
    });

    testWidgets('waiting mail refreshes by itself, and says when a wrong password paused it', (t) async {
      final api = _Api()
        ..account = const BillEmailSettings(
            configured: true, isEnabled: true, lastTestOk: false, lastTestError: 'Bad password')
        ..log = [
          const BillEmailLog(id: '1', billId: 'b1', status: 'failed', sendNo: 1, errorMessage: 'Bad password'),
          const BillEmailLog(id: '2', billId: 'b2', status: 'queued', sendNo: 1),
        ];
      await _pumpCycle(t, api: api);
      expect(find.textContaining('Sending is paused'), findsOneWidget);
      api.log = [const BillEmailLog(id: '2', billId: 'b2', status: 'sent', sendNo: 1)];
      await t.pump(const Duration(seconds: 6));
      await t.pumpAndSettle();
      expect(find.text('Sent 1 of 1'), findsOneWidget);
    });

    testWidgets('turned off: disabled with the reason; unissued or paid bills alone give no button', (t) async {
      await _pumpCycle(t, api: _Api()..account = const BillEmailSettings(configured: true));
      expect(t.widget<ElevatedButton>(find.byKey(const Key('email-bills'))).onPressed, isNull);
      expect(find.textContaining('Bill email is turned off'), findsOneWidget);

      await _pumpCycle(t, billing: _Billing(const ['generated', 'paid']));
      await _chooseWing(t, 'A Wing');
      expect(find.textContaining('Email'), findsNothing);
    });

    for (final width in [390.0, 1024.0, 1440.0]) {
      testWidgets('fits in Marathi while bills still await issue ($width)', (t) async {
        await _pumpCycle(t,
            width: width,
            lang: 'mr',
            billing: _Billing(const ['generated', 'issued']),
            api: _Api()..log = [const BillEmailLog(id: '1', billId: 'b2', status: 'queued', sendNo: 1)]);
        expect(find.byKey(const Key('email-bills')), findsOneWidget);
        expect(t.takeException(), isNull);
        await t.pumpWidget(const SizedBox());
      });
    }
  });

  testWidgets('a waiting single send shows as waiting and cannot be pressed', (t) async {
    await _pump(t, _card(), api: _Api()..log = [_row('queued')]);
    final button = find.byKey(const Key('bill-email-action'));
    expect(find.descendant(of: button, matching: find.text('Waiting to be sent')), findsOneWidget);
    expect(t.widget<OutlinedButton>(button).onPressed, isNull);
    await t.pumpWidget(const SizedBox());
  });

  group('bill screen', () {
    test('only issued, part paid, overdue and paid bills can be emailed', () {
      expect([for (final s in ['draft', 'generated', 'cancelled', 'issued', 'partially_paid', 'overdue', 'paid'])
          BillEmailCard.appliesTo(_bill(s))], [false, false, false, true, true, true, true]);
    });

    testWidgets('a first send is confirmed, then says who got it', (t) async {
      final api = await _pump(t, _card());
      expect(find.text('Not emailed yet'), findsOneWidget);
      await _tap(t, 'bill-email-action');
      expect(api.calls, isEmpty);
      await _tap(t, 'bill-email-confirm');
      expect(api.calls, ['send b1 null null']);
      expect(find.text('Sent to R. Patil'), findsOneWidget);
    });

    testWidgets('a failed send is retried', (t) async {
      final api = await _pump(t, _card(), api: _Api()..log = [_row('failed')]);
      expect(find.text('Retry'), findsOneWidget);
      await _tap(t, 'bill-email-action');
      expect(api.calls, ['retry l1']);
    });

    testWidgets('sending again needs a reason and warns when it may have arrived', (t) async {
      final api = await _pump(t, _card(), api: _Api()..log = [_row('unconfirmed')]);
      await _tap(t, 'bill-email-action');
      expect(find.textContaining('could receive it twice'), findsOneWidget);
      await _tap(t, 'reason-ok');
      expect(api.calls, isEmpty);
      await t.enterText(find.byKey(const Key('reason-field')), 'Asked again');
      await _tap(t, 'reason-ok');
      expect(api.calls, ['send b1 l1 Asked again']);
    });

    testWidgets('a skip says why and can be tried again; another bill\'s rows are ignored', (t) async {
      final api = _Api()
        ..log = [
          const BillEmailLog(id: 'x', billId: 'other', status: 'sent', sendNo: 1),
          _row('skipped', sendNo: null, skip: 'no_primary_owner'),
        ];
      await _pump(t, _card(), api: api);
      expect(find.textContaining('No primary owner'), findsOneWidget);
      expect(find.text('Email bill'), findsOneWidget);
    });

    testWidgets('turned off: the button is disabled and says why', (t) async {
      final api = _Api()..account = const BillEmailSettings(configured: true);
      await _pump(t, _card(), api: api);
      expect(find.textContaining('turned off'), findsOneWidget);
      expect(t.widget<OutlinedButton>(find.byKey(const Key('bill-email-action'))).onPressed, isNull);
    });
  });

  group('settings tab', () {
    const tab = BillEmailTab(societyId: 's1');

    testWidgets('saves without resending the password, which is never filled in', (t) async {
      final api = await _pump(t, tab);
      expect(t.widget<TextFormField>(find.byKey(const Key('bill-email-password'))).controller!.text, isEmpty);
      await _tap(t, 'bill-email-save');
      expect(api.calls, ['save office@example.com password= on=true']);
    });

    testWidgets('a new address needs a new password', (t) async {
      final api = await _pump(t, tab);
      await t.enterText(find.byKey(const Key('bill-email-address')), 'new@example.com');
      await _tap(t, 'bill-email-save');
      expect(api.calls, isEmpty);
      expect(find.text('Required'), findsOneWidget);
    });

    testWidgets('tests, and removes only after confirming', (t) async {
      final api = await _pump(t, tab);
      await _tap(t, 'bill-email-test');
      await _tap(t, 'bill-email-remove');
      expect(api.calls, ['test']);
      await _tap(t, 'bill-email-remove-confirm');
      expect(api.calls, ['test', 'remove']);
    });

    testWidgets('a committee member can only look', (t) async {
      await _pump(t, tab, role: 'Committee Secretary');
      expect(find.text('Only the Society Admin can change this'), findsOneWidget);
      for (final key in ['bill-email-save', 'bill-email-password', 'bill-email-test', 'bill-email-remove']) {
        expect(find.byKey(Key(key)), findsNothing, reason: key);
      }
    });
  });

  group('resident switches', () {
    Widget section(ResidentModel r, {bool own = false}) =>
        ResidentBillEmailSection(resident: r, own: own, onChanged: () {});

    testWidgets('a resident opts out without giving a reason', (t) async {
      final api = await _pump(t, section(_resident(userId: 'u'), own: true), role: 'Resident');
      await _tap(t, 'bill-opt-out');
      expect(api.calls, ['optout r1 true null']);
      expect(find.byKey(const Key('billing-recipient')), findsNothing);
    });

    testWidgets('the office gives a reason, and the committee sets the recipient', (t) async {
      final api = await _pump(t, section(_resident()));
      await _tap(t, 'billing-recipient');
      await _tap(t, 'bill-opt-out');
      await t.enterText(find.byKey(const Key('reason-field')), 'Asked at office');
      await _tap(t, 'reason-ok');
      expect(api.calls, ['recipient r1 true', 'optout r1 true Asked at office']);
    });

    testWidgets('what the office may not change is disabled', (t) async {
      await _pump(t, section(_resident(userId: 'someone')), role: 'Manager');
      expect([_enabled(t, 'bill-opt-out'), _enabled(t, 'billing-recipient')], [false, false]);
      await _pump(t, section(_resident(optOut: true, by: 'resident')));
      expect(_enabled(t, 'bill-opt-out'), isFalse);
    });

    testWidgets('nothing is shown when the server hides the settings', (t) async {
      const hidden = ResidentModel(
          id: 'r', flatId: 'f', fullName: 'N', residentType: ResidentType.owner, isPrimary: false);
      await _pump(t, section(hidden), role: 'Resident');
      expect(find.byKey(const Key('bill-opt-out')), findsNothing);
    });
  });

  // Marathi on a phone and a desktop, in both looks: no overflow.
  for (final look in AppLook.values) {
    for (final width in [390.0, 1440.0]) {
      testWidgets('the four surfaces fit in Marathi ($look, $width)', (t) async {
        AppTheme.look = look;
        addTearDown(() => AppTheme.look = AppLook.light);
        await _pump(t, _card(), lang: 'mr', width: width, api: _Api()..log = [_row('unconfirmed')]);
        expect(find.text('पुन्हा पाठवा'), findsOneWidget);
        await _pump(t, const BillEmailTab(societyId: 's1'), lang: 'mr', width: width);
        expect(find.text('कनेक्शन तपासा'), findsOneWidget);
        await _pump(t, ResidentBillEmailSection(resident: _resident(), onChanged: () {}), lang: 'mr', width: width);
        expect(find.text('अधिकृत बिल प्राप्तकर्ता'), findsOneWidget);
        expect(t.takeException(), isNull);
      });
    }
  }
}
