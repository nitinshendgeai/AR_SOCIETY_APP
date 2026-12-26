import 'dart:convert';
import 'package:ar_society_app/core/l10n/app_locale.dart';
import 'package:ar_society_app/core/motion/loading.dart';
import 'dart:io';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:path_provider/path_provider.dart';
import 'package:share_plus/share_plus.dart';
import 'package:ar_society_app/core/api/api_client.dart';
import 'package:ar_society_app/core/router/app_router.dart';
import 'package:ar_society_app/core/theme/app_theme.dart';
import 'package:ar_society_app/features/auth/presentation/providers/auth_provider.dart';
import 'package:ar_society_app/features/billing/data/payment_setoff_api.dart';
import 'package:ar_society_app/features/billing/data/repositories/billing_repository.dart';
import 'package:ar_society_app/features/billing/domain/entities/billing_entities.dart';
import 'package:ar_society_app/features/billing/presentation/providers/billing_providers.dart';
import 'package:ar_society_app/features/billing/presentation/screens/online_payment_detail_screen.dart';
import 'package:ar_society_app/features/billing/presentation/screens/online_payment_submit_screen.dart';
import 'package:ar_society_app/features/maintenance_billing/presentation/screens/payment_claims_screen.dart' show ResidentClaimsBanner;
import 'package:ar_society_app/shared/widgets/app_widgets.dart';
import 'package:ar_society_app/shared/widgets/app_data_table.dart';
import 'package:ar_society_app/core/layout/app_shell.dart' show isDesktopLayout;
import 'package:ar_society_app/shared/widgets/app_form.dart';
import 'package:ar_society_app/features/maintenance_billing/data/maintenance_billing_api.dart' show formatRupees;

/// FMC Manager/Admin/Committee: list of resident payment screenshots
/// captured for bank reconciliation.
class OnlinePaymentsListScreen extends ConsumerStatefulWidget {
  const OnlinePaymentsListScreen({super.key});

  @override
  ConsumerState<OnlinePaymentsListScreen> createState() => _OnlinePaymentsListScreenState();
}

class _OnlinePaymentsListScreenState extends ConsumerState<OnlinePaymentsListScreen> {
  String? _statusFilter;
  bool _exporting = false;

  Future<void> _exportCsv(String societyId) async {
    setState(() => _exporting = true);
    try {
      final result = await ref.read(billingRepositoryProvider).exportCsv(societyId, status: _statusFilter);
      switch (result) {
        case BillingSuccess(:final data):
          final dir = await getTemporaryDirectory();
          final file = File('${dir.path}/online_payments.csv');
          await file.writeAsBytes(utf8.encode(data));
          await Share.shareXFiles([XFile(file.path)], subject: 'Online Payments — Bank Reconciliation');
        case BillingFailure(:final message):
          throw Exception(message);
      }
    } catch (e) {
      if (mounted) showErrorToast(context, e);
    } finally {
      if (mounted) setState(() => _exporting = false);
    }
  }

  Future<void> _recordPayment() => Navigator.push(context, MaterialPageRoute(
        builder: (_) => const OnlinePaymentSubmitScreen(),
      ));

  void _openPayment(OnlinePaymentEntity p) => Navigator.push(context, MaterialPageRoute(
        builder: (_) => OnlinePaymentDetailScreen(paymentId: p.id),
      ));

  Widget _statusChips() => Wrap(spacing: 8, children: [
        _FilterChip(label: 'All', selected: _statusFilter == null, onTap: () => setState(() => _statusFilter = null)),
        for (final s in const ['pending', 'reconciled', 'rejected'])
          _FilterChip(
            label: reconciliationStatusLabel(s),
            selected: _statusFilter == s,
            onTap: () => setState(() => _statusFilter = s),
          ),
      ]);

