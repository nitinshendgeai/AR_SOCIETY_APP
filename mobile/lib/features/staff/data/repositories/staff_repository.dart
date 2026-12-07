import 'package:ar_society_app/features/staff/domain/entities/attendance_geo.dart';
import 'dart:typed_data';

import 'package:dio/dio.dart';
import 'package:ar_society_app/core/api/api_client.dart';
import 'package:ar_society_app/features/staff/data/datasources/staff_remote_datasource.dart';
import 'package:ar_society_app/features/staff/domain/entities/staff_entities.dart';

// ── Result type ───────────────────────────────────────────────────────────────

sealed class StaffResult<T> {}

class StaffSuccess<T> extends StaffResult<T> {
  final T data;
  StaffSuccess(this.data);
}

class StaffFailure<T> extends StaffResult<T> {
  final String message;
  final int? statusCode;
  StaffFailure(this.message, {this.statusCode});
}

// ── Repository ────────────────────────────────────────────────────────────────

class StaffRepository {
  final StaffRemoteDataSource _ds;
  StaffRepository({StaffRemoteDataSource? ds})
      : _ds = ds ?? StaffRemoteDataSource();

  StaffResult<T> _handle<T>(Object e) {
    if (e is DioException) {
      final code = e.response?.statusCode;
      // Map backend-specific codes to friendly messages
      if (code == 409) {
        final detail = (e.response?.data as Map?)?['detail']?.toString() ?? '';
        return StaffFailure(detail.isNotEmpty ? detail : 'Action not allowed in current state', statusCode: 409);
      }
      return StaffFailure(parseApiError(e), statusCode: code);
    }
    return StaffFailure('Unexpected error: $e');
  }

  // ── Staff CRUD ─────────────────────────────────────────────────────────────

  Future<StaffResult<StaffEntity>> getStaff(String staffId) async {
    try {
      final m = await _ds.getStaff(staffId);
      return StaffSuccess(m.toEntity());
    } catch (e) { return _handle(e); }
  }

  Future<StaffResult<StaffEntity>> getStaffByUser(String userId) async {
    try {
      final m = await _ds.getStaffByUser(userId);
      return StaffSuccess(m.toEntity());
    } catch (e) { return _handle(e); }
  }

  Future<StaffResult<List<StaffEntity>>> listStaff(String societyId, {String? department}) async {
    try {
      final list = await _ds.listStaff(societyId, department: department);
      return StaffSuccess(list.map((m) => m.toEntity()).toList());
    } catch (e) { return _handle(e); }
  }

  Future<StaffResult<StaffEntity>> createStaff(Map<String, dynamic> data) async {
    try {
      final m = await _ds.createStaff(data);
      return StaffSuccess(m.toEntity());
    } catch (e) { return _handle(e); }
  }

  Future<StaffResult<StaffEntity>> updateStaff(String staffId, Map<String, dynamic> data) async {
    try {
      final m = await _ds.updateStaff(staffId, data);
      return StaffSuccess(m.toEntity());
    } catch (e) { return _handle(e); }
  }

  Future<StaffResult<StaffEntity>> createStaffLogin(String staffId) async {
    try {
      final m = await _ds.createStaffLogin(staffId);
      return StaffSuccess(m.toEntity());
    } catch (e) { return _handle(e); }
  }

  // ── Designations & Shifts ──────────────────────────────────────────────────

  Future<StaffResult<List<DesignationEntity>>> listDesignations(String societyId) async {
    try {
      final list = await _ds.listDesignations(societyId);
      return StaffSuccess(list.map((m) => m.toEntity()).toList());
    } catch (e) { return _handle(e); }
  }

  Future<StaffResult<DesignationEntity>> createDesignation({
    required String societyId,
    required String name,
    required String department,
    String? description,
  }) async {
    try {
      final m = await _ds.createDesignation(
        societyId: societyId, name: name, department: department,
        description: description,
      );
      return StaffSuccess(m.toEntity());
    } catch (e) { return _handle(e); }
  }

