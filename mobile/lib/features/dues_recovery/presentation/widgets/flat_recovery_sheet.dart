import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:ar_society_app/core/api/api_client.dart';
import 'package:ar_society_app/core/layout/app_sheet.dart';
import 'package:ar_society_app/core/theme/app_theme.dart';
import 'package:ar_society_app/features/auth/presentation/providers/auth_provider.dart';
import 'package:ar_society_app/features/dues_recovery/data/dues_recovery_api.dart';
import 'package:ar_society_app/features/dues_recovery/presentation/providers/dues_recovery_providers.dart';
import 'package:ar_society_app/features/dues_recovery/presentation/widgets/plan_detail_sheet.dart';
import 'package:ar_society_app/features/dues_recovery/presentation/widgets/plan_form_sheet.dart';
import 'package:ar_society_app/features/maintenance_billing/data/maintenance_billing_api.dart' show formatBillDate;
import 'package:ar_society_app/features/maintenance_billing/presentation/widgets/billing_sheet_frame.dart';
import 'package:ar_society_app/features/share_register/data/share_register_api.dart' show rupees;
import 'package:ar_society_app/shared/utils/file_saver.dart';
import 'package:ar_society_app/shared/widgets/app_data_table.dart' show StatusPill;
import 'package:ar_society_app/shared/widgets/app_widgets.dart';

/// One defaulting flat: its dues, the notices sent, and the steps — send a notice, or agree an instalment plan.
class FlatRecoverySheet extends ConsumerStatefulWidget {
  final OverviewRow row;
  const FlatRecoverySheet({super.key, required this.row});

  @override
  ConsumerState<FlatRecoverySheet> createState() => _FlatRecoverySheetState();
}

class _FlatRecoverySheetState extends ConsumerState<FlatRecoverySheet> {
  bool _busy = false;
  String get _society => ref.read(currentUserProvider)!.societyId!;

  void _refresh() => ref.invalidate(flatNoticesProvider((_society, widget.row.flatId)));

