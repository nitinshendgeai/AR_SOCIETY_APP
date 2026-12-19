import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:ar_society_app/core/api/api_client.dart';

/// How sure the app is that an entry is repeated: `confirmed` (strong evidence), `possible` (amount and date match),
/// `marked` (an administrator said so).
enum DuplicateLevel { possible, confirmed, marked }

DuplicateLevel? _level(Object? v) => switch (v) {
      'confirmed' => DuplicateLevel.confirmed,
      'possible' => DuplicateLevel.possible,
      'marked' => DuplicateLevel.marked,
      _ => null,
    };

/// One entry of a group: a payment received, a voucher, a vendor bill or a vendor payment.
class DuplicateEntry {
  final String type, id, number, label, date, amount, detail;
  final String? reference;
  DuplicateEntry.fromJson(Map<String, dynamic> j)
      : type = '${j['type']}',
        id = '${j['id']}',
        number = '${j['number'] ?? ''}',
        label = '${j['label'] ?? ''}',
        date = '${j['date'] ?? ''}',
        amount = '${j['amount'] ?? ''}',
        detail = '${j['detail'] ?? ''}',
        reference = j['reference'] as String?;
}

class DuplicateGroup {
  final String key, why;
  final DuplicateLevel level;
  final List<DuplicateEntry> entries;
  DuplicateGroup.fromJson(Map<String, dynamic> j)
      : key = '${j['key']}',
        why = '${j['why'] ?? ''}',
        level = _level(j['level']) ?? DuplicateLevel.possible,
        entries = [for (final e in (j['entries'] as List? ?? const [])) DuplicateEntry.fromJson(e as Map<String, dynamic>)];
}

/// Which entries to highlight in the registers and reports: `{type: {id: level}}`.
class DuplicateFlags {
  final Map<String, Map<String, DuplicateLevel>> _byType;
  const DuplicateFlags(this._byType);
  static const none = DuplicateFlags({});

  factory DuplicateFlags.fromJson(Map<String, dynamic> j) => DuplicateFlags({
        for (final t in j.entries)
          t.key: {
            for (final e in (t.value as Map).entries)
              if (_level(e.value) != null) '${e.key}': _level(e.value)!,
          },
      });

  DuplicateLevel? of(String type, String id) => _byType[type]?[id];
}

/// The highlight for one society. A failure here must never break the list that asks, so it falls back to "nothing
/// flagged" (the Duplicate Check screen itself reports errors).
final duplicateFlagsProvider = FutureProvider.autoDispose.family<DuplicateFlags, String>((ref, societyId) async {
  try {
    final r = await ApiClient.instance.get('/duplicates/$societyId/flags');
    return DuplicateFlags.fromJson(r.data as Map<String, dynamic>);
  } catch (_) {
    return DuplicateFlags.none;
  }
});

final duplicateGroupsProvider = FutureProvider.autoDispose.family<List<DuplicateGroup>, String>((ref, societyId) async {
  final r = await ApiClient.instance.get('/duplicates/$societyId');
  return [for (final g in ((r.data as Map)['groups'] as List? ?? const [])) DuplicateGroup.fromJson(g as Map<String, dynamic>)];
});

/// Administrator actions. Each throws on failure; the caller shows it.
class DuplicatesApi {
  const DuplicatesApi();

  Future<void> reverse(String societyId, DuplicateEntry e, String reason) => ApiClient.instance
      .post('/duplicates/$societyId/reverse', data: {'entity_type': e.type, 'entity_id': e.id, 'reason': reason});

  Future<void> notDuplicate(String societyId, DuplicateEntry e, String reason) => ApiClient.instance
      .post('/duplicates/$societyId/dismiss', data: {'entity_type': e.type, 'entity_id': e.id, 'reason': reason});

  Future<void> mark(String societyId, String type, String id, String reason, {String? duplicateOf}) =>
      ApiClient.instance.post('/duplicates/$societyId/mark', data: {
        'entity_type': type,
        'entity_id': id,
        'reason': reason,
        if (duplicateOf != null) 'duplicate_of_id': duplicateOf,
      });

  Future<void> unmark(String societyId, String type, String id) =>
      ApiClient.instance.post('/duplicates/$societyId/unmark', data: {'entity_type': type, 'entity_id': id});
}

const duplicatesApi = DuplicatesApi();
