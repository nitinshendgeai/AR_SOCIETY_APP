import 'dart:convert';
import 'dart:typed_data';

import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_dotenv/flutter_dotenv.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:ar_society_app/core/api/api_client.dart';
import 'package:ar_society_app/features/auth/domain/entities/user_entity.dart';
import 'package:ar_society_app/features/auth/presentation/providers/auth_provider.dart';
import 'package:ar_society_app/features/resident_master/presentation/screens/resident_login_status_screen.dart';

ResidentLoginRow _row(String id, String name, String status, {String? phone, String? loginName}) => ResidentLoginRow(
      id: id,
      fullName: name,
      residentType: 'owner',
      flatLabel: 'A / 10$id',
      status: status,
      phone: phone,
      loginName: loginName,
    );

/// Answers the create-logins call: a preview, then the run.
class _Server implements HttpClientAdapter {
  final asked = <bool>[];

  @override
  Future<ResponseBody> fetch(RequestOptions options, Stream<Uint8List>? body, Future<void>? cancel) async {
    final dryRun = (options.data as Map)['dry_run'] as bool;
    asked.add(dryRun);
    final made = {'name': 'No Login Owner', 'flat': 'A / 103', 'mobile': '9000000003', if (!dryRun) 'password': 'pw'};
    return ResponseBody.fromString(
        jsonEncode({
          'create': [made],
          'link': <Object>[],
          'skipped': [{'name': 'Doubtful Owner', 'flat': 'A / 105', 'mobile': '1', 'reason': 'Not a valid number'}],
          'remaining': dryRun ? 1 : 0,
        }),
        200,
        headers: {Headers.contentTypeHeader: ['application/json']});
  }

  @override
  void close({bool force = false}) {}
}

class _Checks implements HttpClientAdapter {
  final offsets = <int>[];

  @override
  Future<ResponseBody> fetch(RequestOptions options, Stream<Uint8List>? body, Future<void>? cancel) async {
    final offset = (options.data as Map)['offset'] as int;
    offsets.add(offset);
    return ResponseBody.fromString(
        jsonEncode({
          'total': 2,
          'next_offset': offset == 0 ? 1 : null,
          'people': [
            {
              'name': offset == 0 ? 'Asha Default' : 'Bela Changed',
              'mobile': '900000000$offset',
              'email': null,
              'roles': ['Resident'],
              'state': offset == 0 ? 'never_signed_in' : 'own_password',
              'matches': offset == 0,
            }
          ],
        }),
        200,
        headers: {Headers.contentTypeHeader: ['application/json']});
  }

  @override
  void close({bool force = false}) {}
}

Widget _app(ResidentLoginReport report, {String role = 'Society Admin'}) => ProviderScope(
      overrides: [
        residentLoginReportProvider.overrideWith((ref) async => report),
        currentUserProvider.overrideWithValue(
            UserEntity(id: 'u', email: 'u@t.com', fullName: 'U', roles: [role], societyId: 's1')),
      ],
      child: const MaterialApp(home: ResidentLoginStatusScreen()),
    );

void main() {
  final report = ResidentLoginReport({
    'linked': 1,
    'login_disabled': 0,
    'login_unlinked': 1,
    'no_login': 1,
    'no_mobile': 1,
    'total': 4,
    'needs_attention': 3,
  }, [
    _row('1', 'Linked Owner', 'linked', phone: '9000000001'),
    _row('2', 'Unlinked Owner', 'login_unlinked', phone: '9000000002', loginName: 'Unlinked Login'),
    _row('3', 'No Login Owner', 'no_login', phone: '9000000003'),
    _row('4', 'No Mobile Owner', 'no_mobile'),
  ]);

  testWidgets('it counts who can sign in and lists only the residents who cannot, until All is chosen', (tester) async {
    await tester.pumpWidget(_app(report));
    await tester.pumpAndSettle();

    expect(find.text('1 of 4 residents can sign in. 3 cannot.'), findsOneWidget);
    expect(find.textContaining('Unlinked Owner'), findsOneWidget);
    expect(find.textContaining('No Login Owner'), findsOneWidget);
    expect(find.textContaining('No Mobile Owner'), findsOneWidget);
    expect(find.textContaining('Linked Owner'), findsNothing);
    // A login with the resident's own mobile number is named, ready to link
    expect(find.textContaining('Login "Unlinked Login" has this mobile number'), findsOneWidget);

    await tester.tap(find.byKey(const ValueKey('login-filter-all')));
    await tester.pumpAndSettle();
    expect(find.textContaining('Linked Owner'), findsOneWidget);
  });

  testWidgets('a status chip narrows the list to that status and search narrows it further', (tester) async {
    await tester.pumpWidget(_app(report));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const ValueKey('login-filter-no_mobile')));
    await tester.pumpAndSettle();
    expect(find.textContaining('No Mobile Owner'), findsOneWidget);
    expect(find.textContaining('No Login Owner'), findsNothing);

    await tester.tap(find.byKey(const ValueKey('login-filter-all')));
    await tester.pumpAndSettle();
    await tester.enterText(find.byType(TextField), '9000000003');
    await tester.pumpAndSettle();
    expect(find.textContaining('No Login Owner'), findsOneWidget);
    expect(find.textContaining('Linked Owner'), findsNothing);
  });

  testWidgets('only the admin has the Create missing logins button', (tester) async {
    await tester.pumpWidget(_app(report, role: 'Committee Secretary'));
    await tester.pumpAndSettle();
    expect(find.byKey(const ValueKey('create-logins')), findsNothing);
  });

  testWidgets('it previews first, creates only after a yes, and then offers the passwords', (tester) async {
    dotenv.testLoad(fileInput: 'API_BASE_URL=http://test');
    ApiClient.initialize();
    final server = _Server();
    ApiClient.instance.interceptors.clear();
    ApiClient.instance.httpClientAdapter = server;

    await tester.pumpWidget(_app(report));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const ValueKey('create-logins')));
    await tester.pumpAndSettle();
    expect(server.asked, [true]);
    expect(find.textContaining('1 new login will be created'), findsOneWidget);
    expect(find.textContaining('Doubtful Owner'), findsOneWidget);

    await tester.tap(find.text('Create'));
    await tester.pumpAndSettle();
    expect(server.asked, [true, false]);
    expect(find.text('Download passwords'), findsOneWidget);
    expect(find.text('Close without downloading'), findsOneWidget);
  });

  testWidgets('Check passwords: admin only; it asks batch after batch and lists who still has the default',
      (tester) async {
    await tester.pumpWidget(_app(report, role: 'Committee Secretary'));
    await tester.pumpAndSettle();
    expect(find.byKey(const ValueKey('check-passwords')), findsNothing);

    dotenv.testLoad(fileInput: 'API_BASE_URL=http://test');
    ApiClient.initialize();
    final server = _Checks();
    ApiClient.instance.interceptors.clear();
    ApiClient.instance.httpClientAdapter = server;
    await tester.pumpWidget(const SizedBox());
    await tester.pumpWidget(_app(report));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const ValueKey('check-passwords')));
    await tester.pumpAndSettle();
    await tester.enterText(find.byKey(const ValueKey('check-password-field')), 'Welcome@123');
    await tester.tap(find.text('Check'));
    await tester.pumpAndSettle();

    expect(server.offsets, [0, 1]);
    expect(find.textContaining('1 of 2 logins still use this password'), findsOneWidget);
    expect(find.textContaining('Asha Default'), findsOneWidget);
    expect(find.textContaining('Bela Changed'), findsNothing);
  });
}
