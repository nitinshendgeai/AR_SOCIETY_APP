import 'package:dio/dio.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:ar_society_app/core/api/long_request_interceptor.dart';

RequestOptions _send(bool web, {Duration? receive}) {
  final options = RequestOptions(
      path: '/x', connectTimeout: const Duration(seconds: 15), receiveTimeout: receive ?? const Duration(seconds: 15));
  LongRequestInterceptor(web: web).onRequest(options, RequestInterceptorHandler());
  return options;
}

void main() {
  test('on the web a long request waits as long for the reply to start', () {
    expect(_send(true, receive: const Duration(minutes: 5)).connectTimeout, const Duration(minutes: 5));
  });

  test('ordinary requests, and apps outside the browser, keep the usual limit', () {
    expect(_send(true).connectTimeout, const Duration(seconds: 15));
    expect(_send(false, receive: const Duration(minutes: 5)).connectTimeout, const Duration(seconds: 15));
  });
}
