import 'package:flutter/material.dart';
import 'package:ar_society_app/features/maintenance_billing/presentation/widgets/charge_interest_question.dart';
import 'package:ar_society_app/core/motion/loading.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:ar_society_app/core/api/api_client.dart';
import 'package:ar_society_app/core/l10n/app_locale.dart';
import 'package:ar_society_app/core/theme/app_theme.dart';
import 'package:ar_society_app/features/maintenance_billing/data/maintenance_billing_api.dart';
import 'package:ar_society_app/features/maintenance_billing/presentation/providers/maintenance_billing_providers.dart';
import 'package:ar_society_app/features/maintenance_billing/presentation/screens/tower_parking_preview_screen.dart';
import 'package:ar_society_app/features/maintenance_billing/presentation/widgets/hover_highlight.dart';
import 'package:ar_society_app/features/maintenance_billing/presentation/widgets/month_end_checklist.dart';
import 'package:ar_society_app/shared/widgets/app_widgets.dart';
import 'package:ar_society_app/shared/widgets/app_form.dart';

/// Shows exactly what Generate Bills will create — every flat's lines as
/// calculated from the charge heads and rules — before anything is saved.
/// Pops `true` once bills are generated.
class CyclePreviewScreen extends ConsumerStatefulWidget {
  final String cycleId;
  final String cycleName;
  const CyclePreviewScreen({super.key, required this.cycleId, required this.cycleName});

  @override
  ConsumerState<CyclePreviewScreen> createState() => _CyclePreviewScreenState();
}

class _CyclePreviewScreenState extends ConsumerState<CyclePreviewScreen> {
  bool _generating = false;
  String _search = '';