  Future<StaffResult<List<ShiftEntity>>> listShifts(String societyId) async {
    try {
      final list = await _ds.listShifts(societyId);
      return StaffSuccess(list.map((m) => m.toEntity()).toList());
    } catch (e) { return _handle(e); }
  }

  // ── Attendance ─────────────────────────────────────────────────────────────

  Future<StaffResult<AttendanceEntity>> checkIn(String staffId, {String? notes, GeoReading? location}) async {
    try {
      final m = await _ds.checkIn(staffId, notes: notes, location: location?.toJson());
      return StaffSuccess(m.toEntity());
    } catch (e) { return _handle(e); }
  }

  Future<StaffResult<AttendanceEntity>> checkOut(String staffId, {String? notes, GeoReading? location}) async {
    try {
      final m = await _ds.checkOut(staffId, notes: notes, location: location?.toJson());
      return StaffSuccess(m.toEntity());
    } catch (e) { return _handle(e); }
  }

  Future<StaffResult<List<AttendanceEntity>>> getAttendanceHistory(
    String staffId, {int skip = 0, int limit = 30}
  ) async {
    try {
      final list = await _ds.getAttendanceHistory(staffId, skip: skip, limit: limit);
      return StaffSuccess(list.map((m) => m.toEntity()).toList());
    } catch (e) { return _handle(e); }
  }

  Future<StaffResult<List<AttendanceEntity>>> getPendingAttendance(
    String societyId, {String? department}
  ) async {
    try {
      final list = await _ds.getPendingAttendance(societyId, department: department);
      return StaffSuccess(list.map((m) => m.toEntity()).toList());
    } catch (e) { return _handle(e); }
  }

  Future<StaffResult<List<AttendanceEntity>>> getPendingCheckout(
    String societyId, {String? department}
  ) async {
    try {
      final list = await _ds.getPendingCheckout(societyId, department: department);
      return StaffSuccess(list.map((m) => m.toEntity()).toList());
    } catch (e) { return _handle(e); }
  }

  Future<StaffResult<AttendanceEntity>> approveAttendance(String attendanceId, {String? notes}) async {
    try {
      final m = await _ds.approveAttendance(attendanceId, notes: notes);
      return StaffSuccess(m.toEntity());
    } catch (e) { return _handle(e); }
  }

  Future<StaffResult<AttendanceEntity>> approveCheckout(String attendanceId, {String? notes}) async {
    try {
      final m = await _ds.approveCheckout(attendanceId, notes: notes);
      return StaffSuccess(m.toEntity());
    } catch (e) { return _handle(e); }
  }

  Future<StaffResult<AttendanceEntity>> rejectAttendance(String attendanceId, {String? reason}) async {
    try {
      final m = await _ds.rejectAttendance(attendanceId, reason: reason);
      return StaffSuccess(m.toEntity());
    } catch (e) { return _handle(e); }
  }

  Future<StaffResult<AttendanceEntity>> rejectCheckout(String attendanceId, {String? reason}) async {
    try {
      final m = await _ds.rejectCheckout(attendanceId, reason: reason);
      return StaffSuccess(m.toEntity());
    } catch (e) { return _handle(e); }
  }

  Future<StaffResult<Map<String, dynamic>>> getAttendanceSummary(String societyId, String date) async {
    try {
      final data = await _ds.getAttendanceSummary(societyId, date);
      return StaffSuccess(data);
    } catch (e) { return _handle(e); }
  }

  // ── Attendance Correction ──────────────────────────────────────────────────

