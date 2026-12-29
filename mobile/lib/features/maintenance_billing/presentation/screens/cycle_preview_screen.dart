import 'package:flutter/material.dart';
import 'package:ar_society_app/features/maintenance_billing/presentation/widgets/wing_filter.dart';
import 'package:ar_society_app/features/maintenance_billing/presentation/widgets/charge_interest_question.dart';
import 'package:ar_society_app/features/maintenance_billing/presentation/widgets/bill_date_row.dart';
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
  /// The cycle already has bills: list only the flats without one.
  final bool billOthers;
  const CyclePreviewScreen({super.key, required this.cycleId, required this.cycleName, this.billOthers = false});

  @override
  ConsumerState<CyclePreviewScreen> createState() => _CyclePreviewScreenState();
}

class _CyclePreviewScreenState extends ConsumerState<CyclePreviewScreen> {
  bool _generating = false;
  String _search = '';
  /// Flats the person unticked; every other flat listed is billed.
  final Set<String> _unticked = {};
  String? _wing; // null: all wings

  static String _wingOf(FlatPreview f) {
    final i = f.flatLabel.lastIndexOf(' / ');
    return i < 0 ? '' : f.flatLabel.substring(0, i);
  }

  /// The bill date chosen here; null leaves it to the server (the cycle's start, or today if that is earlier).
  DateTime? _billDate;

  /// The flats that can be billed here: all of the preview's, or those without a bill. Null while the bills load.
  List<FlatPreview>? _billable(CyclePreview p) {
    if (!widget.billOthers) return p.flats;
    final bills = ref.watch(cycleBillsProvider(widget.cycleId)).valueOrNull;
    if (bills == null) return null;
    final billed = {for (final b in bills) if (!b.isCancelled) b.flatId};
    return [for (final f in p.flats) if (!billed.contains(f.flatId)) f];
  }

