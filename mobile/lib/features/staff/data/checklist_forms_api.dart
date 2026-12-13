import 'package:dio/dio.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:intl/intl.dart';
import 'package:ar_society_app/core/api/api_client.dart';
import 'package:ar_society_app/core/utils/server_time.dart';

/// "5 Nov, 10:30 am" - when a form was last filled in.
String formStamp(DateTime d) => DateFormat('d MMM, h:mm a').format(d);

/// A checklist the manager set up as a floor-wise or common-area form, as the staff see it in My Duties.
class ChecklistFormInfo {
  final String templateId, name, scope, department;
  final String? description;
  final int itemCount, requiredCount, submittedToday;
  final DateTime? lastSubmittedAt;
  const ChecklistFormInfo({
    required this.templateId,
    required this.name,
    required this.scope,
    required this.department,
    this.description,
    this.itemCount = 0,
    this.requiredCount = 0,
    this.submittedToday = 0,
    this.lastSubmittedAt,
  });

  bool get isFloorWise => scope == 'floor';

  factory ChecklistFormInfo.fromJson(Map<String, dynamic> j) => ChecklistFormInfo(
        templateId: j['template_id'] as String,
        name: j['name'] as String,
        scope: j['scope'] as String,
        department: j['department'] as String? ?? '',
        description: j['description'] as String?,
        itemCount: (j['item_count'] as num?)?.toInt() ?? 0,
        requiredCount: (j['required_count'] as num?)?.toInt() ?? 0,
        submittedToday: (j['submitted_today'] as num?)?.toInt() ?? 0,
        lastSubmittedAt: parseStampOrNull(j['last_submitted_at']),
      );
}

/// A floor of a wing, or a common area, to fill a form for - with whether it was done today.
class FormTarget {
  final int? floorNumber;
  final String? areaId;
  final String name;
  final bool doneToday;
  final DateTime? lastSubmittedAt;
  final int? lastIssueCount;
  const FormTarget({
    this.floorNumber,
    this.areaId,
    required this.name,
    this.doneToday = false,
    this.lastSubmittedAt,
    this.lastIssueCount,
  });

  factory FormTarget.floor(Map<String, dynamic> j) => FormTarget(
        floorNumber: (j['floor_number'] as num).toInt(),
        name: j['name'] as String,
        doneToday: j['done_today'] as bool? ?? false,
        lastSubmittedAt: parseStampOrNull(j['last_submitted_at']),
        lastIssueCount: (j['last_issue_count'] as num?)?.toInt(),
      );

  factory FormTarget.area(Map<String, dynamic> j) => FormTarget(
        areaId: j['area_id'] as String,
        name: j['name'] as String,
        doneToday: j['done_today'] as bool? ?? false,
        lastSubmittedAt: parseStampOrNull(j['last_submitted_at']),
        lastIssueCount: (j['last_issue_count'] as num?)?.toInt(),
      );
}

class FormLine {
  final String itemId, title;
  final String? description, lastResult, lastNote;
  final bool isRequired;
  const FormLine({
    required this.itemId,
    required this.title,
    this.description,
    this.isRequired = true,
    this.lastResult,
    this.lastNote,
  });

  factory FormLine.fromJson(Map<String, dynamic> j) => FormLine(
        itemId: j['item_id'] as String,
        title: j['title'] as String,
        description: j['description'] as String?,
        isRequired: j['is_required'] as bool? ?? true,
        lastResult: j['last_result'] as String?,
        lastNote: j['last_note'] as String?,
      );
}

class FormSheet {
  final String name, target;
  final bool doneToday;
  final DateTime? lastSubmittedAt;
  final String? lastSubmittedBy;
  final List<FormLine> items;
  const FormSheet({
    required this.name,
    required this.target,
    this.doneToday = false,
    this.lastSubmittedAt,
    this.lastSubmittedBy,
    this.items = const [],
  });

  factory FormSheet.fromJson(Map<String, dynamic> j) => FormSheet(
        name: j['name'] as String,
        target: j['target'] as String,
        doneToday: j['done_today'] as bool? ?? false,
        lastSubmittedAt: parseStampOrNull(j['last_submitted_at']),
        lastSubmittedBy: j['last_submitted_by'] as String?,
        items: [for (final e in j['items'] as List) FormLine.fromJson(e as Map<String, dynamic>)],
      );
}

/// What was found and who recorded it; the issues come with their remarks.
class FormSubmissionInfo {
  final String target;
  final String? submittedBy, note;
  final DateTime? submittedAt;
  final int issueCount;
  final List<(String, String?)> issues;
  /// Every line as it was marked (`ok`, `issue` or `na`), so a past entry can be read in full.
  final List<({String title, String result, String? note})> lines;
  const FormSubmissionInfo({
    required this.target,
    this.submittedBy,
    this.submittedAt,
    this.issueCount = 0,
    this.note,
    this.issues = const [],
    this.lines = const [],
  });

