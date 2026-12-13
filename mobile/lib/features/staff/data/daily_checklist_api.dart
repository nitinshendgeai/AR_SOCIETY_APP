import 'package:dio/dio.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:ar_society_app/core/api/api_client.dart';
import 'package:ar_society_app/core/utils/server_time.dart';

/// One line of a daily checklist, with whether this person has ticked it today.
class DailyItem {
  final String id, title;
  final String? description;
  final bool isRequired;
  final bool done;
  const DailyItem({required this.id, required this.title, this.description, this.isRequired = true, this.done = false});

  factory DailyItem.fromJson(Map<String, dynamic> j) => DailyItem(
        id: j['id'] as String,
        title: j['title'] as String,
        description: j['description'] as String?,
        isRequired: j['is_required'] as bool? ?? true,
        done: j['done'] as bool? ?? false,
      );
}

/// A checklist a manager made for one of this person's roles.
class DailyChecklist {
  final String id, name;
  final String? description;
  final List<DailyItem> items;
  const DailyChecklist({required this.id, required this.name, this.description, this.items = const []});

  int get doneCount => items.where((i) => i.done).length;

  factory DailyChecklist.fromJson(Map<String, dynamic> j) => DailyChecklist(
        id: j['id'] as String,
        name: j['name'] as String,
        description: j['description'] as String?,
        items: [for (final e in (j['items'] as List? ?? const [])) DailyItem.fromJson(e as Map<String, dynamic>)],
      );
}

/// A person a checklist can be given to by name.
class PersonChoice {
  final String id, name;
  final List<String> roles;
  const PersonChoice(this.id, this.name, [this.roles = const []]);
}

/// A role a daily checklist can be made for.
class RoleChoice {
  final String id, name;
  const RoleChoice(this.id, this.name);
}

/// One person's day against a daily checklist, for the manager.
class DailyPersonReport {
  final String name;
  final List<String> roles;
  final int doneCount, total;
  final List<({String title, bool done, DateTime? tickedAt})> items;
  const DailyPersonReport(
      {required this.name, required this.roles, required this.doneCount, required this.total, required this.items});

  factory DailyPersonReport.fromJson(Map<String, dynamic> j) => DailyPersonReport(
        name: j['name'] as String,
        roles: [for (final r in (j['roles'] as List? ?? const [])) r as String],
        doneCount: (j['done_count'] as num).toInt(),
        total: (j['total'] as num).toInt(),
        items: [
          for (final i in (j['items'] as List? ?? const []))
            (title: (i as Map)['title'] as String, done: i['done'] as bool, tickedAt: parseStampOrNull(i['ticked_at'])),
        ],
      );
}

/// `2026-12-13`: how a day is sent to the server.
String dayKey(DateTime d) =>
    '${d.year.toString().padLeft(4, '0')}-${d.month.toString().padLeft(2, '0')}-${d.day.toString().padLeft(2, '0')}';

class DailyChecklistApi {
  final Dio _dio;
  DailyChecklistApi({Dio? dio}) : _dio = dio ?? ApiClient.instance;

  /// The checklists with the ticks of [day] (default today). Any day but today is read-only on the server too.
  Future<List<DailyChecklist>> mine({DateTime? day}) async {
    final r = await _dio.get('/staff/daily-checklists/mine',
        queryParameters: {if (day != null) 'for_date': dayKey(day)});
    final list = (r.data as Map<String, dynamic>)['checklists'] as List? ?? const [];
    return [for (final e in list) DailyChecklist.fromJson(e as Map<String, dynamic>)];
  }

  Future<List<DailyPersonReport>> report(String templateId, DateTime day) async {
    final d = dayKey(day);
    final r = await _dio.get('/staff/daily-checklists/templates/$templateId/report', queryParameters: {'for_date': d});
    return [for (final e in (r.data as Map)['people'] as List) DailyPersonReport.fromJson(e as Map<String, dynamic>)];
  }

  Future<void> tick(String itemId, bool done) async {
    await _dio.post('/staff/daily-checklists/items/$itemId/tick', data: {'done': done});
  }

  Future<List<RoleChoice>> assignableRoles(String societyId) async {
    final r = await _dio.get('/staff/daily-checklists/roles/$societyId');
    return [for (final e in r.data as List) RoleChoice((e as Map)['id'] as String, e['name'] as String)];
  }

  Future<List<PersonChoice>> people(String societyId) async {
    final r = await _dio.get('/staff/daily-checklists/people/$societyId');
    return [
      for (final e in r.data as List)
        PersonChoice((e as Map)['id'] as String, e['name'] as String,
            [for (final x in (e['roles'] as List? ?? const [])) x as String]),
    ];
  }

  /// The roles and the named people a checklist was given to.
  Future<({Set<String> roleIds, Map<String, String> users})> assigneesOf(String templateId) async {
    final r = await _dio.get('/staff/daily-checklists/templates/$templateId/assignees');
    final m = r.data as Map<String, dynamic>;
    return (
      roleIds: {for (final e in m['roles'] as List) (e as Map)['id'] as String},
      users: {for (final e in m['users'] as List) (e as Map)['id'] as String: e['name'] as String},
    );
  }

  Future<void> setAssignees(String templateId, Iterable<String> roleIds, Iterable<String> userIds) async {
    await _dio.put('/staff/daily-checklists/templates/$templateId/assignees',
        data: {'role_ids': roleIds.toList(), 'user_ids': userIds.toList()});
  }

  Future<Set<String>> rolesOf(String templateId) async {
    final r = await _dio.get('/staff/daily-checklists/templates/$templateId/roles');
    return {for (final e in r.data as List) (e as Map)['id'] as String};
  }

  Future<void> setRoles(String templateId, Iterable<String> roleIds) async {
    await _dio.put('/staff/daily-checklists/templates/$templateId/roles', data: {'role_ids': roleIds.toList()});
  }
}

final dailyChecklistApiProvider = Provider<DailyChecklistApi>((_) => DailyChecklistApi());

/// The signed-in person's daily checklists with the ticks of a day (`null` = today; the key is `dayKey`).
/// Refresh with `ref.invalidate(myDailyChecklistsProvider)`, which refreshes every day.
final myDailyChecklistsProvider = FutureProvider.autoDispose.family<List<DailyChecklist>, String?>(
    (ref, day) => ref.watch(dailyChecklistApiProvider).mine(day: day == null ? null : DateTime.parse(day)));

final dailyReportProvider = FutureProvider.autoDispose.family<List<DailyPersonReport>, ({String id, DateTime day})>(
    (ref, a) => ref.watch(dailyChecklistApiProvider).report(a.id, a.day));
