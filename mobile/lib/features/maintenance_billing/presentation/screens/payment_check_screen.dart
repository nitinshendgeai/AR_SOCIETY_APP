import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:ar_society_app/core/api/api_client.dart';
import 'package:ar_society_app/core/motion/loading.dart';
import 'package:ar_society_app/core/theme/app_theme.dart';
import 'package:ar_society_app/features/billing/presentation/providers/billing_providers.dart' show onlinePaymentsProvider;
import 'package:ar_society_app/features/billing/data/payment_setoff_api.dart';
import 'package:ar_society_app/features/maintenance_billing/data/maintenance_billing_api.dart';
import 'package:ar_society_app/features/maintenance_billing/presentation/providers/maintenance_billing_providers.dart';
import 'package:ar_society_app/features/staff/presentation/widgets/staff_widgets.dart' show AppCard;
import 'package:ar_society_app/shared/widgets/app_form.dart' show AppPage;
import 'package:ar_society_app/shared/widgets/app_widgets.dart';

/// Why some bills of a cycle are paid and others are not, when members paid in advance: every bill that still owes
/// something, with its reason, the reasons counted, and an action for money that is recorded but not set off.
class PaymentCheckScreen extends ConsumerStatefulWidget {
  final String cycleId;
  final String cycleName;
  final String societyId;
  const PaymentCheckScreen({super.key, required this.cycleId, required this.cycleName, required this.societyId});

  @override
  ConsumerState<PaymentCheckScreen> createState() => _PaymentCheckScreenState();
}

class _PaymentCheckScreenState extends ConsumerState<PaymentCheckScreen> {
  bool _applying = false;

  Future<void> _apply() async {
    setState(() => _applying = true);
    try {
      final (bills, amount) = await ref.read(paymentSetOffApiProvider).apply(widget.societyId);
      invalidateCycle(ref, widget.societyId, widget.cycleId);
      ref.invalidate(paymentCheckProvider(widget.cycleId));
      ref.invalidate(onlinePaymentsProvider(widget.societyId));
      if (mounted) AppToast.success(context, '${formatRupees(amount.toStringAsFixed(2))} set off against $bills bill${bills == 1 ? '' : 's'}');
    } catch (e) {
      if (mounted) showErrorToast(context, e);
    } finally {
      if (mounted) setState(() => _applying = false);
    }
  }

