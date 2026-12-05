import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:ar_society_app/core/api/api_client.dart';
import 'package:ar_society_app/core/layout/app_sheet.dart';
import 'package:ar_society_app/core/theme/app_theme.dart';
import 'package:ar_society_app/features/maintenance_billing/data/maintenance_billing_api.dart' show formatBillDate;
import 'package:ar_society_app/features/maintenance_billing/presentation/widgets/billing_sheet_frame.dart';
import 'package:ar_society_app/features/share_register/data/share_register_api.dart' show rupees;
import 'package:ar_society_app/features/structural_audit/data/structural_audit_api.dart';
import 'package:ar_society_app/features/structural_audit/presentation/providers/structural_audit_providers.dart';
import 'package:ar_society_app/features/structural_audit/presentation/widgets/audit_form_sheet.dart';
import 'package:ar_society_app/features/structural_audit/presentation/widgets/repair_sheet.dart';
import 'package:ar_society_app/shared/widgets/app_data_table.dart' show StatusPill;
import 'package:ar_society_app/shared/widgets/app_widgets.dart';

Color categoryColor(String? c) => switch (c) {
      'C1' || 'C2A' => AppTheme.error,
      'C2B' => AppTheme.warning,
      'C3' => AppTheme.success,
      _ => AppTheme.textSecondary,
    };

Color dueColor(String s) => switch (s) {
      'overdue' => AppTheme.error,
      'due_soon' => AppTheme.warning,
      'upcoming' => AppTheme.primary,
      _ => AppTheme.success,
    };

String dueLabel(String s) => switch (s) {
      'overdue' => 'Overdue',
      'due_soon' => 'Due soon',
      'upcoming' => 'Planned',
      _ => 'Up to date',
    };

Color _priorityColor(String p) => switch (p) {
      'immediate' => AppTheme.error,
      'high' => AppTheme.warning,
      'medium' => AppTheme.primary,
      _ => AppTheme.textSecondary,
    };

/// One audit: the report, and the repairs it calls for with their progress.
class AuditDetailSheet extends ConsumerStatefulWidget {
  final String auditId;
  const AuditDetailSheet({super.key, required this.auditId});

  @override
  ConsumerState<AuditDetailSheet> createState() => _AuditDetailSheetState();
}

class _AuditDetailSheetState extends ConsumerState<AuditDetailSheet> {
  Audit? _audit;
  Object? _error;

  @override
  void initState() {
    super.initState();
    ref.read(structuralAuditApiProvider).get(widget.auditId).then((a) {
      if (mounted) setState(() => _audit = a);
    }).catchError((Object e) {
      if (mounted) setState(() => _error = e);
    });
  }

  Future<void> _edit(Audit a) async {
    final saved = await showAppSheet<Audit>(context: context, builder: (_) => AuditFormSheet(audit: a));
    if (saved != null) setState(() => _audit = saved);
  }

  Future<void> _repair(Audit a, [Repair? r]) async {
    final saved = await showAppSheet<Audit>(context: context, builder: (_) => RepairSheet(auditId: a.id, repair: r));
    if (saved != null) setState(() => _audit = saved);
  }