  Future<void> _issue(String stage) async {
    int days = stage == 'final' ? 7 : 15;
    String delivery = 'app';
    bool inApp = true;
    final ok = await showDialog<bool>(
      context: context,
      builder: (d) => StatefulBuilder(
        builder: (d, set) => AlertDialog(
          title: Text(stage == 'final' ? 'Send a final notice?' : 'Send a first notice?'),
          content: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.start, children: [
            Text('${widget.row.flatLabel} owes ${rupees(widget.row.total)}. The notice lists the unpaid bills and the date to pay by.'),
            const SizedBox(height: 12),
            DropdownButtonFormField<int>(
              initialValue: days,
              decoration: const InputDecoration(labelText: 'Time to pay'),
              items: [for (final n in const [7, 10, 15, 21, 30]) DropdownMenuItem(value: n, child: Text('$n days'))],
              onChanged: (v) => set(() => days = v ?? days),
            ),
            const SizedBox(height: 8),
            DropdownButtonFormField<String>(
              initialValue: delivery,
              decoration: const InputDecoration(labelText: 'How it will be delivered'),
              items: [for (final m in kDeliveryModes) DropdownMenuItem(value: m.$1, child: Text(m.$2))],
              onChanged: (v) => set(() => delivery = v ?? delivery),
            ),
            SwitchListTile(
                contentPadding: EdgeInsets.zero,
                title: const Text('Also notify in the app'),
                value: inApp,
                onChanged: (v) => set(() => inApp = v)),
          ]),
          actions: [
            TextButton(onPressed: () => Navigator.pop(d, false), child: const Text('Cancel')),
            FilledButton(onPressed: () => Navigator.pop(d, true), child: const Text('Send')),
          ],
        ),
      ),
    );
    if (ok != true || !mounted) return;
    setState(() => _busy = true);
    try {
      await ref.read(duesRecoveryApiProvider).issue(flatId: widget.row.flatId, stage: stage, payWithinDays: days, delivery: delivery, sendInApp: inApp);
      _refresh();
      if (mounted) AppToast.success(context, 'Notice issued');
    } catch (e) {
      if (mounted) showErrorToast(context, e);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _pdf(DuesNotice n) async {
    try {
      final bytes = await ref.read(duesRecoveryApiProvider).noticePdf(n.id);
      final name = 'notice-${n.noticeNumber.replaceAll('/', '-')}.pdf';
      final saved = await saveFileBytes(bytes, name, mimeType: 'application/pdf');
      if (mounted && saved) AppToast.success(context, 'Saved $name');
    } catch (e) {
      if (mounted) showErrorToast(context, e);
    }
  }

  Future<void> _withdraw(DuesNotice n) async {
    final c = TextEditingController();
    final ok = await showDialog<bool>(
      context: context,
      builder: (d) => AlertDialog(
        title: Text('Withdraw ${n.noticeNumber}?'),
        content: TextField(controller: c, maxLength: 300, autofocus: true, decoration: const InputDecoration(labelText: 'Reason')),
        actions: [
          TextButton(onPressed: () => Navigator.pop(d, false), child: const Text('Cancel')),
          FilledButton(onPressed: () => Navigator.pop(d, true), child: const Text('Withdraw')),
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
    try {
      await ref.read(duesRecoveryApiProvider).withdraw(n.id, reason);
      _refresh();
    } catch (e) {
      if (mounted) showErrorToast(context, e);
    }
  }

  Future<void> _plan() async {
    final p = await showAppSheet<DuesPlan>(context: context, builder: (_) => PlanFormSheet(flatId: widget.row.flatId, flatLabel: widget.row.flatLabel));
    if (p != null && mounted) {
      await showAppSheet(context: context, builder: (_) => PlanDetailSheet(planId: p.id));
      if (mounted) Navigator.pop(context);
    }
  }

  @override
  Widget build(BuildContext context) {
    final r = widget.row;
    final notices = ref.watch(flatNoticesProvider((_society, r.flatId)));
    final step = r.nextStep;
    return BillingSheetFrame(
      title: '${r.flatLabel}${r.memberName == null ? '' : ' · ${r.memberName}'}',
      subtitle: '${rupees(r.total)} owed on ${r.bills} bill${r.bills == 1 ? '' : 's'}${r.phone == null ? '' : ' · ${r.phone}'}',
      child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        Text(r.nextStepLabel, style: const TextStyle(fontSize: 15, fontWeight: FontWeight.w800)),
        if (r.lastNotice != null)
          Padding(
              padding: const EdgeInsets.only(top: 4),
              child: Text('${r.lastNotice!.stageLabel} ${r.lastNotice!.noticeNumber} sent ${formatBillDate(r.lastNotice!.issuedOn)}, pay by ${formatBillDate(r.lastNotice!.payBy)}',
                  style: TextStyle(fontSize: 12, color: AppTheme.textSecondary))),
        const SizedBox(height: 12),
        if (r.plan != null)
          OutlinedButton.icon(
              onPressed: () => showAppSheet(context: context, builder: (_) => PlanDetailSheet(planId: r.plan!.id)),
              icon: const Icon(Icons.event_repeat_rounded),
              label: Text('Open plan ${r.plan!.planNumber} (${r.plan!.healthLabel})'))
        else ...[
          if (step == 'first_notice')
            AppPrimaryButton(label: 'Send first notice', isLoading: _busy, onPressed: _busy ? null : () => _issue('first'))
          else if (step == 'final_notice')
            AppPrimaryButton(label: 'Send final notice', isLoading: _busy, onPressed: _busy ? null : () => _issue('final'))
          else if (step == 'escalate')
            Text('The final notice has run out. Place this before the committee for action under the bye-laws.',
                style: TextStyle(fontSize: 13, color: AppTheme.error)),
          const SizedBox(height: 8),
          OutlinedButton.icon(onPressed: _busy ? null : _plan, icon: const Icon(Icons.event_repeat_rounded), label: const Text('Agree an instalment plan')),
        ],
        const SizedBox(height: 16),
        const Text('Notices sent', style: TextStyle(fontSize: 16, fontWeight: FontWeight.w800)),
        const SizedBox(height: 8),
        notices.when(
          loading: () => const Padding(padding: EdgeInsets.all(16), child: Center(child: CircularProgressIndicator())),
          error: (e, _) => Text(friendlyErrorMessage(e), style: TextStyle(color: AppTheme.error)),
          data: (list) => list.isEmpty
              ? Text('None yet.', style: TextStyle(color: AppTheme.textSecondary))
              : Column(children: [
                  for (final n in list)
                    Card(
                      margin: const EdgeInsets.only(bottom: 6),
                      child: ListTile(
                        title: Text('${n.stageLabel} · ${n.noticeNumber}', style: const TextStyle(fontWeight: FontWeight.w700, fontSize: 14)),
                        subtitle: Text(
                            '${rupees(n.totalDue)} · sent ${formatBillDate(n.issuedOn)} · pay by ${formatBillDate(n.payBy)}'
                            '${n.withdrawn ? '\nWithdrawn: ${n.withdrawReason}' : ''}',
                            style: const TextStyle(fontSize: 12)),
                        isThreeLine: n.withdrawn,
                        trailing: Row(mainAxisSize: MainAxisSize.min, children: [
                          if (n.withdrawn) const StatusPill('Withdrawn', Colors.grey),
                          IconButton(tooltip: 'Notice PDF', icon: const Icon(Icons.picture_as_pdf_rounded), onPressed: () => _pdf(n)),
                          if (!n.withdrawn) IconButton(tooltip: 'Withdraw', icon: const Icon(Icons.undo_rounded), onPressed: () => _withdraw(n)),
                        ]),
                      ),
                    ),
                ]),
        ),
      ]),
    );
  }
}