  Future<void> _convert() async {
    final api = ref.read(paymentSetOffApiProvider);
    setState(() => _applying = true);
    try {
      // First only look: nothing is changed until the manager confirms the list.
      final preview = await api.convertVoucherAdvances(widget.societyId, dryRun: true);
      if (!mounted) return;
      final ok = await showDialog<bool>(
        context: context,
        builder: (ctx) => AlertDialog(
          title: Text('Convert ${preview.converted.length} advance voucher${preview.converted.length == 1 ? '' : 's'}?'),
          content: SizedBox(
            width: double.maxFinite,
            child: ListView(shrinkWrap: true, children: [
              const Text('Each voucher below is cancelled and the same money is recorded as a Billing payment, '
                  'then set off against the flat\'s bills.', style: TextStyle(fontSize: 12.5)),
              const SizedBox(height: 8),
              for (final r in preview.converted)
                Text('${r['flat_label']} · ${formatRupees('${r['amount']}')} · ${r['date']} · ${r['voucher']}',
                    style: const TextStyle(fontSize: 13)),
              if (preview.skipped.isNotEmpty) ...[
                const SizedBox(height: 10),
                const Text('Left alone (handle by hand):', style: TextStyle(fontWeight: FontWeight.w700, fontSize: 13)),
                for (final r in preview.skipped)
                  Text('${r['voucher'] ?? ''} — ${r['reason']}', style: TextStyle(fontSize: 12.5, color: AppTheme.textSecondary)),
              ],
            ]),
          ),
          actions: [
            TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancel')),
            if (preview.converted.isNotEmpty)
              ElevatedButton(onPressed: () => Navigator.pop(ctx, true), child: const Text('Convert')),
          ],
        ),
      );
      if (ok != true || !mounted) return;
      final done = await api.convertVoucherAdvances(widget.societyId);
      invalidateCycle(ref, widget.societyId, widget.cycleId);
      ref.invalidate(paymentCheckProvider(widget.cycleId));
      ref.invalidate(onlinePaymentsProvider(widget.societyId));
      if (mounted) {
        final left = done.skipped.length;
        AppToast.success(context,
            '${done.converted.length} voucher${done.converted.length == 1 ? '' : 's'} converted and set off${left > 0 ? ' · $left left for you to handle' : ''}');
      }
    } catch (e) {
      if (mounted) showErrorToast(context, e);
    } finally {
      if (mounted) setState(() => _applying = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final async = ref.watch(paymentCheckProvider(widget.cycleId));
    return AppPage(
      title: 'Why unpaid · ${widget.cycleName}',
      actions: [
        IconButton(
          tooltip: 'Refresh',
          icon: const Icon(Icons.refresh_rounded),
          onPressed: () => ref.invalidate(paymentCheckProvider(widget.cycleId)),
        ),
      ],
      body: async.when(
        loading: () => const AppLoader(),
        error: (e, _) => AppErrorState(
            message: friendlyErrorMessage(e), onRetry: () => ref.invalidate(paymentCheckProvider(widget.cycleId))),
        data: (c) => ListView(padding: const EdgeInsets.all(16), children: [
          Text('${c.paid} of ${c.bills} bills are paid · ${c.owing} still owe something',
              key: const Key('check-summary'), style: const TextStyle(fontSize: 15, fontWeight: FontWeight.w700)),
          const SizedBox(height: 4),
          Text(
            'A bill is paid by the advance or payments recorded for its flat, set off against its flat\'s oldest bill '
            'first. Here is why each of the others is not.',
            style: TextStyle(fontSize: 12.5, color: AppTheme.textSecondary),
          ),
          const SizedBox(height: 12),
          if (c.notSetOffAmount > 0)
            AppCard(
              child: Row(children: [
                Icon(Icons.warning_amber_rounded, color: AppTheme.warning),
                const SizedBox(width: 10),
                Expanded(
                  child: Text(
                    '${formatRupees(c.notSetOffAmount.toStringAsFixed(2))} is recorded as paid but not set off '
                    'against these bills.',
                    style: const TextStyle(fontSize: 13, fontWeight: FontWeight.w600),
                  ),
                ),
                ElevatedButton(
                  key: const Key('check-apply'),
                  style: ElevatedButton.styleFrom(minimumSize: const Size(0, 40)),     // the theme's buttons are full width
                  onPressed: _applying ? null : _apply,
                  child: Text(_applying ? 'Applying…' : 'Apply advances'),
                ),
              ]),
            ),
          if (c.byReason.any((g) => g.reason == 'books_only_advance'))
            AppCard(
              child: Row(children: [
                Icon(Icons.swap_horiz_rounded, color: AppTheme.warning),
                const SizedBox(width: 10),
                const Expanded(
                  child: Text(
                    'Some advances were entered in Accounts as Receipt vouchers, so Billing cannot set them off. '
                    'Convert them to Billing payments.',
                    style: TextStyle(fontSize: 13, fontWeight: FontWeight.w600),
                  ),
                ),
                ElevatedButton(
                  key: const Key('check-convert'),
                  style: ElevatedButton.styleFrom(minimumSize: const Size(0, 40)),
                  onPressed: _applying ? null : _convert,
                  child: Text(_applying ? 'Converting…' : 'Convert'),
                ),
              ]),
            ),
          if (c.owing == 0)
            const Padding(
              padding: EdgeInsets.only(top: 24),
              child: AppEmptyState(
                  icon: Icons.verified_rounded, title: 'Every bill is paid', subtitle: 'Nothing owes anything in this cycle.'),
            ),
          for (final g in c.byReason) ...[
            const SizedBox(height: 14),
            Text('${g.text} — ${g.count} bill${g.count == 1 ? '' : 's'}, ${formatRupees(g.outstanding)} due',
                key: Key('check-group-${g.reason}'), style: const TextStyle(fontSize: 13.5, fontWeight: FontWeight.w700)),
            const SizedBox(height: 6),
            for (final r in c.rows.where((r) => r.reason == g.reason))
              Container(
                margin: const EdgeInsets.only(bottom: 6),
                padding: const EdgeInsets.all(12),
                decoration: BoxDecoration(
                    color: AppTheme.cardBg, borderRadius: BorderRadius.circular(AppTheme.radiusS), boxShadow: AppTheme.cardShadow),
                child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
                  Expanded(
                    child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                      Text(r.flatLabel, style: const TextStyle(fontSize: 13, fontWeight: FontWeight.w600)),
                      if (r.memberName.isNotEmpty)
                        Text(r.memberName, style: TextStyle(fontSize: 12, color: AppTheme.textSecondary)),
                      Text(
                        'Bill ${formatRupees(r.total)} · set off ${formatRupees(r.paid)} · received on this flat '
                        '${formatRupees(r.receivedOnFlat)}',
                        style: TextStyle(fontSize: 11.5, color: AppTheme.textSecondary),
                      ),
                    ]),
                  ),
                  Text(formatRupees(r.outstanding), style: const TextStyle(fontSize: 13, fontWeight: FontWeight.w700)),
                ]),
              ),
          ],
        ]),
      ),
    );
  }
}
