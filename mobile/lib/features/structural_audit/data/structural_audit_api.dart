import 'package:dio/dio.dart';
import 'package:ar_society_app/core/api/api_client.dart';
import 'package:ar_society_app/features/share_register/data/share_register_api.dart' show apiDate;

DateTime? _date(Object? v) => v == null ? null : DateTime.tryParse(v.toString());
double _num(Object? v) => v == null ? 0 : double.tryParse(v.toString()) ?? 0;
double? _opt(Object? v) => v == null ? null : double.tryParse(v.toString());

/// (api value, label)
const kCategories = <(String, String)>[
  ('C1', 'C1: dangerous, to be vacated and pulled down'),
  ('C2A', 'C2A: unsafe, major repairs with the building vacated'),
  ('C2B', 'C2B: unsafe, major repairs without vacating'),
  ('C3', 'C3: only minor repairs needed'),
];

const kPriorities = <(String, String)>[
  ('immediate', 'Immediate'),
  ('high', 'High'),
  ('medium', 'Medium'),
  ('low', 'Low'),
];

const kRepairStatuses = <(String, String)>[
  ('open', 'Open'),
  ('in_progress', 'In progress'),
  ('done', 'Done'),
  ('cancelled', 'Cancelled'),
];

class Progress {
  final int total, done, percent;
  final double estimatedCost, actualCost;
  Progress.fromJson(Map<String, dynamic> j)
      : total = j['total'] as int? ?? 0,
        done = j['done'] as int? ?? 0,
        percent = j['percent'] as int? ?? 0,
        estimatedCost = _num(j['estimated_cost']),
        actualCost = _num(j['actual_cost']);
}

class Repair {
  final String id;
  final String description;
  final String? location;
  final String priority;
  final String priorityLabel;
  final double? estimatedCost;
  final double? actualCost;
  final DateTime? dueOn;
  final String status;
  final String statusLabel;
  final DateTime? doneOn;
  final String? note;
  final bool overdue;
  Repair.fromJson(Map<String, dynamic> j)
      : id = j['id'] as String,
        description = j['description'] as String,
        location = j['location'] as String?,
        priority = j['priority'] as String,
        priorityLabel = j['priority_label'] as String? ?? '',
        estimatedCost = _opt(j['estimated_cost']),
        actualCost = _opt(j['actual_cost']),
        dueOn = _date(j['due_on']),
        status = j['status'] as String,
        statusLabel = j['status_label'] as String? ?? '',
        doneOn = _date(j['done_on']),
        note = j['note'] as String?,
        overdue = j['overdue'] as bool? ?? false;
  bool get live => status == 'open' || status == 'in_progress';
}

class Audit {
  final String id;
  final String scope;
  final String status;
  final DateTime? scheduledFor;
  final String? auditorName;
  final String? auditorRegistration;
  final DateTime? auditedOn;
  final String? reportReference;
  final String? category;
  final String? categoryLabel;
  final int cycleYears;
  final DateTime? nextDueOn;
  final String dueStatus;
  final String? summary;
  final double? fee;
  final DateTime? presentedOn;
  final String? alert;
  final Progress progress;
  final List<Repair> repairs;
  Audit.fromJson(Map<String, dynamic> j)
      : id = j['id'] as String,
        scope = j['scope'] as String,
        status = j['status'] as String,
        scheduledFor = _date(j['scheduled_for']),
        auditorName = j['auditor_name'] as String?,
        auditorRegistration = j['auditor_registration'] as String?,
        auditedOn = _date(j['audited_on']),
        reportReference = j['report_reference'] as String?,
        category = j['category'] as String?,
        categoryLabel = j['category_label'] as String?,
        cycleYears = j['cycle_years'] as int? ?? 3,
        nextDueOn = _date(j['next_due_on']),
        dueStatus = j['due_status'] as String? ?? 'ok',
        summary = j['summary'] as String?,
        fee = _opt(j['fee']),
        presentedOn = _date(j['presented_on']),
        alert = j['alert'] as String?,
        progress = Progress.fromJson(j['progress'] as Map<String, dynamic>),
        repairs = [for (final a in j['actions'] as List) Repair.fromJson(a as Map<String, dynamic>)];
  bool get completed => status == 'completed';
}

