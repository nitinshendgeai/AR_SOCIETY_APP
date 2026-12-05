import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:ar_society_app/features/transfers/data/transfers_api.dart';

final transfersApiProvider = Provider<TransfersApi>((_) => TransfersApi());

final transfersProvider = FutureProvider.autoDispose.family<List<TransferRow>, String>(
  (ref, societyId) => ref.watch(transfersApiProvider).list(societyId),
);

final transferSettingsProvider = FutureProvider.autoDispose.family<TransferSettings, String>(
  (ref, societyId) => ref.watch(transfersApiProvider).settings(societyId),
);
