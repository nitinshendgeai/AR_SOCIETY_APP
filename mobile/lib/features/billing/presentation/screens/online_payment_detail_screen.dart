import 'dart:typed_data';

import 'package:flutter/material.dart';
import 'package:ar_society_app/core/motion/loading.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:ar_society_app/core/api/api_client.dart';
import 'package:ar_society_app/core/l10n/app_locale.dart';
import 'package:ar_society_app/core/theme/app_theme.dart';
import 'package:ar_society_app/features/accounts/presentation/widgets/accounts_widgets.dart' show PdfMenuButton;
import 'package:ar_society_app/features/auth/presentation/providers/auth_provider.dart';
import 'package:ar_society_app/features/billing/data/repositories/billing_repository.dart';
import 'package:ar_society_app/features/billing/domain/entities/billing_entities.dart';
import 'package:ar_society_app/features/billing/presentation/providers/billing_providers.dart';
import 'package:ar_society_app/features/billing/presentation/widgets/edit_payment_dialog.dart';
import 'package:ar_society_app/shared/widgets/app_data_table.dart' show tableMoney;
import 'package:ar_society_app/shared/widgets/app_widgets.dart';
import 'package:ar_society_app/shared/widgets/app_form.dart';
import 'package:ar_society_app/features/maintenance_billing/data/maintenance_billing_api.dart' show formatRupees;
import 'package:ar_society_app/features/maintenance_billing/presentation/screens/maintenance_bill_detail_screen.dart' show BillFormatView;

class OnlinePaymentDetailScreen extends ConsumerStatefulWidget {
  final String paymentId;
  const OnlinePaymentDetailScreen({super.key, required this.paymentId});

  @override
  ConsumerState<OnlinePaymentDetailScreen> createState() => _OnlinePaymentDetailScreenState();
}

class _OnlinePaymentDetailScreenState extends ConsumerState<OnlinePaymentDetailScreen> {
  bool _updating = false;

  OnlinePaymentEntity? _findPayment(String societyId) {
    final list = ref.watch(onlinePaymentsProvider(societyId)).valueOrNull;
    if (list == null) return null;
    for (final p in list) {
      if (p.id == widget.paymentId) return p;
    }
    return null;
  }

