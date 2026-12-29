import 'dart:typed_data';
import 'package:ar_society_app/features/maintenance_billing/presentation/widgets/bill_email_card.dart';
import 'package:ar_society_app/core/motion/loading.dart';
import 'package:flutter/material.dart';
import 'package:ar_society_app/core/l10n/app_locale.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:ar_society_app/core/api/api_client.dart';
import 'package:ar_society_app/core/theme/app_theme.dart';
import 'package:ar_society_app/features/billing/domain/entities/billing_entities.dart' show paymentModeLabel;
import 'package:ar_society_app/features/billing/presentation/screens/online_payment_submit_screen.dart';
import 'package:ar_society_app/features/maintenance_billing/presentation/widgets/pay_widgets.dart';
import 'package:ar_society_app/features/maintenance_billing/data/maintenance_billing_api.dart';
import 'package:ar_society_app/features/maintenance_billing/presentation/providers/maintenance_billing_providers.dart';
import 'package:ar_society_app/features/maintenance_billing/presentation/screens/billing_cycle_screen.dart' show billStatusColor;
import 'package:ar_society_app/features/accounts/presentation/widgets/accounts_widgets.dart'
    show PdfDelivery, deliverPdfAs;
import 'package:ar_society_app/shared/widgets/app_widgets.dart';
import 'package:ar_society_app/shared/widgets/app_form.dart';

/// One maintenance bill. [canManage] (society side) adds Issue / Record
/// Payment / Cancel; residents get the read-only view plus PDF sharing.
/// Wing_Flat_Cycle.pdf, e.g. B-Wing_2305_Sept-2026-To-Nov-2026.pdf, as the server names the bills in the ZIP.
String billPdfName(MaintenanceBill bill) {
  String clean(String? text) => (text ?? '')
      .replaceAll(RegExp(r'[^\p{L}\p{M}\p{N}]+', unicode: true), '-')
      .replaceAll(RegExp(r'^-+|-+$'), '');
  final parts = [clean(bill.wingName), clean(bill.flatNumber), clean(bill.cycleName)];
  // With a part unknown the name could repeat, so the invoice number (never repeated) is used instead.
  return parts.any((p) => p.isEmpty) ? '${bill.invoiceNumber}.pdf' : '${parts.join('_')}.pdf';
}

class MaintenanceBillDetailScreen extends ConsumerStatefulWidget {
  final String billId;
  final String? societyId;
  final bool canManage;
  const MaintenanceBillDetailScreen({
    super.key,
    required this.billId,
    this.societyId,
    this.canManage = false,
  });

  @override
  ConsumerState<MaintenanceBillDetailScreen> createState() => _MaintenanceBillDetailScreenState();
}

class _MaintenanceBillDetailScreenState extends ConsumerState<MaintenanceBillDetailScreen> {
  bool _busy = false;
  bool _withReceipts = true; // print with the flat's last receipt

  void _refresh(MaintenanceBill bill) {
    ref.invalidate(maintenanceBillProvider(widget.billId));
    if (widget.societyId != null) invalidateCycle(ref, widget.societyId!, bill.cycleId);
    ref.invalidate(myBillsProvider);
  }

