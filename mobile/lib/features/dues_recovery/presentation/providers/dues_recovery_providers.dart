import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:ar_society_app/features/dues_recovery/data/dues_recovery_api.dart';

final duesRecoveryApiProvider = Provider<DuesRecoveryApi>((_) => DuesRecoveryApi());

final duesOverviewProvider = FutureProvider.autoDispose.family<Overview, String>(
  (ref, societyId) => ref.watch(duesRecoveryApiProvider).overview(societyId),
);

/// Notices sent to one flat: key is (society id, flat id).
final flatNoticesProvider = FutureProvider.autoDispose.family<List<DuesNotice>, (String, String)>(
  (ref, k) => ref.watch(duesRecoveryApiProvider).notices(k.$1, k.$2),
);
