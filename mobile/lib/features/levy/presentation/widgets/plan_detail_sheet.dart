import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:ar_society_app/core/api/api_client.dart';
import 'package:ar_society_app/core/l10n/app_locale.dart';
import 'package:ar_society_app/core/layout/app_sheet.dart';
import 'package:ar_society_app/core/theme/app_theme.dart';
import 'package:ar_society_app/features/levy/data/levy_api.dart';
import 'package:ar_society_app/features/levy/presentation/providers/levy_providers.dart';
import 'package:ar_society_app/features/levy/presentation/widgets/breakdown_card.dart';
import 'package:ar_society_app/features/levy/presentation/widgets/plan_form_sheet.dart';
import 'package:ar_society_app/features/levy/presentation/widgets/plan_tracking_card.dart';
import 'package:ar_society_app/features/maintenance_billing/data/maintenance_billing_api.dart' show formatBillDate;
import 'package:ar_society_app/features/maintenance_billing/presentation/widgets/billing_sheet_frame.dart';
import 'package:ar_society_app/features/share_register/data/share_register_api.dart' show rupees;
import 'package:ar_society_app/shared/widgets/app_data_table.dart' show StatusPill;
import 'package:ar_society_app/shared/widgets/app_widgets.dart';

Color levyStatusColor(String s) => switch (s) {
      'approved' => AppTheme.success,
      'cancelled' => AppTheme.textSecondary,
      _ => AppTheme.warning,
    };

/// One levy plan: how the amount is arrived at, each flat's share and instalments, and the steps to approve it.
class PlanDetailSheet extends ConsumerStatefulWidget {
  final String planId;
  const PlanDetailSheet({super.key, required this.planId});

  @override
  ConsumerState<PlanDetailSheet> createState() => _PlanDetailSheetState();
}

class _PlanDetailSheetState extends ConsumerState<PlanDetailSheet> {
  LevyPlan? _plan;
  Object? _error;
  bool _busy = false;

  @override
  void initState() {
    super.initState();
    ref.read(levyApiProvider).get(widget.planId).then((p) {
      if (mounted) setState(() => _plan = p);
    }).catchError((Object e) {
      if (mounted) setState(() => _error = e);
    });
  }

  Future<void> _reload() async {
    try {
      _changed(await ref.read(levyApiProvider).get(widget.planId));
    } catch (e) {
      if (mounted) showErrorToast(context, e);
    }
  }

  void _changed(LevyPlan p) {
    ref.invalidate(levyPlansProvider);
    setState(() => _plan = p);
  }

