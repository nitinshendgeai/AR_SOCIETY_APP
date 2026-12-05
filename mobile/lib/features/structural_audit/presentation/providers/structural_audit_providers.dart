import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:ar_society_app/features/structural_audit/data/structural_audit_api.dart';

final structuralAuditApiProvider = Provider<StructuralAuditApi>((_) => StructuralAuditApi());

final structuralAuditsProvider = FutureProvider.autoDispose.family<List<AuditRow>, String>(
  (ref, societyId) => ref.watch(structuralAuditApiProvider).list(societyId),
);

final structuralAuditSummaryProvider = FutureProvider.autoDispose.family<AuditSummary, String>(
  (ref, societyId) => ref.watch(structuralAuditApiProvider).summary(societyId),
);
