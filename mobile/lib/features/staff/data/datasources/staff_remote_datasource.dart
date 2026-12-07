import 'dart:convert';

import 'package:dio/dio.dart';
import 'package:flutter/foundation.dart';
import 'package:ar_society_app/core/api/api_client.dart';
import 'package:ar_society_app/features/staff/data/models/staff_models.dart';
import 'package:ar_society_app/features/staff/domain/entities/staff_entities.dart' show StandardChecklistEntity;

/// Calls FastAPI /staff/* and /handovers/* endpoints.
/// API prefix: /api/v1/staff and /api/v1/handovers
class StaffRemoteDataSource {
  final Dio _dio;
  StaffRemoteDataSource({Dio? dio}) : _dio = dio ?? ApiClient.instance;

  // ── Attendance ─────────────────────────────────────────────────────────────

  /// POST /staff/attendance/{staff_id}/checkin
  Future<AttendanceModel> checkIn(String staffId, {String? notes, Map<String, dynamic>? location}) async {
    final r = await _dio.post(
      '/staff/attendance/$staffId/checkin',
      data: {'notes': notes, if (location != null) 'location': location},
    );
    return AttendanceModel.fromJson(r.data as Map<String, dynamic>);
  }

  /// POST /staff/attendance/{staff_id}/checkout
  Future<AttendanceModel> checkOut(String staffId, {String? notes, Map<String, dynamic>? location}) async {
    final r = await _dio.post(
      '/staff/attendance/$staffId/checkout',
      data: {'notes': notes, if (location != null) 'location': location},
    );
    return AttendanceModel.fromJson(r.data as Map<String, dynamic>);
  }

  /// GET /staff/attendance/{staff_id}?skip=0&limit=30
  Future<List<AttendanceModel>> getAttendanceHistory(
    String staffId, {
    int skip = 0,
    int limit = 30,
  }) async {
    final r = await _dio.get(
      '/staff/attendance/$staffId',
      queryParameters: {'skip': skip, 'limit': limit},
    );
    return (r.data as List)
        .map((e) => AttendanceModel.fromJson(e as Map<String, dynamic>))
        .toList();
  }

  // ── Attendance Approval (supervisor/manager) ────────────────────────────────

  void _logApproval(String label, String method, String url, {int? status, Object? error, StackTrace? stack}) {
    // TEMP LOGGING — remove after approval screen diagnosis is complete
    if (error != null) {
      debugPrint('[APPROVAL] ✗ $label | $method $url | status=$status | error=$error');
      if (stack != null) debugPrint('[APPROVAL] stack: $stack');
    } else {
      debugPrint('[APPROVAL] ✓ $label | $method $url | status=$status');
    }
  }

  /// GET /staff/attendance/pending/supervisor/{society_id}
  Future<List<AttendanceModel>> getPendingAttendance(String societyId, {String? department}) async {
    final path = '/staff/attendance/pending/supervisor/$societyId';
    final qp   = department != null ? {'department': department} : null;
    debugPrint('[APPROVAL] → GET $path dept=$department societyId=$societyId');
    try {
      final r = await _dio.get(path, queryParameters: qp);
      _logApproval('getPendingAttendance', 'GET', path, status: r.statusCode);
      return (r.data as List)
          .map((e) => AttendanceModel.fromJson(e as Map<String, dynamic>))
          .toList();
    } catch (e, s) {
      final status = (e is DioException) ? e.response?.statusCode : null;
      _logApproval('getPendingAttendance', 'GET', path, status: status, error: e, stack: s);
      rethrow;
    }
  }

  /// GET /staff/attendance/pending-checkout/{society_id}
  Future<List<AttendanceModel>> getPendingCheckout(String societyId, {String? department}) async {
    final path = '/staff/attendance/pending-checkout/$societyId';
    final qp   = department != null ? {'department': department} : null;
    debugPrint('[APPROVAL] → GET $path dept=$department societyId=$societyId');
    try {
      final r = await _dio.get(path, queryParameters: qp);
      _logApproval('getPendingCheckout', 'GET', path, status: r.statusCode);
      return (r.data as List)
          .map((e) => AttendanceModel.fromJson(e as Map<String, dynamic>))
          .toList();
    } catch (e, s) {
      final status = (e is DioException) ? e.response?.statusCode : null;
      _logApproval('getPendingCheckout', 'GET', path, status: status, error: e, stack: s);
      rethrow;
    }
  }

