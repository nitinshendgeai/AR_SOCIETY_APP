import 'package:ar_society_app/features/staff/domain/entities/attendance_geo.dart';

// ── Designation entity ────────────────────────────────────────────────────────

class DesignationEntity {
  final String id;
  final String societyId;
  final String name;
  final String department;
  final String? description;

  const DesignationEntity({
    required this.id,
    required this.societyId,
    required this.name,
    required this.department,
    this.description,
  });
}

// ── Shift entity ──────────────────────────────────────────────────────────────

class ShiftEntity {
  final String id;
  final String societyId;
  final String name;
  final String shiftType;
  final String startTime;
  final String endTime;
  final bool isOvernight;

  const ShiftEntity({
    required this.id,
    required this.societyId,
    required this.name,
    required this.shiftType,
    required this.startTime,
    required this.endTime,
    this.isOvernight = false,
  });
}

// ── Staff entity ──────────────────────────────────────────────────────────────

class StaffEntity {
  final String id;
  final String societyId;
  final String employeeCode;
  final String fullName;
  final String mobile;
  final String department;
  final String status;
  final String? shiftId;
  final String? userId;
  final String? reportingManagerId;
  final String? email;
  final String? joiningDate;
  final String? designationId;
  final String? designationName;
  final String? reportingManagerName;
  final String? tempPassword;
  final String? loginMessage;
  final String? address;
  final String? notes;
  final String? photoUrl;
  final String? emergencyContactName;
  final String? emergencyContactPhone;

  const StaffEntity({
    required this.id,
    required this.societyId,
    required this.employeeCode,
    required this.fullName,
    required this.mobile,
    required this.department,
    required this.status,
    this.shiftId,
    this.userId,
    this.reportingManagerId,
    this.email,
    this.joiningDate,
    this.designationId,
    this.designationName,
    this.reportingManagerName,
    this.tempPassword,
    this.loginMessage,
    this.address,
    this.notes,
    this.photoUrl,
    this.emergencyContactName,
    this.emergencyContactPhone,
  });

  String get departmentLabel {
    switch (department.toLowerCase()) {
      case 'security':     return 'Security';
      case 'housekeeping': return 'Housekeeping';
      case 'technical':    return 'Technical';
      case 'gym':          return 'Gym';
      case 'maintenance':  return 'Maintenance';
      case 'electrical':   return 'Electrical';
      case 'plumbing':     return 'Plumbing';
      case 'gardening':    return 'Gardening';
      case 'amenities':    return 'Amenities';
      case 'admin':        return 'Administration';
      default:             return department;
    }
  }
}

// ── Attendance status ─────────────────────────────────────────────────────────

enum AttendanceStatus {
  present,
  absent,
  halfDay,
  leave,
  overtime,
  offDuty;

  String get label {
    switch (this) {
      case AttendanceStatus.present:   return 'Present';
      case AttendanceStatus.absent:    return 'Absent';
      case AttendanceStatus.halfDay:   return 'Half Day';
      case AttendanceStatus.leave:     return 'On Leave';
      case AttendanceStatus.overtime:  return 'Overtime';
      case AttendanceStatus.offDuty:   return 'Off Duty';
    }
  }

  static AttendanceStatus fromString(String s) {
    switch (s.toLowerCase()) {
      case 'present':   return AttendanceStatus.present;
      case 'absent':    return AttendanceStatus.absent;
      case 'half_day':  return AttendanceStatus.halfDay;
      case 'leave':     return AttendanceStatus.leave;
      case 'overtime':  return AttendanceStatus.overtime;
      default:          return AttendanceStatus.offDuty;
    }
  }

  /// Backend wire value, needed when sending a requested status back
  /// (e.g. on an attendance correction request).
  String get value {
    switch (this) {
      case AttendanceStatus.present:  return 'present';
      case AttendanceStatus.absent:   return 'absent';
      case AttendanceStatus.halfDay:  return 'half_day';
      case AttendanceStatus.leave:    return 'leave';
      case AttendanceStatus.overtime: return 'overtime';
      case AttendanceStatus.offDuty:  return 'off_duty';
    }
  }
}