  factory FormSubmissionInfo.fromJson(Map<String, dynamic> j) => FormSubmissionInfo(
        target: j['target'] as String? ?? '',
        submittedBy: j['submitted_by'] as String?,
        submittedAt: parseStampOrNull(j['submitted_at']),
        issueCount: (j['issue_count'] as num?)?.toInt() ?? 0,
        note: j['note'] as String?,
        issues: [
          for (final i in (j['issues'] as List? ?? const []))
            ((i as Map<String, dynamic>)['title'] as String, i['note'] as String?),
        ],
        lines: [
          for (final l in (j['lines'] as List? ?? const []))
            (title: (l as Map)['title'] as String, result: l['result'] as String, note: l['note'] as String?),
        ],
      );
}

class ChecklistFormsApi {
  final Dio _dio;
  ChecklistFormsApi({Dio? dio}) : _dio = dio ?? ApiClient.instance;

  Future<List<ChecklistFormInfo>> forms(String societyId) async {
    final r = await _dio.get('/staff/checklist-forms/$societyId');
    return [for (final e in r.data as List) ChecklistFormInfo.fromJson(e as Map<String, dynamic>)];
  }

  Future<List<FormTarget>> floors(String societyId, String templateId, String wingId) async {
    final r = await _dio.get('/staff/checklist-forms/$societyId/$templateId/floors', queryParameters: {'wing_id': wingId});
    return [for (final e in r.data as List) FormTarget.floor(e as Map<String, dynamic>)];
  }

  Future<List<FormTarget>> areas(String societyId, String templateId) async {
    final r = await _dio.get('/staff/checklist-forms/$societyId/$templateId/areas');
    return [for (final e in r.data as List) FormTarget.area(e as Map<String, dynamic>)];
  }

  Future<FormSheet> sheet(String societyId, String templateId, {String? wingId, int? floor, String? areaId}) async {
    final r = await _dio.get('/staff/checklist-forms/$societyId/$templateId/sheet', queryParameters: {
      if (wingId != null) 'wing_id': wingId,
      if (floor != null) 'floor_number': floor,
      if (areaId != null) 'area_id': areaId,
    });
    return FormSheet.fromJson(r.data as Map<String, dynamic>);
  }

  /// [results]: each `{item_id, result: ok|issue|na, note?}`. Returns how many issues were reported.
  Future<int> submit(String societyId, String templateId,
      {String? wingId, int? floor, String? areaId, required List<Map<String, dynamic>> results, String? note}) async {
    final r = await _dio.post('/staff/checklist-forms/$societyId/$templateId/submit', data: {
      if (wingId != null) 'wing_id': wingId,
      if (floor != null) 'floor_number': floor,
      if (areaId != null) 'area_id': areaId,
      'results': results,
      if (note != null && note.trim().isNotEmpty) 'note': note.trim(),
    });
    return (r.data as Map<String, dynamic>)['issues'] as int;
  }

  /// The latest entries, or with [day] only what was filled in that day.
  Future<List<FormSubmissionInfo>> history(String societyId, String templateId,
      {bool issuesOnly = false, DateTime? day}) async {
    final r = await _dio.get('/staff/checklist-forms/$societyId/$templateId/history', queryParameters: {
      'limit': day == null ? 30 : 200,
      if (issuesOnly) 'issues_only': true,
      if (day != null)
        'for_date': '${day.year.toString().padLeft(4, '0')}-${day.month.toString().padLeft(2, '0')}-${day.day.toString().padLeft(2, '0')}',
    });
    return [for (final e in r.data as List) FormSubmissionInfo.fromJson(e as Map<String, dynamic>)];
  }
}

final checklistFormsApiProvider = Provider<ChecklistFormsApi>((_) => ChecklistFormsApi());

final checklistFormsProvider = FutureProvider.autoDispose.family<List<ChecklistFormInfo>, String>(
  (ref, societyId) => ref.watch(checklistFormsApiProvider).forms(societyId),
);

typedef FormFloorsKey = ({String societyId, String templateId, String wingId});
final checklistFormFloorsProvider = FutureProvider.autoDispose.family<List<FormTarget>, FormFloorsKey>(
  (ref, k) => ref.watch(checklistFormsApiProvider).floors(k.societyId, k.templateId, k.wingId),
);

typedef FormKey = ({String societyId, String templateId});
final checklistFormAreasProvider = FutureProvider.autoDispose.family<List<FormTarget>, FormKey>(
  (ref, k) => ref.watch(checklistFormsApiProvider).areas(k.societyId, k.templateId),
);

final checklistFormHistoryProvider = FutureProvider.autoDispose.family<List<FormSubmissionInfo>, FormKey>(
  (ref, k) => ref.watch(checklistFormsApiProvider).history(k.societyId, k.templateId),
);

typedef FormDayKey = ({String societyId, String templateId, DateTime day});
final checklistFormDayProvider = FutureProvider.autoDispose.family<List<FormSubmissionInfo>, FormDayKey>(
  (ref, k) => ref.watch(checklistFormsApiProvider).history(k.societyId, k.templateId, day: k.day),
);