  Future<void> _run(MaintenanceBill bill, Future<void> Function() action, String done) async {
    setState(() => _busy = true);
    try {
      await action();
      _refresh(bill);
      if (mounted) AppToast.success(context, done);
    } catch (e) {
      if (mounted) showErrorToast(context, e);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  /// The bill's PDF: shown (to read or print), saved, or handed to the share sheet (WhatsApp, e-mail, ...).
  Future<void> _pdf(MaintenanceBill bill, PdfDelivery how) => _deliver(
        () => ref.read(maintenanceBillingApiProvider).billPdf(bill.id, withReceipts: _withReceipts),
        fileName: billPdfName(bill),
        subject: 'Maintenance Bill ${bill.invoiceNumber}',
        how: how,
      );

  /// The same for a payment's receipt — a separate document from the bill.
  Future<void> _receipt(BillPayment p, PdfDelivery how) => _deliver(
        () => ref.read(maintenanceBillingApiProvider).receiptPdf(p.receiptNumber),
        fileName: 'Receipt-${p.receiptNumber}.pdf',
        subject: 'Payment Receipt ${p.receiptNumber}',
        how: how,
      );

  Future<void> _deliver(Future<Uint8List> Function() load,
      {required String fileName, required String subject, required PdfDelivery how}) async {
    setState(() => _busy = true);
    try {
      await deliverPdfAs(context, load, fileName, how, subject: subject);
    } catch (e) {
      if (mounted) showErrorToast(context, e);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Widget _pdfButtons(MaintenanceBill bill) {
    Widget button(String key, IconData icon, String label, PdfDelivery how) => OutlinedButton.icon(
          key: Key(key),
          onPressed: _busy ? null : () => _pdf(bill, how),
          icon: Icon(icon, size: 18),
          label: Text(context.tr(label)),
        );
    return Wrap(spacing: 8, runSpacing: 8, children: [
      button('bill-view', Icons.print_rounded, 'View / Print', PdfDelivery.open),
      button('bill-download', Icons.download_rounded, 'Download', PdfDelivery.download),
      button('bill-share', Icons.share_rounded, 'WhatsApp / Share', PdfDelivery.share),
      if (widget.canManage && BillEmailCard.appliesTo(bill)) BillEmailButton(bill: bill, societyId: widget.societyId),
    ]);
  }

  Future<void> _cancel(MaintenanceBill bill) async {
    final reasonCtrl = TextEditingController();
    final reason = await showDialog<String>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: Text(context.tr('Cancel this bill?')),
        content: Column(mainAxisSize: MainAxisSize.min, children: [
          Text('${bill.flatLabel} · ${formatRupees(bill.totalAmount)}\n'
              'The amount is removed from the flat\'s dues.'),
          const SizedBox(height: 12),
          FormFieldBox(label: 'Reason', required: true, child: TextField(
            controller: reasonCtrl,
            autofocus: true,
            decoration: const InputDecoration(hintText: 'e.g. Raised in error'),
          )),
        ]),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx), child: Text(context.tr('Keep Bill'))),
          TextButton(
            style: TextButton.styleFrom(foregroundColor: AppTheme.error),
            onPressed: () {
              if (reasonCtrl.text.trim().isNotEmpty) Navigator.pop(ctx, reasonCtrl.text.trim());
            },
            child: Text(context.tr('Cancel Bill')),
          ),
        ],
      ),
    );
    if (reason == null) return;
    await _run(bill, () => ref.read(maintenanceBillingApiProvider).cancelBill(bill.id, reason),
        'Bill cancelled');
  }

  Future<void> _recordPayment(MaintenanceBill bill) async {
    await Navigator.push(context, MaterialPageRoute(
      builder: (_) => OnlinePaymentSubmitScreen(
        presetWingId: bill.wingId,
        presetFlatId: bill.flatId,
        presetBillId: bill.id,
        presetAmount: bill.outstanding,
      ),
    ));
    _refresh(bill);
  }

  @override
  Widget build(BuildContext context) {
    final billAsync = ref.watch(maintenanceBillProvider(widget.billId));
    return AppPage(
      title: billAsync.valueOrNull?.invoiceNumber ?? 'Bill',
      actions: [
          if (billAsync.valueOrNull != null) ...[
            IconButton(
              key: const Key('bill-receipts-toggle'),
              tooltip: _withReceipts
                  ? 'Printing with the last receipt (tap to leave them out)'
                  : 'Printing without the last receipt (tap to include them)',
              icon: Icon(_withReceipts ? Icons.receipt_long_rounded : Icons.receipt_long_outlined),
              onPressed: () => setState(() => _withReceipts = !_withReceipts),
            ),
          ],
        ],
      bottomNavigationBar: billAsync.valueOrNull == null ? null : _actions(billAsync.value!),
      body: billAsync.when(
        loading: () => const AppLoader(),
        error: (e, _) => AppErrorState(
            message: friendlyErrorMessage(e), onRetry: () => ref.invalidate(maintenanceBillProvider(widget.billId))),
        data: (bill) => RefreshIndicator(
          onRefresh: () async => _refresh(bill),
          child: ListView(
            padding: const EdgeInsets.all(16),
            children: [
              BillSummaryCard(bill: bill),
              const SizedBox(height: 12),
              _pdfButtons(bill),
              const SizedBox(height: 16),
              if (widget.canManage && BillEmailCard.appliesTo(bill)) ...[
                BillEmailCard(bill: bill, societyId: widget.societyId),
                const SizedBox(height: 16),
              ],
              BillSection(title: 'Charges', child: BillChargesList(bill: bill)),
              const SizedBox(height: 16),
              if (bill.advance != null) ...[
                BillAdvanceSection(advance: bill.advance!),
                const SizedBox(height: 16),
              ],
              BillSection(
                title: 'Payments',
                child: bill.payments.isEmpty
                    ? Padding(
                        padding: EdgeInsets.symmetric(vertical: 8),
                        child: Text(context.tr('No payments recorded yet'),
                            style: TextStyle(color: AppTheme.textSecondary)),
                      )
                    : Column(children: [
                        for (final p in bill.payments)
                          ListTile(
                            contentPadding: EdgeInsets.zero,
                            leading: Icon(Icons.check_circle_rounded, color: AppTheme.success),
                            title: Text(formatRupees(p.amount),
                                style: const TextStyle(fontWeight: FontWeight.w600)),
                            subtitle: Text([
                              formatBillDate(p.paymentDate),
                              paymentModeLabel(p.paymentMode),
                              p.receiptNumber,
                            ].join(' · ')),
                            trailing: Row(mainAxisSize: MainAxisSize.min, children: [
                              IconButton(
                                tooltip: context.tr('View / Print'),
                                icon: const Icon(Icons.print_rounded),
                                onPressed: _busy ? null : () => _receipt(p, PdfDelivery.open),
                              ),
                              IconButton(
                                tooltip: 'Download receipt',
                                icon: const Icon(Icons.download_rounded),
                                onPressed: _busy ? null : () => _receipt(p, PdfDelivery.download),
                              ),
                              IconButton(
                                tooltip: 'Share receipt',
                                icon: const Icon(Icons.share_rounded),
                                onPressed: _busy ? null : () => _receipt(p, PdfDelivery.share),
                              ),
                            ]),
                          ),
                      ]),
              ),
              if (bill.isCancelled && bill.cancellationReason != null) ...[
                const SizedBox(height: 16),
                BillSection(title: 'Cancelled', child: Text(bill.cancellationReason!)),
              ],
              if (!widget.canManage && bill.canRecordPayment) ...[
                const SizedBox(height: 16),
                Text(context.tr('Pay the society, then tell the office. Your bill updates here once they have checked the payment.'),
                  style: TextStyle(fontSize: 12, color: AppTheme.textSecondary),
                ),
                const SizedBox(height: 8),
                Row(children: [
                  Expanded(
                    child: ElevatedButton.icon(
                      onPressed: () => showHowToPaySheet(context, bill: bill),
                      icon: const Icon(Icons.payments_rounded, size: 18),
                      label: Text(context.tr('Pay this bill')),
                    ),
                  ),
                ]),
              ],
            ],
          ),
        ),
      ),
    );
  }

  Widget? _actions(MaintenanceBill bill) {
    if (!widget.canManage) return null;
    final buttons = <Widget>[
      if (!bill.isPaid && !bill.isCancelled)
        OutlinedButton(
          style: OutlinedButton.styleFrom(foregroundColor: AppTheme.error),
          onPressed: _busy ? null : () => _cancel(bill),
          child: Text(context.tr('Cancel Bill')),
        ),
      if (bill.isGenerated)
        ElevatedButton(
          onPressed: _busy ? null : () => _run(bill,
              () => ref.read(maintenanceBillingApiProvider).issueBill(bill.id), 'Bill issued'),
          child: Text(context.tr('Issue Bill')),
        )
      else if (bill.canRecordPayment)
        ElevatedButton(
          onPressed: _busy ? null : () => _recordPayment(bill),
          child: Text(context.tr('Record Payment')),
        ),
    ];
    if (buttons.isEmpty) return null;
    return SafeArea(
      child: Padding(
        padding: const EdgeInsets.fromLTRB(16, 8, 16, 12),
        child: Row(children: [
          for (var i = 0; i < buttons.length; i++) ...[
            if (i > 0) const SizedBox(width: 12),
            Expanded(child: buttons[i]),
          ],
        ]),
      ),
    );
  }
}