  /// Desktop: summary tiles above a sortable payments register.
  Widget _table(String societyId, AsyncValue<List<OnlinePaymentEntity>> paymentsAsync) {
    final payments = paymentsAsync.valueOrNull ?? const <OnlinePaymentEntity>[];
    final rows = _statusFilter == null ? payments : payments.where((p) => p.status == _statusFilter).toList();
    return RefreshIndicator(
      onRefresh: () => ref.read(onlinePaymentsProvider(societyId).notifier).refresh(),
      child: ListView(padding: const EdgeInsets.fromLTRB(24, 8, 24, 32), children: [
        ResidentClaimsBanner(societyId: societyId, padding: const EdgeInsets.only(bottom: 14)),
        _SetOffBanner(societyId: societyId, padding: const EdgeInsets.only(bottom: 14)),
        if (paymentsAsync.hasValue) ...[
          KpiGrid(cards: [
            KpiCard(
              icon: Icons.hourglass_top_rounded,
              label: 'Pending Review',
              value: '${payments.where((p) => p.isPending).length}',
              color: AppTheme.warning,
            ),
            KpiCard(
              icon: Icons.verified_rounded,
              label: 'Reconciled',
              value: '${payments.where((p) => p.isReconciled).length}',
              color: AppTheme.success,
            ),
          ]),
          const SizedBox(height: 16),
        ],
        AppDataTable<OnlinePaymentEntity>(
          toolbar: _statusChips(),
          rows: rows,
          loading: paymentsAsync.isLoading && !paymentsAsync.hasValue,
          error: paymentsAsync.hasError ? friendlyErrorMessage(paymentsAsync.error!) : null,
          onRetry: () => ref.read(onlinePaymentsProvider(societyId).notifier).refresh(),
          onRowTap: _openPayment,
          empty: const AppEmptyState(
            icon: Icons.receipt_long_rounded,
            title: 'No payments recorded yet',
            subtitle: 'Use "Record Payment" to add one.',
          ),
          columns: [
            AppDataColumn.text('Receipt', (p) => p.receiptNumber, flex: 2, bold: true),
            AppDataColumn.text('Date', (p) => tableDate(p.paymentDate),
                flex: 2, sortKey: (p) => p.paymentDate.millisecondsSinceEpoch),
            AppDataColumn.text('Flat', (p) => '${p.wingName ?? ''} ${p.flatNumber ?? ''}'.trim().ifEmpty('—')),
            AppDataColumn(
              label: 'For',
              flex: 3,
              sortKey: (p) => p.appliedLabel.toLowerCase(),
              cell: (p) => Builder(builder: (context) {
                final line = p.isAdvance ? _advanceLine(context, p) : null;
                return Tooltip(
                  message: line == null ? p.appliedLabel : '${p.appliedLabel}\n$line',
                  waitDuration: const Duration(milliseconds: 500),
                  child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.start, children: [
                    Text(p.appliedLabel, maxLines: 1, overflow: TextOverflow.ellipsis),
                    if (line != null)
                      Text(line,
                          maxLines: 1,
                          overflow: TextOverflow.ellipsis,
                          style: TextStyle(fontSize: 11.5, color: AppTheme.textSecondary)),
                  ]),
                );
              }),
            ),
            AppDataColumn.text('Mode', (p) => paymentModeLabel(p.paymentMode)),
            AppDataColumn.text('Reference', (p) => p.transactionRef ?? '—', flex: 2),
            AppDataColumn.text('Amount', (p) => tableMoney(p.amount),
                numeric: true, bold: true, sortKey: (p) => double.tryParse(p.amount) ?? 0),
            AppDataColumn(
              label: 'Status',
              width: 120,
              sortKey: (p) => p.status,
              cell: (p) => StatusPill(
                reconciliationStatusLabel(p.status),
                switch (p.status) {
                  'reconciled' => AppTheme.success,
                  'rejected' => AppTheme.error,
                  _ => AppTheme.warning,
                },
              ),
            ),
          ],
        ),
      ]),
    );
  }

  @override
  Widget build(BuildContext context) {
    final societyId = ref.watch(currentUserProvider)?.societyId;
    if (societyId == null) {
      return const Scaffold(body: Center(child: Text('No society context')));
    }
    final paymentsAsync = ref.watch(onlinePaymentsProvider(societyId));
    final desktop = isDesktopLayout(context);

    return AppPage(
      title: 'Online Payments',
      actions: [
          AppBarTextAction(
              icon: Icons.upload_file_rounded, label: 'Import advances',
              onPressed: () => context.push(AppRoutes.advanceImport)),
          IconButton(
            icon: _exporting
                ? const SizedBox(width: 18, height: 18, child: CircularProgressIndicator(strokeWidth: 2))
                : const Icon(Icons.ios_share_rounded),
            tooltip: 'Export CSV for bank reconciliation',
            onPressed: _exporting ? null : () => _exportCsv(societyId),
          ),
          IconButton(
            icon: const Icon(Icons.refresh_rounded),
            tooltip: 'Refresh',
            onPressed: () => ref.read(onlinePaymentsProvider(societyId).notifier).refresh(),
          ),
          if (desktop)
            HeaderActionButton(icon: Icons.add_rounded, label: 'Record Payment', onPressed: _recordPayment),
        ],
      floatingActionButton: desktop
          ? null
          : FloatingActionButton.extended(
              onPressed: _recordPayment,
              icon: const Icon(Icons.add_rounded),
              label: const Text('Record Payment'),
            ),
      body: desktop ? _table(societyId, paymentsAsync) : Column(
        children: [
          ResidentClaimsBanner(societyId: societyId, padding: const EdgeInsets.fromLTRB(16, 12, 16, 0)),
          _SetOffBanner(societyId: societyId, padding: const EdgeInsets.fromLTRB(16, 12, 16, 0)),
          paymentsAsync.when(
            loading: () => const SizedBox.shrink(),
            error: (_, __) => const SizedBox.shrink(),
            data: (payments) {
              final pending = payments.where((p) => p.isPending).length;
              final reconciled = payments.where((p) => p.isReconciled).length;
              return Padding(
                padding: const EdgeInsets.fromLTRB(16, 12, 16, 0),
                child: KpiGrid(cards: [
                  KpiCard(
                    icon: Icons.hourglass_top_rounded,
                    label: 'Pending Review',
                    value: '$pending',
                    color: AppTheme.warning,
                  ),
                  KpiCard(
                    icon: Icons.verified_rounded,
                    label: 'Reconciled',
                    value: '$reconciled',
                    color: AppTheme.success,
                  ),
                ]),
              );
            },
          ),
          SizedBox(
            height: 48,
            child: ListView(
              scrollDirection: Axis.horizontal,
              padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 6),
              children: [
                _FilterChip(label: 'All', selected: _statusFilter == null,
                    onTap: () => setState(() => _statusFilter = null)),
                for (final s in const ['pending', 'reconciled', 'rejected'])
                  Padding(
                    padding: const EdgeInsets.only(left: 8),
                    child: _FilterChip(
                      label: reconciliationStatusLabel(s), selected: _statusFilter == s,
                      onTap: () => setState(() => _statusFilter = s),
                    ),
                  ),
              ],
            ),
          ),
          Expanded(
            child: paymentsAsync.when(
              loading: () => const SkeletonList(),
              error: (e, _) => AppErrorState(
                  message: friendlyErrorMessage(e), onRetry: () => ref.invalidate(onlinePaymentsProvider(societyId))),
              data: (payments) {
                final filtered = _statusFilter == null
                    ? payments
                    : payments.where((p) => p.status == _statusFilter).toList();
                if (filtered.isEmpty) {
                  return const AppEmptyState(
                    icon: Icons.receipt_long_rounded,
                    title: 'No payments recorded yet',
                    subtitle: 'Tap "Record Payment" to add one.',
                  );
                }
                return RefreshIndicator(
                  onRefresh: () => ref.read(onlinePaymentsProvider(societyId).notifier).refresh(),
                  child: ListView.builder(
                    padding: const EdgeInsets.fromLTRB(16, 8, 16, 88),
                    itemCount: filtered.length,
                    itemBuilder: (_, i) => _PaymentCard(
                      payment: filtered[i],
                      onTap: () => Navigator.push(context, MaterialPageRoute(
                        builder: (_) => OnlinePaymentDetailScreen(paymentId: filtered[i].id),
                      )),
                    ),
                  ),
                );
              },
            ),
          ),
        ],
      ),
    );
  }
}