  /// POST /staff/attendance/{attendance_id}/approve
  Future<AttendanceModel> approveAttendance(String attendanceId, {String? notes}) async {
    final r = await _dio.post(
      '/staff/attendance/$attendanceId/approve',
      data: {'notes': notes},
    );
    return AttendanceModel.fromJson(r.data as Map<String, dynamic>);
  }

  /// POST /staff/attendance/{attendance_id}/approve-checkout
  Future<AttendanceModel> approveCheckout(String attendanceId, {String? notes}) async {
    final r = await _dio.post(
      '/staff/attendance/$attendanceId/approve-checkout',
      data: {'notes': notes},
    );
    return AttendanceModel.fromJson(r.data as Map<String, dynamic>);
  }

  /// POST /staff/attendance/{attendance_id}/reject
  Future<AttendanceModel> rejectAttendance(String attendanceId, {String? reason}) async {
    final r = await _dio.post(
      '/staff/attendance/$attendanceId/reject',
      data: {'reason': reason},
    );
    return AttendanceModel.fromJson(r.data as Map<String, dynamic>);
  }

  /// POST /staff/attendance/{attendance_id}/reject-checkout
  Future<AttendanceModel> rejectCheckout(String attendanceId, {String? reason}) async {
    final r = await _dio.post(
      '/staff/attendance/$attendanceId/reject-checkout',
      data: {'reason': reason},
    );
    return AttendanceModel.fromJson(r.data as Map<String, dynamic>);
  }

  /// GET /staff/society/{society_id}/summary?att_date=
  Future<Map<String, dynamic>> getAttendanceSummary(String societyId, String date) async {
    final r = await _dio.get('/staff/society/$societyId/summary', queryParameters: {'att_date': date});
    return r.data as Map<String, dynamic>;
  }

  // ── Attendance Correction (payroll readiness) ───────────────────────────────

  /// POST /payroll/attendance-correction
  Future<AttendanceCorrectionModel> requestCorrection({
    required String societyId,
    required String staffId,
    required String attendanceId,
    required String correctionDate,
    required String reason,
    String? requestedStatus,
    String? requestedCheckIn,
    String? requestedCheckOut,
  }) async {
    final r = await _dio.post('/payroll/attendance-correction', data: {
      'society_id': societyId,
      'staff_id': staffId,
      'attendance_id': attendanceId,
      'correction_date': correctionDate,
      'reason': reason,
      if (requestedStatus != null) 'requested_status': requestedStatus,
      if (requestedCheckIn != null) 'requested_check_in': requestedCheckIn,
      if (requestedCheckOut != null) 'requested_check_out': requestedCheckOut,
    });
    return AttendanceCorrectionModel.fromJson(r.data as Map<String, dynamic>);
  }

  /// GET /payroll/attendance-correction/staff/{staff_id}
  Future<List<AttendanceCorrectionModel>> listCorrectionsByStaff(String staffId) async {
    final r = await _dio.get('/payroll/attendance-correction/staff/$staffId');
    return (r.data as List)
        .map((e) => AttendanceCorrectionModel.fromJson(e as Map<String, dynamic>))
        .toList();
  }

  /// GET /payroll/attendance-correction/society/{society_id}
  Future<List<AttendanceCorrectionModel>> listCorrectionsBySociety(
    String societyId, {
    String? status,
  }) async {
    final r = await _dio.get(
      '/payroll/attendance-correction/society/$societyId',
      queryParameters: status != null ? {'status': status} : null,
    );
    return (r.data as List)
        .map((e) => AttendanceCorrectionModel.fromJson(e as Map<String, dynamic>))
        .toList();
  }

  /// POST /payroll/attendance-correction/{id}/approve
  Future<AttendanceCorrectionModel> approveCorrection(String correctionId) async {
    final r = await _dio.post('/payroll/attendance-correction/$correctionId/approve');
    return AttendanceCorrectionModel.fromJson(r.data as Map<String, dynamic>);
  }

  /// POST /payroll/attendance-correction/{id}/reject
  Future<AttendanceCorrectionModel> rejectCorrection(String correctionId, String reason) async {
    final r = await _dio.post(
      '/payroll/attendance-correction/$correctionId/reject',
      data: {'reason': reason},
    );
    return AttendanceCorrectionModel.fromJson(r.data as Map<String, dynamic>);
  }

