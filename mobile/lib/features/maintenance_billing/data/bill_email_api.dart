import 'dart:async';

import 'package:dio/dio.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:ar_society_app/core/api/api_client.dart';

/// The society's Gmail account for bills. The App Password is never sent back by the server.
class BillEmailSettings {
  final bool configured, isEnabled;
  final String gmailAddress, senderName, replyTo;
  final DateTime? lastTestAt;
  final bool? lastTestOk;
  final String? lastTestError;

  const BillEmailSettings({
    this.configured = false,
    this.isEnabled = false,
    this.gmailAddress = '',
    this.senderName = '',
    this.replyTo = '',
    this.lastTestAt,
    this.lastTestOk,
    this.lastTestError,
  });

  factory BillEmailSettings.fromJson(Map<String, dynamic> j) => BillEmailSettings(
        configured: j['configured'] as bool? ?? false,
        isEnabled: j['is_enabled'] as bool? ?? false,
        gmailAddress: j['gmail_address'] as String? ?? '',
        senderName: j['sender_name'] as String? ?? '',
        replyTo: j['reply_to'] as String? ?? '',
        lastTestAt: _utc(j['last_test_at']),
        lastTestOk: j['last_test_ok'] as bool?,
        lastTestError: j['last_test_error'] as String?,
      );
}

/// The server's times are UTC without a zone.
DateTime? _utc(Object? v) {
  if (v is! String) return null;
  final hasZone = v.endsWith('Z') || RegExp(r'[+-]\d\d:\d\d$').hasMatch(v);
  return DateTime.tryParse(hasZone ? v : '${v}Z')?.toLocal();
}

/// One row of a cycle's bill email history.
class BillEmailLog {
  final String id, status;
  final String? billId, recipientName, recipientEmail, skipReason, errorMessage;
  final int? sendNo;
  final DateTime? sentAt;

  const BillEmailLog({
    required this.id,
    required this.status,
    this.billId,
    this.recipientName,
    this.recipientEmail,
    this.skipReason,
    this.errorMessage,
    this.sendNo,
    this.sentAt,
  });

  factory BillEmailLog.fromJson(Map<String, dynamic> j) => BillEmailLog(
        id: j['id'] as String,
        status: j['status'] as String,
        billId: j['bill_id'] as String?,
        recipientName: j['recipient_name'] as String?,
        recipientEmail: j['recipient_email'] as String?,
        skipReason: j['skip_reason'] as String?,
        errorMessage: j['error_message'] as String?,
        sendNo: j['send_no'] as int?,
        sentAt: _utc(j['sent_at']),
      );
}

/// What a bulk send of a cycle or wing would do. Asking sends nothing.
class BulkEmailPreview {
  final int toSend, waiting, failed, unconfirmed, sent, overLimit, dailyLimit;
  final bool enabled;
  final List<({String flatLabel, String reason})> skipped;

  const BulkEmailPreview({
    this.toSend = 0,
    this.waiting = 0,
    this.failed = 0,
    this.unconfirmed = 0,
    this.sent = 0,
    this.overLimit = 0,
    this.dailyLimit = 0,
    this.enabled = true,
    this.skipped = const [],
  });

  factory BulkEmailPreview.fromJson(Map<String, dynamic> j) => BulkEmailPreview(
        toSend: j['to_send'] as int,
        waiting: j['waiting'] as int,
        failed: j['failed'] as int,
        unconfirmed: j['unconfirmed'] as int,
        sent: j['sent'] as int,
        overLimit: j['over_limit'] as int,
        dailyLimit: j['daily_limit'] as int,
        enabled: j['enabled'] as bool,
        skipped: [
          for (final s in j['skipped'] as List)
            (flatLabel: (s as Map)['flat_label'] as String, reason: s['reason'] as String)
        ],
      );
}

class BillEmailApi {
  final Dio? _given;
  BillEmailApi({Dio? dio}) : _given = dio;
  Dio get _dio => _given ?? ApiClient.instance;

  /// Sending and testing talk to Gmail while the request waits.
  static final _slow = Options(receiveTimeout: const Duration(seconds: 90));

