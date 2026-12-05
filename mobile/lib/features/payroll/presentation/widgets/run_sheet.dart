import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:ar_society_app/core/api/api_client.dart';
import 'package:ar_society_app/core/layout/app_sheet.dart';
import 'package:ar_society_app/core/theme/app_theme.dart';
import 'package:ar_society_app/features/maintenance_billing/data/maintenance_billing_api.dart' show formatBillDate;
import 'package:ar_society_app/features/maintenance_billing/presentation/widgets/billing_sheet_frame.dart';
import 'package:ar_society_app/features/payroll/data/payroll_api.dart';
import 'package:ar_society_app/features/payroll/presentation/providers/payroll_providers.dart';
import 'package:ar_society_app/features/payroll/presentation/widgets/adjust_sheet.dart';
import 'package:ar_society_app/features/payroll/presentation/widgets/pay_sheet.dart';
import 'package:ar_society_app/features/share_register/data/share_register_api.dart' show rupees;
import 'package:ar_society_app/shared/utils/file_saver.dart';
import 'package:ar_society_app/shared/widgets/app_data_table.dart' show StatusPill;
import 'package:ar_society_app/shared/widgets/app_widgets.dart';

Color runStatusColor(String s) => switch (s) {
      'paid' => AppTheme.success,
      'finalized' => AppTheme.primary,
      _ => AppTheme.warning,
    };

/// One month's payroll: the totals, each staff member's payslip, and the steps draft → finalized → paid.
class RunSheet extends ConsumerStatefulWidget {
  final String runId;
  const RunSheet({super.key, required this.runId});

  @override
  ConsumerState<RunSheet> createState() => _RunSheetState();
}

