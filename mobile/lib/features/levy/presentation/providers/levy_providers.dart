import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:ar_society_app/features/levy/data/levy_api.dart';

final levyApiProvider = Provider<LevyApi>((_) => LevyApi());

final levyPlansProvider = FutureProvider.autoDispose.family<List<PlanRow>, String>(
  (ref, societyId) => ref.watch(levyApiProvider).list(societyId),
);

final levyTrackingProvider = FutureProvider.autoDispose.family<LevyTracking, String>(
  (ref, planId) => ref.watch(levyApiProvider).tracking(planId),
);