  Future<void> _updateStatus(String societyId, String status) async {
    final notesCtrl = TextEditingController();
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: Text(status == 'reconciled' ? 'Mark Reconciled?' : 'Reject Submission?'),
        content: FormFieldBox(label: 'Notes (optional)', child: TextField(
          controller: notesCtrl,
          maxLines: 2,
          decoration: const InputDecoration(),
        )),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancel')),
          ElevatedButton(
            style: ElevatedButton.styleFrom(
                backgroundColor: status == 'rejected' ? AppTheme.error : AppTheme.success),
            onPressed: () => Navigator.pop(ctx, true),
            child: const Text('Confirm'),
          ),
        ],
      ),
    );
    if (confirmed != true) return;

    setState(() => _updating = true);
    try {
      await ref.read(onlinePaymentsProvider(societyId).notifier).updateStatus(
            widget.paymentId, status,
            reviewNotes: notesCtrl.text.trim().isEmpty ? null : notesCtrl.text.trim(),
          );
    } catch (e) {
      if (mounted) showErrorToast(context, e);
    } finally {
      if (mounted) setState(() => _updating = false);
    }
  }

  /// Correct the date the payment was received on: a date and the reason, then the receipt moves to it.
  Future<void> _changeDate(String societyId, OnlinePaymentEntity payment) async {
    final picked = await showDatePicker(
      context: context,
      helpText: 'Payment ${payment.receiptNumber} was received on',
      initialDate: payment.paymentDate,
      firstDate: DateTime(2020),
      lastDate: DateTime.now(),
    );
    if (picked == null || picked == payment.paymentDate || !mounted) return;
    final reasonCtrl = TextEditingController(text: 'Date was entered wrongly');
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('Change the payment date?'),
        content: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.start, children: [
          Text(
            '${_dmy(payment.paymentDate)} becomes ${_dmy(picked)}. The receipt voucher is cancelled (the books keep it, '
            'with the reason) and posted again on the new date, in that year\'s numbering; the bills it settled are '
            'set off again for the same amounts.',
            style: const TextStyle(fontSize: 13),
          ),
          const SizedBox(height: 12),
          TextField(
            key: const Key('payment-date-reason'),
            controller: reasonCtrl,
            decoration: const InputDecoration(labelText: 'Reason'),
          ),
        ]),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancel')),
          ElevatedButton(
            key: const Key('payment-date-confirm'),
            onPressed: () => Navigator.pop(ctx, true),
            child: const Text('Change date'),
          ),
        ],
      ),
    );
    final reason = reasonCtrl.text.trim();      // not disposed: the dialog is still closing and reads it
    if (ok != true || !mounted) return;
    setState(() => _updating = true);
    try {
      await ref.read(onlinePaymentsProvider(societyId).notifier).changeDate(widget.paymentId, picked, reason);
      if (mounted) AppToast.success(context, 'Payment date changed to ${_dmy(picked)}');
    } catch (e) {
      if (mounted) showErrorToast(context, e);
    } finally {
      if (mounted) setState(() => _updating = false);
    }
  }

  /// Correct an advance that was entered wrongly (society admin, while none of it is set off against a bill).
  Future<void> _edit(String societyId, OnlinePaymentEntity payment) async {
    final data = await showDialog<Map<String, dynamic>>(
      context: context,
      builder: (_) => EditPaymentDialog(payment: payment),
    );
    if (data == null || !mounted) return;
    setState(() => _updating = true);
    try {
      await ref.read(onlinePaymentsProvider(societyId).notifier).edit(widget.paymentId, data);
      if (mounted) AppToast.success(context, context.tr('Payment updated'));
    } catch (e) {
      if (mounted) showErrorToast(context, e);
    } finally {
      if (mounted) setState(() => _updating = false);
    }
  }

  static String _dmy(DateTime d) => '${d.day}/${d.month}/${d.year}';

  /// Distinct bills this payment is on or was set off against, oldest first.
  List<String> _billIds(OnlinePaymentEntity p) {
    final ids = <String>[
      for (final a in p.liveSetOffs) a.billId,
      if (p.billId != null) p.billId!,
    ];
    return ids.toSet().toList();
  }

  /// The receipt's PDF, from memory rather than a temp file, so it works on the web too.
  Future<Uint8List> _loadReceipt() async {
    final result = await ref.read(billingRepositoryProvider).getReceiptPdfBytes(widget.paymentId);
    return switch (result) {
      BillingSuccess(:final data) => data,
      BillingFailure(:final message) => throw Exception(message),
    };
  }

  @override
  Widget build(BuildContext context) {
    final societyId = ref.watch(currentUserProvider)?.societyId;
    if (societyId == null) {
      return const Scaffold(body: Center(child: Text('No society context')));
    }
    final payment = _findPayment(societyId);
    if (payment == null) {
      return const Scaffold(body: const AppLoader());
    }

    return AppPage(
      title: payment.receiptNumber,
      body: ListView(
        padding: const EdgeInsets.all(20),
        children: [
          // The bill(s) this payment settles, in the same format as Maintenance Billing.
          for (final id in _billIds(payment)) ...[
            BillFormatView(billId: id),
            const SizedBox(height: 16),
          ],
          Card(
            child: Padding(
              padding: const EdgeInsets.all(16),
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                _row('Flat', '${payment.wingName ?? '-'} / ${payment.flatNumber ?? '-'}'),
                _row('Amount', formatRupees(payment.amount)),
                if (!payment.isOnBill) _row('On Account Of', onlinePaymentPurposeLabel(payment.purpose)),
                _row('Payment Date', _dmy(payment.paymentDate)),
                if ((ref.watch(currentUserProvider)?.isAdminOrCommittee ?? false) && !payment.isRejected)
                  Align(
                    alignment: Alignment.centerLeft,
                    child: TextButton.icon(
                      key: const Key('payment-change-date'),
                      onPressed: _updating ? null : () => _changeDate(societyId, payment),
                      icon: const Icon(Icons.edit_calendar_rounded, size: 18),
                      label: const Text('Change date'),
                    ),
                  ),
                if ((ref.watch(currentUserProvider)?.isAdmin ?? false) && !payment.isRejected)
                  payment.liveSetOffs.isEmpty
                      ? Align(
                          alignment: Alignment.centerLeft,
                          child: TextButton.icon(
                            key: const Key('payment-edit'),
                            onPressed: _updating ? null : () => _edit(societyId, payment),
                            icon: const Icon(Icons.edit_rounded, size: 18),
                            label: Text(context.tr('Edit payment')),
                          ),
                        )
                      : Padding(
                          padding: const EdgeInsets.only(bottom: 8),
                          child: Text(
                            context.tr('Already adjusted against a bill, so it cannot be edited.'),
                            style: TextStyle(fontSize: 12, color: AppTheme.textSecondary),
                          ),
                        ),
                _row('Payment Mode', paymentModeLabel(payment.paymentMode)),
                _row('Transaction Ref', payment.transactionRef ?? '-'),
                _row('Bank', payment.bankName ?? '-'),
                _row('Status', reconciliationStatusLabel(payment.status)),
                if (payment.notes != null) _row('Notes', payment.notes!),
                if (payment.reviewNotes != null) _row('Review Notes', payment.reviewNotes!),
              ]),
            ),
          ),
          const SizedBox(height: 16),
          _SetOffCard(payment),
          const SizedBox(height: 16),
          const Text('Screenshot', style: TextStyle(fontWeight: FontWeight.w700, fontSize: 14)),
          const SizedBox(height: 8),
          if (!payment.hasScreenshot)
            Text('No screenshot attached', style: TextStyle(color: AppTheme.textSecondary, fontSize: 13))
          else
            Consumer(builder: (context, ref, _) {
              final screenshotAsync = ref.watch(onlinePaymentScreenshotProvider(widget.paymentId));
              return screenshotAsync.when(
                loading: () => const AppLoader(),
                error: (e, _) => Text(friendlyErrorMessage(e), style: TextStyle(color: AppTheme.error)),
                data: (bytes) => ClipRRect(
                  borderRadius: BorderRadius.circular(8),
                  child: Image.memory(bytes, fit: BoxFit.contain),
                ),
              );
            }),
          const SizedBox(height: 20),
          PdfMenuButton(
            load: _loadReceipt,
            fileName: 'Receipt-${payment.receiptNumber}.pdf',
            subject: 'Payment Receipt ${payment.receiptNumber}',
          ),
          if (payment.isPending) ...[
            const SizedBox(height: 20),
            const Text('Reconciliation', style: TextStyle(fontWeight: FontWeight.w700, fontSize: 14)),
            const SizedBox(height: 8),
            Row(children: [
              Expanded(
                child: ElevatedButton.icon(
                  style: ElevatedButton.styleFrom(backgroundColor: AppTheme.success),
                  onPressed: _updating ? null : () => _updateStatus(societyId, 'reconciled'),
                  icon: const Icon(Icons.check_circle_outline),
                  label: const Text('Reconciled'),
                ),
              ),
              const SizedBox(width: 12),
              Expanded(
                child: OutlinedButton.icon(
                  style: OutlinedButton.styleFrom(foregroundColor: AppTheme.error, side: BorderSide(color: AppTheme.error.withOpacity(0.5))),
                  onPressed: _updating ? null : () => _updateStatus(societyId, 'rejected'),
                  icon: const Icon(Icons.cancel_outlined),
                  label: const Text('Reject'),
                ),
              ),
            ]),
          ],
        ],
      ),
    );
  }

  Widget _row(String label, String value) => Padding(
        padding: const EdgeInsets.only(bottom: 8),
        child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
          SizedBox(width: 120, child: Text(label, style: TextStyle(color: AppTheme.textSecondary))),
          Expanded(child: Text(value, style: const TextStyle(fontWeight: FontWeight.w500))),
        ]),
      );
}