class BillSummaryCard extends StatelessWidget {
  final MaintenanceBill bill;
  const BillSummaryCard({required this.bill});

  @override
  Widget build(BuildContext context) {
    final status = bill.displayStatus;
    final color = billStatusColor(status);
    final settled = bill.isPaid || bill.isCancelled;
    return Container(
      padding: const EdgeInsets.all(16),
      decoration: BoxDecoration(
        color: AppTheme.cardBg,
        borderRadius: BorderRadius.circular(AppTheme.radiusL),
        boxShadow: AppTheme.cardShadow,
      ),
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Row(children: [
          Expanded(
            child: Text(bill.flatLabel.isEmpty ? '—' : bill.flatLabel,
                style: const TextStyle(fontSize: 16, fontWeight: FontWeight.w600)),
          ),
          Container(
            padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 4),
            decoration: BoxDecoration(
              color: color.withOpacity(0.12),
              borderRadius: BorderRadius.circular(AppTheme.radiusXl),
            ),
            child: Text(billStatusLabel(status),
                style: TextStyle(fontSize: 11, fontWeight: FontWeight.w600, color: color)),
          ),
        ]),
        if (bill.residentName != null)
          Text(bill.residentName!, style: TextStyle(color: AppTheme.textSecondary)),
        const SizedBox(height: 16),
        Text(settled ? 'Bill amount' : 'Balance due',
            style: TextStyle(fontSize: 12, color: AppTheme.textSecondary)),
        Text(
          formatRupees(settled ? bill.totalAmount : bill.outstanding),
          style: TextStyle(
            fontSize: 28,
            fontWeight: FontWeight.w700,
            color: bill.isOverdue ? AppTheme.error : AppTheme.textPrimary,
            fontFeatures: const [FontFeature.tabularFigures()],
          ),
        ),
        if (amountOf(bill.totalDue ?? '0') > amountOf(bill.outstanding))
          Text(context.trf('Total due: {amount}', {'amount': formatRupees(bill.totalDue!)}),
              style: const TextStyle(fontSize: 14, fontWeight: FontWeight.w700)),
        const SizedBox(height: 12),
        Wrap(spacing: 20, runSpacing: 8, children: [
          _Meta(label: 'Period', value: bill.cycleName ?? '—'),
          _Meta(label: 'Bill date', value: formatBillDate(bill.billDate)),
          _Meta(label: 'Due date', value: formatBillDate(bill.dueDate)),
          if (amountOf(bill.paidAmount) > 0)
            _Meta(label: 'Paid', value: formatRupees(bill.paidAmount)),
        ]),
      ]),
    );
  }
}

