import 'package:flutter/material.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:go_router/go_router.dart';

import 'package:ar_society_app/core/api/api_client.dart';
import 'package:ar_society_app/core/l10n/app_locale.dart';
import 'package:ar_society_app/core/navigation/app_menu.dart';
import 'package:ar_society_app/core/navigation/route_access.dart';
import 'package:ar_society_app/core/theme/app_theme.dart';
import 'package:ar_society_app/features/auth/domain/entities/user_entity.dart';
import 'package:ar_society_app/features/auth/presentation/providers/auth_provider.dart';
import 'package:ar_society_app/features/shifting/data/shifting_api.dart';
import 'package:ar_society_app/features/shifting/presentation/screens/shifting_form_screen.dart';
import 'package:ar_society_app/features/shifting/presentation/screens/shifting_list_screen.dart';
import 'package:ar_society_app/features/shifting/presentation/screens/shifting_register_screen.dart';
import 'package:ar_society_app/features/shifting/presentation/screens/shifting_request_screen.dart';
import 'package:ar_society_app/features/shifting/presentation/screens/shifting_settings_screen.dart';
import 'package:ar_society_app/features/users/presentation/providers/user_providers.dart' show myFormCodesProvider;
import 'package:ar_society_app/shared/widgets/app_widgets.dart' show KpiCard;

Json _request({String status = 'submitted', Map<String, dynamic> flags = const {}, List<Json> payments = const []}) => {
      'id': 'r1', 'request_number': 'SHF/2026-27/0001', 'flat': 'Tower A 101', 'shifting_type': 'outward',
      'status': status, 'owner_name': 'Sample Owner', 'tenant_name': 'Sample Tenant', 'contact_number': '9000000000',
      'expected_date': '2027-01-12', 'amount': '5000.00', 'remarks': null, 'created_by_name': 'Office',
      'decided_by_name': null, 'decision_note': null, 'documents': <Json>[], 'payments': payments,
      'can_decide': false, 'can_collect': false, 'can_cancel_receipt': false, 'can_withdraw': false,
      'can_settle': false, 'can_reopen': false, ...flags,
    };

class _Api extends ShiftingApi {
  _Api({Json? request, this.blocker, this.office = true, this.flats = true}) : one = request ?? _request();
  Json one;
  final String? blocker;
  final bool office, flats;
  final done = <String>[];
  bool refuse = false;

  @override
  Future<Json> people(String flatId) async => {'owner_name': 'Sample Owner', 'tenants': <Json>[]};
  @override
  Future<Json> create(Json body) async {
    if (refuse) throw Exception('A request is already open for this flat');
    return one;
  }

  @override
  Future<Json> me() async => {
        'configured': true, 'inward_amount': '5000.00', 'outward_amount': '5000.00', 'is_office': office,
        'can_create': office, 'can_approve': office, 'can_collect': office, 'can_cancel': office,
        'can_view': office, 'can_configure': office,
        'flats': flats
            ? [
                {'id': 'f1', 'label': 'Tower A 101', 'wing_id': 'w1', 'wing': 'Tower A'}
              ]
            : <Json>[],
      };

  @override
  Future<List<Json>> requests(String societyId) async => [one];
  @override
  Future<Json> request(String id) async => one;
  @override
  Future<Json> billed(String requestId) async => {
        'blocks_collection': blocker,
        'linked': null,
        'waiting_charges': <Json>[],
        'candidates': blocker == null
            ? <Json>[]
            : [
                {'line_item_id': 'l1', 'invoice_number': 'INV-91', 'description': 'In & Out Charges',
                 'amount': '5000.00', 'state': 'paid'}
              ],
      };
  @override
  Future<void> act(String id, String action, {String? note, String? reason}) async => done.add('$action ${reason ?? ''}');
  @override
  Future<void> settle(String requestId, String action, Json body) async => done.add(action);
  @override
  Future<Json> collect(String requestId, Json body) async {
    done.add('collect ${body['payment_mode']} ${body['amount']}');
    return one;
  }

  @override
  Future<Json> settings(String societyId) async => {'configured': false};
  @override
  Future<Json> register(String societyId, Map<String, String> query) async => {
        'title': 'Shifting Charges Register',
        'columns': [
          {'key': 'request_no', 'label': 'Request No.', 'right': false},
          {'key': 'amount', 'label': 'Amount Rs.', 'right': true},
        ],
        'rows': [
          {'request_no': 'SHF/2026-27/0001', 'amount': '5000.00'}
        ],
        'totals': [
          {'label': 'Collected Rs.', 'value': '5000.00'}
        ],
        'checks': [
          {'ledger': 'Outward Shifting Charges', 'difference': '0.00'}
        ],
      };
}