// ── Attendance entity ─────────────────────────────────────────────────────────

class AttendanceEntity {
  final String id;
  final String staffId;
  final String societyId;
  final String attendanceDate;
  final AttendanceStatus status;
  final DateTime? checkInTime;
  final DateTime? checkOutTime;
  final double? workingHours;
  final double? overtimeHours;
  final bool isManualEntry;
  final bool isApproved;
  final bool isCheckoutApproved;
  final String? notes;
  final String? staffName;

  /// Where the phone was at check-in and check-out, when the society checks location.
  final AttendanceGeoResult? geoIn, geoOut;

  const AttendanceEntity({
    required this.id,
    required this.staffId,
    required this.societyId,
    required this.attendanceDate,
    required this.status,
    this.checkInTime,
    this.checkOutTime,
    this.workingHours,
    this.overtimeHours,
    this.isManualEntry = false,
    this.isApproved = false,
    this.isCheckoutApproved = false,
    this.notes,
    this.staffName,
    this.geoIn,
    this.geoOut,
  });

  bool get isCheckedIn  => checkInTime != null;
  bool get isCheckedOut => checkOutTime != null;
  bool get isComplete   => isCheckedIn && isCheckedOut;
  bool get needsCheckinApproval  => isCheckedIn && !isApproved;
  bool get needsCheckoutApproval => isCheckedOut && !isCheckoutApproved;
}

// ── Attendance correction ─────────────────────────────────────────────────────

enum CorrectionStatus {
  pending,
  approved,
  rejected;

  String get label {
    switch (this) {
      case CorrectionStatus.pending:  return 'Pending';
      case CorrectionStatus.approved: return 'Approved';
      case CorrectionStatus.rejected: return 'Rejected';
    }
  }

  static CorrectionStatus fromString(String s) {
    switch (s.toLowerCase()) {
      case 'approved': return CorrectionStatus.approved;
      case 'rejected': return CorrectionStatus.rejected;
      default:         return CorrectionStatus.pending;
    }
  }
}

class AttendanceCorrectionEntity {
  final String id;
  final String societyId;
  final String staffId;
  final String? staffName;
  final String attendanceId;
  final String correctionDate;
  final String? originalStatus;
  final String? requestedStatus;
  final String? originalCheckIn;
  final String? requestedCheckIn;
  final String? originalCheckOut;
  final String? requestedCheckOut;
  final String reason;
  final CorrectionStatus status;
  final String? rejectionReason;
  final DateTime createdAt;

  const AttendanceCorrectionEntity({
    required this.id,
    required this.societyId,
    required this.staffId,
    this.staffName,
    required this.attendanceId,
    required this.correctionDate,
    this.originalStatus,
    this.requestedStatus,
    this.originalCheckIn,
    this.requestedCheckIn,
    this.originalCheckOut,
    this.requestedCheckOut,
    required this.reason,
    required this.status,
    this.rejectionReason,
    required this.createdAt,
  });

  bool get isPending => status == CorrectionStatus.pending;
}

// ── Duty entity ───────────────────────────────────────────────────────────────

class DutyEntity {
  final String id;
  final String staffId;
  final String societyId;
  final String dutyName;
  final String? description;
  final String? location;
  final String dutyDate;
  final String? startTime;
  final String? endTime;
  final bool isCompleted;
  final bool isRecurring;
  final DateTime? completedAt;
  final String? verifiedBy;
  final DateTime? verifiedAt;
  final String? notes;
  final String? checklistTemplateId;
  final String? seriesId;
  /// "app" when the staff member completed it, "paper" when a supervisor
  /// entered it from the printed sheet.
  final String? completionSource;
  final List<DutyChecklistItemEntity> checklistItems;

