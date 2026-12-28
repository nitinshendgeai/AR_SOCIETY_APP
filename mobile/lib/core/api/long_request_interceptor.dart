import 'package:dio/dio.dart';
import 'package:flutter/foundation.dart';

/// Lets a request that was given a long time to answer actually wait that long in a browser.
///
/// On the web, Dio gives up with a connection timeout when no reply has started within `connectTimeout`, whatever the
/// `receiveTimeout` says: a print of every bill, which the server prepares before it sends a byte, failed after the
/// usual 15 seconds. Elsewhere `connectTimeout` only limits opening the connection, so nothing changes there.
class LongRequestInterceptor extends Interceptor {
  LongRequestInterceptor({this.web = kIsWeb});

  final bool web;

  @override
  void onRequest(RequestOptions options, RequestInterceptorHandler handler) {
    final connect = options.connectTimeout;
    final receive = options.receiveTimeout;
    if (web && connect != null && receive != null && receive > connect) options.connectTimeout = receive;
    handler.next(options);
  }
}
