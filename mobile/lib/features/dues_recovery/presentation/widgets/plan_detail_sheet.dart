import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:ar_society_app/core/api/api_client.dart';
import 'package:ar_society_app/core/theme/app_theme.dart';
import 'package:ar_society_app/features/dues_recovery/data/dues_recovery_api.dart';
import 'package:ar_society_app/features/dues_recovery/presentation/providers/dues_recovery_providers.dart';
import 'package:ar_society_app/features/maintenance_billing/data/maintenance_billing_api.dart' show formatBillDate;
import 'package:ar_society_app/features/maintenance_billing/presentation/widgets/billing_sheet_frame.dart';
import 'package:ar_society_app/features/share_register/data/share_register_api.dart' show rupees;
import 'package:ar_society_app/shared/widgets/app_data_table.dart' show StatusPill;
import 'package:ar_society_app/shared/widgets/app_widgets.dart';

Color planStateColor(String s) => switch (s) {
      'paid' => AppTheme.success,
      'overdue' => AppTheme.error,
      'due' => AppTheme.warning,
      _ => AppTheme.textSecondary,
    };

/// An agreed instalment plan: what has been paid, each instalment's state, and the steps to close it.
class PlanDetailSheet extends ConsumerStatefulWidget {
  final String planId;
  const PlanDetailSheet({super.key, required this.planId});

  @override
  ConsumerState<PlanDetailSheet> createState() => _PlanDetailSheetState();
}

class _PlanDetailSheetState extends ConsumerState<PlanDetailSheet> {
  DuesPlan? _plan;
  Object? _error;
  bool _busy = false;

  @override
  void initState() {
    super.initState();
    ref.read(duesRecoveryApiProvider).plan(widget.planId).then((p) {
      if (mounted) setState(() => _plan = p);
    }).catchError((Object e) {
      if (mounted) setState(() => _error = e);
    });
  }

  Future<void> _close(DuesPlan p, bool broken) async {
    final c = TextEditingController();
    final ok = await showDialog<bool>(
      context: context,
      builder: (d) => AlertDialog(
        title: Text(broken ? 'Mark this plan broken?' : 'Cancel this plan?'),
        content: Column(mainAxisSize: MainAxisSize.min, children: [
          Text(broken
              ? 'Use this when the member has missed the instalments. Any interest waiver ends, and the flat goes back to notices.'
              : 'Use this when the plan was agreed in error. Any interest waiver ends.'),
          TextField(controller: c, maxLength: 300, autofocus: true, decoration: const InputDecoration(labelText: 'Reason')),
        ]),
        actions: [
          TextButton(onPressed: () => Navigator.pop(d, false), child: const Text('Back')),
          FilledButton(onPressed: () => Navigator.pop(d, true), child: Text(broken ? 'Mark broken' : 'Cancel plan')),
        ],
      ),
    );
    final reason = c.text.trim();
    c.dispose();
    if (ok != true || !mounted) return;
    if (reason.isEmpty) {
      AppToast.error(context, 'Give a reason');
      return;
    }
    setState(() => _busy = true);
    try {
      final api = ref.read(duesRecoveryApiProvider);
      final updated = broken ? await api.markBroken(p.id, reason) : await api.cancelPlan(p.id, reason);
      if (mounted) setState(() => _plan = updated);
    } catch (e) {
      if (mounted) showErrorToast(context, e);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final p = _plan;
    if (p == null) {
      return BillingSheetFrame(
        title: 'Payment plan',
        child: _error != null
            ? Text(friendlyErrorMessage(_error!), style: TextStyle(color: AppTheme.error))
            : const Padding(padding: EdgeInsets.all(24), child: Center(child: CircularProgressIndicator())),
      );
    }
    final color = switch (p.health) { 'done' => AppTheme.success, 'behind' => AppTheme.error, 'closed' => AppTheme.textSecondary, _ => AppTheme.primary };
    return BillingSheetFrame(
      title: '${p.planNumber} · ${p.flatLabel}',
      subtitle: 'Agreed ${formatBillDate(p.agreedOn)} · ${p.approvalReference}',
      child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        Align(alignment: Alignment.centerLeft, child: StatusPill('${p.statusLabel} · ${p.healthLabel}', color)),
        const SizedBox(height: 12),
        Card(
          child: Padding(
            padding: const EdgeInsets.symmetric(vertical: 12, horizontal: 8),
            child: Row(children: [
              for (final (label, v) in [('Covered', p.totalCovered), ('Paid', p.paid), ('Outstanding', p.outstanding)])
                Expanded(
                    child: Column(children: [
                  Text(rupees(v), style: const TextStyle(fontWeight: FontWeight.w800)),
                  Text(label, style: TextStyle(fontSize: 11, color: AppTheme.textSecondary)),
                ])),
            ]),
          ),
        ),
        const SizedBox(height: 12),
        for (final i in p.instalments)
          Padding(
            padding: const EdgeInsets.symmetric(vertical: 3),
            child: Row(children: [
              Expanded(child: Text('${i.no}. ${formatBillDate(i.dueOn)}', style: const TextStyle(fontSize: 13))),
              Text(rupees(i.amount), style: const TextStyle(fontSize: 13, fontWeight: FontWeight.w600)),
              const SizedBox(width: 8),
              StatusPill(i.stateLabel, planStateColor(i.state)),
            ]),
          ),
        const SizedBox(height: 12),
        Text('Bills covered: ${p.bills.map((b) => '${b.invoiceNumber} (${rupees(b.now)} left)').join(', ')}',
            style: TextStyle(fontSize: 12, color: AppTheme.textSecondary)),
        if (p.waiveInterest) Text('Interest is waived while the plan runs.', style: TextStyle(fontSize: 12, color: AppTheme.textSecondary)),
        if (p.graceDays > 0) Text('An instalment is late ${p.graceDays} days after its date.', style: TextStyle(fontSize: 12, color: AppTheme.textSecondary)),
        if (p.closeReason != null) Text('Closed: ${p.closeReason}', style: TextStyle(fontSize: 12, color: AppTheme.textSecondary)),
        if (p.isActive) ...[
          const SizedBox(height: 16),
          Row(children: [
            Expanded(child: OutlinedButton(onPressed: _busy ? null : () => _close(p, true), child: const Text('Mark broken'))),
            const SizedBox(width: 8),
            Expanded(child: OutlinedButton(onPressed: _busy ? null : () => _close(p, false), child: const Text('Cancel plan'))),
          ]),
        ],
      ]),
    );
  }
}
