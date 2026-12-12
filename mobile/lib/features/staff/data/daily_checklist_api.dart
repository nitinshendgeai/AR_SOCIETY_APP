import 'package:dio/dio.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:ar_society_app/core/api/api_client.dart';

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

/// A role a daily checklist can be made for.
class RoleChoice {
  final String id, name;
  const RoleChoice(this.id, this.name);
}

class DailyChecklistApi {
  final Dio _dio;
  DailyChecklistApi({Dio? dio}) : _dio = dio ?? ApiClient.instance;

  Future<List<DailyChecklist>> mine() async {
    final r = await _dio.get('/staff/daily-checklists/mine');
    final list = (r.data as Map<String, dynamic>)['checklists'] as List? ?? const [];
    return [for (final e in list) DailyChecklist.fromJson(e as Map<String, dynamic>)];
  }

  Future<void> tick(String itemId, bool done) async {
    await _dio.post('/staff/daily-checklists/items/$itemId/tick', data: {'done': done});
  }

  Future<List<RoleChoice>> assignableRoles(String societyId) async {
    final r = await _dio.get('/staff/daily-checklists/roles/$societyId');
    return [for (final e in r.data as List) RoleChoice((e as Map)['id'] as String, e['name'] as String)];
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

/// The signed-in person's daily checklists (today's ticks included). Refresh with `ref.invalidate`.
final myDailyChecklistsProvider = FutureProvider.autoDispose<List<DailyChecklist>>(
    (ref) => ref.watch(dailyChecklistApiProvider).mine());