  Future<void> _run(Future<LevyPlan> Function() action, [String? done]) async {
    setState(() => _busy = true);
    try {
      _changed(await action());
      if (done != null && mounted) AppToast.success(context, done);
    } catch (e) {
      if (mounted) showErrorToast(context, e);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<String?> _ask(String title, String label, {String? hint}) async {
    final c = TextEditingController();
    final ok = await showDialog<bool>(
      context: context,
      builder: (d) => AlertDialog(
        title: Text(title),
        content: TextField(controller: c, maxLength: 300, autofocus: true, decoration: InputDecoration(labelText: label, hintText: hint)),
        actions: [
          TextButton(onPressed: () => Navigator.pop(d, false), child: const Text('Cancel')),
          FilledButton(onPressed: () => Navigator.pop(d, true), child: const Text('OK')),
        ],
      ),
    );
    final v = c.text.trim();
    c.dispose();
    if (ok != true) return null;
    if (v.isEmpty) {
      if (mounted) AppToast.error(context, 'Please fill this in');
      return null;
    }
    return v;
  }

  Future<void> _exempt(LevyPlan p, FlatShare s) async {
    final reason = await _ask('Exempt ${s.label}', 'Reason', hint: 'e.g. Society office');
    if (reason != null) await _run(() => ref.read(levyApiProvider).exempt(p.id, s.flatId, reason));
  }

  Future<void> _approve(LevyPlan p) async {
    final ref0 = TextEditingController();
    DateTime on = DateTime.now();
    final ok = await showDialog<bool>(
      context: context,
      builder: (d) => StatefulBuilder(
        builder: (d, set) => AlertDialog(
          title: const Text('Approve this levy?'),
          content: Column(mainAxisSize: MainAxisSize.min, children: [
            Text('${rupees(p.breakdown.amountToCollect)} will be fixed over ${p.breakdown.flatsCharged} flats. '
                'Each flat\'s share is frozen and the plan can no longer be edited.'),
            const SizedBox(height: 12),
            TextField(
                controller: ref0,
                maxLength: 200,
                decoration: const InputDecoration(labelText: 'Resolution it was approved by', hintText: 'e.g. SGM resolution 4, 1 Dec 2026')),
            const SizedBox(height: 8),
            OutlinedButton.icon(
              icon: const Icon(Icons.event_rounded, size: 18),
              label: Text('Approved on ${formatBillDate(on)}'),
              onPressed: () async {
                final d0 = await showDatePicker(context: d, initialDate: on, firstDate: DateTime(2000), lastDate: DateTime.now());
                if (d0 != null) set(() => on = d0);
              },
            ),
          ]),
          actions: [
            TextButton(onPressed: () => Navigator.pop(d, false), child: const Text('Cancel')),
            FilledButton(onPressed: () => Navigator.pop(d, true), child: const Text('Approve')),
          ],
        ),
      ),
    );
    final reference = ref0.text.trim();
    ref0.dispose();
    if (ok != true || !mounted) return;
    if (reference.isEmpty) {
      AppToast.error(context, 'Give the resolution this levy was approved by');
      return;
    }
    await _run(() => ref.read(levyApiProvider).approve(p.id, on: on, reference: reference), 'Levy approved');
  }

  Future<void> _cancel(LevyPlan p) async {
    final reason = await _ask('Cancel this levy?', 'Reason');
    if (reason != null) await _run(() => ref.read(levyApiProvider).cancel(p.id, reason), 'Levy cancelled');
  }

  Future<void> _edit(LevyPlan p) async {
    final saved = await showAppSheet<LevyPlan>(context: context, builder: (_) => PlanFormSheet(plan: p));
    if (saved != null) _changed(saved);
  }

  Widget _share(LevyPlan p, FlatShare s) => Card(
        margin: const EdgeInsets.only(bottom: 6),
        child: Theme(
          data: Theme.of(context).copyWith(dividerColor: Colors.transparent),
          child: ExpansionTile(
            tilePadding: const EdgeInsets.symmetric(horizontal: 12),
            title: Text(s.label, style: const TextStyle(fontWeight: FontWeight.w700)),
            subtitle: Text(
                s.exempt ? 'Exempt: ${s.exemptReason}' : (s.areaSqft != null ? '${s.areaSqft!.toStringAsFixed(0)} sq ft' : 'Area not recorded'),
                style: TextStyle(fontSize: 12, color: s.exempt ? AppTheme.warning : AppTheme.textSecondary)),
            trailing: Text(s.exempt ? '-' : rupees(s.amount), style: const TextStyle(fontWeight: FontWeight.w800)),
            childrenPadding: const EdgeInsets.fromLTRB(12, 0, 12, 8),
            children: [
              for (final i in s.instalments)
                Padding(
                  padding: const EdgeInsets.symmetric(vertical: 2),
                  child: Row(children: [
                    Expanded(child: Text('Instalment ${i.no}, due ${formatBillDate(i.dueOn)}', style: const TextStyle(fontSize: 13))),
                    Text(rupees(i.amount), style: const TextStyle(fontSize: 13, fontWeight: FontWeight.w600)),
                  ]),
                ),
              if (p.isDraft && !_busy)
                Align(
                  alignment: Alignment.centerRight,
                  child: s.exempt
                      ? TextButton(
                          onPressed: () => _run(() => ref.read(levyApiProvider).unexempt(p.id, s.flatId)), child: const Text('Remove exemption'))
                      : TextButton(onPressed: () => _exempt(p, s), child: const Text('Exempt this flat')),
                ),
            ],
          ),
        ),
      );

  @override
  Widget build(BuildContext context) {
    final p = _plan;
    if (p == null) {
      return BillingSheetFrame(
        title: 'Special levy',
        child: _error != null
            ? Text(friendlyErrorMessage(_error!), style: TextStyle(color: AppTheme.error))
            : const Padding(padding: EdgeInsets.all(24), child: Center(child: CircularProgressIndicator())),
      );
    }
    final b = p.breakdown;
    final canApprove = p.isDraft && b.blockers.isEmpty && b.amountToCollect > 0;
    return BillingSheetFrame(
      title: p.title,
      subtitle: '${p.basisLabel} · ${p.instalmentCount == 1 ? 'one payment' : '${p.instalmentCount} monthly instalments'} from ${formatBillDate(p.firstDueOn)}',
      child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        Align(alignment: Alignment.centerLeft, child: StatusPill(p.statusLabel, levyStatusColor(p.status))),
        if (p.purpose != null) Padding(padding: const EdgeInsets.only(top: 8), child: Text(p.purpose!, style: const TextStyle(fontSize: 13))),
        if (p.auditScope != null)
          Padding(
              padding: const EdgeInsets.only(top: 4),
              child: Text('Follows from the structural audit of ${p.auditScope}', style: TextStyle(fontSize: 12, color: AppTheme.textSecondary))),
        if (p.isApproved)
          Padding(
              padding: const EdgeInsets.only(top: 4),
              child: Text('Approved ${p.approvedOn == null ? '' : formatBillDate(p.approvedOn!)} · ${p.approvalReference ?? ''}',
                  style: TextStyle(fontSize: 12, color: AppTheme.success))),
        if (p.cancelReason != null)
          Padding(padding: const EdgeInsets.only(top: 4), child: Text('Cancelled: ${p.cancelReason}', style: TextStyle(fontSize: 12, color: AppTheme.textSecondary))),
        Padding(
            padding: const EdgeInsets.only(top: 4),
            child: Text(
                p.creditLedgerName == null
                    ? context.tr('What the levy is for has not been chosen yet')
                    : '${context.trf('Credit to: {ledger}', {'ledger': p.creditLedgerName!})} · '
                        '${context.tr(p.creditKind == 'fund' ? 'Fund contribution' : 'Operating income')}',
                style: TextStyle(fontSize: 12, color: p.creditLedgerName == null ? AppTheme.warning : AppTheme.textSecondary))),
        const SizedBox(height: 12),
        BreakdownCard(b: b),
        const SizedBox(height: 14),
        if (p.isApproved) ...[
          PlanTrackingCard(plan: p, onPosted: _reload),
          const SizedBox(height: 14),
        ],
        const Text('Each flat\'s share', style: TextStyle(fontSize: 16, fontWeight: FontWeight.w800)),
        const SizedBox(height: 8),
        if (p.shares.isEmpty)
          const AppEmptyState(icon: Icons.apartment_rounded, title: 'No flats', subtitle: 'Set up the society\'s flats first.')
        else
          for (final s in p.shares) _share(p, s),
        const SizedBox(height: 12),
        if (p.isDraft) ...[
          AppPrimaryButton(label: 'Approve levy', isLoading: _busy, onPressed: !canApprove || _busy ? null : () => _approve(p)),
          const SizedBox(height: 8),
          Row(children: [
            Expanded(child: OutlinedButton.icon(onPressed: _busy ? null : () => _edit(p), icon: const Icon(Icons.edit_outlined), label: const Text('Edit'))),
            const SizedBox(width: 8),
            Expanded(child: OutlinedButton.icon(onPressed: _busy ? null : () => _cancel(p), icon: const Icon(Icons.close_rounded), label: const Text('Cancel levy'))),
          ]),
        ] else if (p.isApproved)
          OutlinedButton.icon(onPressed: _busy ? null : () => _cancel(p), icon: const Icon(Icons.close_rounded), label: const Text('Cancel levy')),
      ]),
    );
  }
}