/// The bills a payment was set off against, oldest first, and the advance
/// left over. Set-offs undone by a rejection or a cancelled bill are shown
/// struck out with the reason.
class _SetOffCard extends StatelessWidget {
  final OnlinePaymentEntity payment;
  const _SetOffCard(this.payment);

  static String _rs(double v) => tableMoney(v);

  Widget _figure(String label, String value) => Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Text(label, style: TextStyle(fontSize: 12, color: AppTheme.textSecondary)),
        Text(value, style: const TextStyle(fontSize: 16, fontWeight: FontWeight.w700)),
      ]);

  @override
  Widget build(BuildContext context) {
    final live = payment.liveSetOffs;
    final released = payment.setOffs.where((a) => !a.isLive).toList();
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          const Text('Set off against bills', style: TextStyle(fontWeight: FontWeight.w700, fontSize: 14)),
          const SizedBox(height: 4),
          Text('A payment settles the flat\'s open bills, oldest first. Anything over is kept as an '
              'advance and set off against the next bill.',
              style: TextStyle(fontSize: 12, color: AppTheme.textSecondary)),
          const SizedBox(height: 10),
          if (payment.isAdvance) ...[
            Wrap(spacing: 24, runSpacing: 8, children: [
              _figure(context.tr('Advance received'), _rs(double.tryParse(payment.amount) ?? 0)),
              _figure(context.trf('Adjusted in bills: {count}', {'count': payment.adjustedBillCount}),
                  _rs(payment.appliedAmount)),
              _figure(context.tr('Advance Balance'), _rs(payment.unappliedAmount)),
            ]),
            const Divider(height: 20),
          ],
          if (live.isEmpty && payment.unappliedAmount <= 0)
            Text(payment.isRejected ? 'Rejected — not set off against any bill.' : 'Not set off against any bill.',
                style: TextStyle(fontSize: 13, color: AppTheme.textSecondary)),
          for (final a in live)
            Padding(
              padding: const EdgeInsets.only(bottom: 6),
              child: Row(children: [
                Icon(Icons.check_circle_rounded, size: 16, color: AppTheme.success),
                const SizedBox(width: 8),
                Expanded(child: Text('Bill ${a.invoiceNumber ?? a.billId}', style: const TextStyle(fontSize: 13.5))),
                Text(_rs(a.amount), style: const TextStyle(fontSize: 13.5, fontWeight: FontWeight.w600)),
              ]),
            ),
          if (payment.unappliedAmount > 0)
            Padding(
              padding: const EdgeInsets.only(bottom: 6),
              child: Row(children: [
                Icon(Icons.savings_outlined, size: 16, color: AppTheme.primary),
                const SizedBox(width: 8),
                const Expanded(
                    child: Text('Advance — for the next bill', style: TextStyle(fontSize: 13.5))),
                Text(_rs(payment.unappliedAmount), style: const TextStyle(fontSize: 13.5, fontWeight: FontWeight.w600)),
              ]),
            ),
          for (final a in released)
            Padding(
              padding: const EdgeInsets.only(bottom: 6),
              child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
                Icon(Icons.undo_rounded, size: 16, color: AppTheme.textTertiary),
                const SizedBox(width: 8),
                Expanded(
                  child: Text('Bill ${a.invoiceNumber ?? a.billId} — undone${a.releasedReason == null ? '' : ': ${a.releasedReason}'}',
                      style: TextStyle(fontSize: 12.5, color: AppTheme.textSecondary)),
                ),
                Text(_rs(a.amount),
                    style: TextStyle(
                        fontSize: 12.5, color: AppTheme.textTertiary, decoration: TextDecoration.lineThrough)),
              ]),
            ),
        ]),
      ),
    );
  }
}
