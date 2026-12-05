import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:ar_society_app/features/payroll/data/payroll_api.dart';

final payrollApiProvider = Provider<PayrollApi>((_) => PayrollApi());

final payrollSettingsProvider = FutureProvider.autoDispose.family<PayrollSettings, String>(
  (ref, societyId) => ref.watch(payrollApiProvider).settings(societyId),
);

final payrollRunsProvider = FutureProvider.autoDispose.family<List<RunRow>, String>(
  (ref, societyId) => ref.watch(payrollApiProvider).runs(societyId),
);

final payrollAdvancesProvider = FutureProvider.autoDispose.family<List<Advance>, String>(
  (ref, societyId) => ref.watch(payrollApiProvider).advances(societyId),
);

final payrollRegisterProvider = FutureProvider.autoDispose.family<Register, String>(
  (ref, societyId) => ref.watch(payrollApiProvider).register(societyId),
);

final payrollRunProvider = FutureProvider.autoDispose.family<Run, String>(
  (ref, runId) => ref.watch(payrollApiProvider).run(runId),
);
