import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'package:ar_society_app/core/api/api_client.dart' show friendlyErrorMessage;
import 'package:ar_society_app/core/l10n/app_locale.dart';
import 'package:ar_society_app/core/layout/app_sheet.dart';
import 'package:ar_society_app/core/motion/loading.dart';
import 'package:ar_society_app/features/accounts/presentation/widgets/accounts_widgets.dart' show PdfActions;
import 'package:ar_society_app/features/shifting/data/shifting_api.dart';
import 'package:ar_society_app/features/shifting/presentation/widgets/billed_panel.dart';
import 'package:ar_society_app/features/shifting/presentation/widgets/collect_sheet.dart';
import 'package:ar_society_app/features/shifting/presentation/widgets/shifting_widgets.dart';
import 'package:ar_society_app/shared/utils/file_saver.dart' show openFileBytes, saveFileBytes;
import 'package:ar_society_app/shared/widgets/app_data_table.dart' show StatusPill;
import 'package:ar_society_app/shared/widgets/app_form.dart' show AppPage;
import 'package:ar_society_app/shared/widgets/app_widgets.dart';
import 'package:ar_society_app/core/theme/app_theme.dart';
import 'package:ar_society_app/core/theme/design_tokens.dart';

/// Buttons that sit side by side: the theme's phone buttons would each take a whole row.
const _buttonSize = Size(110, AppSpacing.minTouch);

/// One shifting request and everything that can be done with it. The server says which actions this person has.
class ShiftingRequestScreen extends ConsumerStatefulWidget {
  final String requestId;
  const ShiftingRequestScreen({super.key, required this.requestId});

  @override
  ConsumerState<ShiftingRequestScreen> createState() => _ShiftingRequestScreenState();
}

class _ShiftingRequestScreenState extends ConsumerState<ShiftingRequestScreen> {
  bool _busy = false;

  String get _id => widget.requestId;

  void _reload() {
    ref.invalidate(shiftingRequestProvider(_id));
    ref.invalidate(shiftingBilledProvider(_id));
  }

  Future<void> _run(Future<void> Function() work, String done) async {
    setState(() => _busy = true);
    try {
      await work();
      if (mounted) AppToast.success(context, done);
    } catch (e) {
      if (mounted) showErrorToast(context, e);
    } finally {
      if (mounted) {
        setState(() => _busy = false);
        _reload(); // also after a refusal: someone else may have acted first
      }
    }
  }

  Future<void> _withReason(String action, String title, String confirm, String done) async {
    final reason = await askShiftingText(context, title: title, label: 'Reason', confirm: confirm);
    if (reason == null || !mounted) return;
    await _run(() => ref.read(shiftingApiProvider).act(_id, action, reason: reason), done);
  }

  Future<void> _collect(Json request) async {
    final saved = await showAppSheet<bool>(context: context, builder: (_) => CollectSheet(request: request));
    if (!mounted) return;
    if (saved == true) AppToast.success(context, 'Receipt issued');
    _reload();
  }

  Future<void> _openDocument(Json d) async {
    Future<dynamic> load() => ref.read(shiftingApiProvider).documentBytes('${d['id']}');
    try {
      if (await openFileBytes(() => ref.read(shiftingApiProvider).documentBytes('${d['id']}'),
          mimeType: '${d['mime_type']}')) {
        return;
      }
      await saveFileBytes(await load(), '${d['file_name']}', mimeType: '${d['mime_type']}');
    } catch (e) {
      if (mounted) showErrorToast(context, e);
    }
  }

  @override
  Widget build(BuildContext context) {
    final async = ref.watch(shiftingRequestProvider(_id));
    final me = ref.watch(shiftingMeProvider).valueOrNull;
    return AppPage(
      title: 'Shifting request',
      maxWidth: 860,
      body: async.when(
        loading: () => const Padding(padding: EdgeInsets.all(16), child: SkeletonList()),
        error: (e, _) => AppErrorState(message: friendlyErrorMessage(e), onRetry: _reload),
        data: (r) => RefreshIndicator(
          onRefresh: () async => _reload(),
          child: ListView(padding: const EdgeInsets.all(16), children: _body(context, r, me)),
        ),
      ),
    );
  }

