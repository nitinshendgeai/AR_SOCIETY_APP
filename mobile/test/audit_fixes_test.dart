import 'dart:io';

import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:ar_society_app/core/api/api_client.dart';
import 'package:ar_society_app/core/utils/open_link.dart';
import 'package:ar_society_app/features/auth/data/datasources/auth_remote_datasource.dart';
import 'package:ar_society_app/features/auth/data/models/auth_models.dart';
import 'package:ar_society_app/features/auth/data/repositories/auth_repository.dart';
import 'package:ar_society_app/features/auth/presentation/providers/auth_provider.dart';
import 'package:ar_society_app/features/splash/presentation/screens/splash_screen.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';

class _Me extends AuthRemoteDataSource {
  _Me(this.status);
  final int? status;

  @override
  Future<UserModel> getMe() async {
    final request = RequestOptions(path: '/auth/me');
    throw DioException(
      requestOptions: request,
      type: status == null ? DioExceptionType.connectionError : DioExceptionType.badResponse,
      response: status == null ? null : Response(requestOptions: request, statusCode: status),
    );
  }
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  setUp(() {
    ApiClient.initialize();
    FlutterSecureStorage.setMockInitialValues({'access_token': 'a', 'refresh_token': 'r'});
  });

  for (final status in <int?>[null, 503]) {
    test('a saved login is "unreachable", not signed out, when the server gives ${status ?? 'no answer'}', () async {
      final result = await AuthRepository(remote: _Me(status)).validateSession();
      expect(result, isA<AuthServerUnreachable<Object?>>());
    });
  }

  test('a refused saved login is signed out', () async {
    final result = await AuthRepository(remote: _Me(401)).validateSession();
    expect(result, isNot(isA<AuthServerUnreachable<Object?>>()));
  });

  testWidgets('the splash screen offers to try again', (tester) async {
    final repo = AuthRepository(remote: _Me(null));
    await tester.pumpWidget(ProviderScope(
      overrides: [authRepositoryProvider.overrideWithValue(repo)],
      child: const MaterialApp(home: SplashScreen()),
    ));
    await tester.pumpAndSettle(const Duration(seconds: 1));
    expect(find.text('Cannot reach the server'), findsOneWidget);
    expect(find.text('Try again'), findsOneWidget);
    expect(find.byType(CircularProgressIndicator), findsNothing);
  });

  testWidgets('a link goes to the phone, and is copied when the phone cannot open it', (tester) async {
    final asked = <Object?>[];
    var opens = true;
    String? copied;
    final messenger = tester.binding.defaultBinaryMessenger;
    messenger.setMockMethodCallHandler(const MethodChannel('ar_society/links'), (call) async {
      asked.add(call.arguments);
      return opens;
    });
    messenger.setMockMethodCallHandler(SystemChannels.platform, (call) async {
      if (call.method == 'Clipboard.setData') copied = (call.arguments as Map)['text'] as String;
      return null;
    });

    await tester.pumpWidget(MaterialApp(
      home: Scaffold(
        body: Builder(
          builder: (context) =>
              TextButton(onPressed: () => openLink(context, privacyPolicyUrl), child: const Text('open')),
        ),
      ),
    ));
    await tester.tap(find.text('open'));
    await tester.pump();
    expect(asked, [privacyPolicyUrl]);
    expect(copied, isNull);

    opens = false;
    await tester.tap(find.text('open'));
    await tester.pump();
    expect(copied, privacyPolicyUrl);
    expect(find.text(privacyPolicyUrl), findsOneWidget);
  });

  test('the pages the app links to are part of the web build', () {
    for (final url in [privacyPolicyUrl, deleteAccountUrl]) {
      expect(File('web/${Uri.parse(url).pathSegments.last}').existsSync(), isTrue, reason: url);
    }
  });
}