Future<void> _show(WidgetTester tester, Widget screen, _Api api,
    {double width = 390, Locale? locale, List<String> roles = const ['Society Admin']}) async {
  tester.view.physicalSize = Size(width, 900);
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.reset);
  await tester.pumpWidget(ProviderScope(
    overrides: [
      shiftingApiProvider.overrideWithValue(api),
      currentUserProvider.overrideWithValue(UserEntity(
          id: 'u', email: 'a@b.c', fullName: 'A B', roles: roles, societyId: 'soc', termsAccepted: true)),
      myFormCodesProvider.overrideWith((ref) async => ['shifting']),
    ],
    child: MaterialApp.router(
      locale: locale,
      supportedLocales: kSupportedLocales,
      localizationsDelegates: const [
        GlobalMaterialLocalizations.delegate,
        GlobalWidgetsLocalizations.delegate,
        GlobalCupertinoLocalizations.delegate,
      ],
      routerConfig: GoRouter(routes: [GoRoute(path: '/', builder: (_, __) => screen)]),
    ),
  ));
  await tester.pumpAndSettle();
}

void main() {
  setUp(ApiClient.initialize);

  test('the menu and the address bar follow the two forms', () {
    const owner = UserEntity(
        id: 'o', email: 'o@b.c', fullName: 'O', roles: ['Resident'], societyId: 'soc', termsAccepted: true);
    List<String> routes(Set<String> codes, {bool field = false}) => [
          for (final c in visibleMenuCategories(codes, user: owner, fieldEdition: field))
            for (final i in c.items) i.route ?? ''
        ];
    expect(routes({'my_shifting'}), ['/shifting/mine']);
    expect(routes({'my_shifting'}, field: true), isEmpty); // not in the field APK
    expect(routes({'visitors'}), isNot(contains('/shifting/mine')));
    expect(formCodeForPath('/shifting'), 'shifting');
    expect(formCodeForPath('/shifting/register'), 'shifting');
    expect(formCodeForPath('/shifting/settings'), 'shifting');
    expect(formCodeForPath('/shifting/mine'), 'my_shifting');
    expect(formCodeForPath('/shifting/new'), isNull);
    expect(formCodeForPath('/shifting/requests/x'), isNull);
  });

  // Every screen at phone and computer width, in both looks, in English and Marathi, without overflowing.
  for (final width in [390.0, 1440.0]) {
    for (final look in [AppLook.light, AppLook.deck]) {
      for (final locale in [const Locale('en'), const Locale('mr')]) {
        testWidgets('screens fit at $width in ${look.name} ${locale.languageCode}', (tester) async {
          AppTheme.look = look;
          addTearDown(() => AppTheme.look = AppLook.light);
          for (final screen in const <Widget>[
            ShiftingListScreen(),
            ShiftingListScreen(mine: true),
            ShiftingFormScreen(),
            ShiftingRequestScreen(requestId: 'r1'),
            ShiftingRegisterScreen(),
            ShiftingSettingsScreen(),
          ]) {
            await _show(tester, screen, _Api(request: _request(status: 'approved', flags: {'can_collect': true})),
                width: width, locale: locale);
            expect(tester.takeException(), isNull, reason: '$screen');
            await tester.pumpWidget(const SizedBox());
          }
        });
      }
    }
  }

  testWidgets('the form offers the request already open for that flat', (tester) async {
    final api = _Api(request: {..._request(), 'flat_id': 'f1'})..refuse = true;
    await _show(tester, const ShiftingFormScreen(), api);
    await tester.tap(find.byKey(const ValueKey('shifting-flat')));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Tower A 101').last);
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const ValueKey('shifting-type-outward')));
    await tester.tap(find.text('Select date'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('OK'));
    await tester.pumpAndSettle();
    await tester.ensureVisible(find.byKey(const ValueKey('shifting-tenant')));
    await tester.enterText(find.byKey(const ValueKey('shifting-tenant')), 'Sample Tenant');
    await tester.enterText(find.byKey(const ValueKey('shifting-contact')), '9000000000');
    await tester.tap(find.text('Save request'));
    await tester.pumpAndSettle();
    expect(find.byKey(const ValueKey('shifting-open-existing')), findsOneWidget);
  });

  testWidgets('a resident with no owned flat cannot add a request', (tester) async {
    await _show(tester, const ShiftingListScreen(mine: true), _Api(office: false, flats: false), roles: ['Resident']);
    expect(find.byKey(const ValueKey('shifting-new')), findsNothing);
    expect(find.text('Register'), findsNothing);
  });

  testWidgets('the maker is told another person must approve, and gets no button', (tester) async {
    await _show(tester, const ShiftingRequestScreen(requestId: 'r1'), _Api());
    expect(find.byKey(const ValueKey('shifting-approve')), findsNothing);
    expect(find.text('Another person must approve this request'), findsOneWidget);
  });

  testWidgets('another approver approves, and rejects only with a reason', (tester) async {
    final api = _Api(request: _request(flags: {'can_decide': true}));
    await _show(tester, const ShiftingRequestScreen(requestId: 'r1'), api);
    await tester.tap(find.byKey(const ValueKey('shifting-reject')));
    await tester.pumpAndSettle();
    expect(tester.widget<FilledButton>(find.byKey(const ValueKey('shifting-reason-ok'))).onPressed, isNull);
    await tester.enterText(find.byKey(const ValueKey('shifting-reason')), 'Wrong flat');
    await tester.pump();
    await tester.tap(find.byKey(const ValueKey('shifting-reason-ok')));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const ValueKey('shifting-approve')));
    await tester.pumpAndSettle();
    expect(api.done, ['reject Wrong flat', 'approve ']);
  });

  testWidgets('collect stays off while a billed charge is unsettled', (tester) async {
    final api = _Api(
        request: _request(status: 'approved', flags: {'can_collect': true, 'can_settle': true}),
        blocker: "Maintenance bill INV-91 has a line 'In & Out Charges'. Link it or dismiss it");
    await _show(tester, const ShiftingRequestScreen(requestId: 'r1'), api);
    expect(find.textContaining('Maintenance bill INV-91 has a line'), findsOneWidget);
    expect(tester.widget<ButtonStyleButton>(find.byKey(const ValueKey('shifting-collect'))).onPressed, isNull);
    await tester.tap(find.byKey(const ValueKey('shifting-link-l1')));
    await tester.pumpAndSettle();
    expect(api.done, ['link']);
  });

  testWidgets('collecting by UPI needs a reference and sends the request amount', (tester) async {
    final api = _Api(request: _request(status: 'approved', flags: {'can_collect': true}));
    await _show(tester, const ShiftingRequestScreen(requestId: 'r1'), api);
    await tester.tap(find.byKey(const ValueKey('shifting-collect')));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const ValueKey('shifting-mode')));
    await tester.pumpAndSettle();
    await tester.tap(find.text('UPI').last);
    await tester.pumpAndSettle();
    await tester.ensureVisible(find.byKey(const ValueKey('shifting-collect-save')));
    await tester.tap(find.byKey(const ValueKey('shifting-collect-save')));
    await tester.pumpAndSettle();
    expect(api.done, isEmpty);
    await tester.enterText(find.byKey(const ValueKey('shifting-ref')), 'U1');
    await tester.ensureVisible(find.byKey(const ValueKey('shifting-collect-save')));
    await tester.tap(find.byKey(const ValueKey('shifting-collect-save')));
    await tester.pumpAndSettle();
    expect(api.done, ['collect upi 5000.00']);
  });

  testWidgets('a receipt waiting for the Treasurer says so, apart from being issued', (tester) async {
    await _show(
        tester,
        const ShiftingRequestScreen(requestId: 'r1'),
        _Api(request: _request(status: 'paid', payments: [
          {
            'id': 'p1', 'receipt_number': 'RCP-1', 'payment_date': '2027-01-01', 'amount': '5000.00',
            'payment_mode': 'cash', 'receipt_status': 'issued', 'posting_status': 'pending_verification',
            'posting_status_label': 'Pending verification',
          }
        ])));
    expect(find.text('Issued'), findsOneWidget);
    expect(find.text('Pending verification'), findsOneWidget);
    expect(find.byKey(const ValueKey('shifting-cancel-receipt')), findsNothing);
  });

  testWidgets('the register shows the server totals and the ledger check', (tester) async {
    await _show(tester, const ShiftingRegisterScreen(), _Api(), width: 1440);
    expect(find.widgetWithText(KpiCard, '5000.00'), findsOneWidget);
    expect(find.text('Outward Shifting Charges: agrees with the ledger'), findsOneWidget);
    expect(find.text('SHF/2026-27/0001'), findsOneWidget);
  });

  testWidgets('in Marathi the billed-charge warning and the register headings are translated', (tester) async {
    await _show(tester, const ShiftingRequestScreen(requestId: 'r1'),
        _Api(request: _request(status: 'approved'), blocker: 'server words'), locale: const Locale('mr'));
    expect(find.textContaining('मेंटेनन्स बिल INV-91 वर'), findsOneWidget);
    expect(find.text('server words'), findsNothing);

    await _show(tester, const ShiftingRegisterScreen(), _Api(), width: 1440, locale: const Locale('mr'));
    expect(find.text('विनंती क्र.'), findsOneWidget);
    expect(find.widgetWithText(KpiCard, 'वसुली रु.'), findsOneWidget);
  });
}