  // ── Staff CRUD ────────────────────────────────────────────────────────────

  /// GET /staff/{staff_id}
  Future<StaffModel> getStaff(String staffId) async {
    final r = await _dio.get('/staff/$staffId');
    return StaffModel.fromJson(r.data as Map<String, dynamic>);
  }

  /// GET /staff/by-user/{user_id}
  Future<StaffModel> getStaffByUser(String userId) async {
    final r = await _dio.get('/staff/by-user/$userId');
    return StaffModel.fromJson(r.data as Map<String, dynamic>);
  }

  /// GET /staff/society/{society_id}
  Future<List<StaffModel>> listStaff(String societyId, {String? department}) async {
    final r = await _dio.get(
      '/staff/society/$societyId',
      queryParameters: department != null ? {'department': department} : null,
    );
    return (r.data as List)
        .map((e) => StaffModel.fromJson(e as Map<String, dynamic>))
        .toList();
  }

  /// POST /staff/
  Future<StaffModel> createStaff(Map<String, dynamic> data) async {
    final r = await _dio.post('/staff/', data: data);
    return StaffModel.fromJson(r.data as Map<String, dynamic>);
  }

  /// PATCH /staff/{staff_id}
  Future<StaffModel> updateStaff(String staffId, Map<String, dynamic> data) async {
    final r = await _dio.patch('/staff/$staffId', data: data);
    return StaffModel.fromJson(r.data as Map<String, dynamic>);
  }

  /// POST /staff/{staff_id}/login: gives a staff member a login (email, else mobile number)
  Future<StaffModel> createStaffLogin(String staffId) async {
    final r = await _dio.post('/staff/$staffId/login');
    return StaffModel.fromJson(r.data as Map<String, dynamic>);
  }

  // ── Designations ─────────────────────────────────────────────────────────

  /// GET /staff/designations/{society_id}
  Future<List<DesignationModel>> listDesignations(String societyId) async {
    final r = await _dio.get('/staff/designations/$societyId');
    return (r.data as List)
        .map((e) => DesignationModel.fromJson(e as Map<String, dynamic>))
        .toList();
  }

  /// POST /staff/designations
  Future<DesignationModel> createDesignation({
    required String societyId,
    required String name,
    required String department,
    String? description,
  }) async {
    final r = await _dio.post('/staff/designations', data: {
      'society_id': societyId,
      'name': name,
      'department': department,
      if (description != null) 'description': description,
    });
    return DesignationModel.fromJson(r.data as Map<String, dynamic>);
  }

  // ── Shifts ────────────────────────────────────────────────────────────────

  /// GET /staff/shifts/{society_id}
  Future<List<ShiftModel>> listShifts(String societyId) async {
    final r = await _dio.get('/staff/shifts/$societyId');
    return (r.data as List)
        .map((e) => ShiftModel.fromJson(e as Map<String, dynamic>))
        .toList();
  }

  // ── Duties ─────────────────────────────────────────────────────────────────

  /// POST /staff/duties/plan — one duty for several staff over a range of
  /// days (every day, or only the chosen weekdays: 0 = Monday … 6 = Sunday).
  Future<DutyPlanResultModel> assignDutyPlan({
    required String societyId,
    required List<String> staffIds,
    required String dutyName,
    required String fromDate,
    String? toDate,
    List<int>? weekdays,
    String? description,
    String? location,
    String? startTime,
    String? endTime,
    String? checklistTemplateId,
  }) async {
    final r = await _dio.post('/staff/duties/plan', data: {
      'society_id': societyId,
      'staff_ids': staffIds,
      'duty_name': dutyName,
      'from_date': fromDate,
      if (toDate != null) 'to_date': toDate,
      if (weekdays != null && weekdays.isNotEmpty) 'weekdays': weekdays,
      if (description != null) 'description': description,
      if (location != null) 'location': location,
      if (startTime != null) 'start_time': startTime,
      if (endTime != null) 'end_time': endTime,
      if (checklistTemplateId != null) 'checklist_template_id': checklistTemplateId,
    });
    return DutyPlanResultModel.fromJson(r.data as Map<String, dynamic>);
  }

