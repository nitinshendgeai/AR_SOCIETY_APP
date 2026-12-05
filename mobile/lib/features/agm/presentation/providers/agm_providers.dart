import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:ar_society_app/features/agm/data/agm_api.dart';
import 'package:ar_society_app/features/society_structure/presentation/providers/structure_providers.dart';

final agmApiProvider = Provider<AgmApi>((_) => AgmApi());

final agmRulesProvider = FutureProvider.autoDispose.family<AgmRules, String>(
  (ref, societyId) => ref.watch(agmApiProvider).rules(societyId),
);

final agmNoticesProvider = FutureProvider.autoDispose.family<List<IssuedNotice>, String>(
  (ref, meetingId) => ref.watch(agmApiProvider).notices(meetingId),
);

final agmProxiesProvider = FutureProvider.autoDispose.family<List<Proxy>, String>(
  (ref, meetingId) => ref.watch(agmApiProvider).proxies(meetingId),
);

final agmQuorumProvider = FutureProvider.autoDispose.family<Quorum, String>(
  (ref, meetingId) => ref.watch(agmApiProvider).quorum(meetingId),
);

/// (flat id, label) for every active flat, labelled the way the server labels them.
final agmFlatsProvider = Provider.autoDispose<AsyncValue<List<(String, String)>>>((ref) => ref.watch(flatsBySocietyProvider).whenData(
      (list) => [for (final f in list.where((f) => f.isActive)) (f.id, '${f.wingName ?? ''} ${f.flatNumber}'.trim())],
    ));