  Widget _fact(String label, String value) => Padding(
        padding: const EdgeInsets.symmetric(vertical: 2),
        child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
          SizedBox(width: 130, child: Text(label, style: TextStyle(fontSize: 13, color: AppTheme.textSecondary))),
          Expanded(child: Text(value, style: const TextStyle(fontSize: 13, fontWeight: FontWeight.w500))),
        ]),
      );

  Widget _repairCard(Audit a, Repair r) => Card(
        margin: const EdgeInsets.only(bottom: 8),
        child: InkWell(
          borderRadius: BorderRadius.circular(12),
          onTap: () => _repair(a, r),
          child: Padding(
            padding: const EdgeInsets.all(12),
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Row(children: [
                Expanded(
                    child: Text(r.description,
                        style: TextStyle(
                            fontWeight: FontWeight.w700,
                            decoration: r.status == 'cancelled' ? TextDecoration.lineThrough : null))),
                const SizedBox(width: 8),
                StatusPill(r.statusLabel, r.status == 'done' ? AppTheme.success : (r.status == 'cancelled' ? AppTheme.textSecondary : AppTheme.primary)),
              ]),
              const SizedBox(height: 6),
              Wrap(spacing: 12, runSpacing: 4, children: [
                StatusPill(r.priorityLabel, _priorityColor(r.priority)),
                if (r.location != null) Text(r.location!, style: TextStyle(fontSize: 12, color: AppTheme.textSecondary)),
                if (r.estimatedCost != null) Text('Est. ${rupees(r.estimatedCost!)}', style: TextStyle(fontSize: 12, color: AppTheme.textSecondary)),
                if (r.actualCost != null) Text('Actual ${rupees(r.actualCost!)}', style: TextStyle(fontSize: 12, color: AppTheme.textSecondary)),
                if (r.dueOn != null)
                  Text('${r.overdue ? 'Overdue, was due' : 'Due'} ${formatBillDate(r.dueOn!)}',
                      style: TextStyle(fontSize: 12, color: r.overdue ? AppTheme.error : AppTheme.textSecondary, fontWeight: r.overdue ? FontWeight.w700 : null)),
                if (r.doneOn != null) Text('Done ${formatBillDate(r.doneOn!)}', style: TextStyle(fontSize: 12, color: AppTheme.success)),
              ]),
              if (r.note != null) Padding(padding: const EdgeInsets.only(top: 4), child: Text(r.note!, style: const TextStyle(fontSize: 12))),
            ]),
          ),
        ),
      );

  @override
  Widget build(BuildContext context) {
    final a = _audit;
    if (a == null) {
      return BillingSheetFrame(
        title: 'Structural audit',
        child: _error != null
            ? Text(friendlyErrorMessage(_error!), style: TextStyle(color: AppTheme.error))
            : const Padding(padding: EdgeInsets.all(24), child: Center(child: CircularProgressIndicator())),
      );
    }
    final p = a.progress;
    return BillingSheetFrame(
      title: a.scope,
      subtitle: a.completed ? 'Audited ${formatBillDate(a.auditedOn!)}' : 'Planned for ${a.scheduledFor == null ? '-' : formatBillDate(a.scheduledFor!)}',
      child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        Wrap(spacing: 8, children: [
          if (a.category != null) StatusPill(a.category!, categoryColor(a.category)),
          StatusPill(dueLabel(a.dueStatus), dueColor(a.dueStatus)),
        ]),
        if (a.alert != null)
          Container(
            margin: const EdgeInsets.only(top: 12),
            padding: const EdgeInsets.all(12),
            decoration: BoxDecoration(color: AppTheme.error.withValues(alpha: 0.1), borderRadius: BorderRadius.circular(10)),
            child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Icon(Icons.warning_amber_rounded, color: AppTheme.error, size: 20),
              const SizedBox(width: 8),
              Expanded(child: Text(a.alert!, style: TextStyle(fontSize: 13, color: AppTheme.error, fontWeight: FontWeight.w600))),
            ]),
          ),
        const SizedBox(height: 12),
        if (a.categoryLabel != null) _fact('Category', a.categoryLabel!),
        if (a.auditorName != null) _fact('Auditor', '${a.auditorName}${a.auditorRegistration != null ? ' (${a.auditorRegistration})' : ''}'),
        if (a.reportReference != null) _fact('Report', a.reportReference!),
        if (a.nextDueOn != null) _fact('Next audit due', '${formatBillDate(a.nextDueOn!)} (every ${a.cycleYears} year${a.cycleYears == 1 ? '' : 's'})'),
        if (a.presentedOn != null) _fact('Presented to members', formatBillDate(a.presentedOn!)),
        if (a.fee != null) _fact('Audit fee', rupees(a.fee!)),
        if (a.summary != null) ...[
          const SizedBox(height: 8),
          Text(a.summary!, style: const TextStyle(fontSize: 13)),
        ],
        const SizedBox(height: 8),
        Align(
            alignment: Alignment.centerLeft,
            child: TextButton.icon(
                onPressed: () => _edit(a),
                icon: const Icon(Icons.edit_outlined, size: 18),
                label: Text(a.completed ? 'Edit report' : 'Record the report'))),
        if (a.completed) ...[
          const Divider(),
          Row(children: [
            const Expanded(child: Text('Repairs', style: TextStyle(fontSize: 16, fontWeight: FontWeight.w800))),
            TextButton.icon(onPressed: () => _repair(a), icon: const Icon(Icons.add_rounded, size: 18), label: const Text('Add repair')),
          ]),
          if (p.total > 0) ...[
            LinearProgressIndicator(value: p.percent / 100, minHeight: 8, borderRadius: BorderRadius.circular(4)),
            const SizedBox(height: 6),
            Text('${p.done} of ${p.total} done (${p.percent}%) · estimate ${rupees(p.estimatedCost)} · spent ${rupees(p.actualCost)}',
                style: TextStyle(fontSize: 12, color: AppTheme.textSecondary)),
            const SizedBox(height: 10),
          ],
          if (a.repairs.isEmpty)
            const AppEmptyState(
                icon: Icons.construction_rounded, title: 'No repairs listed', subtitle: 'Add what the report calls for and track it to done.')
          else
            for (final r in a.repairs) _repairCard(a, r),
        ],
      ]),
    );
  }
}