/// Shown while payments recorded on account (before set-off was
/// automatic) could still settle open bills: one tap sets them off,
/// oldest bill first.
class _SetOffBanner extends ConsumerStatefulWidget {
  final String societyId;
  final EdgeInsets padding;
  const _SetOffBanner({required this.societyId, required this.padding});

  @override
  ConsumerState<_SetOffBanner> createState() => _SetOffBannerState();
}

class _SetOffBannerState extends ConsumerState<_SetOffBanner> {
  bool _busy = false;

  Future<void> _apply() async {
    setState(() => _busy = true);
    try {
      final (bills, amount) = await ref.read(paymentSetOffApiProvider).apply(widget.societyId);
      ref.invalidate(unappliedPaymentsProvider(widget.societyId));
      ref.invalidate(flatOutstandingBillsProvider);
      await ref.read(onlinePaymentsProvider(widget.societyId).notifier).refresh();
      if (mounted) {
        AppToast.success(context, '${tableMoney(amount)} set off against $bills bill${bills == 1 ? '' : 's'}');
      }
    } catch (e) {
      if (mounted) showErrorToast(context, e);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final u = ref.watch(unappliedPaymentsProvider(widget.societyId)).valueOrNull;
    if (u == null || u.flatsWithOpenBills == 0) return const SizedBox.shrink();
    return Padding(
      padding: widget.padding,
      child: Container(
        padding: const EdgeInsets.fromLTRB(14, 12, 12, 12),
        decoration: BoxDecoration(color: AppTheme.warningSoft, borderRadius: BorderRadius.circular(AppTheme.radiusM)),
        child: Wrap(
          spacing: 12,
          runSpacing: 8,
          crossAxisAlignment: WrapCrossAlignment.center,
          alignment: WrapAlignment.spaceBetween,
          children: [
            ConstrainedBox(
              constraints: const BoxConstraints(maxWidth: 560),
              child: Text(
                '${tableMoney(u.amountAgainstOpenBills)} paid by ${u.flatsWithOpenBills} '
                'flat${u.flatsWithOpenBills == 1 ? '' : 's'} is held on account while their bills are still open. '
                'Set it off against the open bills, oldest first.',
                style: TextStyle(fontSize: 13, color: AppTheme.textPrimary),
              ),
            ),
            FilledButton.icon(
              onPressed: _busy ? null : _apply,
              icon: _busy
                  ? const SizedBox(width: 16, height: 16, child: CircularProgressIndicator(strokeWidth: 2))
                  : const Icon(Icons.playlist_add_check_rounded, size: 18),
              label: const Text('Set off now'),
            ),
          ],
        ),
      ),
    );
  }
}

class _FilterChip extends StatelessWidget {
  final String label;
  final bool selected;
  final VoidCallback onTap;
  const _FilterChip({required this.label, required this.selected, required this.onTap});

