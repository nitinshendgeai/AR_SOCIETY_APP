import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:ar_society_app/core/api/api_client.dart';
import 'package:ar_society_app/core/layout/app_shell.dart' show isDesktopLayout;
import 'package:ar_society_app/core/layout/app_sheet.dart';
import 'package:ar_society_app/core/motion/loading.dart';
import 'package:ar_society_app/core/theme/app_theme.dart';
import 'package:ar_society_app/features/auth/presentation/providers/auth_provider.dart';
import 'package:ar_society_app/features/fd_register/data/fd_api.dart';
import 'package:ar_society_app/features/fd_register/presentation/providers/fd_providers.dart';
import 'package:ar_society_app/features/fd_register/presentation/widgets/fd_detail_sheet.dart';
import 'package:ar_society_app/features/fd_register/presentation/widgets/fd_form_sheet.dart';
import 'package:ar_society_app/features/fd_register/presentation/widgets/fd_statement_sheet.dart';
import 'package:ar_society_app/features/maintenance_billing/data/maintenance_billing_api.dart' show formatBillDate;
import 'package:ar_society_app/features/share_register/data/share_register_api.dart' show rupees;
import 'package:ar_society_app/shared/utils/file_saver.dart';
import 'package:ar_society_app/shared/widgets/app_data_table.dart' show HeaderActionButton, StatusPill;
import 'package:ar_society_app/shared/widgets/app_form.dart';
import 'package:ar_society_app/shared/widgets/app_widgets.dart';

Color fdStatusColor(Fd f) {
  if (!f.isActive) return AppTheme.textSecondary;
  final d = f.daysToMaturity ?? 0;
  if (d < 0) return AppTheme.error;
  if (d <= 30) return AppTheme.warning;
  return AppTheme.success;
}

String fdStatusText(Fd f) {
  if (!f.isActive) return f.statusLabel;
  final d = f.daysToMaturity ?? 0;
  if (d < 0) return 'Matured ${-d} days ago';
  if (d == 0) return 'Matures today';
  return 'Matures in $d days';
}

/// The society's fixed deposits: what is held where, when each matures, and the interest earned.
class FdRegisterScreen extends ConsumerStatefulWidget {
  const FdRegisterScreen({super.key});

  @override
  ConsumerState<FdRegisterScreen> createState() => _FdRegisterScreenState();
}

class _FdRegisterScreenState extends ConsumerState<FdRegisterScreen> {
  String _status = 'open';

  String get _society => ref.read(currentUserProvider)!.societyId!;

  void _reload() {
    ref.invalidate(fdRegisterProvider);
    ref.invalidate(fdLadderProvider);
  }

  Future<void> _new() async {
    final f = await showAppSheet<Fd>(context: context, builder: (_) => const FdFormSheet());
    if (f != null) _reload();
  }

  Future<void> _open(Fd f) async {
    await showAppSheet(context: context, builder: (_) => FdDetailSheet(fdId: f.id));
    _reload();
  }

  Future<void> _pdf() async {
    try {
      final bytes = await ref.read(fdApiProvider).registerPdf(_society);
      final saved = await saveFileBytes(bytes, 'fd-register.pdf', mimeType: 'application/pdf');
      if (mounted && saved) AppToast.success(context, 'Saved fd-register.pdf');
    } catch (e) {
      if (mounted) showErrorToast(context, e);
    }
  }

