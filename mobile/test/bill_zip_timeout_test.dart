import 'dart:typed_data';

import 'package:dio/dio.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:ar_society_app/features/maintenance_billing/data/maintenance_billing_api.dart';

class _Capture implements HttpClientAdapter {
  final waits = <String, Duration?>{};

  @override
  Future<ResponseBody> fetch(RequestOptions o, Stream<Uint8List>? body, Future<void>? cancel) async {
    waits[o.path.split('/').last] = o.receiveTimeout;
    return ResponseBody.fromBytes([1], 200);
  }

  @override
  void close({bool force = false}) {}
}

void main() {
  test('downloading every bill of a cycle waits longer than an ordinary request', () async {
    final adapter = _Capture();
    final dio = Dio(BaseOptions(receiveTimeout: const Duration(seconds: 15)))..httpClientAdapter = adapter;
    final api = MaintenanceBillingApi(dio: dio);
    await api.cycleBillsZip('c1');
    await api.cycleBillsPdf('c1');
    expect(adapter.waits, {'bills.zip': const Duration(minutes: 5), 'bills.pdf': const Duration(minutes: 5)});
  });
}
