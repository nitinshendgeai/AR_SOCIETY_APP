import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:intl/intl.dart';
import 'package:ar_society_app/core/api/api_client.dart';
import 'package:ar_society_app/core/l10n/app_locale.dart';
import 'package:ar_society_app/core/theme/app_theme.dart';
import 'package:ar_society_app/features/auth/presentation/providers/auth_provider.dart';
import 'package:ar_society_app/features/maintenance_billing/data/bill_email_api.dart';
import 'package:ar_society_app/features/maintenance_billing/data/maintenance_billing_api.dart';
import 'package:ar_society_app/shared/widgets/app_form.dart';
import 'package:ar_society_app/shared/widgets/app_widgets.dart';

const _skipReasons = {
  'no_primary_owner': 'No primary owner is recorded for this flat',
  'primary_opted_out_no_alternate': 'The primary owner opted out and no one else is authorised',
  'no_email_no_alternate': 'No usable email for the primary owner or an authorised co-owner',
  'no_longer_eligible': 'The recipient was no longer eligible at the time of sending',
};

String _sendSummary(BuildContext context, BillEmailLog row) {
  final who = [row.recipientName, row.recipientEmail].whereType<String>().join(', ');
  return switch (row.status) {
    'sent' => context.trf('Sent to {who}', {'who': who}) +
        (row.sentAt == null ? '' : ' · ${DateFormat('d MMM, h:mm a').format(row.sentAt!)}'),
    'failed' => '${context.tr('Not sent')}: ${row.errorMessage ?? ''}',
    'unconfirmed' => context.tr('May not have arrived: the connection was lost while sending'),
    'skipped' => '${context.tr('Not sent')}: ${skipReasonText(context, row.skipReason)}',
    'sending' => context.tr('Sending'),
    _ => context.tr('Waiting to be sent'),
  };
}

/// Why nobody could be emailed, in words.
String skipReasonText(BuildContext context, String? reason) =>
    context.tr(_skipReasons[reason] ?? 'Nobody is eligible');

/// This bill's send that counts (the highest numbered one; a skip without a number sits beside it) and its newest row.
({BillEmailLog? current, BillEmailLog? newest}) billEmailState(List<BillEmailLog> all, String billId) {
  final rows = all.where((r) => r.billId == billId).toList();
  final numbered = rows.where((r) => r.sendNo != null).toList()..sort((a, b) => b.sendNo!.compareTo(a.sendNo!));
  return (current: numbered.firstOrNull ?? rows.firstOrNull, newest: rows.firstOrNull);
}

String _societyOf(WidgetRef ref, String? given) => given ?? ref.read(currentUserProvider)?.societyId ?? '';

/// The email button that sits with View, Download and Share: Email bill, Retry or Send again, as the history calls for.
class BillEmailButton extends ConsumerStatefulWidget {
  final MaintenanceBill bill;
  final String? societyId;
  const BillEmailButton({super.key, required this.bill, this.societyId});

  @override
  ConsumerState<BillEmailButton> createState() => _BillEmailButtonState();
}

class _BillEmailButtonState extends ConsumerState<BillEmailButton> {
  bool _busy = false;

  Future<void> _run(Future<BillEmailLog> Function(BillEmailApi api) action) async {
    setState(() => _busy = true);
    final messenger = ScaffoldMessenger.of(context);
    try {
      final row = await action(ref.read(billEmailApiProvider));
      if (mounted) messenger.showSnackBar(SnackBar(content: Text(_sendSummary(context, row))));
    } catch (e) {
      if (mounted) messenger.showSnackBar(SnackBar(content: Text(friendlyErrorMessage(e))));
    } finally {
      if (mounted) {
        // Also after an error: a lost reply may still have sent it.
        ref.invalidate(billEmailLogProvider(widget.bill.cycleId));
        setState(() => _busy = false);
      }
    }
  }