  /// POST /staff/duties/{id}/cancel — a duty nobody has started.
  Future<({int cancelled, int kept})> cancelDuty(String dutyId) async {
    final r = await _dio.post('/staff/duties/$dutyId/cancel');
    final j = r.data as Map<String, dynamic>;
    return (cancelled: j['cancelled'] as int? ?? 0, kept: j['kept'] as int? ?? 0);
  }

  /// POST /staff/duties/series/{id}/cancel — the rest of a plan, from [fromDate], for [staffId] or everyone in it.
  Future<({int cancelled, int kept})> cancelDutySeries(String seriesId, {String? fromDate, String? staffId}) async {
    final r = await _dio.post('/staff/duties/series/$seriesId/cancel', queryParameters: {
      if (fromDate != null) 'from_date': fromDate,
      if (staffId != null) 'staff_id': staffId,
    });
    final j = r.data as Map<String, dynamic>;
    return (cancelled: j['cancelled'] as int? ?? 0, kept: j['kept'] as int? ?? 0);
  }

  /// POST /staff/sheets/entry — a supervisor records a filled-in printed sheet.
  /// [duties] are `{duty_id, mark_complete, items: [{item_id, is_completed, notes}]}`.
  Future<void> enterPaperSheet({
    required String staffId,
    required String sheetDate,
    String? attendanceStatus,
    String? checkIn,
    String? checkOut,
    required List<Map<String, dynamic>> duties,
    String? notes,
  }) async {
    await _dio.post('/staff/sheets/entry', data: {
      'staff_id': staffId,
      'sheet_date': sheetDate,
      if (attendanceStatus != null) 'attendance_status': attendanceStatus,
      if (checkIn != null) 'check_in': checkIn,
      if (checkOut != null) 'check_out': checkOut,
      'duties': duties,
      if (notes != null) 'notes': notes,
    });
  }

  Future<Uint8List> _pdf(String path, Map<String, dynamic> query) async {
    try {
      final r = await _dio.get<List<int>>(path,
          queryParameters: query, options: Options(responseType: ResponseType.bytes));
      return Uint8List.fromList(r.data!);
    } on DioException catch (e) {
      // An error body arrives as bytes here; decode it so the server's reason is shown.
      final raw = e.response?.data;
      if (raw is List<int>) {
        try {
          final decoded = jsonDecode(utf8.decode(raw));
          throw DioException(
            requestOptions: e.requestOptions, type: e.type, error: e.error, message: e.message,
            response: Response(
                requestOptions: e.requestOptions, statusCode: e.response?.statusCode, data: decoded),
          );
        } on FormatException {
          // not JSON — fall through to the original error
        }
      }
      rethrow;
    }
  }

  /// The printable duty sheets (one page per staff member per day) for a society.
  /// [floors] prints the floor-wise housekeeping layout (every floor a row, one page per wing).
  Future<Uint8List> dutySheetsPdf(String societyId, String date,
          {String? toDate, String? department, bool floors = false}) =>
      _pdf('/staff/duties/sheet/society/$societyId', {
        'duty_date': date,
        if (toDate != null) 'to_date': toDate,
        if (department != null) 'department': department,
        if (floors) 'layout': 'floors',
      });

  /// One staff member's printable sheet.
  Future<Uint8List> staffSheetPdf(String staffId, String date, {String? toDate, bool floors = false}) =>
      _pdf('/staff/duties/sheet/staff/$staffId', {
        'duty_date': date,
        if (toDate != null) 'to_date': toDate,
        if (floors) 'layout': 'floors',
      });

  /// A checklist template as a blank sheet.
  Future<Uint8List> templateSheetPdf(String templateId, {bool floors = false}) =>
      _pdf('/staff/checklist-templates/$templateId/sheet', {if (floors) 'layout': 'floors'});

  /// A standard checklist (plumber, electrician, both) as a blank sheet, in Hindi ('hi') or English ('en').
  Future<Uint8List> standardSheetPdf(String societyId, String code, String lang) =>
      _pdf('/staff/checklist-templates/standard/$societyId/$code/sheet', {'lang': lang});

  /// GET /staff/duties/society/{society_id}?duty_date=
  Future<List<DutyModel>> getDailyDuties(String societyId, String date) async {
    final r = await _dio.get(
      '/staff/duties/society/$societyId',
      queryParameters: {'duty_date': date},
    );
    return (r.data as List)
        .map((e) => DutyModel.fromJson(e as Map<String, dynamic>))
        .toList();
  }