  Future<StaffResult<AttendanceCorrectionEntity>> requestCorrection({
    required String societyId,
    required String staffId,
    required String attendanceId,
    required String correctionDate,
    required String reason,
    String? requestedStatus,
    String? requestedCheckIn,
    String? requestedCheckOut,
  }) async {
    try {
      final m = await _ds.requestCorrection(
        societyId: societyId, staffId: staffId, attendanceId: attendanceId,
        correctionDate: correctionDate, reason: reason,
        requestedStatus: requestedStatus,
        requestedCheckIn: requestedCheckIn,
        requestedCheckOut: requestedCheckOut,
      );
      return StaffSuccess(m.toEntity());
    } catch (e) { return _handle(e); }
  }

  Future<StaffResult<List<AttendanceCorrectionEntity>>> listCorrectionsByStaff(String staffId) async {
    try {
      final list = await _ds.listCorrectionsByStaff(staffId);
      return StaffSuccess(list.map((m) => m.toEntity()).toList());
    } catch (e) { return _handle(e); }
  }

  Future<StaffResult<List<AttendanceCorrectionEntity>>> listCorrectionsBySociety(
    String societyId, {String? status}
  ) async {
    try {
      final list = await _ds.listCorrectionsBySociety(societyId, status: status);
      return StaffSuccess(list.map((m) => m.toEntity()).toList());
    } catch (e) { return _handle(e); }
  }

  Future<StaffResult<AttendanceCorrectionEntity>> approveCorrection(String correctionId) async {
    try {
      final m = await _ds.approveCorrection(correctionId);
      return StaffSuccess(m.toEntity());
    } catch (e) { return _handle(e); }
  }

  Future<StaffResult<AttendanceCorrectionEntity>> rejectCorrection(String correctionId, String reason) async {
    try {
      final m = await _ds.rejectCorrection(correctionId, reason);
      return StaffSuccess(m.toEntity());
    } catch (e) { return _handle(e); }
  }

  // ── Duties ─────────────────────────────────────────────────────────────────

  Future<StaffResult<List<DutyEntity>>> getMyDuties(String staffId, {String? fromDate, String? toDate}) async {
    try {
      final list = await _ds.getMyDuties(staffId, fromDate: fromDate, toDate: toDate);
      return StaffSuccess(list.map((m) => m.toEntity()).toList());
    } catch (e) { return _handle(e); }
  }

  Future<StaffResult<DutyEntity>> completeDuty(String dutyId) async {
    try {
      final m = await _ds.completeDuty(dutyId);
      return StaffSuccess(m.toEntity());
    } catch (e) { return _handle(e); }
  }

  Future<StaffResult<DutyEntity>> verifyDuty(String dutyId, {String? notes}) async {
    try {
      final m = await _ds.verifyDuty(dutyId, notes: notes);
      return StaffSuccess(m.toEntity());
    } catch (e) { return _handle(e); }
  }