  Future<void> _generate(int count) async {
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: Text('Generate $count bills?'),
        content: const Text('Bills are created as shown. Residents won\'t see them until you issue them.'),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancel')),
          ElevatedButton(onPressed: () => Navigator.pop(ctx, true), child: const Text('Generate')),
        ],
      ),
    );
    if (ok != true || !mounted) return;
    final interest = ref.read(cyclePreviewProvider(widget.cycleId)).valueOrNull?.interest ?? const InterestFigures();
    final chargeInterest = await askChargeInterest(context, interest);        // null: cancelled
    if (chargeInterest == null || !mounted) return;
    setState(() => _generating = true);
    try {
      final n = await ref.read(maintenanceBillingApiProvider).generateBills(widget.cycleId, chargeInterest: chargeInterest);
      if (mounted) {
        AppToast.success(context, '$n bills generated — review, then issue them');
        Navigator.pop(context, true);
      }
    } catch (e) {
      if (mounted) showErrorToast(context, e);
    } finally {
      if (mounted) setState(() => _generating = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final previewAsync = ref.watch(cyclePreviewProvider(widget.cycleId));
    final preview = previewAsync.valueOrNull;

    return AppPage(
      title: 'Preview · ${widget.cycleName}',
      bottomNavigationBar: preview == null || preview.flatsCount == 0
          ? null
          : SafeArea(
              child: Padding(
                padding: const EdgeInsets.fromLTRB(16, 8, 16, 12),
                child: ElevatedButton.icon(
                  onPressed: _generating || preview.blockers.isNotEmpty ? null : () => _generate(preview.flatsCount),
                  icon: _generating
                      ? const SizedBox(width: 18, height: 18, child: CircularProgressIndicator(strokeWidth: 2))
                      : const Icon(Icons.auto_awesome_rounded),
                  label: Text('Generate ${preview.flatsCount} Bills'),
                ),
              ),
            ),
      body: previewAsync.when(
        loading: () => const AppLoader(),
        error: (e, _) => Center(
          child: Padding(
            padding: const EdgeInsets.all(24),
            child: Text(friendlyErrorMessage(e), style: TextStyle(color: AppTheme.error)),
          ),
        ),
        data: (p) {
          final q = _search.toLowerCase();
          final flats = q.isEmpty ? p.flats : p.flats.where((f) => f.flatLabel.toLowerCase().contains(q)).toList();
          final avg = p.flatsCount > 0 ? amountOf(p.total) / p.flatsCount : 0.0;
          return RefreshIndicator(
            onRefresh: () async => ref.invalidate(cyclePreviewProvider(widget.cycleId)),
            child: ListView(
              padding: const EdgeInsets.all(16),
              children: [
                if (p.blockers.isNotEmpty) ...[
                  _BlockersCard(blockers: p.blockers),
                  const SizedBox(height: 10),
                ],
                KpiGrid(cards: [
                  KpiCard(
                    icon: Icons.receipt_long_rounded,
                    label: 'Total to bill',
                    value: formatRupees(p.total),
                    color: AppTheme.primary,
                    note: p.months == 1 ? '1 month' : '${p.months} months',
                  ),
                  KpiCard(
                    icon: Icons.home_work_rounded,
                    label: 'Flats',
                    value: '${p.flatsCount}',
                    color: AppTheme.success,
                    note: 'avg ${formatRupees('$avg')}',
                  ),
                ]),
                const SizedBox(height: 10),
                OutlinedButton.icon(
                  onPressed: () => Navigator.push(
                    context,
                    MaterialPageRoute(
                      builder: (_) => TowerParkingPreviewScreen(cycleId: widget.cycleId, cycleName: widget.cycleName),
                    ),
                  ),
                  icon: const Icon(Icons.local_parking_rounded),
                  label: const Text('Tower parking bill preview'),
                ),
                if (p.heads.isNotEmpty) ...[
                  const SizedBox(height: 10),
                  _HeadSourcesCard(heads: p.heads),
                ],
                const SizedBox(height: 10),
                MonthEndChecklist(cycleId: widget.cycleId, preview: p),
                for (final a in p.expenseAllocations) ...[
                  const SizedBox(height: 10),
                  _ExpenseAllocationCard(a),
                ],
                for (final w in p.warnings) ...[
                  const SizedBox(height: 10),
                  Container(
                    padding: const EdgeInsets.all(12),
                    decoration: BoxDecoration(
                      color: AppTheme.warningSoft,
                      borderRadius: BorderRadius.circular(AppTheme.radiusM),
                    ),
                    child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
                      Icon(Icons.warning_amber_rounded, color: AppTheme.warning, size: 20),
                      const SizedBox(width: 10),
                      Expanded(child: Text(w, style: const TextStyle(fontSize: 13))),
                    ]),
                  ),
                ],
                const SizedBox(height: 16),
                if (p.flats.length > 6) ...[
                  TextField(
                    decoration: const InputDecoration(
                      prefixIcon: Icon(Icons.search_rounded),
                      hintText: 'Search flat',
                      isDense: true,
                    ),
                    onChanged: (v) => setState(() => _search = v.trim()),
                  ),
                  const SizedBox(height: 12),
                ],
                if (p.flats.isEmpty)
                  const Padding(
                    padding: EdgeInsets.only(top: 32),
                    child: AppEmptyState(
                      icon: Icons.calculate_outlined,
                      title: 'Nothing to bill',
                      subtitle: 'Check the warnings above, your charge heads, and flat areas.',
                    ),
                  ),
                for (final f in flats) _FlatPreviewCard(flat: f),
              ],
            ),
          );
        },
      ),
    );
  }
}

/// Why bills can't be generated yet, said before Generate is pressed.
class _BlockersCard extends StatelessWidget {
  final List<String> blockers;
  const _BlockersCard({required this.blockers});

  @override
  Widget build(BuildContext context) => Container(
        key: const ValueKey('preview-blockers'),
        padding: const EdgeInsets.all(12),
        decoration: BoxDecoration(
          color: AppTheme.cardBg,
          borderRadius: BorderRadius.circular(AppTheme.radiusM),
          border: Border.all(color: AppTheme.error),
        ),
        child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Icon(Icons.error_rounded, color: AppTheme.error, size: 20),
          const SizedBox(width: 10),
          Expanded(
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Text(context.tr('Bills can\'t be generated yet'), style: const TextStyle(fontWeight: FontWeight.w700)),
              for (final b in blockers)
                Padding(padding: const EdgeInsets.only(top: 4), child: Text(b, style: const TextStyle(fontSize: 13))),
            ]),
          ),
        ]),
      );
}