  // ── Complaint Assignment ───────────────────────────────────────────────────

  /// POST /staff/complaints/assign-department
  Future<Map<String, dynamic>> assignComplaintToDepartment({
    required String complaintId,
    required String department,
    String? notes,
  }) async {
    final r = await _dio.post('/staff/complaints/assign-department', data: {
      'complaint_id': complaintId,
      'department': department,
      if (notes != null) 'notes': notes,
    });
    return r.data as Map<String, dynamic>;
  }

  // ── Duties ─────────────────────────────────────────────────────────────────

  /// GET /staff/duties/me/{staff_id}
  Future<List<DutyModel>> getMyDuties(String staffId, {String? fromDate, String? toDate}) async {
    final r = await _dio.get('/staff/duties/me/$staffId', queryParameters: {
      if (fromDate != null) 'from_date': fromDate,
      if (toDate != null) 'to_date': toDate,
    });
    return (r.data as List)
        .map((e) => DutyModel.fromJson(e as Map<String, dynamic>))
        .toList();
  }

  /// POST /staff/duties/{duty_id}/complete
  Future<DutyModel> completeDuty(String dutyId) async {
    final r = await _dio.post('/staff/duties/$dutyId/complete');
    return DutyModel.fromJson(r.data as Map<String, dynamic>);
  }

  /// POST /staff/duties/{duty_id}/verify
  Future<DutyModel> verifyDuty(String dutyId, {String? notes}) async {
    final r = await _dio.post(
      '/staff/duties/$dutyId/verify',
      data: {if (notes != null) 'notes': notes},
    );
    return DutyModel.fromJson(r.data as Map<String, dynamic>);
  }

  // ── Duty checklist ───────────────────────────────────────────────────────────

  /// GET /staff/duties/{duty_id}/checklist
  Future<List<DutyChecklistItemModel>> getDutyChecklist(String dutyId) async {
    final r = await _dio.get('/staff/duties/$dutyId/checklist');
    return (r.data as List)
        .map((e) => DutyChecklistItemModel.fromJson(e as Map<String, dynamic>))
        .toList();
  }

  /// POST /staff/duties/{duty_id}/checklist/{item_id}/complete
  Future<DutyChecklistItemModel> completeChecklistItem(
      String dutyId, String itemId, {required bool isCompleted, String? notes}) async {
    final r = await _dio.post('/staff/duties/$dutyId/checklist/$itemId/complete', data: {
      'is_completed': isCompleted,
      if (notes != null) 'notes': notes,
    });
    return DutyChecklistItemModel.fromJson(r.data as Map<String, dynamic>);
  }

  // ── Checklist templates ───────────────────────────────────────────────────────

  /// POST /staff/checklist-templates
  Future<ChecklistTemplateModel> createChecklistTemplate({
    required String societyId,
    required String department,
    required String name,
    String? description,
    String scope = 'duty',
    required List<Map<String, dynamic>> items,
  }) async {
    final r = await _dio.post('/staff/checklist-templates', data: {
      'society_id': societyId,
      'department': department,
      'name': name,
      if (description != null) 'description': description,
      'scope': scope,
      'items': items,
    });
    return ChecklistTemplateModel.fromJson(r.data as Map<String, dynamic>);
  }

  /// GET /staff/checklist-templates/society/{society_id}
  Future<List<ChecklistTemplateModel>> listChecklistTemplates(
      String societyId, {String? department}) async {
    final r = await _dio.get('/staff/checklist-templates/society/$societyId',
        queryParameters: {if (department != null) 'department': department});
    return (r.data as List)
        .map((e) => ChecklistTemplateModel.fromJson(e as Map<String, dynamic>))
        .toList();
  }

  /// GET /staff/checklist-templates/standard/{society_id}
  Future<List<StandardChecklistEntity>> standardChecklists(String societyId) async {
    final r = await _dio.get('/staff/checklist-templates/standard/$societyId');
    return (r.data as List)
        .map((e) => StandardChecklistEntity.fromJson(e as Map<String, dynamic>))
        .toList();
  }