  Future<BillEmailSettings> settings(String societyId) async => BillEmailSettings.fromJson(
      (await _dio.get('/billing/email-settings/$societyId')).data as Map<String, dynamic>);

  /// An empty password keeps the saved one.
  Future<void> saveSettings(String societyId,
          {required String gmailAddress,
          required String senderName,
          required String replyTo,
          required String appPassword,
          required bool isEnabled}) =>
      _dio.put('/billing/email-settings/$societyId', data: {
        'gmail_address': gmailAddress,
        'sender_name': senderName,
        'reply_to': replyTo.isEmpty ? null : replyTo,
        if (appPassword.isNotEmpty) 'app_password': appPassword,
        'is_enabled': isEnabled,
      });

  Future<void> removeSettings(String societyId) => _dio.delete('/billing/email-settings/$societyId');

  Future<({bool ok, String message})> testSettings(String societyId) async {
    final j = (await _dio.post('/billing/email-settings/$societyId/test', options: _slow)).data as Map;
    return (ok: j['ok'] as bool, message: j['message'] as String);
  }

  Future<List<BillEmailLog>> cycleLog(String cycleId) async => [
        for (final j in (await _dio.get('/billing/cycles/$cycleId/email-log')).data as List)
          BillEmailLog.fromJson(j as Map<String, dynamic>)
      ];

  Future<BulkEmailPreview> preview(String cycleId, {String? wingId}) async => BulkEmailPreview.fromJson(
      (await _dio.get('/billing/cycles/$cycleId/email-preview',
              queryParameters: {if (wingId != null) 'wing_id': wingId}))
          .data as Map<String, dynamic>);

  /// Queues the cycle's bills (or one wing's); returns how many were queued.
  Future<int> sendCycle(String cycleId, {String? wingId}) async =>
      ((await _dio.post('/billing/cycles/$cycleId/email', data: {'wing_id': wingId})).data as Map)['queued'] as int;

  Future<int> retryFailed(String cycleId, {String? wingId}) async =>
      ((await _dio.post('/billing/cycles/$cycleId/email/retry-failed', data: {'wing_id': wingId})).data
          as Map)['queued'] as int;

  /// The first send, or with [resendOf] and a [reason] a confirmed repeat.
  Future<BillEmailLog> send(String billId, {String? resendOf, String? reason}) async => BillEmailLog.fromJson(
      (await _dio.post('/billing/bills/$billId/email',
              data: {if (resendOf != null) ...{'resend_of': resendOf, 'reason': reason, 'confirm': true}},
              options: _slow))
          .data as Map<String, dynamic>);

  Future<BillEmailLog> retry(String logId) async => BillEmailLog.fromJson(
      (await _dio.post('/billing/email-logs/$logId/retry', options: _slow)).data as Map<String, dynamic>);

  /// Returns true if the address is still blocked by another resident's own opt-out.
  Future<bool> setOptOut(String residentId, bool optOut, {String? reason}) async {
    final j = (await _dio.put('/residents/$residentId/bill-email-preference',
            data: {'opt_out': optOut, 'reason': reason}))
        .data as Map;
    return j['address_still_blocked'] as bool? ?? false;
  }

  Future<void> setBillingRecipient(String residentId, bool value) =>
      _dio.put('/residents/$residentId/billing-recipient', data: {'is_billing_recipient': value});
}

final billEmailApiProvider = Provider<BillEmailApi>((ref) => BillEmailApi());

final billEmailSettingsProvider = FutureProvider.autoDispose
    .family<BillEmailSettings, String>((ref, societyId) => ref.watch(billEmailApiProvider).settings(societyId));

/// Asks again every few seconds while any mail of the cycle is still on its way.
final billEmailLogProvider = FutureProvider.autoDispose.family<List<BillEmailLog>, String>((ref, cycleId) async {
  Timer? again;
  var gone = false;
  ref.onDispose(() {
    gone = true;
    again?.cancel();
  });
  final rows = await ref.watch(billEmailApiProvider).cycleLog(cycleId);
  if (!gone && rows.any((r) => r.status == 'queued' || r.status == 'sending')) {
    again = Timer(const Duration(seconds: 5), ref.invalidateSelf);
  }
  return rows;
});