  List<Widget> _body(BuildContext context, Json r, Json? me) {
    final status = '${r['status']}';
    final office = me?['is_office'] == true;
    final billedAsync = office && (status == 'approved' || status == 'collected_on_bill')
        ? ref.watch(shiftingBilledProvider(_id))
        : null;
    final billed = billedAsync?.valueOrNull;
    // Collecting waits for the billed-charge check, and stays off while one is unsettled.
    final blocked = billedAsync != null && (billed == null || billed['blocks_collection'] != null);
    final payments = [for (final p in (r['payments'] as List?) ?? const []) Map<String, dynamic>.from(p as Map)];
    final documents = [for (final d in (r['documents'] as List?) ?? const []) Map<String, dynamic>.from(d as Map)];
    final text = Theme.of(context).textTheme;

    Widget line(String label, Object? value) => value == null || '$value'.isEmpty
        ? const SizedBox.shrink()
        : Padding(
            padding: const EdgeInsets.only(bottom: 4),
            child: Text('${context.tr(label)}: $value'),
          );

    return [
      Card(
        margin: EdgeInsets.zero,
        child: Padding(
          padding: const EdgeInsets.all(14),
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Wrap(spacing: 10, runSpacing: 6, crossAxisAlignment: WrapCrossAlignment.center, children: [
              Text('${r['request_number']} · ${r['flat']}', style: text.titleLarge),
              ShiftingStatusPill(status),
            ]),
            const SizedBox(height: 10),
            line('Type', context.tr(r['shifting_type'] == 'inward' ? 'Inward' : 'Outward')),
            line('Owner', r['owner_name']),
            line('Tenant', r['tenant_name']),
            line('Contact number', r['contact_number']),
            line('Shifting date', shiftingDate(r['expected_date'])),
            line('Amount', shiftingAmount(r['amount'])),
            line('Remarks', r['remarks']),
            line('Requested by', r['created_by_name']),
            line('Decided by', r['decided_by_name']),
            line('Note', r['decision_note']),
            for (final d in documents)
              TextButton.icon(
                  onPressed: () => _openDocument(d),
                  icon: const Icon(Icons.attach_file_rounded),
                  label: Text('${d['file_name']}')),
          ]),
        ),
      ),
      if (billed != null)
        BilledPanel(request: r, billed: billed, canCollect: me?['can_collect'] == true, onChanged: _reload),
      if (billedAsync?.hasError ?? false)
        Padding(
          padding: const EdgeInsets.only(top: 12),
          child: AppErrorState(
              compact: true,
              message: friendlyErrorMessage(billedAsync!.error!),
              onRetry: () => ref.invalidate(shiftingBilledProvider(_id))),
        ),
      for (final p in payments) _receipt(context, r, p),
      const SizedBox(height: 16),
      if (status == 'submitted' && r['can_decide'] != true && me?['can_approve'] == true)
        Padding(
          padding: const EdgeInsets.only(bottom: 10),
          child: Text(context.tr('Another person must approve this request')),
        ),
      Wrap(spacing: 10, runSpacing: 10, alignment: WrapAlignment.end, children: [
        if (r['can_withdraw'] == true)
          TextButton(
              key: const ValueKey('shifting-withdraw'),
              onPressed: _busy ? null : () => _withReason('withdraw', 'Withdraw request', 'Withdraw', 'Request withdrawn'),
              child: Text(context.tr('Withdraw'))),
        if (r['can_decide'] == true) ...[
          OutlinedButton(
              key: const ValueKey('shifting-reject'),
              style: OutlinedButton.styleFrom(minimumSize: _buttonSize),
              onPressed: _busy ? null : () => _withReason('reject', 'Reject request', 'Reject', 'Request rejected'),
              child: Text(context.tr('Reject'))),
          FilledButton(
              key: const ValueKey('shifting-approve'),
              style: FilledButton.styleFrom(minimumSize: _buttonSize),
              onPressed: _busy
                  ? null
                  : () => _run(() => ref.read(shiftingApiProvider).act(_id, 'approve'), 'Request approved'),
              child: Text(context.tr('Approve'))),
        ],
        if (r['can_collect'] == true)
          FilledButton.icon(
              key: const ValueKey('shifting-collect'),
              style: FilledButton.styleFrom(minimumSize: _buttonSize),
              onPressed: _busy || blocked ? null : () => _collect(r),
              icon: const Icon(Icons.payments_outlined),
              label: Text(context.trf('Collect {amount}', {'amount': shiftingAmount(r['amount'])}))),
      ]),
    ];
  }

  Widget _receipt(BuildContext context, Json r, Json p) {
    final cancelled = p['receipt_status'] == 'cancelled';
    final posting = '${p['posting_status']}';
    return Card(
      margin: const EdgeInsets.only(top: 12),
      child: Padding(
        padding: const EdgeInsets.all(14),
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Text('${context.tr('Receipt')} ${p['receipt_number']}', style: Theme.of(context).textTheme.titleMedium),
          const SizedBox(height: 4),
          Text('${shiftingDate(p['payment_date'])} · ${shiftingAmount(p['amount'])} · ${context.tr(shiftingPaymentModes[p['payment_mode']] ?? '${p['payment_mode']}')}'),
          const SizedBox(height: 8),
          // Two separate things: whether the receipt stands, and how far the money has got in the books.
          Wrap(spacing: 8, runSpacing: 6, children: [
            StatusPill(context.tr(cancelled ? 'Cancelled' : 'Issued'), cancelled ? AppTheme.error : AppTheme.success),
            StatusPill(context.tr('${p['posting_status_label']}'),
                posting == 'posted' ? AppTheme.success : AppTheme.warning),
          ]),
          if (cancelled) Text('${p['cancel_reason'] ?? ''}'),
          const SizedBox(height: 6),
          Wrap(spacing: 8, crossAxisAlignment: WrapCrossAlignment.center, children: [
            PdfActions(
                load: () => ref.read(shiftingApiProvider).receiptPdf('${p['id']}'),
                fileName: 'Receipt-${p['receipt_number']}.pdf',
                subject: '${p['receipt_number']}'),
            if (!cancelled && r['can_cancel_receipt'] == true)
              TextButton(
                  key: const ValueKey('shifting-cancel-receipt'),
                  onPressed: _busy
                      ? null
                      : () async {
                          final reason = await askShiftingText(context,
                              title: 'Cancel receipt', label: 'Reason', confirm: 'Cancel receipt');
                          if (reason == null || !mounted) return;
                          await _run(() => ref.read(shiftingApiProvider).cancelReceipt('${p['id']}', reason),
                              'Receipt cancelled');
                        },
                  child: Text(context.tr('Cancel receipt'))),
          ]),
        ]),
      ),
    );
  }
}
