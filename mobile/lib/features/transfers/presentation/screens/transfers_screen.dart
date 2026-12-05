import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:ar_society_app/core/api/api_client.dart';
import 'package:ar_society_app/core/layout/app_shell.dart' show isDesktopLayout;
import 'package:ar_society_app/core/layout/app_sheet.dart';
import 'package:ar_society_app/core/motion/loading.dart';
import 'package:ar_society_app/core/theme/app_theme.dart';
import 'package:ar_society_app/features/auth/presentation/providers/auth_provider.dart';
import 'package:ar_society_app/features/maintenance_billing/data/maintenance_billing_api.dart' show formatBillDate;
import 'package:ar_society_app/features/share_register/data/share_register_api.dart' show rupees;
import 'package:ar_society_app/features/transfers/data/transfers_api.dart';
import 'package:ar_society_app/features/transfers/presentation/providers/transfers_providers.dart';
import 'package:ar_society_app/features/transfers/presentation/widgets/application_sheet.dart';
import 'package:ar_society_app/features/transfers/presentation/widgets/transfer_detail_sheet.dart';
import 'package:ar_society_app/features/transfers/presentation/widgets/transfer_settings_sheet.dart';
import 'package:ar_society_app/shared/widgets/app_data_table.dart' show HeaderActionButton, StatusPill;
import 'package:ar_society_app/shared/widgets/app_form.dart';
import 'package:ar_society_app/shared/widgets/app_widgets.dart';

/// Flat transfers: applications from filing to completion, the NOC, and the society's transfer charges.
class TransfersScreen extends ConsumerStatefulWidget {
  const TransfersScreen({super.key});

  @override
  ConsumerState<TransfersScreen> createState() => _TransfersScreenState();
}

class _TransfersScreenState extends ConsumerState<TransfersScreen> {
  String _q = '';
  String? _status;

  Future<void> _settings(String societyId) async {
    try {
      final s = await ref.read(transferSettingsProvider(societyId).future);
      if (!mounted) return;
      await showAppSheet(context: context, builder: (_) => TransferSettingsSheet(current: s));
    } catch (e) {
      if (mounted) showErrorToast(context, e);
    }
  }

  Future<void> _new() async {
    final id = await showAppSheet<String>(context: context, builder: (_) => const ApplicationSheet());
    if (id != null && mounted) _open(id);
  }

  void _open(String id) => showAppSheet(context: context, builder: (_) => TransferDetailSheet(applicationId: id));

