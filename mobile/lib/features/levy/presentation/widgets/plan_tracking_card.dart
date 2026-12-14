import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:ar_society_app/core/api/api_client.dart';
import 'package:ar_society_app/core/l10n/app_locale.dart';
import 'package:ar_society_app/core/theme/app_theme.dart';
import 'package:ar_society_app/features/levy/data/levy_api.dart';
import 'package:ar_society_app/features/auth/presentation/providers/auth_provider.dart';
import 'package:ar_society_app/features/levy/presentation/providers/levy_providers.dart';
import 'package:ar_society_app/features/maintenance_billing/data/maintenance_billing_api.dart' show formatBillDate;
import 'package:ar_society_app/features/maintenance_billing/presentation/widgets/credit_ledger_field.dart';
import 'package:ar_society_app/features/share_register/data/share_register_api.dart' show rupees;
import 'package:ar_society_app/shared/widgets/app_data_table.dart' show StatusPill;
import 'package:ar_society_app/shared/widgets/app_widgets.dart';

Color trackStateColor(String s) => switch (s) {
      'paid' => AppTheme.success,
      'partly_paid' || 'billed' => AppTheme.warning,
      'not_posted' || 'withdrawn' => AppTheme.textSecondary,
      _ => AppTheme.primary,
    };

/// For an approved levy: post it to the flats' maintenance bills and see what has been billed and paid.
class PlanTrackingCard extends ConsumerStatefulWidget {
  final LevyPlan plan;
  final VoidCallback? onPosted;
  const PlanTrackingCard({super.key, required this.plan, this.onPosted});

  @override
  ConsumerState<PlanTrackingCard> createState() => _PlanTrackingCardState();
}

class _PlanTrackingCardState extends ConsumerState<PlanTrackingCard> {
  bool _busy = false;

  Future<void> _post(LevyTracking t) async {
    final plan = widget.plan;
    String? ledger = plan.creditLedgerId;
    final ok = await showDialog<bool>(
      context: context,
      builder: (d) => StatefulBuilder(
        builder: (d, set) => AlertDialog(
          title: const Text('Post to maintenance bills?'),
          content: SizedBox(
            width: 420,
            child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.start, children: [
              Text('${rupees(t.notPosted)} of instalments will be added to the flats\' next maintenance bills, '
                  'each from its due date. Instalments already posted are not repeated.'),
              const SizedBox(height: 12),
              if (plan.creditLedgerId == null)
                CreditLedgerField(societyId: ref.read(currentUserProvider)?.societyId ?? '', value: ledger, required: true, onChanged: (v) => set(() => ledger = v))
              else
                Text(context.trf('Credit to: {ledger}', {'ledger': plan.creditLedgerName ?? ''})),
            ]),
          ),
          actions: [
            TextButton(onPressed: () => Navigator.pop(d, false), child: const Text('Cancel')),
            FilledButton(onPressed: ledger == null ? null : () => Navigator.pop(d, true), child: const Text('Post')),
          ],
        ),
      ),
    );
    if (ok != true || !mounted) return;
    setState(() => _busy = true);
    try {
      final r = await ref.read(levyApiProvider).post(plan.id, creditLedgerId: ledger);
      ref.invalidate(levyTrackingProvider(plan.id));
      widget.onPosted?.call();
      if (mounted) AppToast.success(context, '${r.posted} charge(s) posted for ${r.flats} flats');
    } catch (e) {
      if (mounted) showErrorToast(context, e);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Widget _kpi(String label, double v, [Color? c]) => Expanded(
        child: Column(children: [
          Text(rupees(v), style: TextStyle(fontWeight: FontWeight.w800, fontSize: 14, color: c)),
          Text(label, style: TextStyle(fontSize: 11, color: AppTheme.textSecondary)),
        ]),
      );

  Widget _flat(TrackFlat f) => Card(
        margin: const EdgeInsets.only(bottom: 6),
        child: Theme(
          data: Theme.of(context).copyWith(dividerColor: Colors.transparent),
          child: ExpansionTile(
            tilePadding: const EdgeInsets.symmetric(horizontal: 12),
            title: Text(f.label, style: const TextStyle(fontWeight: FontWeight.w700)),
            subtitle: Text('Paid ${rupees(f.settled)} of ${rupees(f.amount)}', style: TextStyle(fontSize: 12, color: AppTheme.textSecondary)),
            trailing: Text(f.outstanding <= 0 ? 'Paid' : 'Due ${rupees(f.outstanding)}',
                style: TextStyle(fontWeight: FontWeight.w800, color: f.outstanding <= 0 ? AppTheme.success : null)),
            childrenPadding: const EdgeInsets.fromLTRB(12, 0, 12, 8),
            children: [
              for (final i in f.instalments)
                Padding(
                  padding: const EdgeInsets.symmetric(vertical: 3),
                  child: Row(children: [
                    Expanded(
                        child: Text('${i.no}. ${formatBillDate(i.dueOn)}${i.invoiceNumber == null ? '' : ' · ${i.invoiceNumber}'}',
                            style: const TextStyle(fontSize: 13))),
                    Text(rupees(i.amount), style: const TextStyle(fontSize: 13, fontWeight: FontWeight.w600)),
                    const SizedBox(width: 8),
                    StatusPill(i.stateLabel, trackStateColor(i.state)),
                  ]),
                ),
            ],
          ),
        ),
      );

  @override
  Widget build(BuildContext context) {
    final async = ref.watch(levyTrackingProvider(widget.plan.id));
    return async.when(
      loading: () => const Padding(padding: EdgeInsets.all(16), child: Center(child: CircularProgressIndicator())),
      error: (e, _) => Text(friendlyErrorMessage(e), style: TextStyle(color: AppTheme.error)),
      data: (t) => Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        const Text('Billing and payments', style: TextStyle(fontSize: 16, fontWeight: FontWeight.w800)),
        const SizedBox(height: 8),
        Card(
          child: Padding(
            padding: const EdgeInsets.symmetric(vertical: 12, horizontal: 8),
            child: Row(children: [
              _kpi('Posted', t.posted),
              _kpi('Billed', t.billed),
              _kpi('Paid', t.settled, AppTheme.success),
              _kpi('Outstanding', t.outstanding),
            ]),
          ),
        ),
        // also offered when nothing says yet what the levy is for: charges waiting for a bill need it
        if (!t.fullyPosted || widget.plan.creditLedgerId == null) ...[
          const SizedBox(height: 8),
          Text('${rupees(t.notPosted)} is not on any bill yet.', style: TextStyle(fontSize: 12, color: AppTheme.warning)),
          const SizedBox(height: 6),
          AppPrimaryButton(label: 'Post to maintenance bills', isLoading: _busy, onPressed: _busy ? null : () => _post(t)),
        ],
        const SizedBox(height: 8),
        for (final f in t.flats) _flat(f),
        Text(t.note, style: TextStyle(fontSize: 11, color: AppTheme.textSecondary)),
      ]),
    );
  }
}
