import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:ar_society_app/core/api/api_client.dart';
import 'package:ar_society_app/core/layout/app_shell.dart' show isDesktopLayout;
import 'package:ar_society_app/core/layout/app_sheet.dart';
import 'package:ar_society_app/core/motion/loading.dart';
import 'package:ar_society_app/core/theme/app_theme.dart';
import 'package:ar_society_app/features/auth/presentation/providers/auth_provider.dart';
import 'package:ar_society_app/features/maintenance_billing/data/maintenance_billing_api.dart' show formatBillDate;
import 'package:ar_society_app/features/payroll/data/payroll_api.dart';
import 'package:ar_society_app/features/payroll/presentation/providers/payroll_providers.dart';
import 'package:ar_society_app/features/payroll/presentation/widgets/advance_sheet.dart';
import 'package:ar_society_app/features/payroll/presentation/widgets/new_run_sheet.dart';
import 'package:ar_society_app/features/payroll/presentation/widgets/payroll_settings_sheet.dart';
import 'package:ar_society_app/features/payroll/presentation/widgets/run_sheet.dart';
import 'package:ar_society_app/features/share_register/data/share_register_api.dart' show rupees;
import 'package:ar_society_app/shared/widgets/app_data_table.dart' show HeaderActionButton, StatusPill;
import 'package:ar_society_app/shared/widgets/app_form.dart';
import 'package:ar_society_app/shared/widgets/app_widgets.dart';

/// Payroll: monthly runs from draft to paid, staff advances, and the register of what has been paid.
class PayrollScreen extends ConsumerStatefulWidget {
  const PayrollScreen({super.key});

  @override
  ConsumerState<PayrollScreen> createState() => _PayrollScreenState();
}

class _PayrollScreenState extends ConsumerState<PayrollScreen> {
  Future<void> _settings(String societyId) async {
    try {
      final s = await ref.read(payrollSettingsProvider(societyId).future);
      if (!mounted) return;
      await showAppSheet(context: context, builder: (_) => PayrollSettingsSheet(current: s));
    } catch (e) {
      if (mounted) showErrorToast(context, e);
    }
  }

  Future<void> _newRun() async {
    final id = await showAppSheet<String>(context: context, builder: (_) => const NewRunSheet());
    if (id != null && mounted) _open(id);
  }

  void _open(String id) => showAppSheet(context: context, builder: (_) => RunSheet(runId: id));

  Future<void> _newAdvance() => showAppSheet(context: context, builder: (_) => const AdvanceSheet());

  Future<void> _waive(Advance a) async {
    final note = TextEditingController();
    final ok = await showDialog<bool>(
      context: context,
      builder: (c) => AlertDialog(
        title: Text('Waive ${a.staffName}\'s advance?'),
        content: Column(mainAxisSize: MainAxisSize.min, children: [
          Text('The remaining ${rupees(a.outstanding)} will not be recovered.'),
          const SizedBox(height: 12),
          TextField(controller: note, maxLength: 300, decoration: const InputDecoration(labelText: 'Reason')),
        ]),
        actions: [
          TextButton(onPressed: () => Navigator.pop(c, false), child: const Text('Cancel')),
          FilledButton(onPressed: () => Navigator.pop(c, true), child: const Text('Waive')),
        ],
      ),
    );
    final reason = note.text.trim();
    note.dispose();
    if (ok != true || !mounted) return;
    if (reason.isEmpty) {
      AppToast.error(context, 'Give a reason');
      return;
    }
    try {
      await ref.read(payrollApiProvider).waiveAdvance(a.id, reason);
      ref.invalidate(payrollAdvancesProvider);
    } catch (e) {
      if (mounted) showErrorToast(context, e);
    }
  }

  Widget _error(Object e) =>
      ListView(children: [Padding(padding: const EdgeInsets.all(24), child: Text(friendlyErrorMessage(e), style: TextStyle(color: AppTheme.error)))]);

  Widget _runs(String societyId, EdgeInsets pad) {
    final async = ref.watch(payrollRunsProvider(societyId));
    return RefreshIndicator(
      onRefresh: () async => ref.invalidate(payrollRunsProvider(societyId)),
      child: async.when(
        loading: () => const SkeletonList(),
        error: (e, _) => _error(e),
        data: (runs) => ListView(padding: pad, children: [
          if (runs.isEmpty)
            const AppEmptyState(
                icon: Icons.payments_outlined,
                title: 'No payroll runs yet',
                subtitle: 'Start a run to calculate a month\'s pay from salary structures and attendance.')
          else
            for (final r in runs)
              Card(
                margin: const EdgeInsets.only(bottom: 8),
                child: ListTile(
                  onTap: () => _open(r.id),
                  title: Text(r.label, style: const TextStyle(fontWeight: FontWeight.w700)),
                  subtitle: Text('${r.staff} staff · ${rupees(r.net)} net · ${r.paid}/${r.staff} paid'),
                  trailing: StatusPill(r.statusLabel, runStatusColor(r.status)),
                ),
              ),
        ]),
      ),
    );
  }