/// A line of the audits list.
class AuditRow {
  final String id;
  final String scope;
  final String status;
  final DateTime? scheduledFor;
  final DateTime? auditedOn;
  final String? auditorName;
  final String? category;
  final DateTime? nextDueOn;
  final String dueStatus;
  final Progress progress;
  AuditRow.fromJson(Map<String, dynamic> j)
      : id = j['id'] as String,
        scope = j['scope'] as String,
        status = j['status'] as String,
        scheduledFor = _date(j['scheduled_for']),
        auditedOn = _date(j['audited_on']),
        auditorName = j['auditor_name'] as String?,
        category = j['category'] as String?,
        nextDueOn = _date(j['next_due_on']),
        dueStatus = j['due_status'] as String? ?? 'ok',
        progress = Progress.fromJson(j['progress'] as Map<String, dynamic>);
  bool get completed => status == 'completed';
}

class AuditSummary {
  final int audits;
  final String? latestCategory;
  final String? latestCategoryLabel;
  final DateTime? latestAuditedOn;
  final DateTime? nextDueOn;
  final String dueStatus;
  final int openActions, immediateOpen, overdueActions;
  final double remainingEstimate, spent;
  final String? alert;
  AuditSummary.fromJson(Map<String, dynamic> j)
      : audits = j['audits'] as int? ?? 0,
        latestCategory = j['latest_category'] as String?,
        latestCategoryLabel = j['latest_category_label'] as String?,
        latestAuditedOn = _date(j['latest_audited_on']),
        nextDueOn = _date(j['next_due_on']),
        dueStatus = j['due_status'] as String? ?? 'ok',
        openActions = j['open_actions'] as int? ?? 0,
        immediateOpen = j['immediate_open'] as int? ?? 0,
        overdueActions = j['overdue_actions'] as int? ?? 0,
        remainingEstimate = _num(j['remaining_estimate']),
        spent = _num(j['spent']),
        alert = j['alert'] as String?;
}

class StructuralAuditApi {
  final Dio _dio;
  StructuralAuditApi({Dio? dio}) : _dio = dio ?? ApiClient.instance;

  Audit _audit(Response r) => Audit.fromJson(r.data as Map<String, dynamic>);

  Future<List<AuditRow>> list(String societyId) async {
    final r = await _dio.get('/structural-audits/society/$societyId');
    return [for (final x in r.data as List) AuditRow.fromJson(x as Map<String, dynamic>)];
  }

  Future<AuditSummary> summary(String societyId) async =>
      AuditSummary.fromJson((await _dio.get('/structural-audits/summary/$societyId')).data as Map<String, dynamic>);

  Future<Audit> get(String id) async => _audit(await _dio.get('/structural-audits/$id'));

  Future<Audit> create(Map<String, dynamic> body) async => _audit(await _dio.post('/structural-audits', data: body));

  Future<Audit> update(String id, Map<String, dynamic> body) async => _audit(await _dio.put('/structural-audits/$id', data: body));

  Future<Audit> addRepair(String auditId, Map<String, dynamic> body) async =>
      _audit(await _dio.post('/structural-audits/$auditId/actions', data: body));

  Future<Audit> updateRepair(String repairId, Map<String, dynamic> body) async =>
      _audit(await _dio.patch('/structural-audits/actions/$repairId', data: body));
}

Map<String, dynamic> auditBody({
  required String scope,
  DateTime? scheduledFor,
  DateTime? auditedOn,
  String? auditorName,
  String? auditorRegistration,
  String? reportReference,
  String? category,
  required int cycleYears,
  String? summary,
  String? fee,
  DateTime? presentedOn,
}) =>
    {
      'scope': scope,
      if (scheduledFor != null) 'scheduled_for': apiDate(scheduledFor),
      if (auditedOn != null) 'audited_on': apiDate(auditedOn),
      if (auditorName != null) 'auditor_name': auditorName,
      if (auditorRegistration != null) 'auditor_registration': auditorRegistration,
      if (reportReference != null) 'report_reference': reportReference,
      if (category != null) 'category': category,
      'cycle_years': cycleYears,
      if (summary != null) 'summary': summary,
      if (fee != null) 'fee': fee,
      if (presentedOn != null) 'presented_on': apiDate(presentedOn),
    };