class _RunSheetState extends ConsumerState<RunSheet> {
  Run? _run;
  Object? _error;
  bool _busy = false;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    try {
      final r = await ref.read(payrollApiProvider).run(widget.runId);
      if (mounted) setState(() => _run = r);
    } catch (e) {
      if (mounted) setState(() => _error = e);
    }
  }

  void _changed(Run r) {
    ref.invalidate(payrollRunsProvider);
    ref.invalidate(payrollRegisterProvider);
    ref.invalidate(payrollAdvancesProvider);
    setState(() => _run = r);
  }

  Future<void> _do(Future<Run> Function() action, String done) async {
    setState(() => _busy = true);
    try {
      final r = await action();
      _changed(r);
      if (mounted) AppToast.success(context, done);
    } catch (e) {
      if (mounted) showErrorToast(context, e);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _finalize(Run run) async {
    final ok = await showDialog<bool>(
      context: context,
      builder: (c) => AlertDialog(
        title: Text('Finalize ${run.label}?'),
        content: const Text('This recalculates every payslip, takes the advance recoveries and locks the month\'s attendance. '
            'Bonuses and deductions can no longer be changed afterwards.'),
        actions: [
          TextButton(onPressed: () => Navigator.pop(c, false), child: const Text('Cancel')),
          FilledButton(onPressed: () => Navigator.pop(c, true), child: const Text('Finalize')),
        ],
      ),
    );
    if (ok == true) await _do(() => ref.read(payrollApiProvider).finalize(run.id), 'Payroll finalized');
  }

  Future<void> _pay(Run run, [Payslip? slip]) async {
    final r = await showAppSheet<Run>(context: context, builder: (_) => PaySheet(run: run, payslip: slip));
    if (r != null) _changed(r);
  }

  Future<void> _download(Run run, Payslip p) async {
    try {
      final bytes = await ref.read(payrollApiProvider).payslipPdf(run.id, p.id);
      final who = p.staffName.toLowerCase().replaceAll(RegExp(r'[^a-z0-9]+'), '-').replaceAll(RegExp(r'^-+|-+$'), '');
      final name = 'payslip-${run.year}-${run.month.toString().padLeft(2, '0')}-$who.pdf';
      final saved = await saveFileBytes(bytes, name, mimeType: 'application/pdf');
      if (mounted && saved) AppToast.success(context, 'Saved $name');
    } catch (e) {
      if (mounted) showErrorToast(context, e);
    }
  }

  Future<void> _adjust(Run run, Payslip slip) async {
    final r = await showAppSheet<Run>(context: context, builder: (_) => AdjustSheet(run: run, payslip: slip));
    if (r != null) _changed(r);
  }

  Widget _line(String label, double v, {bool minus = false, bool bold = false}) => Padding(
        padding: const EdgeInsets.symmetric(vertical: 2),
        child: Row(children: [
          Expanded(child: Text(label, style: TextStyle(fontSize: 13, color: AppTheme.textSecondary, fontWeight: bold ? FontWeight.w700 : null))),
          Text('${minus && v > 0 ? '− ' : ''}${rupees(v)}', style: TextStyle(fontSize: 13, fontWeight: bold ? FontWeight.w800 : FontWeight.w500)),
        ]),
      );

  Widget _slip(Run run, Payslip p) => Card(
        margin: const EdgeInsets.only(bottom: 8),
        child: Theme(
          data: Theme.of(context).copyWith(dividerColor: Colors.transparent),
          child: ExpansionTile(
            tilePadding: const EdgeInsets.symmetric(horizontal: 14),
            title: Text(p.staffName, style: const TextStyle(fontWeight: FontWeight.w700, fontSize: 15)),
            subtitle: Text(
                '${p.employeeCode ?? ''} · ${p.paidDays % 1 == 0 ? p.paidDays.toStringAsFixed(0) : p.paidDays} of ${p.workingDays} days'
                '${p.paid ? ' · paid ${formatBillDate(p.paidOn!)}' : ''}',
                style: TextStyle(fontSize: 12, color: AppTheme.textSecondary)),
            trailing: Column(mainAxisAlignment: MainAxisAlignment.center, crossAxisAlignment: CrossAxisAlignment.end, children: [
              Text(rupees(p.net), style: const TextStyle(fontWeight: FontWeight.w800, fontSize: 14)),
              if (p.paid) Icon(Icons.check_circle_rounded, size: 14, color: AppTheme.success),
            ]),
            childrenPadding: const EdgeInsets.fromLTRB(14, 0, 14, 12),
            children: [
              _line('Basic', p.basic),
              if (p.hra > 0) _line('HRA', p.hra),
              if (p.conveyance > 0) _line('Conveyance', p.conveyance),
              if (p.medical > 0) _line('Medical', p.medical),
              if (p.special > 0) _line('Special allowance', p.special),
              if (p.shiftAllowance > 0) _line('Shift allowance', p.shiftAllowance),
              if (p.overtimePay > 0) _line('Overtime (${p.overtimeHours} h)', p.overtimePay),
              if (p.bonus > 0) _line('Bonus', p.bonus),
              _line('Gross pay', p.gross, bold: true),
              const Divider(height: 14),
              _line('PF${p.pfApplies ? '' : ' (not applicable)'}', p.pfEmployee, minus: true),
              _line('ESI${p.esiApplies ? '' : ' (not applicable)'}', p.esiEmployee, minus: true),
              if (p.tds > 0) _line('TDS', p.tds, minus: true),
              if (p.advanceRecovery > 0) _line('Advance recovery', p.advanceRecovery, minus: true),
              if (p.otherDeduction > 0) _line('Other deduction', p.otherDeduction, minus: true),
              _line('Net pay', p.net, bold: true),
              if (p.pfEmployer > 0 || p.esiEmployer > 0)
                Padding(
                  padding: const EdgeInsets.only(top: 6),
                  child: Text('Employer contributions: PF ${rupees(p.pfEmployer)}, ESI ${rupees(p.esiEmployer)}',
                      style: TextStyle(fontSize: 12, color: AppTheme.textSecondary)),
                ),
              if (p.adjustmentNote != null)
                Padding(padding: const EdgeInsets.only(top: 6), child: Text('Note: ${p.adjustmentNote}', style: const TextStyle(fontSize: 12))),
              for (final n in p.notes)
                Padding(
                    padding: const EdgeInsets.only(top: 4),
                    child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
                      Icon(Icons.info_outline_rounded, size: 14, color: AppTheme.warning),
                      const SizedBox(width: 6),
                      Expanded(child: Text(n, style: TextStyle(fontSize: 12, color: AppTheme.textSecondary))),
                    ])),
              if (p.paid)
                Padding(
                  padding: const EdgeInsets.only(top: 6),
                  child: Text('Paid ${formatBillDate(p.paidOn!)}${p.payMode != null ? ' by ${p.payMode!.replaceAll('_', ' ')}' : ''}'
                      '${p.payReference != null ? ' · ${p.payReference}' : ''}',
                      style: TextStyle(fontSize: 12, color: AppTheme.success)),
                ),
              if (!_busy)
                Align(
                  alignment: Alignment.centerRight,
                  child: Wrap(spacing: 4, children: [
                    if (run.isDraft)
                      TextButton.icon(onPressed: () => _adjust(run, p), icon: const Icon(Icons.tune_rounded, size: 18), label: const Text('Adjust'))
                    else ...[
                      TextButton.icon(
                          onPressed: () => _download(run, p), icon: const Icon(Icons.picture_as_pdf_rounded, size: 18), label: const Text('Payslip PDF')),
                      if (!p.paid)
                        TextButton.icon(onPressed: () => _pay(run, p), icon: const Icon(Icons.payments_outlined, size: 18), label: const Text('Mark paid')),
                    ],
                  ]),
                ),
            ],
          ),
        ),
      );

  @override
  Widget build(BuildContext context) {
    final run = _run;
    if (run == null) {
      return BillingSheetFrame(
        title: 'Payroll',
        child: _error != null
            ? Text(friendlyErrorMessage(_error!), style: TextStyle(color: AppTheme.error))
            : const Padding(padding: EdgeInsets.all(24), child: Center(child: CircularProgressIndicator())),
      );
    }
    final unpaid = run.payslips.where((p) => !p.paid).length;
    return BillingSheetFrame(
      title: run.label,
      subtitle: run.isDraft
          ? 'A draft. Check each payslip, add bonuses or deductions, then finalize.'
          : run.isFinalized
              ? 'Finalized${run.finalizedOn != null ? ' on ${formatBillDate(run.finalizedOn!)}' : ''}. Record payments as salaries are paid.'
              : 'Paid in full.',
      child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        Align(alignment: Alignment.centerLeft, child: StatusPill(run.statusLabel, runStatusColor(run.status))),
        const SizedBox(height: 12),
        KpiGrid(cards: [
          KpiCard(icon: Icons.groups_rounded, label: 'Staff', value: '${run.staff}', color: AppTheme.primary),
          KpiCard(icon: Icons.account_balance_wallet_outlined, label: 'Gross pay', value: rupees(run.gross), color: AppTheme.primary),
          KpiCard(icon: Icons.payments_rounded, label: 'Net pay', value: rupees(run.net), color: AppTheme.success),
          KpiCard(
              icon: Icons.volunteer_activism_outlined,
              label: 'Employer PF + ESI',
              value: rupees(run.pfEmployer + run.esiEmployer),
              color: AppTheme.warning),
        ]),
        const SizedBox(height: 12),
        for (final p in run.payslips) _slip(run, p),
        if (run.skipped.isNotEmpty) ...[
          const SizedBox(height: 4),
          Text('Not in this run', style: TextStyle(fontWeight: FontWeight.w700, color: AppTheme.textSecondary)),
          for (final s in run.skipped)
            Padding(padding: const EdgeInsets.only(top: 4), child: Text('${s.staffName}: ${s.reason}', style: const TextStyle(fontSize: 13))),
        ],
        const SizedBox(height: 14),
        if (run.isDraft) ...[
          AppPrimaryButton(label: 'Finalize payroll', isLoading: _busy, onPressed: _busy ? null : () => _finalize(run)),
          const SizedBox(height: 8),
          OutlinedButton.icon(
              onPressed: _busy ? null : () => _do(() => ref.read(payrollApiProvider).recalculate(run.id), 'Recalculated'),
              icon: const Icon(Icons.refresh_rounded),
              label: const Text('Recalculate from attendance')),
        ] else if (run.isFinalized && unpaid > 0)
          AppPrimaryButton(label: 'Pay all ($unpaid unpaid)', onPressed: _busy ? null : () => _pay(run)),
      ]),
    );
  }
}
