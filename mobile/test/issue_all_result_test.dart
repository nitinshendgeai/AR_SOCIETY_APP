import 'dart:convert';
import 'dart:typed_data';

import 'package:dio/dio.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:ar_society_app/features/maintenance_billing/data/maintenance_billing_api.dart';

/// Answers every request with a fixed JSON body.
class _Reply implements HttpClientAdapter {
  _Reply(this.body);
  final Map<String, dynamic> body;

  @override
  Future<ResponseBody> fetch(RequestOptions options, Stream<Uint8List>? requestStream, Future<void>? cancelFuture) async =>
      ResponseBody.fromString(jsonEncode(body), 200, headers: {
        Headers.contentTypeHeader: ['application/json'],
      });

  @override
  void close({bool force = false}) {}
}

MaintenanceBillingApi _api(Map<String, dynamic> body) =>
    MaintenanceBillingApi(dio: Dio()..httpClientAdapter = _Reply(body));

void main() {
  test('a finished Issue All returns how many bills were issued', () async {
    final n = await _api({'bills_issued': 12, 'complete': true, 'results': <Object>[]}).issueAll('c1');
    expect(n, 12);
  });

  test('an Issue All that stopped part-way is an error with the server message, never a success', () async {
    const message = 'Issue All did not finish: 5 issued, 1 failed, 6 not tried.';
    final api = _api({'bills_issued': 5, 'complete': false, 'message': message, 'results': <Object>[]});
    expect(api.issueAll('c1'), throwsA(predicate((e) => e is Exception && e.toString().contains(message))));
  });
}
