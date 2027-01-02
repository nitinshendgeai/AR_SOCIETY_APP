import 'package:dio/dio.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'package:ar_society_app/core/api/api_client.dart';

/// The kinds of request the Approvals page counts.
enum ApprovalKind { residentChanges, certificates, amenities, domesticHelp, shifting, attendance, leave, creditNotes }

class LeaveRequestItem {
  final String id, staffId, type, from, to;
  final int days;
  final String? reason;
  LeaveRequestItem.fromJson(Map<String, dynamic> j)
      : id = j['id'] as String,
        staffId = j['staff_id'] as String,
        type = j['leave_type'] as String,
        from = j['from_date'] as String,
        to = j['to_date'] as String,
        days = j['total_days'] as int,
        reason = j['reason'] as String?;
}

class ApprovalsApi {
  ApprovalsApi([Dio? dio]) : _dio = dio ?? ApiClient.instance;
  final Dio _dio;

  Future<List<Map<String, dynamic>>> _list(String path) async =>
      ((await _dio.get(path)).data as List).cast<Map<String, dynamic>>();

  /// How many requests of [kind] are waiting. Throws when it cannot be found out: never shown as "none".
  Future<int> waiting(ApprovalKind kind, String societyId) async {
    switch (kind) {
      case ApprovalKind.residentChanges:
        return (await _list('/residents/edit-requests/pending')).length +
            (await _list('/residents/family-requests/pending')).length;
      case ApprovalKind.certificates:
        return (await _list('/certificates/society/$societyId')).where((r) => r['status'] == 'pending').length;
      case ApprovalKind.amenities:
        return (await _list('/amenities/bookings/society/$societyId/pending')).length;
      case ApprovalKind.domesticHelp:
        return (await _list('/gate/help/society/$societyId')).where((r) => r['status'] == 'pending').length;
      case ApprovalKind.shifting:
        // only those this person may decide: never their own
        return (await _list('/shifting/requests/society/$societyId?status=submitted&limit=500'))
            .where((r) => r['can_decide'] == true)
            .length;
      case ApprovalKind.attendance:
        return (await _list('/staff/attendance/pending/supervisor/$societyId')).length +
            (await _list('/staff/attendance/pending-checkout/$societyId')).length;
      case ApprovalKind.leave:
        return (await _list('/staff/leaves/pending/$societyId')).length;
      case ApprovalKind.creditNotes:
        // only those this person may approve: never one they raised, or for their own flat
        return (await _list('/billing/credit-notes/society/$societyId?status=pending'))
            .where((r) => r['can_approve'] == true)
            .length;
    }
  }

  Future<List<LeaveRequestItem>> pendingLeaves(String societyId) async =>
      (await _list('/staff/leaves/pending/$societyId')).map(LeaveRequestItem.fromJson).toList();

  /// Staff names by staff id, for showing whose leave it is.
  Future<Map<String, String>> staffNames(String societyId) async => {
        for (final s in await _list('/staff/society/$societyId')) s['id'] as String: (s['full_name'] ?? '') as String,
      };

  Future<void> approveLeave(String id) => _dio.post('/staff/leaves/$id/approve', data: <String, dynamic>{});

  Future<void> rejectLeave(String id, String reason) => _dio.post('/staff/leaves/$id/reject', data: {'reason': reason});
}

final approvalsApiProvider = Provider<ApprovalsApi>((_) => ApprovalsApi());

final approvalCountProvider = FutureProvider.autoDispose.family<int, (ApprovalKind, String)>(
    (ref, key) => ref.watch(approvalsApiProvider).waiting(key.$1, key.$2));
