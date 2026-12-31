import 'dart:async';
import 'dart:convert';
import 'dart:typed_data';

import 'package:dio/dio.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:ar_society_app/core/api/api_client.dart';
import 'package:ar_society_app/core/auth/token_storage.dart';

/// A server where the access token "old" has expired. [refresh] is what /auth/refresh answers (null = no network),
/// [retry] what a request carrying the renewed token answers. A path ending in "/ok" always succeeds with it.
class _Server implements HttpClientAdapter {
  _Server({this.refresh = 200, this.retry = 200});

  int? refresh;
  final int retry;

  @override
  Future<ResponseBody> fetch(RequestOptions options, Stream<Uint8List>? requestStream, Future<void>? cancel) async {
    await requestStream?.drain<void>();
    var code = 200;
    Object body = <String, dynamic>{};
    if (options.path.endsWith('/auth/refresh')) {
      if (refresh == null) {
        throw DioException(requestOptions: options, type: DioExceptionType.connectionError);
      }
      code = refresh!;
      body = {'access_token': 'new', 'refresh_token': 'r2'};
    } else if (options.headers['Authorization'] != 'Bearer new') {
      code = 401;
    } else {
      code = options.path.endsWith('/ok') ? 200 : retry;
    }
    return ResponseBody.fromString(jsonEncode(body), code, headers: {
      Headers.contentTypeHeader: [Headers.jsonContentType],
    });
  }

  @override
  void close({bool force = false}) {}
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  var signedOut = false;

  void serve(_Server server) {
    FlutterSecureStorage.setMockInitialValues({'access_token': 'old', 'refresh_token': 'r1'});
    signedOut = false;
    ApiClient.initialize();
    ApiClient.instance.httpClientAdapter = server;
    ApiClient.onSessionEnded = () => signedOut = true;
  }

  tearDown(() => ApiClient.onSessionEnded = null);

  /// The status code a call ends with, or the failure type when nothing answered. Fails the test if it never ends.
  Future<Object?> call(Future<Response<dynamic>> Function(Dio dio) send) async {
    try {
      return (await send(ApiClient.instance).timeout(const Duration(seconds: 10))).statusCode;
    } on DioException catch (e) {
      return e.response?.statusCode ?? e.type;
    }
  }

  for (final status in [403, 404, 422, 500]) {
    test('a $status on the retried request is reported, and later requests still finish', () async {
      serve(_Server(retry: status));
      expect(await call((d) => d.post('/things', data: {})), status);
      expect(await call((d) => d.post('/things', data: {})), status);
      expect(await call((d) => d.get('/things/ok')), 200);
      expect(signedOut, isFalse);
    });
  }

  test('an upload is sent again after the login is renewed', () async {
    serve(_Server());
    final form = FormData.fromMap({'file': MultipartFile.fromString('a,b', filename: 'a.csv')});
    expect(await call((d) => d.post('/things/ok', data: form)), 200);
    expect(signedOut, isFalse);
  });

  for (final status in [401, 403]) {
    test('a renewal refused with $status signs out', () async {
      serve(_Server(refresh: status));
      expect(await call((d) => d.post('/things', data: {})), 401);
      expect(signedOut, isTrue);
      expect(await TokenStorage.getRefreshToken(), isNull);
    });
  }

  test('a request refused even with the renewed token signs out', () async {
    serve(_Server(retry: 401));
    expect(await call((d) => d.post('/things', data: {})), 401);
    expect(signedOut, isTrue);
  });

  for (final status in [500, 502, 503, 429]) {
    test('a $status while renewing keeps the login', () async {
      final server = _Server(refresh: status);
      serve(server);
      expect(await call((d) => d.post('/things', data: {})), status);
      expect(signedOut, isFalse);
      expect(await TokenStorage.getRefreshToken(), 'r1');

      server.refresh = 200; // the server is back
      expect(await call((d) => d.post('/things/ok', data: {})), 200);
    });
  }

  test('no network while renewing keeps the login, for reads too', () async {
    serve(_Server(refresh: null));
    expect(await call((d) => d.get('/things')), DioExceptionType.connectionError);
    expect(signedOut, isFalse);
    expect(await TokenStorage.getRefreshToken(), 'r1');
  });
}