class _Meta extends StatelessWidget {
  final String label;
  final String value;
  const _Meta({required this.label, required this.value});

  @override
  Widget build(BuildContext context) => Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        mainAxisSize: MainAxisSize.min,
        children: [
          Text(label, style: TextStyle(fontSize: 11, color: AppTheme.textSecondary)),
          Text(value, style: const TextStyle(fontSize: 13, fontWeight: FontWeight.w500)),
        ],
      );
}

class BillSection extends StatelessWidget {
  final String title;
  final Widget child;
  const BillSection({required this.title, required this.child});

  @override
  Widget build(BuildContext context) => Container(
        width: double.infinity,
        padding: const EdgeInsets.all(16),
        decoration: BoxDecoration(
          color: AppTheme.cardBg,
          borderRadius: BorderRadius.circular(AppTheme.radiusL),
          boxShadow: AppTheme.cardShadow,
        ),
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Text(title, style: const TextStyle(fontSize: 14, fontWeight: FontWeight.w700)),
          const SizedBox(height: 8),
          child,
        ]),
      );
}

class BillChargesList extends StatelessWidget {
  final MaintenanceBill bill;
  const BillChargesList({super.key, required this.bill});

  Widget _row(String label, String value, {bool bold = false, Color? color}) => Padding(
        padding: const EdgeInsets.symmetric(vertical: 5),
        child: Row(children: [
          Expanded(
            child: Text(label,
                style: TextStyle(fontWeight: bold ? FontWeight.w700 : FontWeight.w400, color: color)),
          ),
          Text(formatRupees(value),
              style: TextStyle(fontWeight: bold ? FontWeight.w700 : FontWeight.w500, color: color)),
        ]),
      );

  /// Largest charge first; equal amounts keep their original order.
  static List<T> _byAmountDesc<T extends BillLineItem>(List<T> items) {
    final indexed = items.asMap().entries.toList()
      ..sort((a, b) {
        final c = amountOf(b.value.total).compareTo(amountOf(a.value.total));
        return c != 0 ? c : a.key.compareTo(b.key);
      });
    return [for (final e in indexed) e.value];
  }

  /// The same table as the printed Maintenance Bill: the heads charged, the Current Bill Amount, the arrears /
  /// interest rows and the Total Maintenance Payable Amount.
  Widget _printed(BillSummary s) => Column(children: [
        for (final h in s.heads) _row(h.label, h.amount),
        const Divider(height: 20),
        _row('Current Bill Amount', s.currentBillAmount, bold: true),
        for (final r in s.rows) _row(r.label, r.amount),
        const Divider(height: 20),
        _row('Total Maintenance Payable Amount', s.payable, bold: true),
      ]);