  /// POST /staff/checklist-templates/standard/{society_id}
  Future<List<ChecklistTemplateModel>> addStandardChecklists(
      String societyId, List<String> codes) async {
    final r = await _dio.post('/staff/checklist-templates/standard/$societyId', data: {'codes': codes});
    return (r.data as List)
        .map((e) => ChecklistTemplateModel.fromJson(e as Map<String, dynamic>))
        .toList();
  }

  /// PATCH /staff/checklist-templates/{template_id}
  Future<ChecklistTemplateModel> updateChecklistTemplate(
    String templateId, {
    String? name,
    String? description,
    String? department,
    String? scope,
    List<Map<String, dynamic>>? items,
  }) async {
    final r = await _dio.patch('/staff/checklist-templates/$templateId', data: {
      if (name != null) 'name': name,
      if (description != null) 'description': description,
      if (department != null) 'department': department,
      if (scope != null) 'scope': scope,
      if (items != null) 'items': items,
    });
    return ChecklistTemplateModel.fromJson(r.data as Map<String, dynamic>);
  }

  /// DELETE /staff/checklist-templates/{template_id}
  Future<void> deleteChecklistTemplate(String templateId) async {
    await _dio.delete('/staff/checklist-templates/$templateId');
  }

  // ── Handovers ──────────────────────────────────────────────────────────────

  /// POST /handovers/
  Future<HandoverModel> createHandover({
    required String societyId,
    String? outgoingStaffId,
    String? incomingStaffId,
    String? area,
    required String summary,
    required List<Map<String, dynamic>> items,
  }) async {
    final r = await _dio.post('/handovers/', data: {
      'society_id': societyId,
      if (outgoingStaffId != null) 'outgoing_staff_id': outgoingStaffId,
      if (incomingStaffId != null) 'incoming_staff_id': incomingStaffId,
      if (area != null) 'area': area,
      'summary': summary,
      'items': items,
    });
    return HandoverModel.fromJson(r.data as Map<String, dynamic>);
  }

  /// POST /handovers/{id}/submit
  Future<HandoverModel> submitHandover(String handoverId) async {
    final r = await _dio.post('/handovers/$handoverId/submit');
    return HandoverModel.fromJson(r.data as Map<String, dynamic>);
  }

  /// POST /handovers/{id}/accept
  Future<HandoverModel> acceptHandover(String handoverId, {String? notes}) async {
    final r = await _dio.post(
      '/handovers/$handoverId/accept',
      data: {'notes': notes},
    );
    return HandoverModel.fromJson(r.data as Map<String, dynamic>);
  }

  /// POST /handovers/{id}/dispute
  Future<HandoverModel> disputeHandover(String handoverId, String reason) async {
    final r = await _dio.post(
      '/handovers/$handoverId/dispute',
      data: {'reason': reason},
    );
    return HandoverModel.fromJson(r.data as Map<String, dynamic>);
  }

  /// GET /handovers/pending/{staff_id}
  Future<List<HandoverModel>> getPendingHandovers(String staffId) async {
    final r = await _dio.get('/handovers/pending/$staffId');
    return (r.data as List)
        .map((e) => HandoverModel.fromJson(e as Map<String, dynamic>))
        .toList();
  }

  /// GET /handovers/staff/{staff_id}/history
  Future<List<HandoverModel>> getHandoverHistory(String staffId) async {
    final r = await _dio.get('/handovers/staff/$staffId/history');
    return (r.data as List)
        .map((e) => HandoverModel.fromJson(e as Map<String, dynamic>))
        .toList();
  }

  /// GET /handovers/{id}
  Future<HandoverModel> getHandover(String handoverId) async {
    final r = await _dio.get('/handovers/$handoverId');
    return HandoverModel.fromJson(r.data as Map<String, dynamic>);
  }

  // ── User account management (staff login) ─────────────────────────────────

  /// GET /users/{user_id}
  Future<Map<String, dynamic>> getUserById(String userId) async {
    final r = await _dio.get('/users/$userId');
    return r.data as Map<String, dynamic>;
  }

  /// POST /users/{user_id}/reset-password
  Future<String> resetUserPassword(String userId) async {
    final r = await _dio.post('/users/$userId/reset-password');
    return (r.data as Map<String, dynamic>)['temporary_password'] as String;
  }

  /// PATCH /users/{user_id} with status: "active" | "suspended"
  Future<void> setUserStatus(String userId, String status) async {
    await _dio.patch('/users/$userId', data: {'status': status});
  }
}