  Widget _advances(String societyId, EdgeInsets pad) {
    final async = ref.watch(payrollAdvancesProvider(societyId));
    return RefreshIndicator(
      onRefresh: () async => ref.invalidate(payrollAdvancesProvider(societyId)),
      child: async.when(
        loading: () => const SkeletonList(),
        error: (e, _) => _error(e),
        data: (all) {
          final outstanding = all.where((a) => a.open).fold<double>(0, (s, a) => s + a.outstanding);
          return ListView(padding: pad, children: [
            KpiGrid(cards: [
              KpiCard(icon: Icons.request_quote_outlined, label: 'Outstanding', value: rupees(outstanding), color: outstanding == 0 ? AppTheme.success : AppTheme.warning),
              KpiCard(icon: Icons.pending_actions_rounded, label: 'Open advances', value: '${all.where((a) => a.open).length}', color: AppTheme.primary),
            ]),
            const SizedBox(height: 12),
            if (all.isEmpty)
              const AppEmptyState(
                  icon: Icons.request_quote_outlined, title: 'No advances', subtitle: 'Advances given to staff are recovered from their monthly pay.')
            else
              for (final a in all)
                Card(
                  margin: const EdgeInsets.only(bottom: 8),
                  child: Padding(
                    padding: const EdgeInsets.all(14),
                    child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                      Row(children: [
                        Expanded(child: Text(a.staffName, style: const TextStyle(fontSize: 15, fontWeight: FontWeight.w700))),
                        StatusPill(a.status[0].toUpperCase() + a.status.substring(1),
                            a.open ? AppTheme.warning : (a.status == 'closed' ? AppTheme.success : AppTheme.textSecondary)),
                      ]),
                      const SizedBox(height: 4),
                      Text(
                          '${rupees(a.amount)} given ${formatBillDate(a.givenOn)} · ${rupees(a.recovered)} recovered · ${rupees(a.outstanding)} left'
                          ' · ${rupees(a.monthlyRecovery)} a month${a.reason != null ? '\n${a.reason}' : ''}${a.closeNote != null ? '\nWaived: ${a.closeNote}' : ''}',
                          style: TextStyle(fontSize: 12, color: AppTheme.textSecondary)),
                      if (a.open)
                        Align(
                            alignment: Alignment.centerRight,
                            child: TextButton(onPressed: () => _waive(a), child: const Text('Waive remaining'))),
                    ]),
                  ),
                ),
          ]);
        },
      ),
    );
  }

  Widget _register(String societyId, EdgeInsets pad) {
    final async = ref.watch(payrollRegisterProvider(societyId));
    return RefreshIndicator(
      onRefresh: () async => ref.invalidate(payrollRegisterProvider(societyId)),
      child: async.when(
        loading: () => const SkeletonList(),
        error: (e, _) => _error(e),
        data: (reg) => ListView(padding: pad, children: [
          KpiGrid(cards: [
            KpiCard(icon: Icons.summarize_outlined, label: 'Net pay', value: rupees(reg.totalNet), color: AppTheme.primary),
            KpiCard(icon: Icons.check_circle_outline_rounded, label: 'Paid', value: rupees(reg.totalPaid), color: AppTheme.success),
            KpiCard(
                icon: Icons.hourglass_empty_rounded,
                label: 'Yet to pay',
                value: rupees(reg.totalUnpaid),
                color: reg.totalUnpaid == 0 ? AppTheme.success : AppTheme.warning),
          ]),
          const SizedBox(height: 12),
          if (reg.rows.isEmpty)
            const AppEmptyState(
                icon: Icons.menu_book_outlined, title: 'Nothing in the register', subtitle: 'Finalized payroll appears here, with how and when each salary was paid.')
          else
            for (final r in reg.rows)
              Card(
                margin: const EdgeInsets.only(bottom: 8),
                child: ListTile(
                  title: Text(r.staffName, style: const TextStyle(fontWeight: FontWeight.w700)),
                  subtitle: Text(
                      '${monthLabel(r.year, r.month)}${r.paidOn != null ? ' · paid ${formatBillDate(r.paidOn!)}${r.payModeLabel != null ? ' by ${r.payModeLabel}' : ''}${r.payReference != null ? ' · ${r.payReference}' : ''}' : ' · not paid yet'}'),
                  trailing: Text(rupees(r.net), style: const TextStyle(fontWeight: FontWeight.w800)),
                ),
              ),
        ]),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final societyId = ref.watch(currentUserProvider)?.societyId;
    if (societyId == null) return const Scaffold(body: Center(child: Text('No society context')));
    final desktop = isDesktopLayout(context);
    final pad = EdgeInsets.fromLTRB(desktop ? 24 : 16, 12, desktop ? 24 : 16, 96);
    return DefaultTabController(
      length: 3,
      child: Builder(builder: (context) {
        final tabs = DefaultTabController.of(context);
        return AnimatedBuilder(
          animation: tabs,
          builder: (context, _) {
            final onAdvances = tabs.index == 1;
            return AppPage(
              title: 'Payroll',
              actions: [
                HeaderActionButton(icon: Icons.tune_rounded, label: 'Rules', onPressed: () => _settings(societyId)),
                if (desktop)
                  HeaderActionButton(
                      icon: Icons.add_rounded, label: onAdvances ? 'Give advance' : 'New run', onPressed: onAdvances ? _newAdvance : _newRun),
              ],
              floatingActionButton: desktop || tabs.index == 2
                  ? null
                  : FloatingActionButton.extended(
                      onPressed: onAdvances ? _newAdvance : _newRun,
                      icon: const Icon(Icons.add_rounded),
                      label: Text(onAdvances ? 'Give advance' : 'New run')),
              body: Column(children: [
                const TabBar(tabs: [Tab(text: 'Runs'), Tab(text: 'Advances'), Tab(text: 'Register')]),
                Expanded(
                  child: TabBarView(children: [
                    _runs(societyId, pad),
                    _advances(societyId, pad),
                    _register(societyId, pad),
                  ]),
                ),
              ]),
            );
          },
        );
      }),
    );
  }
}