/// Which charge heads bill the cycle's actual expenses and which bill a typed rate, so it is clear where each line on
/// the bills below comes from.
class _HeadSourcesCard extends StatelessWidget {
  final List<PreviewHead> heads;
  const _HeadSourcesCard({required this.heads});

  @override
  Widget build(BuildContext context) {
    final actual = heads.where((h) => h.source == 'actual').toList();
    final average = heads.where((h) => h.source == 'average').toList();
    final typed = heads.where((h) => h.source == 'typed').toList();
    final idle = actual.where((h) => !h.billed).toList();
    return Card(
      margin: EdgeInsets.zero,
      child: Theme(
        data: Theme.of(context).copyWith(dividerColor: Colors.transparent),
        child: ExpansionTile(
          key: const ValueKey('head-sources'),
          leading: Icon(Icons.account_tree_rounded, color: AppTheme.primary),
          title: Text('${actual.length} on actual expenses · ${typed.length} on typed rates'
              '${average.isEmpty ? '' : ' · ${average.length} on recent average'}',
              style: const TextStyle(fontWeight: FontWeight.w600, fontSize: 14)),
          subtitle: Text(
              idle.isEmpty
                  ? 'Tap to see which charge heads follow the books'
                  : '${idle.length} actual-expense head(s) have no spend this cycle and put nothing on the bills',
              style: TextStyle(fontSize: 12, color: idle.isEmpty ? AppTheme.textSecondary : AppTheme.warning)),
          childrenPadding: const EdgeInsets.fromLTRB(16, 0, 16, 12),
          expandedCrossAxisAlignment: CrossAxisAlignment.start,
          children: [
            _group('Actual expenses of this cycle', actual, AppTheme.primary,
                note: (h) => h.billed ? null : 'no approved expenses in this period: not billed'),
            _group('Recent average of expenses', average, AppTheme.warning),
            _group('Typed rate on the charge head', typed, AppTheme.textSecondary,
                note: (h) => h.zone ? 'parking zone' : null),
          ],
        ),
      ),
    );
  }

  Widget _group(String title, List<PreviewHead> list, Color color, {String? Function(PreviewHead)? note}) {
    if (list.isEmpty) return const SizedBox.shrink();
    return Padding(
      padding: const EdgeInsets.only(top: 8),
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Text('$title (${list.length})', style: TextStyle(fontSize: 12, fontWeight: FontWeight.w700, color: color)),
        const SizedBox(height: 4),
        Wrap(spacing: 6, runSpacing: 4, children: [
          for (final h in list)
            Chip(
              visualDensity: VisualDensity.compact,
              label: Text(note?.call(h) == null ? h.name : '${h.name} · ${note!(h)}',
                  style: const TextStyle(fontSize: 11.5)),
            ),
        ]),
      ]),
    );
  }
}

class _FlatPreviewCard extends StatelessWidget {
  final FlatPreview flat;
  const _FlatPreviewCard({required this.flat});