  Future<void> _send() async {
    final yes = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: Text(context.tr('Email this bill?')),
        content: Text(context.tr('The bill PDF goes to the flat\'s primary owner, or to an authorised co-owner.')),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx), child: Text(context.tr('Cancel'))),
          TextButton(
              key: const Key('bill-email-confirm'),
              onPressed: () => Navigator.pop(ctx, true),
              child: Text(context.tr('Email bill'))),
        ],
      ),
    );
    if (yes == true) await _run((api) => api.send(widget.bill.id));
  }

  Future<void> _sendAgain(BillEmailLog last) async {
    final reason = await askReason(context,
        title: context.tr('Send this bill again?'),
        warning: last.status == 'unconfirmed'
            ? context.tr('The last one may have arrived, so the owner could receive it twice.')
            : null,
        action: context.tr('Send again'));
    if (reason != null) await _run((api) => api.send(widget.bill.id, resendOf: last.id, reason: reason));
  }

  @override
  Widget build(BuildContext context) {
    final log = ref.watch(billEmailLogProvider(widget.bill.cycleId)).valueOrNull;
    final settings = ref.watch(billEmailSettingsProvider(_societyOf(ref, widget.societyId))).valueOrNull;
    final current = log == null ? null : billEmailState(log, widget.bill.id).current;
    final ready = !_busy && log != null && (settings?.isEnabled ?? false);

    final (String label, VoidCallback? onTap) = switch (current?.status) {
      'sending' => (context.tr('Sending'), null),
      'queued' => (context.tr('Waiting to be sent'), null),
      'failed' => (context.tr('Retry'), () => _run((api) => api.retry(current!.id))),
      'sent' || 'unconfirmed' => (context.tr('Send again'), () => _sendAgain(current!)),
      'skipped' when (current!.sendNo ?? 0) > 1 => (context.tr('Send again'), () => _sendAgain(current)),
      _ => (context.tr('Email bill'), _send),
    };
    return OutlinedButton.icon(
      key: const Key('bill-email-action'),
      onPressed: ready ? onTap : null,
      icon: _busy
          ? const SizedBox(width: 16, height: 16, child: CircularProgressIndicator(strokeWidth: 2))
          : const Icon(Icons.mail_outline_rounded, size: 18),
      label: Text(label),
    );
  }
}

/// The office's note under those buttons: whether the bill was emailed, to whom, or why not.
class BillEmailCard extends ConsumerWidget {
  final MaintenanceBill bill;
  final String? societyId;
  const BillEmailCard({super.key, required this.bill, this.societyId});

  static bool appliesTo(MaintenanceBill bill) => !const {'draft', 'generated', 'cancelled'}.contains(bill.status);

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final log = ref.watch(billEmailLogProvider(bill.cycleId));
    final settings = ref.watch(billEmailSettingsProvider(_societyOf(ref, societyId))).valueOrNull;
    return Container(
      width: double.infinity,
      padding: const EdgeInsets.all(16),
      decoration: BoxDecoration(
        color: AppTheme.cardBg,
        borderRadius: BorderRadius.circular(AppTheme.radiusL),
        boxShadow: AppTheme.cardShadow,
      ),
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Text(context.tr('Email'), style: const TextStyle(fontSize: 14, fontWeight: FontWeight.w700)),
        const SizedBox(height: 8),
        log.when(
          loading: () => const LinearProgressIndicator(),
          error: (e, _) => AppErrorState(
              compact: true,
              message: friendlyErrorMessage(e),
              onRetry: () => ref.invalidate(billEmailLogProvider(bill.cycleId))),
          data: (all) {
            final (:current, :newest) = billEmailState(all, bill.id);
            final muted = TextStyle(fontSize: 12, color: AppTheme.textSecondary);
            return Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Text(current == null ? context.tr('Not emailed yet') : _sendSummary(context, current)),
              if (newest != null && current != null && newest.id != current.id && newest.status == 'skipped')
                Text(_sendSummary(context, newest), style: muted),
              if (settings != null && !settings.isEnabled)
                Text(context.tr('Bill email is turned off. The Society Admin turns it on in Society Settings.'),
                    style: muted),
            ]);
          },
        ),
      ]),
    );
  }
}

/// A dialog that will not close on "yes" until a reason is typed. Null: cancelled.
Future<String?> askReason(BuildContext context, {required String title, String? warning, required String action}) {
  return showDialog<String>(
    context: context,
    builder: (_) => _ReasonDialog(title: title, warning: warning, action: action),
  );
}

class _ReasonDialog extends StatefulWidget {
  final String title, action;
  final String? warning;
  const _ReasonDialog({required this.title, this.warning, required this.action});

  @override
  State<_ReasonDialog> createState() => _ReasonDialogState();
}

class _ReasonDialogState extends State<_ReasonDialog> {
  final _reason = TextEditingController();

  @override
  void dispose() {
    _reason.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => AlertDialog(
        title: Text(widget.title),
        content: Column(mainAxisSize: MainAxisSize.min, children: [
          if (widget.warning != null) ...[Text(widget.warning!), const SizedBox(height: 12)],
          FormFieldBox(
              label: 'Reason',
              required: true,
              child: TextField(key: const Key('reason-field'), controller: _reason, autofocus: true, maxLength: 300)),
        ]),
        actions: [
          TextButton(onPressed: () => Navigator.pop(context), child: Text(context.tr('Cancel'))),
          TextButton(
            key: const Key('reason-ok'),
            onPressed: () {
              final text = _reason.text.trim();
              if (text.isNotEmpty) Navigator.pop(context, text);
            },
            child: Text(widget.action),
          ),
        ],
      );
}
