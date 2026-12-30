import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:ar_society_app/core/api/api_client.dart';
import 'package:ar_society_app/core/l10n/app_locale.dart';
import 'package:ar_society_app/core/layout/app_sheet.dart';
import 'package:ar_society_app/core/theme/app_theme.dart';
import 'package:ar_society_app/core/theme/design_tokens.dart';
import 'package:ar_society_app/features/maintenance_billing/data/bill_email_api.dart';
import 'package:ar_society_app/features/maintenance_billing/data/maintenance_billing_api.dart';
import 'package:ar_society_app/features/maintenance_billing/presentation/widgets/bill_email_card.dart';

const _bulkStatuses = {'issued', 'partially_paid', 'overdue'};

/// Whether a bill can go in a bulk send (paid bills are sent one at a time).
bool emailsInBulk(MaintenanceBill b) => _bulkStatuses.contains(b.status);

/// Shows the counts, and queues the cycle's (or one wing's) bills if the office says so.
Future<void> emailCycleBills(BuildContext context, WidgetRef ref,
    {required String cycleId, String? wing, String? wingId}) async {
  final messenger = ScaffoldMessenger.of(context);
  final api = ref.read(billEmailApiProvider);
  try {
    final preview = await api.preview(cycleId, wingId: wingId);
    if (!context.mounted) return;
    final yes = await showDialog<bool>(context: context, builder: (_) => _ConfirmDialog(preview, wing));
    if (yes != true) return;
    final queued = await api.sendCycle(cycleId, wingId: wingId);
    if (context.mounted) {
      messenger.showSnackBar(SnackBar(content: Text(context.trf('{n} bills queued to be emailed', {'n': queued}))));
    }
  } catch (e) {
    messenger.showSnackBar(SnackBar(content: Text(friendlyErrorMessage(e))));
  } finally {
    if (context.mounted) ref.invalidate(billEmailLogProvider(cycleId));
  }
}

class _ConfirmDialog extends StatefulWidget {
  final BulkEmailPreview preview;
  final String? wing;
  const _ConfirmDialog(this.preview, this.wing);

  @override
  State<_ConfirmDialog> createState() => _ConfirmDialogState();
}

class _ConfirmDialogState extends State<_ConfirmDialog> {
  bool _flats = false;

  Widget _line(String label, int n) => Padding(
        padding: const EdgeInsets.symmetric(vertical: 3),
        child: Row(children: [
          Expanded(child: Text(label)),
          const SizedBox(width: 12),
          Text('$n', style: const TextStyle(fontWeight: FontWeight.w700)),
        ]),
      );

  @override
  Widget build(BuildContext context) {
    final p = widget.preview;
    final muted = TextStyle(fontSize: 12, color: AppTheme.textSecondary);
    return AlertDialog(
      title: Text(widget.wing == null
          ? context.tr('Email all bills?')
          : context.trf('Email {wing} bills?', {'wing': widget.wing!})),
      content: SizedBox(
        width: 360,
        child: SingleChildScrollView(
          child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.start, children: [
            _line(context.tr('Will be emailed'), p.toSend),
            if (p.sent > 0) _line(context.tr('Already emailed'), p.sent),
            if (p.waiting > 0) _line(context.tr('Already waiting'), p.waiting),
            if (p.skipped.isNotEmpty) ...[
              _line(context.tr('No email or owner, skipped'), p.skipped.length),
              TextButton(
                key: const Key('bulk-email-see-flats'),
                onPressed: () => setState(() => _flats = !_flats),
                child: Text(context.tr(_flats ? 'Hide flats' : 'See flats')),
              ),
              if (_flats)
                for (final s in p.skipped)
                  Text('${s.flatLabel}: ${skipReasonText(context, s.reason)}', style: muted),
            ],
            if (p.failed > 0) _line(context.tr('Failed earlier (use Retry)'), p.failed),
            if (p.unconfirmed > 0) _line(context.tr('May not have arrived'), p.unconfirmed),
            if (p.overLimit > 0) _line(context.tr('Over the daily limit, will wait'), p.overLimit),
            const SizedBox(height: 10),
            Text(context.tr('Paid bills are not included. Each bill goes to the flat\'s primary owner.'), style: muted),
          ]),
        ),
      ),
      actions: [
        TextButton(onPressed: () => Navigator.pop(context), child: Text(context.tr('Cancel'))),
        TextButton(
          key: const Key('bulk-email-confirm'),
          onPressed: p.toSend > 0 && p.enabled ? () => Navigator.pop(context, true) : null,
          child: Text(context.trf('Email {n} bills', {'n': p.toSend})),
        ),
      ],
    );
  }
}

typedef _Missed = ({MaintenanceBill bill, BillEmailLog row});

/// How far the emailing of the shown bills has got. Nothing until something has been emailed.
class BulkEmailProgress extends ConsumerWidget {
  final String cycleId, societyId;
  final String? wing, wingId;
  final List<MaintenanceBill> bills;
  final ValueChanged<MaintenanceBill> onOpen;
  const BulkEmailProgress({
    super.key,
    required this.cycleId,
    required this.societyId,
    required this.bills,
    required this.onOpen,
    this.wing,
    this.wingId,
  });

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final log = ref.watch(billEmailLogProvider(cycleId)).valueOrNull;
    if (log == null) return const SizedBox.shrink();
    final settings = ref.watch(billEmailSettingsProvider(societyId)).valueOrNull;
    // A pause is noted on the account while mail is going out, so read it again as the history moves.
    ref.listen(billEmailLogProvider(cycleId), (_, __) => ref.invalidate(billEmailSettingsProvider(societyId)));

