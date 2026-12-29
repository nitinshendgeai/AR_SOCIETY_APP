import 'package:flutter/material.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:ar_society_app/core/l10n/app_locale.dart';
import 'package:ar_society_app/core/theme/app_theme.dart';
import 'package:ar_society_app/features/auth/domain/entities/user_entity.dart';
import 'package:ar_society_app/features/auth/presentation/providers/auth_provider.dart';
import 'package:ar_society_app/features/maintenance_billing/data/bill_email_api.dart';
import 'package:ar_society_app/features/maintenance_billing/data/maintenance_billing_api.dart';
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