  @override
  Widget build(BuildContext context) {
    final summary = bill.summary;
    if (summary != null && !bill.isCancelled) return _printed(summary);
    return Column(children: [
      for (final li in _byAmountDesc(bill.lineItems))
        _row(
          amountOf(li.taxAmount) > 0 ? '${li.description} (incl. ${formatRupees(li.taxAmount)} tax)' : li.description,
          li.total,
        ),
      const Divider(height: 20),
      if (amountOf(bill.penaltyAmount) > 0) _row('Late fee', bill.penaltyAmount),
      if (amountOf(bill.roundOff) != 0) _row('Round off', bill.roundOff),
      _row('Total', bill.totalAmount, bold: true),
      if (amountOf(bill.paidAmount) > 0) _row('Paid', bill.paidAmount, color: AppTheme.success),
    ]);
  }
}

/// Each receipt the advance on this bill came from: the bills it was adjusted in, their total and what is left.
class BillAdvanceSection extends StatelessWidget {
  final BillAdvance advance;
  const BillAdvanceSection({super.key, required this.advance});

  Widget _line(String label, String amount, {bool bold = false}) => Padding(
        padding: const EdgeInsets.symmetric(vertical: 3),
        child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Expanded(child: Text(label, style: TextStyle(fontWeight: bold ? FontWeight.w700 : FontWeight.w400))),
          const SizedBox(width: 12),
          Text(formatRupees(amount), style: TextStyle(fontWeight: bold ? FontWeight.w700 : FontWeight.w500)),
        ]),
      );

  @override
  Widget build(BuildContext context) => BillSection(
        title: context.tr(advance.projected ? 'Advance to be adjusted' : 'Advance adjusted'),
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          for (final (i, r) in advance.receipts.indexed) ...[
            if (i > 0) const Divider(height: 20),
            if (r.received == null)
              _line(context.tr(r.reference), r.adjusted, bold: true)
            else ...[
              Text(
                  context.trf('Advance {receipt}, dated {date}, received {amount}', {
                    'receipt': r.reference,
                    'date': r.paidOn == null ? '' : formatBillDate(r.paidOn!),
                    'amount': formatRupees(r.received!),
                  }),
                  style: TextStyle(color: AppTheme.textSecondary)),
              const SizedBox(height: 4),
              for (final b in r.bills)
                _line('${b.invoiceNumber} · ${b.month}${b.thisBill ? ' (${context.tr('this bill')})' : ''}', b.amount),
              _line(context.trf('Total bills: {count}', {'count': r.bills.length}),
                  r.bills.fold<double>(0, (sum, b) => sum + amountOf(b.amount)).toStringAsFixed(2), bold: true),
              _line(context.tr('Advance Balance'), r.balance ?? '0', bold: true),
            ],
          ],
        ]),
      );
}

/// The bill exactly as the Maintenance Billing screen shows it (summary
/// card, Charges, Payments), read-only, for embedding in other screens.
class BillFormatView extends ConsumerWidget {
  final String billId;
  const BillFormatView({super.key, required this.billId});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final async = ref.watch(maintenanceBillProvider(billId));
    return async.when(
      loading: () => const Padding(padding: EdgeInsets.all(24), child: AppLoader()),
      error: (e, _) => AppErrorState(
          message: friendlyErrorMessage(e), onRetry: () => ref.invalidate(maintenanceBillProvider(billId))),
      data: (bill) => Column(children: [
        BillSummaryCard(bill: bill),
        const SizedBox(height: 16),
        BillSection(title: 'Charges', child: BillChargesList(bill: bill)),
        const SizedBox(height: 16),
        if (bill.advance != null) ...[
          BillAdvanceSection(advance: bill.advance!),
          const SizedBox(height: 16),
        ],
        BillSection(
          title: 'Payments',
          child: bill.payments.isEmpty
              ? Text('No payments recorded yet', style: TextStyle(color: AppTheme.textSecondary))
              : Column(children: [
                  for (final p in bill.payments)
                    ListTile(
                      contentPadding: EdgeInsets.zero,
                      leading: Icon(Icons.check_circle_rounded, color: AppTheme.success),
                      title: Text(formatRupees(p.amount), style: const TextStyle(fontWeight: FontWeight.w600)),
                      subtitle: Text([
                        formatBillDate(p.paymentDate),
                        paymentModeLabel(p.paymentMode),
                        p.receiptNumber,
                      ].join(' · ')),
                    ),
                ]),
        ),
      ]),
    );
  }
}