  Future<StaffResult<DutyPlanResultEntity>> assignDutyPlan({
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
    try {
      final m = await _ds.assignDutyPlan(
        societyId: societyId, staffIds: staffIds, dutyName: dutyName, fromDate: fromDate,
        toDate: toDate, weekdays: weekdays, description: description, location: location,
        startTime: startTime, endTime: endTime, checklistTemplateId: checklistTemplateId,
      );
      return StaffSuccess(m.toEntity());
    } catch (e) { return _handle(e); }
  }

  Future<StaffResult<({int cancelled, int kept})>> cancelDuty(String dutyId) async {
    try {
      return StaffSuccess(await _ds.cancelDuty(dutyId));
    } catch (e) { return _handle(e); }
  }

  Future<StaffResult<({int cancelled, int kept})>> cancelDutySeries(String seriesId,
      {String? fromDate, String? staffId}) async {
    try {
      return StaffSuccess(await _ds.cancelDutySeries(seriesId, fromDate: fromDate, staffId: staffId));
    } catch (e) { return _handle(e); }
  }

  Future<StaffResult<bool>> enterPaperSheet({
    required String staffId,
    required String sheetDate,
    String? attendanceStatus,
    String? checkIn,
    String? checkOut,
    required List<Map<String, dynamic>> duties,
  }) async {
    try {
      await _ds.enterPaperSheet(
        staffId: staffId, sheetDate: sheetDate, attendanceStatus: attendanceStatus,
        checkIn: checkIn, checkOut: checkOut, duties: duties,
      );
      return StaffSuccess(true);
    } catch (e) { return _handle(e); }
  }

  Future<StaffResult<Uint8List>> dutySheetsPdf(String societyId, String date,
      {String? toDate, String? department, bool floors = false}) async {
    try {
      return StaffSuccess(
          await _ds.dutySheetsPdf(societyId, date, toDate: toDate, department: department, floors: floors));
    } catch (e) { return _handle(e); }
  }

  Future<StaffResult<Uint8List>> staffSheetPdf(String staffId, String date,
      {String? toDate, bool floors = false}) async {
    try {
      return StaffSuccess(await _ds.staffSheetPdf(staffId, date, toDate: toDate, floors: floors));
    } catch (e) { return _handle(e); }
  }

  Future<StaffResult<Uint8List>> templateSheetPdf(String templateId, {bool floors = false}) async {
    try {
      return StaffSuccess(await _ds.templateSheetPdf(templateId, floors: floors));
    } catch (e) { return _handle(e); }
  }

  Future<StaffResult<Uint8List>> standardSheetPdf(String societyId, String code, String lang) async {
    try {
      return StaffSuccess(await _ds.standardSheetPdf(societyId, code, lang));
    } catch (e) { return _handle(e); }
  }

  // ── Duty checklist ───────────────────────────────────────────────────────────

  Future<StaffResult<List<DutyChecklistItemEntity>>> getDutyChecklist(String dutyId) async {
    try {
      final list = await _ds.getDutyChecklist(dutyId);
      return StaffSuccess(list.map((m) => m.toEntity()).toList());
    } catch (e) { return _handle(e); }
  }

  Future<StaffResult<DutyChecklistItemEntity>> completeChecklistItem(
      String dutyId, String itemId, {required bool isCompleted, String? notes}) async {
    try {
      final m = await _ds.completeChecklistItem(dutyId, itemId, isCompleted: isCompleted, notes: notes);
      return StaffSuccess(m.toEntity());
    } catch (e) { return _handle(e); }
  }

  // ── Checklist templates ───────────────────────────────────────────────────────

  Future<StaffResult<ChecklistTemplateEntity>> createChecklistTemplate({
    required String societyId,
    required String department,
    required String name,
    String? description,
    String scope = 'duty',
    required List<Map<String, dynamic>> items,
  }) async {
    try {
      final m = await _ds.createChecklistTemplate(
        societyId: societyId, department: department, name: name,
        description: description, scope: scope, items: items,
      );
      return StaffSuccess(m.toEntity());
    } catch (e) { return _handle(e); }
  }

  Future<StaffResult<List<ChecklistTemplateEntity>>> listChecklistTemplates(
      String societyId, {String? department}) async {
    try {
      final list = await _ds.listChecklistTemplates(societyId, department: department);
      return StaffSuccess(list.map((m) => m.toEntity()).toList());
    } catch (e) { return _handle(e); }
  }

  Future<StaffResult<List<StandardChecklistEntity>>> standardChecklists(String societyId) async {
    try {
      return StaffSuccess(await _ds.standardChecklists(societyId));
    } catch (e) { return _handle(e); }
  }

  Future<StaffResult<List<ChecklistTemplateEntity>>> addStandardChecklists(
      String societyId, List<String> codes) async {
    try {
      final list = await _ds.addStandardChecklists(societyId, codes);
      return StaffSuccess(list.map((m) => m.toEntity()).toList());
    } catch (e) { return _handle(e); }
  }

  Future<StaffResult<ChecklistTemplateEntity>> updateChecklistTemplate(
    String templateId, {
    String? name,
    String? description,
    String? department,
    String? scope,
    List<Map<String, dynamic>>? items,
  }) async {
    try {
      final m = await _ds.updateChecklistTemplate(
        templateId, name: name, description: description,
        department: department, scope: scope, items: items,
      );
      return StaffSuccess(m.toEntity());
    } catch (e) { return _handle(e); }
  }

  Future<StaffResult<void>> deleteChecklistTemplate(String templateId) async {
    try {
      await _ds.deleteChecklistTemplate(templateId);
      return StaffSuccess(null);
    } catch (e) { return _handle(e); }
  }

  Future<StaffResult<List<DutyEntity>>> getDailyDuties(String societyId, String date) async {
    try {
      final list = await _ds.getDailyDuties(societyId, date);
      return StaffSuccess(list.map((m) => m.toEntity()).toList());
    } catch (e) { return _handle(e); }
  }

  Future<StaffResult<Map<String, dynamic>>> assignComplaintToDepartment({
    required String complaintId,
    required String department,
    String? notes,
  }) async {
    try {
      final data = await _ds.assignComplaintToDepartment(
        complaintId: complaintId, department: department, notes: notes);
      return StaffSuccess(data);
    } catch (e) { return _handle(e); }
  }

  // ── Handovers ──────────────────────────────────────────────────────────────

  Future<StaffResult<HandoverEntity>> createHandover({
    required String societyId,
    String? outgoingStaffId,
    String? incomingStaffId,
    String? area,
    required String summary,
    required List<Map<String, dynamic>> items,
  }) async {
    try {
      final m = await _ds.createHandover(
        societyId: societyId,
        outgoingStaffId: outgoingStaffId,
        incomingStaffId: incomingStaffId,
        area: area,
        summary: summary,
        items: items,
      );
      return StaffSuccess(m.toEntity());
    } catch (e) { return _handle(e); }
  }

  Future<StaffResult<HandoverEntity>> submitHandover(String id) async {
    try {
      return StaffSuccess((await _ds.submitHandover(id)).toEntity());
    } catch (e) { return _handle(e); }
  }

  Future<StaffResult<HandoverEntity>> acceptHandover(String id, {String? notes}) async {
    try {
      return StaffSuccess((await _ds.acceptHandover(id, notes: notes)).toEntity());
    } catch (e) { return _handle(e); }
  }

  Future<StaffResult<HandoverEntity>> disputeHandover(String id, String reason) async {
    try {
      return StaffSuccess((await _ds.disputeHandover(id, reason)).toEntity());
    } catch (e) { return _handle(e); }
  }

  Future<StaffResult<List<HandoverEntity>>> getPendingHandovers(String staffId) async {
    try {
      final list = await _ds.getPendingHandovers(staffId);
      return StaffSuccess(list.map((m) => m.toEntity()).toList());
    } catch (e) { return _handle(e); }
  }

  Future<StaffResult<List<HandoverEntity>>> getHandoverHistory(String staffId) async {
    try {
      final list = await _ds.getHandoverHistory(staffId);
      return StaffSuccess(list.map((m) => m.toEntity()).toList());
    } catch (e) { return _handle(e); }
  }

  // ── User account management ────────────────────────────────────────────────

  Future<StaffResult<Map<String, dynamic>>> getUserById(String userId) async {
    try {
      return StaffSuccess(await _ds.getUserById(userId));
    } catch (e) { return _handle(e); }
  }

  Future<StaffResult<String>> resetStaffPassword(String userId) async {
    try {
      return StaffSuccess(await _ds.resetUserPassword(userId));
    } catch (e) { return _handle(e); }
  }

  Future<StaffResult<bool>> setStaffLoginStatus(String userId, {required bool active}) async {
    try {
      await _ds.setUserStatus(userId, active ? 'active' : 'suspended');
      return StaffSuccess(true);
    } catch (e) { return _handle(e); }
  }
}