  @override
  Widget build(BuildContext context) {
    final societyId = ref.watch(currentUserProvider)?.societyId;
    if (societyId == null) return const Scaffold(body: Center(child: Text('No society context')));
    final desktop = isDesktopLayout(context);
    final async = ref.watch(fdRegisterProvider((societyId, _status)));
    final ladder = ref.watch(fdLadderProvider(societyId)).valueOrNull;
    final soon = ladder == null
        ? null
        : ladder.where((b) => const ['overdue', 'd30', 'd60', 'd90'].contains(b.key)).fold<double>(0, (s, b) => s + b.maturityValue);

    return AppPage(
      title: 'FD Register',
      actions: [if (desktop) HeaderActionButton(icon: Icons.add_rounded, label: 'Add FD', onPressed: _new)],
      floatingActionButton:
          desktop ? null : FloatingActionButton.extended(onPressed: _new, icon: const Icon(Icons.add_rounded), label: const Text('Add FD')),
      body: RefreshIndicator(
        onRefresh: () async => _reload(),
        child: async.when(
          loading: () => const SkeletonList(),
          error: (e, _) => ListView(children: [
            Padding(padding: const EdgeInsets.all(24), child: Text(friendlyErrorMessage(e), style: TextStyle(color: AppTheme.error))),
          ]),
          data: (reg) => ListView(
            padding: EdgeInsets.fromLTRB(desktop ? 24 : 16, 12, desktop ? 24 : 16, 96),
            children: [
              KpiGrid(cards: [
                KpiCard(
                    icon: Icons.savings_rounded,
                    label: 'Held in FDs',
                    value: rupees(reg.totals.principal),
                    color: AppTheme.primary,
                    note: '${reg.totals.count} deposit${reg.totals.count == 1 ? '' : 's'}'),
                KpiCard(icon: Icons.trending_up_rounded, label: 'Interest earned so far', value: rupees(reg.totals.accruedInterest), color: AppTheme.success),
                KpiCard(
                    icon: Icons.event_rounded,
                    label: 'Maturing in 90 days',
                    value: soon == null ? '-' : rupees(soon),
                    color: AppTheme.warning,
                    note: 'Including any past maturity'),
              ]),
              const SizedBox(height: 12),
              Wrap(spacing: 8, runSpacing: 8, children: [
                SegmentedButton<String>(
                  segments: const [ButtonSegment(value: 'open', label: Text('Held')), ButtonSegment(value: '', label: Text('All'))],
                  selected: {_status},
                  onSelectionChanged: (s) => setState(() => _status = s.first),
                ),
                OutlinedButton.icon(
                    onPressed: () => showAppSheet(context: context, builder: (_) => const FdStatementSheet()),
                    icon: const Icon(Icons.receipt_long_rounded, size: 18),
                    label: const Text('Interest statement')),
                OutlinedButton.icon(onPressed: _pdf, icon: const Icon(Icons.picture_as_pdf_rounded, size: 18), label: const Text('Register PDF')),
              ]),
              if (reg.totals.byPurpose.isNotEmpty) ...[
                const SizedBox(height: 12),
                Wrap(spacing: 8, runSpacing: 4, children: [
                  for (final e in reg.totals.byPurpose.entries) StatusPill('${e.key}: ${rupees(e.value)}', AppTheme.primary),
                ]),
              ],
              const SizedBox(height: 12),
              if (reg.rows.isEmpty)
                const AppEmptyState(
                    icon: Icons.savings_rounded,
                    title: 'No fixed deposits yet',
                    subtitle: 'Add each deposit the society holds, with the bank, number, rate and maturity date.')
              else
                for (final f in reg.rows)
                  Card(
                    margin: const EdgeInsets.only(bottom: 8),
                    child: InkWell(
                      borderRadius: BorderRadius.circular(12),
                      onTap: () => _open(f),
                      child: Padding(
                        padding: const EdgeInsets.all(14),
                        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                          Row(children: [
                            Expanded(
                                child: Text('${f.bankName} · ${f.fdNumber}', style: const TextStyle(fontSize: 15, fontWeight: FontWeight.w700))),
                            Text(rupees(f.principal), style: const TextStyle(fontWeight: FontWeight.w800)),
                          ]),
                          const SizedBox(height: 4),
                          Text(
                              '${f.ratePct.toStringAsFixed(2)}% · matures ${formatBillDate(f.maturityDate)}'
                              '${f.purpose == null ? '' : ' · ${f.purpose}'}',
                              style: TextStyle(fontSize: 12, color: AppTheme.textSecondary)),
                          const SizedBox(height: 8),
                          Align(alignment: Alignment.centerLeft, child: StatusPill(fdStatusText(f), fdStatusColor(f))),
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