  /// [flatIds] null: every flat of the cycle.
  Future<void> _generate(int count, List<String>? flatIds, InterestFigures interest) async {
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: Text(_wing == null
            ? 'Generate $count bills?'
            : context.trf('Generate {n} bills of {wing}?', {'n': count, 'wing': _wing!})),
        content: const Text('Bills are created as shown. Residents won\'t see them until you issue them.'),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancel')),
          ElevatedButton(onPressed: () => Navigator.pop(ctx, true), child: const Text('Generate')),
        ],
      ),
    );
    if (ok != true || !mounted) return;
    final chargeInterest = await askChargeInterest(context, interest);        // null: cancelled
    if (chargeInterest == null || !mounted) return;
    setState(() => _generating = true);
    try {
      final api = ref.read(maintenanceBillingApiProvider);
      final n = flatIds == null
          ? await api.generateBills(widget.cycleId, chargeInterest: chargeInterest, billDate: _billDate)
          : await api.generateSelected(widget.cycleId, flatIds, chargeInterest: chargeInterest, billDate: _billDate);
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
    final billable = preview == null ? null : _billable(preview);
    final wings = ({for (final f in billable ?? const <FlatPreview>[]) _wingOf(f)}..remove('')).toList()..sort();
    if (!wings.contains(_wing)) _wing = null;
    final inWing = [for (final f in billable ?? const <FlatPreview>[]) if (_wing == null || _wingOf(f) == _wing) f];
    final chosen = [for (final f in inWing) if (!_unticked.contains(f.flatId)) f];
    // Every flat of a cycle with no bills yet is the plain generation; anything else names the flats.
    final everything = !widget.billOthers && _wing == null && preview != null && chosen.length == preview.flats.length;
    final count = everything ? preview.flatsCount : chosen.length;

    InterestFigures interest() {
      if (everything) return preview.interest;
      final amounts = [for (final f in chosen) if (amountOf(f.interest) > 0) amountOf(f.interest)];
      return InterestFigures(
          total: amounts.fold(0.0, (s, a) => s + a), flats: amounts.length, ratePct: preview!.interest.ratePct);
    }

    return AppPage(
      title: 'Preview · ${widget.cycleName}',
      bottomNavigationBar: preview == null || billable == null || (everything ? count == 0 : billable.isEmpty)
          ? null
          : SafeArea(
              child: Padding(
                padding: const EdgeInsets.fromLTRB(16, 8, 16, 12),
                child: ElevatedButton.icon(
                  onPressed: _generating || preview.blockers.isNotEmpty || count == 0
                      ? null
                      : () => _generate(count, everything ? null : [for (final f in chosen) f.flatId], interest()),
                  icon: _generating
                      ? const SizedBox(width: 18, height: 18, child: CircularProgressIndicator(strokeWidth: 2))
                      : const Icon(Icons.auto_awesome_rounded),
                  label: Text(context.trf('Generate {n} Bills', {'n': count})),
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
          if (billable == null) {
            final bills = ref.watch(cycleBillsProvider(widget.cycleId));
            return bills.hasError
                ? AppErrorState(
                    message: friendlyErrorMessage(bills.error!),
                    onRetry: () => ref.invalidate(cycleBillsProvider(widget.cycleId)))
                : const AppLoader();
          }
          if (widget.billOthers && billable.isEmpty) {
            return Center(child: AppEmptyState(
              icon: Icons.task_alt_rounded,
              title: context.tr('Every flat has a bill'),
              subtitle: context.tr('There is no flat left to bill in this cycle.'),
            ));
          }
          final q = _search.toLowerCase();
          final flats = q.isEmpty ? inWing : inWing.where((f) => f.flatLabel.toLowerCase().contains(q)).toList();
          final total = everything ? p.total : chosen.fold(0.0, (s, f) => s + amountOf(f.total)).toStringAsFixed(2);
          final avg = count > 0 ? amountOf(total) / count : 0.0;
          return RefreshIndicator(
            onRefresh: () async => ref.invalidate(cyclePreviewProvider(widget.cycleId)),
            child: ListView(
              padding: const EdgeInsets.all(16),
              children: [
                if (p.blockers.isNotEmpty) ...[
                  _BlockersCard(blockers: p.blockers),
                  const SizedBox(height: 10),
                ],
                if (wings.length > 1)
                  Align(
                    alignment: Alignment.centerLeft,
                    child: WingFilter(wings: wings, value: _wing, onChanged: (w) => setState(() => _wing = w)),
                  ),
                KpiGrid(cards: [
                  KpiCard(
                    icon: Icons.receipt_long_rounded,
                    label: 'Total to bill',
                    value: formatRupees(total),
                    color: AppTheme.primary,
                    note: p.months == 1 ? '1 month' : '${p.months} months',
                  ),
                  KpiCard(
                    icon: Icons.home_work_rounded,
                    label: 'Flats',
                    value: '$count',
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
                if (billable.length > 6) ...[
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
                if (billable.isNotEmpty && p.cycleStart != null)
                  BillDateRow(
                    date: _billDate ?? BillDateRow.clamp(p.cycleStart!, null),
                    dueDate: p.dueDate,
                    onPicked: (d) => setState(() => _billDate = d),
                  ),
                if (billable.isNotEmpty)
                  Wrap(spacing: 8, crossAxisAlignment: WrapCrossAlignment.center, children: [
                    TextButton(
                      key: const Key('flats-select-all'),
                      onPressed: () => setState(_unticked.clear),
                      child: Text(context.tr('Select all')),
                    ),
                    TextButton(
                      key: const Key('flats-clear'),
                      onPressed: () => setState(() => _unticked.addAll(billable.map((f) => f.flatId))),
                      child: Text(context.tr('Clear')),
                    ),
                  ]),
                if (billable.isEmpty)
                  const Padding(
                    padding: EdgeInsets.only(top: 32),
                    child: AppEmptyState(
                      icon: Icons.calculate_outlined,
                      title: 'Nothing to bill',
                      subtitle: 'Check the warnings above, your charge heads, and flat areas.',
                    ),
                  ),
                for (final f in flats)
                  _FlatPreviewCard(
                    key: ValueKey('flat-card-${f.flatId}'),
                    flat: f,
                    ticked: !_unticked.contains(f.flatId),
                    onTick: (v) => setState(() => v ? _unticked.remove(f.flatId) : _unticked.add(f.flatId)),
                  ),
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
  final bool ticked;
  final ValueChanged<bool> onTick;
  const _FlatPreviewCard({super.key, required this.flat, required this.ticked, required this.onTick});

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
        leading: Checkbox(
          key: Key('flat-tick-${flat.flatId}'),
          value: ticked,
          semanticLabel: flat.flatLabel,
          onChanged: (v) => onTick(v ?? false),
        ),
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