    var sent = 0, waiting = 0, failed = 0, unconfirmed = 0, skipped = 0, retry = 0;
    var paused = false;
    final missed = <_Missed>[];
    for (final b in bills) {
      final row = billEmailState(log, b.id).current;
      if (row == null) continue;
      switch (row.status) {
        case 'sent':
          sent++;
        case 'queued' || 'sending':
          waiting++;
        case 'failed':
          failed++;
          if (row.sendNo == 1 && emailsInBulk(b)) retry++;
          if (settings?.lastTestOk == false && row.errorMessage == settings?.lastTestError) paused = true;
          missed.add((bill: b, row: row));
        case 'unconfirmed':
          unconfirmed++;
          missed.add((bill: b, row: row));
        case 'skipped':
          skipped++;
          missed.add((bill: b, row: row));
      }
    }
    final total = sent + waiting + failed + unconfirmed;
    if (total + skipped == 0) return const SizedBox.shrink();

    return Container(
      key: const Key('bulk-email-progress'),
      width: double.infinity,
      padding: const EdgeInsets.all(16),
      decoration: BoxDecoration(
        color: AppTheme.cardBg,
        borderRadius: BorderRadius.circular(AppTheme.radiusL),
        boxShadow: AppTheme.cardShadow,
      ),
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Text(
            wing == null ? context.tr('Bill emails') : '${context.tr('Bill emails')} · $wing',
            style: const TextStyle(fontSize: 14, fontWeight: FontWeight.w700)),
        const SizedBox(height: 8),
        Text(context.trf('Sent {sent} of {total}', {'sent': sent, 'total': total})),
        const SizedBox(height: 6),
        LinearProgressIndicator(value: total == 0 ? 0 : sent / total),
        const SizedBox(height: 6),
        Text(
            [
              if (waiting > 0) context.trf('{n} waiting', {'n': waiting}),
              if (failed > 0) context.trf('{n} failed', {'n': failed}),
              if (unconfirmed > 0) context.trf('{n} may not have arrived', {'n': unconfirmed}),
              if (skipped > 0) context.trf('{n} skipped', {'n': skipped}),
            ].join(' · '),
            style: TextStyle(fontSize: 12, color: AppTheme.textSecondary)),
        if (paused && waiting > 0) ...[
          const SizedBox(height: 6),
          Text(context.tr('Sending is paused: Gmail did not accept the password. Test the connection in Society Settings.'),
              style: TextStyle(fontSize: 12, color: kToneColors[AppTone.danger]!.foreground)),
        ],
        if (retry > 0 || missed.isNotEmpty) ...[
          const SizedBox(height: 8),
          Wrap(spacing: 8, runSpacing: 8, children: [
            if (retry > 0)
              OutlinedButton.icon(
                key: const Key('bulk-email-retry'),
                onPressed: (settings?.isEnabled ?? false) ? () => _retry(context, ref) : null,
                icon: const Icon(Icons.replay_rounded, size: 18),
                label: Text(context.trf('Retry failed ({n})', {'n': retry})),
              ),
            if (missed.isNotEmpty)
              TextButton(
                key: const Key('bulk-email-missed'),
                onPressed: () => _showMissed(context, missed),
                child: Text(context.tr('See who was missed')),
              ),
          ]),
        ],
      ]),
    );
  }

  Future<void> _retry(BuildContext context, WidgetRef ref) async {
    final messenger = ScaffoldMessenger.of(context);
    try {
      final queued = await ref.read(billEmailApiProvider).retryFailed(cycleId, wingId: wingId);
      if (context.mounted) {
        messenger.showSnackBar(SnackBar(content: Text(context.trf('{n} bills queued to be emailed', {'n': queued}))));
      }
    } catch (e) {
      messenger.showSnackBar(SnackBar(content: Text(friendlyErrorMessage(e))));
    } finally {
      if (context.mounted) ref.invalidate(billEmailLogProvider(cycleId));
    }
  }

  void _showMissed(BuildContext context, List<_Missed> missed) => showAppSheet<void>(
        context: context,
        builder: (ctx) => Material(
          color: AppTheme.cardBg,
          child: ConstrainedBox(
            constraints: BoxConstraints(maxHeight: MediaQuery.sizeOf(ctx).height * 0.9),
            child: ListView(shrinkWrap: true, padding: const EdgeInsets.fromLTRB(16, 48, 16, 24), children: [
              Text(ctx.tr('Not emailed'), style: const TextStyle(fontSize: 16, fontWeight: FontWeight.w700)),
              for (final m in missed)
                ListTile(
                  contentPadding: EdgeInsets.zero,
                  title: Text(m.bill.flatLabel),
                  subtitle: Text(switch (m.row.status) {
                    'skipped' => skipReasonText(ctx, m.row.skipReason),
                    'unconfirmed' => ctx.tr('May not have arrived'),
                    _ => m.row.errorMessage ?? ctx.tr('Not sent'),
                  }),
                  trailing: const Icon(Icons.chevron_right_rounded),
                  onTap: () {
                    Navigator.pop(ctx);
                    onOpen(m.bill);
                  },
                ),
            ]),
          ),
        ),
      );
}
