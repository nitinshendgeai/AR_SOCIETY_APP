import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:ar_society_app/features/share_register/data/share_register_api.dart';

final shareRegisterApiProvider = Provider<ShareRegisterApi>((_) => ShareRegisterApi());

final shareLedgerProvider = FutureProvider.autoDispose.family<ShareLedger, String>(
  (ref, societyId) => ref.watch(shareRegisterApiProvider).ledger(societyId),
);

final shareCertificatesProvider = FutureProvider.autoDispose.family<List<ShareCertificate>, String>(
  (ref, societyId) => ref.watch(shareRegisterApiProvider).certificates(societyId),
);

final shareNomineesProvider = FutureProvider.autoDispose.family<NomineeRegister, String>(
  (ref, societyId) => ref.watch(shareRegisterApiProvider).nominees(societyId),
);