  @override
  Widget build(BuildContext context) {
    String day(DateTime d) => '${d.day} ${const ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'][d.month - 1]} ${d.year}';
    final meta = [
      if (flat.areaSqft != null) '${flat.areaSqft!.toStringAsFixed(0)} sq ft',
      if (flat.periodStart != null && flat.periodEnd != null)
        '${day(flat.periodStart!)} – ${day(flat.periodEnd!)}${flat.months != null ? ' (${flat.months} mo)' : ''}',
      if (flat.occupancy == 'tenant_occupied') 'Let out',
      if (amountOf(flat.previousDues) > 0) 'Arrears ${formatRupees(flat.previousDues)}',
      if (amountOf(flat.roundOff) != 0) 'Round off ${formatRupees(flat.roundOff)}',
    ];
    return Card(
      margin: const EdgeInsets.only(bottom: 10),
      clipBehavior: Clip.antiAlias,
      child: ExpansionTile(
        title: Text(flat.flatLabel, style: const TextStyle(fontWeight: FontWeight.w600)),
        subtitle: meta.isEmpty ? null : Text(meta.join(' · '), style: const TextStyle(fontSize: 12)),
        trailing: Text(formatRupees(flat.total), style: const TextStyle(fontWeight: FontWeight.w700)),
        childrenPadding: const EdgeInsets.fromLTRB(8, 0, 8, 12),
        children: [
          for (final l in flat.linesByAmount)
            HoverHighlight(
              child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
                Expanded(
                  child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                    Row(mainAxisSize: MainAxisSize.min, children: [
                      Flexible(
                        child: Text(
                          amountOf(l.taxAmount) > 0
                              ? '${l.description}\n+ ${formatRupees(l.taxAmount)} GST/tax'
                              : l.description,
                          style: const TextStyle(fontSize: 13),
                        ),
                      ),
                      SourceTag(l.source),
                    ]),
                    if (l.calc.isNotEmpty)
                      Text(l.calc, style: TextStyle(fontSize: 11.5, color: AppTheme.textSecondary)),
                  ]),
                ),
                Text(formatRupees(l.total), style: const TextStyle(fontSize: 13, fontWeight: FontWeight.w500)),
              ]),
            ),
          const Divider(height: 16),
          Padding(
            padding: const EdgeInsets.symmetric(horizontal: 8),
            child: Row(children: [
              const Expanded(child: Text('This bill', style: TextStyle(fontWeight: FontWeight.w700))),
              Text(formatRupees(flat.total), style: const TextStyle(fontWeight: FontWeight.w700)),
            ]),
          ),
        ],
      ),
    );
  }
}


/// The working of a head that bills the cycle's actual expenses: the pool,
/// how it is shared and that the shares add up to it.
class _ExpenseAllocationCard extends StatelessWidget {
  final ExpenseAllocation a;
  const _ExpenseAllocationCard(this.a);

  String _day(DateTime d) => '${d.day.toString().padLeft(2, '0')}/${d.month.toString().padLeft(2, '0')}/${d.year}';

  @override
  Widget build(BuildContext context) {
    final how = a.byArea
        ? 'by flat area at ${a.rate} per sq ft'
        : 'equally at ${a.rate} per flat';
    return Card(
      margin: EdgeInsets.zero,
      child: Theme(
        data: Theme.of(context).copyWith(dividerColor: Colors.transparent),
        child: ExpansionTile(
          key: ValueKey('allocation-${a.chargeName}'),
          leading: Icon(Icons.receipt_long_rounded, color: AppTheme.primary),
          title: Text('${a.chargeName}: ${formatRupees(a.poolAmount)} actual expenses',
              style: const TextStyle(fontWeight: FontWeight.w600)),
          subtitle: Text('${_day(a.periodStart)} – ${_day(a.periodEnd)} · shared $how over ${a.eligibleFlats} flat(s)',
              style: const TextStyle(fontSize: 12.5)),
          childrenPadding: const EdgeInsets.fromLTRB(16, 0, 16, 12),
          children: [
            Row(children: [
              Icon(a.reconciled ? Icons.check_circle_rounded : Icons.error_rounded,
                  size: 18, color: a.reconciled ? AppTheme.success : AppTheme.error),
              const SizedBox(width: 8),
              Expanded(child: Text(
                  a.reconciled
                      ? 'Shares add up to the expenses exactly (${formatRupees(a.allocatedAmount)}).'
                      : 'Shares (${formatRupees(a.allocatedAmount)}) do not match the expenses.',
                  style: const TextStyle(fontSize: 13))),
            ]),
            if (amountOf(a.pendingAmount) > 0) ...[
              const SizedBox(height: 6),
              Text('${formatRupees(a.pendingAmount)} is waiting for approval and is not included.',
                  style: TextStyle(fontSize: 13, color: AppTheme.warning)),
            ],
            const SizedBox(height: 8),
            for (final s in a.sources)
              Padding(
                padding: const EdgeInsets.symmetric(vertical: 2),
                child: Row(children: [
                  Expanded(child: Text('${s.voucherNumber} · ${_day(s.voucherDate)} · ${s.ledgerName}',
                      style: const TextStyle(fontSize: 12.5), overflow: TextOverflow.ellipsis)),
                  Text(formatRupees(s.amount), style: const TextStyle(fontSize: 12.5)),
                ]),
              ),
          ],
        ),
      ),
    );
  }
}