  @override
  Widget build(BuildContext context) {
    final societyId = ref.watch(currentUserProvider)?.societyId;
    if (societyId == null) return const Scaffold(body: Center(child: Text('No society context')));
    final desktop = isDesktopLayout(context);
    final async = ref.watch(transfersProvider(societyId));

    return AppPage(
      title: 'Transfers & NOC',
      actions: [
        HeaderActionButton(icon: Icons.tune_rounded, label: 'Charges', onPressed: () => _settings(societyId)),
        if (desktop) HeaderActionButton(icon: Icons.add_rounded, label: 'New application', onPressed: _new),
      ],
      floatingActionButton: desktop
          ? null
          : FloatingActionButton.extended(onPressed: _new, icon: const Icon(Icons.add_rounded), label: const Text('New application')),
      body: RefreshIndicator(
        onRefresh: () async => ref.invalidate(transfersProvider(societyId)),
        child: async.when(
          loading: () => const SkeletonList(),
          error: (e, _) => ListView(children: [
            Padding(padding: const EdgeInsets.all(24), child: Text(friendlyErrorMessage(e), style: TextStyle(color: AppTheme.error))),
          ]),
          data: (all) {
            final needle = _q.trim().toLowerCase();
            final shown = all.where((r) {
              if (_status != null && r.status != _status) return false;
              if (needle.isEmpty) return true;
              return [r.number, r.flatLabel, r.transferor, r.transferee, r.nocNumber ?? '']
                  .any((v) => v.toLowerCase().contains(needle));
            }).toList();
            final inProgress = all.where((r) => r.open).length;
            final awaitingNoc = all.where((r) => r.status == 'approved' && r.nocNumber == null).length;
            return ListView(
              padding: EdgeInsets.fromLTRB(desktop ? 24 : 16, 12, desktop ? 24 : 16, 96),
              children: [
                KpiGrid(cards: [
                  KpiCard(icon: Icons.swap_horiz_rounded, label: 'In progress', value: '$inProgress', color: AppTheme.primary),
                  KpiCard(
                      icon: Icons.verified_outlined,
                      label: 'Approved, NOC pending',
                      value: '$awaitingNoc',
                      color: awaitingNoc == 0 ? AppTheme.success : AppTheme.warning),
                  KpiCard(
                      icon: Icons.task_alt_rounded,
                      label: 'Completed',
                      value: '${all.where((r) => r.status == 'completed').length}',
                      color: AppTheme.success),
                ]),
                const SizedBox(height: 16),
                TextField(
                  onChanged: (v) => setState(() => _q = v),
                  decoration: const InputDecoration(
                      prefixIcon: Icon(Icons.search_rounded), hintText: 'Search flat, name, application or NOC no.…', isDense: true),
                ),
                const SizedBox(height: 10),
                SingleChildScrollView(
                  scrollDirection: Axis.horizontal,
                  child: Row(children: [
                    Padding(
                      padding: const EdgeInsets.only(right: 8),
                      child: FilterChip(label: const Text('All'), selected: _status == null, onSelected: (_) => setState(() => _status = null)),
                    ),
                    for (final s in kTransferStatuses)
                      Padding(
                        padding: const EdgeInsets.only(right: 8),
                        child: FilterChip(
                            label: Text(s.$2),
                            selected: _status == s.$1,
                            onSelected: (_) => setState(() => _status = _status == s.$1 ? null : s.$1)),
                      ),
                  ]),
                ),
                const SizedBox(height: 12),
                if (shown.isEmpty)
                  AppEmptyState(
                      icon: Icons.swap_horiz_rounded,
                      title: all.isEmpty ? 'No transfers yet' : 'No transfer matches',
                      subtitle: all.isEmpty
                          ? 'File an application when a flat is sold, gifted or inherited.'
                          : 'Try another search or filter.')
                else
                  for (final r in shown)
                    Card(
                      margin: const EdgeInsets.only(bottom: 8),
                      child: InkWell(
                        borderRadius: BorderRadius.circular(12),
                        onTap: () => _open(r.id),
                        child: Padding(
                          padding: const EdgeInsets.all(14),
                          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                            Row(children: [
                              Expanded(
                                child: Text('${r.flatLabel} · ${r.typeLabel}',
                                    style: const TextStyle(fontSize: 15, fontWeight: FontWeight.w700), overflow: TextOverflow.ellipsis),
                              ),
                              StatusPill(r.statusLabel, statusColor(r.status)),
                            ]),
                            const SizedBox(height: 4),
                            Text('${r.transferor} → ${r.transferee}', style: TextStyle(fontSize: 13, color: AppTheme.textSecondary)),
                            const SizedBox(height: 6),
                            Wrap(spacing: 14, runSpacing: 4, children: [
                              _fact(Icons.confirmation_number_outlined, r.number),
                              _fact(Icons.event_rounded, formatBillDate(r.appliedOn)),
                              _fact(Icons.checklist_rounded, '${r.checklistDone}/${r.checklistTotal} documents'),
                              if (r.totalFees > 0)
                                _fact(r.feesPaid ? Icons.check_circle_outline_rounded : Icons.pending_outlined,
                                    '${rupees(r.totalFees)} ${r.feesPaid ? 'received' : 'due'}'),
                              if (r.nocNumber != null) _fact(Icons.verified_outlined, 'NOC ${r.nocNumber}'),
                            ]),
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

  Widget _fact(IconData icon, String text) => Row(mainAxisSize: MainAxisSize.min, children: [
        Icon(icon, size: 14, color: AppTheme.textSecondary),
        const SizedBox(width: 4),
        Flexible(child: Text(text, style: TextStyle(fontSize: 12, color: AppTheme.textSecondary))),
      ]);
}