  const DutyEntity({
    required this.id,
    required this.staffId,
    required this.societyId,
    required this.dutyName,
    this.description,
    this.location,
    required this.dutyDate,
    this.startTime,
    this.endTime,
    required this.isCompleted,
    this.isRecurring = false,
    this.completedAt,
    this.verifiedBy,
    this.verifiedAt,
    this.notes,
    this.checklistTemplateId,
    this.seriesId,
    this.completionSource,
    this.checklistItems = const [],
  });

  bool get completedFromPaper => completionSource == 'paper';

  /// Completed but not yet verified by a supervisor — see
  /// StaffService.verify_duty() on the backend.
  bool get isVerified => verifiedAt != null;
  bool get needsVerification => isCompleted && !isVerified;

  /// Required checklist items that still need to be checked off before the
  /// backend will accept a complete-duty request — mirrors
  /// StaffService.complete_duty()'s validation so the UI can show the same
  /// gate before the user even taps "Complete".
  List<DutyChecklistItemEntity> get incompleteRequiredItems =>
      checklistItems.where((i) => i.isRequired && !i.isCompleted).toList();
  bool get canComplete => incompleteRequiredItems.isEmpty;
}

// ── Duty checklist item (a duty's snapshot of a checklist template item) ──────

class DutyChecklistItemEntity {
  final String id;
  final String dutyId;
  final String? templateItemId;
  final int sequence;
  final String title;
  final String? description;
  final bool isRequired;
  final bool isCompleted;
  final DateTime? completedAt;
  final String? notes;
  final bool enteredFromPaper;

  const DutyChecklistItemEntity({
    required this.id,
    required this.dutyId,
    this.templateItemId,
    this.sequence = 0,
    required this.title,
    this.description,
    this.isRequired = true,
    this.isCompleted = false,
    this.completedAt,
    this.notes,
    this.enteredFromPaper = false,
  });
}

// ── Duty plan (one duty for several staff over several days) ─────────────────

class DutyPlanSkipEntity {
  final String staffId;
  final String staffName;
  final String dutyDate;
  final String reason;
  const DutyPlanSkipEntity({
    required this.staffId, required this.staffName, required this.dutyDate, required this.reason,
  });
}

class DutyPlanResultEntity {
  final int created;
  final String? firstDate;
  final String? lastDate;
  final List<DutyPlanSkipEntity> skipped;
  const DutyPlanResultEntity({
    required this.created, this.firstDate, this.lastDate, this.skipped = const [],
  });
}

// ── Checklist templates (reusable, department-scoped duty checklists) ────────

class ChecklistTemplateItemEntity {
  final String id;
  final String templateId;
  final int sequence;
  final String title;
  final String? description;
  final bool isRequired;

  const ChecklistTemplateItemEntity({
    required this.id,
    required this.templateId,
    this.sequence = 0,
    required this.title,
    this.description,
    this.isRequired = true,
  });
}

class ChecklistTemplateEntity {
  final String id;
  final String societyId;
  final String department;
  final String name;
  final String? description;
  final List<ChecklistTemplateItemEntity> items;

  /// How it is used: `duty` (assigned as a duty and ticked there), `floor` (a form filled in per wing and floor)
  /// or `common` (a form filled in per common area).
  final String scope;

  const ChecklistTemplateEntity({
    required this.id,
    required this.societyId,
    required this.department,
    required this.name,
    this.description,
    this.items = const [],
    this.scope = 'duty',
  });

  bool get isForm => scope == 'floor' || scope == 'common';

  /// A checklist for a role's home screen, ticked daily (never assigned as a duty).
  bool get isDaily => scope == 'daily';
}

/// The ways a checklist can be filled in: (api value, label, explanation).
const kChecklistScopes = <(String, String, String)>[
  ('duty', 'As a duty', 'Assign it to staff for a day; they tick it on their duty.'),
  ('floor', 'Floor-wise form', 'Staff pick a wing and a floor and fill the form for that floor.'),
  ('common', 'Common-area form', 'Staff pick a common area (parking, lobby, gym ...) and fill the form for it.'),
  ('daily', 'Daily checklist for a role', 'Shows on the home screen of everyone with the roles you choose, every day. Each person ticks it for themselves.'),
];

