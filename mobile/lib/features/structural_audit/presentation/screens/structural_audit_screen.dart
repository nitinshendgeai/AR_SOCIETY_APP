import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:ar_society_app/core/api/api_client.dart';
import 'package:ar_society_app/core/layout/app_shell.dart' show isDesktopLayout;
import 'package:ar_society_app/core/layout/app_sheet.dart';
import 'package:ar_society_app/core/motion/loading.dart';
import 'package:ar_society_app/core/theme/app_theme.dart';
import 'package:ar_society_app/features/auth/presentation/providers/auth_provider.dart';
import 'package:ar_society_app/features/maintenance_billing/data/maintenance_billing_api.dart' show formatBillDate;
import 'package:ar_society_app/features/share_register/data/share_register_api.dart' show rupees;
import 'package:ar_society_app/features/structural_audit/data/structural_audit_api.dart';
import 'package:ar_society_app/features/structural_audit/presentation/providers/structural_audit_providers.dart';
import 'package:ar_society_app/features/structural_audit/presentation/widgets/audit_detail_sheet.dart';
import 'package:ar_society_app/features/structural_audit/presentation/widgets/audit_form_sheet.dart';
import 'package:ar_society_app/shared/widgets/app_data_table.dart' show HeaderActionButton, StatusPill;
import 'package:ar_society_app/shared/widgets/app_form.dart';
import 'package:ar_society_app/shared/widgets/app_widgets.dart';

/// Structural audits: when the next one is due, what the last report found, and the repairs it called for.
class StructuralAuditScreen extends ConsumerWidget {
  const StructuralAuditScreen({super.key});

  Future<void> _new(BuildContext context) async {
    final a = await showAppSheet<Audit>(context: context, builder: (_) => const AuditFormSheet());
    if (a != null && context.mounted) _open(context, a.id);
  }

  void _open(BuildContext context, String id) => showAppSheet(context: context, builder: (_) => AuditDetailSheet(auditId: id));

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final societyId = ref.watch(currentUserProvider)?.societyId;
    if (societyId == null) return const Scaffold(body: Center(child: Text('No society context')));
    final desktop = isDesktopLayout(context);
    final list = ref.watch(structuralAuditsProvider(societyId));
    final summary = ref.watch(structuralAuditSummaryProvider(societyId));

    return AppPage(
      title: 'Structural Audit',
      actions: [if (desktop) HeaderActionButton(icon: Icons.add_rounded, label: 'Add audit', onPressed: () => _new(context))],
      floatingActionButton: desktop
          ? null
          : FloatingActionButton.extended(onPressed: () => _new(context), icon: const Icon(Icons.add_rounded), label: const Text('Add audit')),
      body: RefreshIndicator(
        onRefresh: () async {
          ref.invalidate(structuralAuditsProvider(societyId));
          ref.invalidate(structuralAuditSummaryProvider(societyId));
        },
        child: list.when(
          loading: () => const SkeletonList(),
          error: (e, _) => ListView(children: [
            Padding(padding: const EdgeInsets.all(24), child: Text(friendlyErrorMessage(e), style: TextStyle(color: AppTheme.error))),
          ]),
          data: (audits) => ListView(
            padding: EdgeInsets.fromLTRB(desktop ? 24 : 16, 12, desktop ? 24 : 16, 96),
            children: [
              if (summary.valueOrNull case final s?) ...[
                if (s.alert != null)
                  Container(
                    margin: const EdgeInsets.only(bottom: 12),
                    padding: const EdgeInsets.all(12),
                    decoration: BoxDecoration(color: AppTheme.error.withValues(alpha: 0.1), borderRadius: BorderRadius.circular(10)),
                    child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
                      Icon(Icons.warning_amber_rounded, color: AppTheme.error, size: 20),
                      const SizedBox(width: 8),
                      Expanded(child: Text(s.alert!, style: TextStyle(fontSize: 13, color: AppTheme.error, fontWeight: FontWeight.w600))),
                    ]),
                  ),
                KpiGrid(cards: [
                  KpiCard(
                      icon: Icons.foundation_rounded,
                      label: 'Last report',
                      value: s.latestCategory ?? '-',
                      color: categoryColor(s.latestCategory),
                      note: s.latestAuditedOn == null ? 'No audit recorded' : formatBillDate(s.latestAuditedOn!)),
                  KpiCard(
                      icon: Icons.event_available_rounded,
                      label: 'Next audit',
                      value: s.nextDueOn == null ? '-' : formatBillDate(s.nextDueOn!),
                      color: dueColor(s.dueStatus),
                      note: s.nextDueOn == null ? null : dueLabel(s.dueStatus)),
                  KpiCard(
                      icon: Icons.construction_rounded,
                      label: 'Repairs open',
                      value: '${s.openActions}',
                      color: s.immediateOpen > 0 || s.overdueActions > 0 ? AppTheme.error : AppTheme.primary,
                      note: [
                        if (s.immediateOpen > 0) '${s.immediateOpen} immediate',
                        if (s.overdueActions > 0) '${s.overdueActions} overdue',
                      ].join(' · ')),
                  KpiCard(
                      icon: Icons.account_balance_wallet_outlined,
                      label: 'Still to spend',
                      value: rupees(s.remainingEstimate),
                      color: AppTheme.warning,
                      note: 'Spent ${rupees(s.spent)}'),
                ]),
                const SizedBox(height: 16),
              ],
              if (audits.isEmpty)
                const AppEmptyState(
                    icon: Icons.foundation_rounded,
                    title: 'No structural audits yet',
                    subtitle: 'Plan the next audit, or record a report you already have, then track the repairs it calls for.')
              else
                for (final a in audits)
                  Card(
                    margin: const EdgeInsets.only(bottom: 8),
                    child: InkWell(
                      borderRadius: BorderRadius.circular(12),
                      onTap: () => _open(context, a.id),
                      child: Padding(
                        padding: const EdgeInsets.all(14),
                        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                          Row(children: [
                            Expanded(child: Text(a.scope, style: const TextStyle(fontSize: 15, fontWeight: FontWeight.w700))),
                            if (a.category != null) ...[StatusPill(a.category!, categoryColor(a.category)), const SizedBox(width: 6)],
                            StatusPill(dueLabel(a.dueStatus), dueColor(a.dueStatus)),
                          ]),
                          const SizedBox(height: 4),
                          Text(
                              a.completed
                                  ? 'Audited ${formatBillDate(a.auditedOn!)}${a.auditorName != null ? ' by ${a.auditorName}' : ''}'
                                      '${a.nextDueOn != null ? ' · next due ${formatBillDate(a.nextDueOn!)}' : ''}'
                                  : 'Planned for ${a.scheduledFor == null ? '-' : formatBillDate(a.scheduledFor!)}',
                              style: TextStyle(fontSize: 13, color: AppTheme.textSecondary)),
                          if (a.progress.total > 0) ...[
                            const SizedBox(height: 8),
                            LinearProgressIndicator(value: a.progress.percent / 100, minHeight: 6, borderRadius: BorderRadius.circular(3)),
                            const SizedBox(height: 4),
                            Text('${a.progress.done} of ${a.progress.total} repairs done', style: TextStyle(fontSize: 12, color: AppTheme.textSecondary)),
                          ],
                        ]),
                      ),
                    ),
                  ),
            ],
          ),
        ),
      ),
    );
  }
}
