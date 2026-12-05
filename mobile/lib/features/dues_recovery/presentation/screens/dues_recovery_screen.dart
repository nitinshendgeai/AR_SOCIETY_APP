import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:ar_society_app/core/api/api_client.dart';
import 'package:ar_society_app/core/layout/app_shell.dart' show isDesktopLayout;
import 'package:ar_society_app/core/layout/app_sheet.dart';
import 'package:ar_society_app/core/motion/loading.dart';
import 'package:ar_society_app/core/theme/app_theme.dart';
import 'package:ar_society_app/features/auth/presentation/providers/auth_provider.dart';
import 'package:ar_society_app/features/dues_recovery/data/dues_recovery_api.dart';
import 'package:ar_society_app/features/dues_recovery/presentation/providers/dues_recovery_providers.dart';
import 'package:ar_society_app/features/dues_recovery/presentation/widgets/flat_recovery_sheet.dart';
import 'package:ar_society_app/features/share_register/data/share_register_api.dart' show rupees;
import 'package:ar_society_app/shared/widgets/app_data_table.dart' show StatusPill;
import 'package:ar_society_app/shared/widgets/app_form.dart';
import 'package:ar_society_app/shared/widgets/app_widgets.dart';

Color nextStepColor(String s) => switch (s) {
      'on_plan' => AppTheme.success,
      'wait' => AppTheme.textSecondary,
      'escalate' || 'chase_plan' => AppTheme.error,
      _ => AppTheme.warning,
    };

/// Members in default and where the chase stands: which need a first notice, which a final notice, which are on a plan.
class DuesRecoveryScreen extends ConsumerWidget {
  const DuesRecoveryScreen({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final societyId = ref.watch(currentUserProvider)?.societyId;
    if (societyId == null) return const Scaffold(body: Center(child: Text('No society context')));
    final desktop = isDesktopLayout(context);
    final async = ref.watch(duesOverviewProvider(societyId));

    return AppPage(
      title: 'Dues Recovery',
      body: RefreshIndicator(
        onRefresh: () async => ref.invalidate(duesOverviewProvider(societyId)),
        child: async.when(
          loading: () => const SkeletonList(),
          error: (e, _) => ListView(children: [
            Padding(padding: const EdgeInsets.all(24), child: Text(friendlyErrorMessage(e), style: TextStyle(color: AppTheme.error))),
          ]),
          data: (o) => ListView(
            padding: EdgeInsets.fromLTRB(desktop ? 24 : 16, 12, desktop ? 24 : 16, 96),
            children: [
              KpiGrid(cards: [
                KpiCard(
                    icon: Icons.warning_amber_rounded,
                    label: 'Members in default',
                    value: '${o.flats}',
                    color: AppTheme.error,
                    note: 'Dues unpaid over ${o.minMonths} months'),
                KpiCard(icon: Icons.currency_rupee_rounded, label: 'In default', value: rupees(o.inDefault), color: AppTheme.warning),
                KpiCard(icon: Icons.account_balance_wallet_rounded, label: 'Total owed by them', value: rupees(o.totalOutstanding), color: AppTheme.primary),
              ]),
              const SizedBox(height: 16),
              if (o.rows.isEmpty)
                const AppEmptyState(
                    icon: Icons.verified_rounded, title: 'No member is in default', subtitle: 'Members whose dues stay unpaid for three months appear here.')
              else
                for (final r in o.rows)
                  Card(
                    margin: const EdgeInsets.only(bottom: 8),
                    child: InkWell(
                      borderRadius: BorderRadius.circular(12),
                      onTap: () async {
                        await showAppSheet(context: context, builder: (_) => FlatRecoverySheet(row: r));
                        ref.invalidate(duesOverviewProvider(societyId));
                      },
                      child: Padding(
                        padding: const EdgeInsets.all(14),
                        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                          Row(children: [
                            Expanded(
                                child: Text('${r.flatLabel}${r.memberName == null ? '' : ' · ${r.memberName}'}',
                                    style: const TextStyle(fontSize: 15, fontWeight: FontWeight.w700))),
                            Text(rupees(r.total), style: const TextStyle(fontWeight: FontWeight.w800)),
                          ]),
                          const SizedBox(height: 4),
                          Text('${r.bills} bill${r.bills == 1 ? '' : 's'} · oldest ${r.daysOverdue} days overdue',
                              style: TextStyle(fontSize: 12, color: AppTheme.textSecondary)),
                          const SizedBox(height: 8),
                          Align(alignment: Alignment.centerLeft, child: StatusPill(r.nextStepLabel, nextStepColor(r.nextStep))),
                        ]),
                      ),
                    ),
                  ),
            ],
          ),
        ),
      ),
    );
  }
}
