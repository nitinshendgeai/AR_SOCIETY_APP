import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:ar_society_app/core/api/api_client.dart';
import 'package:ar_society_app/core/layout/app_shell.dart' show isDesktopLayout;
import 'package:ar_society_app/core/layout/app_sheet.dart';
import 'package:ar_society_app/core/motion/loading.dart';
import 'package:ar_society_app/core/theme/app_theme.dart';
import 'package:ar_society_app/features/auth/presentation/providers/auth_provider.dart';
import 'package:ar_society_app/features/levy/data/levy_api.dart';
import 'package:ar_society_app/features/levy/presentation/providers/levy_providers.dart';
import 'package:ar_society_app/features/levy/presentation/widgets/plan_detail_sheet.dart';
import 'package:ar_society_app/features/levy/presentation/widgets/plan_form_sheet.dart';
import 'package:ar_society_app/features/maintenance_billing/data/maintenance_billing_api.dart' show formatBillDate;
import 'package:ar_society_app/features/share_register/data/share_register_api.dart' show rupees;
import 'package:ar_society_app/shared/widgets/app_data_table.dart' show HeaderActionButton, StatusPill;
import 'package:ar_society_app/shared/widgets/app_form.dart';
import 'package:ar_society_app/shared/widgets/app_widgets.dart';

/// Special levies: work out what to raise for a major repair, share it over the flats, and fix it once approved.
class LevyScreen extends ConsumerWidget {
  const LevyScreen({super.key});

  Future<void> _new(BuildContext context) async {
    final p = await showAppSheet<LevyPlan>(context: context, builder: (_) => const PlanFormSheet());
    if (p != null && context.mounted) _open(context, p.id);
  }

  void _open(BuildContext context, String id) => showAppSheet(context: context, builder: (_) => PlanDetailSheet(planId: id));

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final societyId = ref.watch(currentUserProvider)?.societyId;
    if (societyId == null) return const Scaffold(body: Center(child: Text('No society context')));
    final desktop = isDesktopLayout(context);
    final async = ref.watch(levyPlansProvider(societyId));

    return AppPage(
      title: 'Special Levy',
      actions: [if (desktop) HeaderActionButton(icon: Icons.add_rounded, label: 'New levy', onPressed: () => _new(context))],
      floatingActionButton: desktop
          ? null
          : FloatingActionButton.extended(onPressed: () => _new(context), icon: const Icon(Icons.add_rounded), label: const Text('New levy')),
      body: RefreshIndicator(
        onRefresh: () async => ref.invalidate(levyPlansProvider(societyId)),
        child: async.when(
          loading: () => const SkeletonList(),
          error: (e, _) => ListView(children: [
            Padding(padding: const EdgeInsets.all(24), child: Text(friendlyErrorMessage(e), style: TextStyle(color: AppTheme.error))),
          ]),
          data: (plans) {
            final approved = plans.where((p) => p.status == 'approved');
            return ListView(
              padding: EdgeInsets.fromLTRB(desktop ? 24 : 16, 12, desktop ? 24 : 16, 96),
              children: [
                KpiGrid(cards: [
                  KpiCard(
                      icon: Icons.request_quote_rounded,
                      label: 'Approved levies',
                      value: rupees(approved.fold<double>(0, (s, p) => s + p.amountToCollect)),
                      color: AppTheme.success,
                      note: '${approved.length} approved'),
                  KpiCard(
                      icon: Icons.edit_note_rounded,
                      label: 'Drafts',
                      value: '${plans.where((p) => p.status == 'draft').length}',
                      color: AppTheme.warning),
                ]),
                const SizedBox(height: 16),
                if (plans.isEmpty)
                  const AppEmptyState(
                      icon: Icons.request_quote_rounded,
                      title: 'No special levies yet',
                      subtitle: 'Work out what a major repair will cost each flat before taking it to the general body.')
                else
                  for (final p in plans)
                    Card(
                      margin: const EdgeInsets.only(bottom: 8),
                      child: InkWell(
                        borderRadius: BorderRadius.circular(12),
                        onTap: () => _open(context, p.id),
                        child: Padding(
                          padding: const EdgeInsets.all(14),
                          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                            Row(children: [
                              Expanded(child: Text(p.title, style: const TextStyle(fontSize: 15, fontWeight: FontWeight.w700))),
                              StatusPill(p.statusLabel, levyStatusColor(p.status)),
                            ]),
                            const SizedBox(height: 4),
                            Text(
                                '${rupees(p.amountToCollect)} · ${p.basisLabel} · '
                                '${p.instalmentCount == 1 ? 'one payment' : '${p.instalmentCount} instalments'} from ${formatBillDate(p.firstDueOn)}',
                                style: TextStyle(fontSize: 13, color: AppTheme.textSecondary)),
                          ]),
                        ),
                      ),
                    ),
              ],
            );
          },
        ),
      ),
    );
  }
}
