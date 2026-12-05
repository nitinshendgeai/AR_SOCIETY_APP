import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:ar_society_app/features/fd_register/data/fd_api.dart';

final fdApiProvider = Provider<FdApi>((_) => FdApi());

/// Key: (society id, 'open' for the deposits held or '' for all).
final fdRegisterProvider = FutureProvider.autoDispose.family<FdRegister, (String, String)>(
  (ref, k) => ref.watch(fdApiProvider).register(k.$1, status: k.$2),
);

final fdLadderProvider = FutureProvider.autoDispose.family<List<LadderBucket>, String>(
  (ref, societyId) => ref.watch(fdApiProvider).ladder(societyId),
);