  @override
  Widget build(BuildContext context) {
    return ChoiceChip(
      label: Text(label, style: const TextStyle(fontSize: 12)),
      selected: selected,
      onSelected: (_) => onTap(),
      selectedColor: AppTheme.primary.withOpacity(0.15),
      labelStyle: TextStyle(color: selected ? AppTheme.primary : AppTheme.textSecondary),
    );
  }
}

/// "Adjusted in 3 bills: Rs … · Balance Rs …", under an advance.
String _advanceLine(BuildContext context, OnlinePaymentEntity p) => context.trf(
      'Bills adjusted: {count} · {amount} · Balance {balance}',
      {
        'count': p.adjustedBillCount,
        'amount': tableMoney(p.appliedAmount),
        'balance': tableMoney(p.unappliedAmount),
      },
    );

class _PaymentCard extends StatelessWidget {
  final OnlinePaymentEntity payment;
  final VoidCallback onTap;
  const _PaymentCard({required this.payment, required this.onTap});

  Color get _statusColor => switch (payment.status) {
        'reconciled' => AppTheme.success,
        'rejected' => AppTheme.error,
        _ => AppTheme.warning,
      };

  @override
  Widget build(BuildContext context) {
    return Card(
      margin: const EdgeInsets.only(bottom: 12),
      child: ListTile(
        onTap: onTap,
        title: Text('${formatRupees(payment.amount)} — ${payment.wingName ?? ''} ${payment.flatNumber ?? ''}'.trim(),
            style: const TextStyle(fontWeight: FontWeight.w600)),
        subtitle: Text(
            '${payment.receiptNumber} · '
            '${payment.appliedLabel} · '
            '${paymentModeLabel(payment.paymentMode)} · '
            '${payment.paymentDate.day}/${payment.paymentDate.month}/${payment.paymentDate.year}'
            '${payment.isAdvance ? '\n${_advanceLine(context, payment)}' : ''}'),
        trailing: Chip(
          label: Text(reconciliationStatusLabel(payment.status),
              style: TextStyle(fontSize: 11, color: _statusColor)),
          backgroundColor: _statusColor.withOpacity(0.12),
          side: BorderSide.none,
        ),
      ),
    );
  }
}

extension on String {
  String ifEmpty(String fallback) => isEmpty ? fallback : this;
}
