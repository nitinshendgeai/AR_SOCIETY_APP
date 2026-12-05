import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:ar_society_app/features/cheque_register/data/cheque_api.dart';

final chequeApiProvider = Provider<ChequeApi>((_) => ChequeApi());

/// Key: (society id, direction, status filter, search).
final chequeRegisterProvider = FutureProvider.autoDispose.family<ChequeRegister, (String, String, String, String)>(
  (ref, k) => ref.watch(chequeApiProvider).register(k.$1, direction: k.$2, status: k.$3, search: k.$4),
);

final chequeBooksProvider = FutureProvider.autoDispose.family<List<ChequeBook>, String>(
  (ref, societyId) => ref.watch(chequeApiProvider).books(societyId),
);