String checklistScopeLabel(String scope) =>
    kChecklistScopes.firstWhere((s) => s.$1 == scope, orElse: () => kChecklistScopes.first).$2;

/// A ready-made checklist the society can add to its own templates (plumber, electrician, both).
class StandardChecklistEntity {
  final String code;
  final String department;
  final String name;
  final String description;
  final int itemCount;
  final int requiredCount;
  final bool alreadyAdded;
  final List<ChecklistTemplateItemEntity> items;

  const StandardChecklistEntity({
    required this.code,
    required this.department,
    required this.name,
    this.description = '',
    this.itemCount = 0,
    this.requiredCount = 0,
    this.alreadyAdded = false,
    this.items = const [],
  });

  factory StandardChecklistEntity.fromJson(Map<String, dynamic> j) {
    final rows = (j['items'] as List<dynamic>? ?? const []);
    return StandardChecklistEntity(
      code: j['code'] as String,
      department: j['department'] as String,
      name: j['name'] as String,
      description: (j['description'] as String?) ?? '',
      itemCount: (j['item_count'] as num?)?.toInt() ?? rows.length,
      requiredCount: (j['required_count'] as num?)?.toInt() ?? 0,
      alreadyAdded: (j['already_added'] as bool?) ?? false,
      items: [
        for (var i = 0; i < rows.length; i++)
          ChecklistTemplateItemEntity(
            id: '$i',
            templateId: j['code'] as String,
            sequence: i,
            title: (rows[i] as Map<String, dynamic>)['title'] as String,
            description: (rows[i] as Map<String, dynamic>)['description'] as String?,
            isRequired: ((rows[i] as Map<String, dynamic>)['is_required'] as bool?) ?? true,
          ),
      ],
    );
  }
}

// ── Handover status ───────────────────────────────────────────────────────────

enum HandoverStatus {
  draft,
  submitted,
  accepted,
  disputed,
  verified,
  closed;

  String get label {
    switch (this) {
      case HandoverStatus.draft:     return 'Draft';
      case HandoverStatus.submitted: return 'Pending Acceptance';
      case HandoverStatus.accepted:  return 'Accepted';
      case HandoverStatus.disputed:  return 'Disputed';
      case HandoverStatus.verified:  return 'Verified';
      case HandoverStatus.closed:    return 'Closed';
    }
  }

  static HandoverStatus fromString(String s) {
    switch (s.toLowerCase()) {
      case 'submitted': return HandoverStatus.submitted;
      case 'accepted':  return HandoverStatus.accepted;
      case 'disputed':  return HandoverStatus.disputed;
      case 'verified':  return HandoverStatus.verified;
      case 'closed':    return HandoverStatus.closed;
      default:          return HandoverStatus.draft;
    }
  }
}

// ── Handover entity ───────────────────────────────────────────────────────────

class HandoverItemEntity {
  final String id;
  final String itemType;
  final String title;
  final String? description;
  final bool isUrgent;
  final bool isResolved;
  final bool acknowledged;
  final int? quantity;

  const HandoverItemEntity({
    required this.id,
    required this.itemType,
    required this.title,
    this.description,
    this.isUrgent = false,
    this.isResolved = false,
    this.acknowledged = false,
    this.quantity,
  });
}

class HandoverEntity {
  final String id;
  final String societyId;
  final String? outgoingStaffId;
  final String? incomingStaffId;
  final String? area;
  final String summary;
  final HandoverStatus status;
  final List<HandoverItemEntity> items;
  final String? acceptanceNotes;
  final String? disputeReason;
  final DateTime? acceptedAt;
  final DateTime createdAt;

  const HandoverEntity({
    required this.id,
    required this.societyId,
    this.outgoingStaffId,
    this.incomingStaffId,
    this.area,
    required this.summary,
    required this.status,
    required this.items,
    this.acceptanceNotes,
    this.disputeReason,
    this.acceptedAt,
    required this.createdAt,
  });

  bool get isPendingMyAction => status == HandoverStatus.submitted;
}
