import 'package:flutter/material.dart';
import 'package:ar_society_app/core/motion/loading.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:intl/intl.dart';
import 'package:ar_society_app/core/api/api_client.dart';
import 'package:ar_society_app/core/l10n/app_locale.dart';
import 'package:ar_society_app/core/router/app_router.dart';
import 'package:ar_society_app/core/theme/app_theme.dart';
import 'package:ar_society_app/features/auth/presentation/providers/auth_provider.dart';
import 'package:ar_society_app/features/maintenance_billing/data/maintenance_billing_api.dart';
import 'package:ar_society_app/features/parking/presentation/providers/parking_providers.dart';
import 'package:ar_society_app/features/maintenance_billing/presentation/widgets/category_field.dart';
import 'package:ar_society_app/features/maintenance_billing/presentation/providers/maintenance_billing_providers.dart';
import 'package:ar_society_app/features/maintenance_billing/presentation/screens/billing_cycle_screen.dart';
import 'package:ar_society_app/features/maintenance_billing/presentation/screens/noc_check_sheet.dart';
import 'package:ar_society_app/features/maintenance_billing/presentation/screens/flat_charges_tab.dart';
import 'package:ar_society_app/features/accounts/data/accounts_api.dart' show apiDate;
import 'package:ar_society_app/features/maintenance_billing/presentation/widgets/billing_sheet_frame.dart';
import 'package:ar_society_app/features/maintenance_billing/presentation/widgets/credit_ledger_field.dart';
import 'package:ar_society_app/features/maintenance_billing/presentation/widgets/bill_actual_expenses_sheet.dart';
import 'package:ar_society_app/features/maintenance_billing/presentation/widgets/parking_billing_sheet.dart';
import 'package:ar_society_app/shared/widgets/app_widgets.dart';
import 'package:ar_society_app/shared/widgets/confirm_remove.dart';
import 'package:ar_society_app/core/layout/app_sheet.dart';
import 'package:ar_society_app/shared/widgets/app_data_table.dart';
import 'package:ar_society_app/core/layout/app_shell.dart' show isDesktopLayout;
import 'package:ar_society_app/shared/widgets/app_form.dart';

/// Society side of maintenance billing: set up charge heads once, then each
/// period create a cycle → generate one bill per flat → issue to residents.
class MaintenanceBillingScreen extends ConsumerStatefulWidget {
  const MaintenanceBillingScreen({super.key});

  @override
  ConsumerState<MaintenanceBillingScreen> createState() => _MaintenanceBillingScreenState();
}

class _MaintenanceBillingScreenState extends ConsumerState<MaintenanceBillingScreen>
    with SingleTickerProviderStateMixin {
  late final TabController _tabs = TabController(length: 4, vsync: this)
    ..addListener(() => setState(() {}));

  @override
  void dispose() {
    _tabs.dispose();
    super.dispose();
  }

  void _openSheet(Widget sheet) => showAppSheet(
        context: context,
        builder: (_) => sheet,
      );

  @override
  Widget build(BuildContext context) {
    final societyId = ref.watch(currentUserProvider)?.societyId;
    if (societyId == null) {
      return const Scaffold(body: Center(child: Text('No society context')));
    }
    final onCycles = _tabs.index == 0;
    final onRules = _tabs.index == 2;
    final onFines = _tabs.index == 3;
    final desktop = isDesktopLayout(context);
    void add() => onFines
        ? showFlatChargeSheet(context, societyId)
        : _openSheet(onCycles ? _NewCycleSheet(societyId: societyId) : _ChargeHeadSheet(societyId: societyId));
    final addLabel = onCycles ? 'New Cycle' : (onFines ? 'Add Fine / Charge' : 'Add Charge Head');

    return AppPage(
      title: 'Maintenance Billing',
      actions: [
          IconButton(
            key: const ValueKey('open-noc-check'),
            tooltip: context.tr('NOC check: why a rented flat has no non-occupancy charge'),
            icon: const Icon(Icons.fact_check_outlined),
            onPressed: () => showNocCheckSheet(context, societyId),
          ),
          IconButton(
            key: const ValueKey('open-bill-estimate'),
            tooltip: 'Bill estimate: what each flat would pay, and a what-if for any element',
            icon: const Icon(Icons.calculate_outlined),
            onPressed: () => context.push(AppRoutes.billEstimate),
          ),
          if (desktop && !onRules)
            HeaderActionButton(
              icon: Icons.add_rounded,
              label: addLabel,
              onPressed: add,
            ),
        ],
      bottom: TabBar(controller: _tabs, isScrollable: !desktop, tabAlignment: desktop ? null : TabAlignment.start, tabs: const [
          Tab(text: 'Cycles'),
          Tab(text: 'Charge Heads'),
          Tab(text: 'Rules'),
          Tab(text: 'Fines & Charges'),
        ]),
      floatingActionButton: onRules || desktop ? null : FloatingActionButton.extended(
        onPressed: add,
        icon: const Icon(Icons.add_rounded),
        label: Text(addLabel),
      ),
      body: TabBarView(controller: _tabs, children: [
        _CyclesTab(societyId: societyId, onAddChargeHeads: () => _tabs.animateTo(1)),
        _ChargeHeadsTab(societyId: societyId, onEdit: (c) => _openSheet(
            _ChargeHeadSheet(societyId: societyId, existing: c))),
        _RulesTab(societyId: societyId),
        FlatChargesTab(societyId: societyId),
      ]),
    );
  }
}

// ── Cycles tab ────────────────────────────────────────────────────────────────

/// Delete a cycle that has not been billed, after asking. True when it was deleted.
Future<bool> deleteBillingCycle(BuildContext context, WidgetRef ref, String societyId, BillingCycle cycle) async {
  final bills = cycle.billsCount > 0 ? ' and its ${cycle.billsCount} unissued bill${cycle.billsCount == 1 ? '' : 's'}' : '';
  final ok = await confirmRemove(
    context,
    title: 'Delete ${cycle.name}?',
    message: 'This cycle$bills will be deleted. Nothing in it has been issued, so no resident is billed and nothing '
        'is posted to the books; the flats\' dues and any fines taken up by those bills go back as they were.',
    action: 'Delete cycle',
  );
  if (!ok || !context.mounted) return false;
  try {
    await ref.read(maintenanceBillingApiProvider).deleteCycle(cycle.id);
    ref.invalidate(billingCyclesProvider(societyId));
    if (context.mounted) AppToast.success(context, '${cycle.name} deleted');
    return true;
  } catch (e) {
    ref.invalidate(billingCyclesProvider(societyId));    // the server may have done it even if the answer was lost
    if (context.mounted) showErrorToast(context, e);
    return false;
  }
}

class _CyclesTab extends ConsumerWidget {
  final String societyId;
  final VoidCallback onAddChargeHeads;
  const _CyclesTab({required this.societyId, required this.onAddChargeHeads});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final cyclesAsync = ref.watch(billingCyclesProvider(societyId));
    final chargesAsync = ref.watch(chargeHeadsProvider(societyId));
    final noCharges = chargesAsync.valueOrNull?.isEmpty ?? false;

    return RefreshIndicator(
      onRefresh: () async {
        ref.invalidate(billingCyclesProvider(societyId));
        ref.invalidate(chargeHeadsProvider(societyId));
      },
      child: cyclesAsync.when(
        loading: () => const AppLoader(),
        error: (e, _) => AppErrorState(
            message: friendlyErrorMessage(e), onRetry: () => ref.invalidate(billingCyclesProvider(societyId))),
        data: (cycles) {
          // Bills already sent to residents; ones made but not yet issued are not owed by anyone (each cycle's row
          // says how many are "to issue").
          final billed = cycles.fold<double>(0, (s, c) => s + amountOf(c.issuedBilled));
          final collected = cycles.fold<double>(0, (s, c) => s + amountOf(c.issuedCollected));
          final outstanding = cycles.fold<double>(0, (s, c) => s + amountOf(c.issuedOutstanding));
          return ListView(
            padding: const EdgeInsets.fromLTRB(16, 16, 16, 96),
            children: [
              if (noCharges) ...[
                _SetupBanner(onTap: onAddChargeHeads),
                const SizedBox(height: 12),
              ],
              KpiGrid(cards: [
                KpiCard(
                  icon: Icons.account_balance_wallet_rounded,
                  label: 'Collected',
                  value: formatRupees('$collected'),
                  color: AppTheme.success,
                  note: billed > 0 ? '${collectedPercent(collected, billed)}% of billed' : null,
                ),
                KpiCard(
                  icon: Icons.pending_actions_rounded,
                  label: 'Outstanding',
                  value: formatRupees('$outstanding'),
                  color: AppTheme.warning,
                ),
              ]),
              const SizedBox(height: 16),
              if (cycles.isEmpty)
                const Padding(
                  padding: EdgeInsets.only(top: 40),
                  child: AppEmptyState(
                    icon: Icons.receipt_long_rounded,
                    title: 'No billing cycles yet',
                    subtitle: 'Create a cycle for the period you want to bill, e.g. "October 2026".',
                  ),
                )
              else if (isDesktopLayout(context))
                AppDataTable<BillingCycle>(
                  rows: cycles,
                  onRowTap: (c) => Navigator.push(context, MaterialPageRoute(
                    builder: (_) => BillingCycleScreen(cycleId: c.id, societyId: societyId),
                  )),
                  columns: [
                    AppDataColumn(
                      label: 'Cycle',
                      flex: 3,
                      sortKey: (c) => c.cycleStart.millisecondsSinceEpoch,
                      cell: (c) => TwoLineCell(
                          c.name, '${formatBillDate(c.cycleStart)} – ${formatBillDate(c.cycleEnd)}'),
                    ),
                    AppDataColumn.text('Due', (c) => formatBillDate(c.dueDate),
                        flex: 2, sortKey: (c) => c.dueDate.millisecondsSinceEpoch),
                    AppDataColumn.text('Flats paid', (c) => c.isFinalized ? '${c.paidCount} / ${c.billsCount}' : '—', width: 110,
                        numeric: true, sortKey: (c) => c.paidCount),
                    AppDataColumn.text('Billed', (c) => formatRupees(c.totalBilled),
                        flex: 2, numeric: true, sortKey: (c) => amountOf(c.totalBilled)),
                    AppDataColumn.text('Collected', (c) => formatRupees(c.totalCollected),
                        flex: 2, numeric: true, sortKey: (c) => amountOf(c.totalCollected)),
                    AppDataColumn.text('Outstanding', (c) => formatRupees(c.totalOutstanding),
                        flex: 2, numeric: true, bold: true, sortKey: (c) => amountOf(c.totalOutstanding)),
                    AppDataColumn(
                      label: 'Stage',
                      flex: 2,
                      sortKey: (c) => _cycleStage(c).$1,
                      cell: (c) => StatusPill(_cycleStage(c).$1, _cycleStage(c).$2),
                    ),
                    AppDataColumn(
                      label: '',
                      width: 100,
                      cell: (c) => Row(mainAxisAlignment: MainAxisAlignment.end, children: [
                        IconButton(
                          key: ValueKey('cycle-edit-${c.id}'),
                          tooltip: 'Rename this cycle or correct its period',
                          icon: const Icon(Icons.edit_calendar_rounded),
                          onPressed: () => editBillingCycle(context, ref, societyId, c),
                        ),
                        if (c.canDelete)
                          IconButton(
                            key: ValueKey('cycle-delete-${c.id}'),
                            tooltip: 'Delete this cycle (not billed)',
                            icon: Icon(Icons.delete_outline_rounded, color: AppTheme.error),
                            onPressed: () => deleteBillingCycle(context, ref, societyId, c),
                          ),
                      ]),
                    ),
                  ],
                )
              else
                for (final c in cycles)
                  _CycleCard(
                    cycle: c,
                    onEdit: () => editBillingCycle(context, ref, societyId, c),
                    onDelete: c.canDelete ? () => deleteBillingCycle(context, ref, societyId, c) : null,
                    onTap: () => Navigator.push(context, MaterialPageRoute(
                      builder: (_) => BillingCycleScreen(cycleId: c.id, societyId: societyId),
                    )),
                  ),
            ],
          );
        },
      ),
    );
  }
}

class _SetupBanner extends StatelessWidget {
  final VoidCallback onTap;
  const _SetupBanner({required this.onTap});

  @override
  Widget build(BuildContext context) => Material(
        color: AppTheme.warningSoft,
        borderRadius: BorderRadius.circular(AppTheme.radiusM),
        child: InkWell(
          borderRadius: BorderRadius.circular(AppTheme.radiusM),
          onTap: onTap,
          child: Padding(
            padding: EdgeInsets.all(14),
            child: Row(children: [
              Icon(Icons.info_outline_rounded, color: AppTheme.warning),
              SizedBox(width: 12),
              Expanded(
                child: Text(
                  'Add at least one charge head (e.g. Maintenance ₹2,500) before generating bills.',
                  style: TextStyle(fontSize: 13, color: AppTheme.textPrimary),
                ),
              ),
              Icon(Icons.chevron_right_rounded, color: AppTheme.textSecondary),
            ]),
          ),
        ),
      );
}

(String, Color) _cycleStage(BillingCycle cycle) {
  if (!cycle.isFinalized) return ('Bills not generated', AppTheme.textSecondary);
  if (cycle.awaitingIssue) return ('${cycle.generatedCount} to issue', AppTheme.warning);
  if (cycle.overdueCount > 0) return ('${cycle.overdueCount} overdue', AppTheme.error);
  return ('Issued', AppTheme.success);
}

class _CycleCard extends StatelessWidget {
  final BillingCycle cycle;
  final VoidCallback onTap;
  final VoidCallback? onDelete; // set for a cycle that has not been billed
  final VoidCallback? onEdit;
  const _CycleCard({required this.cycle, required this.onTap, this.onDelete, this.onEdit});

  (String, Color) get _stage => _cycleStage(cycle);

  @override
  Widget build(BuildContext context) {
    final billed = amountOf(cycle.totalBilled);
    final collected = amountOf(cycle.totalCollected);
    final progress = billed > 0 ? (collected / billed).clamp(0.0, 1.0) : 0.0;
    final (stageLabel, stageColor) = _stage;

    return Card(
      margin: const EdgeInsets.only(bottom: 12),
      child: InkWell(
        borderRadius: BorderRadius.circular(AppTheme.radiusM),
        onTap: onTap,
        child: Padding(
          padding: const EdgeInsets.all(16),
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Row(children: [
              Expanded(
                child: Text(cycle.name,
                    style: const TextStyle(fontSize: 16, fontWeight: FontWeight.w600)),
              ),
              _Pill(label: stageLabel, color: stageColor),
              if (onEdit != null)
                IconButton(
                  key: ValueKey('cycle-edit-${cycle.id}'),
                  tooltip: 'Rename this cycle or correct its period',
                  visualDensity: VisualDensity.compact,
                  icon: const Icon(Icons.edit_calendar_rounded),
                  onPressed: onEdit,
                ),
              if (onDelete != null)
                IconButton(
                  key: ValueKey('cycle-delete-${cycle.id}'),
                  tooltip: 'Delete this cycle (not billed)',
                  visualDensity: VisualDensity.compact,
                  icon: Icon(Icons.delete_outline_rounded, color: AppTheme.error),
                  onPressed: onDelete,
                ),
            ]),
            const SizedBox(height: 4),
            Text(
              '${formatBillDate(cycle.cycleStart)} – ${formatBillDate(cycle.cycleEnd)} · Due ${formatBillDate(cycle.dueDate)}',
              style: TextStyle(fontSize: 12, color: AppTheme.textSecondary),
            ),
            if (cycle.isFinalized) ...[
              const SizedBox(height: 12),
              ClipRRect(
                borderRadius: BorderRadius.circular(4),
                child: LinearProgressIndicator(
                  value: progress, minHeight: 6,
                  backgroundColor: AppTheme.border,
                  color: AppTheme.success,
                ),
              ),
              const SizedBox(height: 8),
              Row(children: [
                Expanded(
                  child: Text('${formatRupees(cycle.totalCollected)} of ${formatRupees(cycle.totalBilled)}',
                      style: const TextStyle(fontSize: 12, fontWeight: FontWeight.w500)),
                ),
                Text('${cycle.paidCount}/${cycle.billsCount} flats paid',
                    style: TextStyle(fontSize: 12, color: AppTheme.textSecondary)),
              ]),
            ],
          ]),
        ),
      ),
    );
  }
}

class _Pill extends StatelessWidget {
  final String label;
  final Color color;
  const _Pill({required this.label, required this.color});

  @override
  Widget build(BuildContext context) => Container(
        padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 4),
        decoration: BoxDecoration(
          color: color.withOpacity(0.12),
          borderRadius: BorderRadius.circular(AppTheme.radiusXl),
        ),
        child: Text(label, style: TextStyle(fontSize: 11, fontWeight: FontWeight.w600, color: color)),
      );
}

// ── New cycle sheet ───────────────────────────────────────────────────────────

class _NewCycleSheet extends ConsumerStatefulWidget {
  final String societyId;
  const _NewCycleSheet({required this.societyId});

  @override
  ConsumerState<_NewCycleSheet> createState() => _NewCycleSheetState();
}

class _NewCycleSheetState extends ConsumerState<_NewCycleSheet> {
  final _formKey = GlobalKey<FormState>();
  late DateTime _start;
  late DateTime _end;
  late DateTime _due;
  late final TextEditingController _nameCtrl;
  bool _nameEdited = false;
  bool _saving = false;

  @override
  void initState() {
    super.initState();
    final now = DateTime.now();
    _setPeriod(DateTime(now.year, now.month, 1));
    _nameCtrl = TextEditingController(text: _defaultName);
  }

  @override
  void dispose() {
    _nameCtrl.dispose();
    super.dispose();
  }

  String get _defaultName => '${DateFormat('MMMM yyyy').format(_start)} Maintenance';

  void _setPeriod(DateTime monthStart) {
    _start = monthStart;
    _end = DateTime(monthStart.year, monthStart.month + 1, 0);
    // Due on the 10th of the month after the billing month (Oct 2026 bill → 10 Nov 2026).
    _due = DateTime(monthStart.year, monthStart.month + 1, 10);
  }

  Future<void> _pick(DateTime current, void Function(DateTime) apply) async {
    final picked = await showDatePicker(
      context: context,
      initialDate: current,
      firstDate: DateTime(2020),
      lastDate: DateTime(DateTime.now().year + 2, 12, 31),
    );
    if (picked != null) setState(() => apply(picked));
  }

  Future<void> _save() async {
    if (!_formKey.currentState!.validate()) return;
    if (_end.isBefore(_start)) {
      AppToast.error(context, 'End date must be on or after the start date');
      return;
    }
    setState(() => _saving = true);
    try {
      await ref.read(maintenanceBillingApiProvider).createCycle(
            societyId: widget.societyId, name: _nameCtrl.text.trim(),
            start: _start, end: _end, dueDate: _due,
          );
      ref.invalidate(billingCyclesProvider(widget.societyId));
      if (mounted) {
        AppToast.success(context, 'Cycle created — open it to generate bills');
        Navigator.pop(context);
      }
    } catch (e) {
      if (mounted) showErrorToast(context, e);
    } finally {
      if (mounted) setState(() => _saving = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    return BillingSheetFrame(
      title: 'New Billing Cycle',
      child: Form(
        key: _formKey,
        child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          _DateField(
            label: 'Billing month',
            value: DateFormat('MMMM yyyy').format(_start),
            onTap: () => _pick(_start, (d) {
              _setPeriod(DateTime(d.year, d.month, 1));
              if (!_nameEdited) _nameCtrl.text = _defaultName;
            }),
          ),
          const SizedBox(height: 14),
          FormFieldBox(label: 'Cycle name', required: true, child: TextFormField(
            controller: _nameCtrl,
            decoration: const InputDecoration(),
            onChanged: (_) => _nameEdited = true,
            validator: (v) => (v == null || v.trim().isEmpty) ? 'Required' : null,
          )),
          const SizedBox(height: 14),
          Row(children: [
            Expanded(child: _DateField(label: 'From', value: formatBillDate(_start),
                onTap: () => _pick(_start, (d) => _start = d))),
            const SizedBox(width: 12),
            Expanded(child: _DateField(label: 'To', value: formatBillDate(_end),
                onTap: () => _pick(_end, (d) => _end = d))),
          ]),
          const SizedBox(height: 14),
          _DateField(label: 'Payment due by *', value: formatBillDate(_due),
              onTap: () => _pick(_due, (d) => _due = d)),
          const SizedBox(height: 24),
          ElevatedButton(
            onPressed: _saving ? null : _save,
            child: _saving
                ? const SizedBox(width: 20, height: 20, child: CircularProgressIndicator(strokeWidth: 2))
                : const Text('Create Cycle'),
          ),
        ]),
      ),
    );
  }
}

// ── Charge heads tab ──────────────────────────────────────────────────────────

class _ChargeHeadsTab extends ConsumerWidget {
  final String societyId;
  final void Function(ChargeHead) onEdit;
  const _ChargeHeadsTab({required this.societyId, required this.onEdit});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final chargesAsync = ref.watch(chargeHeadsProvider(societyId));
    return RefreshIndicator(
      onRefresh: () async => ref.invalidate(chargeHeadsProvider(societyId)),
      child: chargesAsync.when(
        loading: () => const AppLoader(),
        error: (e, _) => ListView(children: [
          Padding(
            padding: const EdgeInsets.all(24),
            child: Text(friendlyErrorMessage(e), style: TextStyle(color: AppTheme.error)),
          ),
        ]),
        data: (charges) {
          void loadStandard() => showAppSheet(
                context: context,
                builder: (_) => _LoadFromElementsSheet(societyId: societyId, existing: charges),
              );
          final me = ref.watch(currentUserProvider);
          final canManageElements = (me?.isAdminOrCommittee ?? false) || (me?.isManager ?? false);
          void suggestBudget() => showAppSheet(
                context: context,
                builder: (_) => _BudgetSuggestionSheet(societyId: societyId),
              );
          final actions = Wrap(spacing: 8, runSpacing: 8, children: [
            OutlinedButton.icon(
              onPressed: loadStandard,
              icon: const Icon(Icons.playlist_add_rounded, size: 18),
              label: const Text('Add from elements'),
            ),
            OutlinedButton.icon(
              onPressed: suggestBudget,
              icon: const Icon(Icons.auto_graph_rounded, size: 18),
              label: const Text('Suggest from expenses'),
            ),
            OutlinedButton.icon(
              key: const ValueKey('bill-actual-expenses'),
              onPressed: () => showBillActualExpensesSheet(context, societyId),
              icon: const Icon(Icons.fact_check_rounded, size: 18),
              label: const Text('Bill actual expenses'),
            ),
            OutlinedButton.icon(
              key: const ValueKey('parking-billing-setup'),
              onPressed: () => showParkingBillingSheet(context, societyId),
              icon: const Icon(Icons.local_parking_rounded, size: 18),
              label: const Text('Parking billing'),
            ),
            if (canManageElements)
              TextButton.icon(
                onPressed: () => context.push(AppRoutes.maintenanceElements),
                icon: const Icon(Icons.tune_rounded, size: 18),
                label: const Text('Manage elements'),
              ),
          ]);
          if (charges.isEmpty) {
            return ListView(children: [
              const SizedBox(height: 60),
              AppEmptyState(
                icon: Icons.list_alt_rounded,
                title: 'No charge heads yet',
                subtitle: 'Start from the standard bye-law elements — service charges, sinking fund, '
                    'repair fund, property tax… — and just fill in your amounts.',
                actionLabel: 'Load standard charge heads',
                onAction: loadStandard,
              ),
              if (canManageElements)
                Center(
                  child: TextButton(
                    onPressed: () => context.push(AppRoutes.maintenanceElements),
                    child: const Text('Manage maintenance elements'),
                  ),
                ),
            ]);
          }
          return ListView(
            padding: const EdgeInsets.fromLTRB(16, 16, 16, 96),
            children: [
              actions,
              const SizedBox(height: 8),
              Text(
                'Each flat\'s bill is worked out from these every cycle. Changes apply to '
                'bills generated from now on — preview a cycle to see exact amounts.',
                style: TextStyle(fontSize: 12, color: AppTheme.textSecondary),
              ),
              const SizedBox(height: 12),
              if (isDesktopLayout(context))
                AppDataTable<ChargeHead>(
                  rows: charges,
                  onRowTap: onEdit,
                  columns: [
                    AppDataColumn.text('Charge head', (c) => c.name, flex: 3, bold: true),
                    AppDataColumn.text('Calculation', (c) => c.rateLabel, flex: 4),
                    AppDataColumn.text('Element', (c) => c.elementName ?? 'Custom', flex: 2),
                    AppDataColumn(
                      label: 'Type',
                      flex: 2,
                      sortKey: (c) => c.isServiceCharge ? 0 : 1,
                      cell: (c) => c.isServiceCharge
                          ? StatusPill('Service charge', AppTheme.success)
                          : Text('—', style: TextStyle(color: AppTheme.textSecondary)),
                    ),
                    AppDataColumn.text('GST', (c) => c.gstApplicable ? '${c.taxPercent}%' : 'No GST'),
                  ],
                )
              else ...[
                for (final c in charges)
                  Card(
                    margin: const EdgeInsets.only(bottom: 10),
                    child: ListTile(
                      onTap: () => onEdit(c),
                      title: Text(c.name, style: const TextStyle(fontWeight: FontWeight.w600)),
                      subtitle: Text([
                        c.rateLabel,
                        if (c.isServiceCharge) 'Service charge',
                        if (c.isPeriodExpense) 'Actual expenses of each cycle' else if (c.autoFromExpenses) 'Budget from expenses',
                        if (!c.gstApplicable) 'No GST',
                      ].join(' · ')),
                      trailing: const Icon(Icons.chevron_right_rounded),
                    ),
                  ),
              ],
            ],
          );
        },
      ),
    );
  }
}

class _ChargeHeadSheet extends ConsumerStatefulWidget {
  final String societyId;
  final ChargeHead? existing;
  const _ChargeHeadSheet({required this.societyId, this.existing});

  @override
  ConsumerState<_ChargeHeadSheet> createState() => _ChargeHeadSheetState();
}

class _ChargeHeadSheetState extends ConsumerState<_ChargeHeadSheet> {
  final _formKey = GlobalKey<FormState>();
  late final _nameCtrl = TextEditingController(text: widget.existing?.name ?? '');
  late final _amountCtrl = TextEditingController(text: widget.existing?.defaultAmount ?? '');
  late final _taxCtrl = TextEditingController(text: widget.existing?.taxPercent ?? '0');
  late String _type = widget.existing?.chargeType ?? 'maintenance';
  late String? _categoryId = widget.existing?.categoryId;
  late String _basis = widget.existing?.basis ?? 'fixed';
  late bool _service = widget.existing?.isServiceCharge ?? true;
  late bool _gst = widget.existing?.gstApplicable ?? true;
  late String? _elementId = widget.existing?.elementId;
  late bool _auto = widget.existing?.autoFromExpenses ?? false;
  late String _expenseMode = widget.existing?.expenseMode ?? 'trailing';
  late final _monthsCtrl = TextEditingController(text: '${widget.existing?.expenseMonths ?? 12}');
  late final _twoWheelerCtrl = TextEditingController(text: widget.existing?.twoWheelerRate ?? '');
  late String? _zoneId = widget.existing?.parkingZoneId;
  late DateTime? _starts = widget.existing?.effectiveFrom;
  late DateTime? _ends = widget.existing?.effectiveTo;
  late String? _ledger = widget.existing?.creditLedgerId;
  bool _saving = false;

  bool get _editing => widget.existing != null;

  /// A sinking or repair fund head can only be credited to a fund.
  bool get _fundType => _type == 'sinking_fund' || _type == 'repair_fund';

  Future<void> _pickDate(DateTime? current, ValueChanged<DateTime> done) async {
    final d = await showDatePicker(
        context: context,
        initialDate: current ?? _starts ?? DateTime.now(),
        firstDate: DateTime(2000),
        lastDate: DateTime(2100));
    if (d != null) setState(() => done(d));
  }

  /// "Budget from expenses" works for a head made from an element whose
  /// amount follows from spend (not a % of construction cost or parking).
  bool get _canAuto => _elementId != null && const {'fixed', 'per_sqft', 'budget_equal', 'budget_area'}.contains(_basis);

  void _applyElement(MaintenanceElement el) {
    _elementId = el.id;
    _ledger = null; // the element decides
    _type = el.category;
    _categoryId = el.categoryId;
    _nameCtrl.text = el.name;
    _basis = el.defaultBasis;
    _amountCtrl.text = el.defaultAmount ?? '';
    _service = el.isServiceCharge;
    _gst = el.gstApplicable;
    // A new head for an element whose amount is a yearly budget starts on "actual expenses of each billing cycle",
    // unless another head already bills that element's expenses (only one may).
    if (!_editing && (_basis == 'budget_equal' || _basis == 'budget_area')) {
      final heads = ref.read(chargeHeadsProvider(widget.societyId)).valueOrNull ?? const <ChargeHead>[];
      final taken = heads.any((c) => c.isActive && c.elementId == el.id && c.autoFromExpenses);
      _auto = !taken;
      _expenseMode = 'period';
    }
  }

  @override
  void dispose() {
    _nameCtrl.dispose();
    _amountCtrl.dispose();
    _taxCtrl.dispose();
    _monthsCtrl.dispose();
    _twoWheelerCtrl.dispose();
    super.dispose();
  }

  /// Picking a type pre-fills the usual bye-law basis/rate for it.
  void _onTypeChanged(String type) {
    if (type != _type) _ledger = null;
    _type = type;
    if (_nameCtrl.text.trim().isEmpty || !_editing) _nameCtrl.text = chargeTypeLabel(type);
    if (_editing) return;
    _service = type == 'maintenance';
    switch (type) {
      case 'sinking_fund':
        _basis = 'construction_cost_pct';
        _amountCtrl.text = '0.25';
      case 'repair_fund':
        _basis = 'construction_cost_pct';
        _amountCtrl.text = '0.75';
      case 'parking':
        _basis = 'parking';
      default:
        break;
    }
  }

  String? _number(String? v, {bool required = true}) {
    if (v == null || v.trim().isEmpty) return required ? 'Required' : null;
    final n = double.tryParse(v.trim());
    if (n == null || n < 0) return 'Enter a valid amount';
    if ((_basis == 'construction_cost_pct' || _basis == 'service_charge_pct') && required && n > 100) {
      return 'Enter a percentage';
    }
    return null;
  }

  Future<void> _run(Future<void> Function() action, String message) async {
    setState(() => _saving = true);
    try {
      await action();
      ref.invalidate(chargeHeadsProvider(widget.societyId));
      if (mounted) {
        AppToast.success(context, message);
        Navigator.pop(context);
      }
    } catch (e) {
      if (mounted) showErrorToast(context, e);
    } finally {
      if (mounted) setState(() => _saving = false);
    }
  }

  Future<void> _save() async {
    if (!_formKey.currentState!.validate()) return;
    final api = ref.read(maintenanceBillingApiProvider);
    final name = _nameCtrl.text.trim();
    final amount = _amountCtrl.text.trim();
    final tax = _taxCtrl.text.trim().isEmpty ? '0' : _taxCtrl.text.trim();
    final auto = _auto && _canAuto;
    final months = int.tryParse(_monthsCtrl.text.trim()) ?? 12;
    final mode = auto ? _expenseMode : 'trailing';
    // Only a parking head has a two-wheeler rate; empty clears it.
    final twoWheeler = _basis == 'parking' && _twoWheelerCtrl.text.trim().isNotEmpty
        ? _twoWheelerCtrl.text.trim()
        : null;
    // A parking-zone head (Tower Parking AMC...) is per slot, so it is fixed or an equal budget share only.
    final zoneId = const {'fixed', 'budget_equal'}.contains(_basis) ? _zoneId : null;
    await _run(
      () => _editing
          ? api.updateChargeHead(widget.existing!.id, {
              'name': name, 'charge_type': _type, 'category_id': _categoryId, 'default_amount': amount, 'basis': _basis,
              'is_service_charge': _service, 'gst_applicable': _gst, 'tax_percent': tax,
              'auto_from_expenses': auto, 'expense_months': months, 'expense_mode': mode,
              'two_wheeler_rate': twoWheeler,
              'parking_zone_id': zoneId,
              // only what changed; a null date clears it. The ledger is for an admin or committee member to set.
              if (_starts != widget.existing!.effectiveFrom)
                'effective_from': _starts == null ? null : apiDate(_starts!),
              if (_ends != widget.existing!.effectiveTo) 'effective_to': _ends == null ? null : apiDate(_ends!),
              if (_elementId == null && _ledger != widget.existing!.creditLedgerId) 'credit_ledger_id': _ledger,
            })
          : api.createChargeHead(
              societyId: widget.societyId, elementId: _elementId,
              chargeType: _type, categoryId: _categoryId, name: name, amount: amount,
              basis: _basis, isServiceCharge: _service, gstApplicable: _gst, taxPercent: tax,
              autoFromExpenses: auto, expenseMonths: months, expenseMode: mode,
              twoWheelerRate: twoWheeler,
              parkingZoneId: zoneId,
              effectiveFrom: _starts,
              effectiveTo: _ends,
              creditLedgerId: _elementId == null ? _ledger : null,
            ),
      _editing ? 'Charge head updated' : 'Charge head added',
    );
  }

  Future<void> _remove() async {
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('Remove charge head?'),
        content: Text('"${widget.existing!.name}" won\'t be added to future bills. '
            'Bills already generated keep it.'),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancel')),
          TextButton(
            onPressed: () => Navigator.pop(ctx, true),
            style: TextButton.styleFrom(foregroundColor: AppTheme.error),
            child: const Text('Remove'),
          ),
        ],
      ),
    );
    if (ok != true) return;
    await _run(
      () => ref.read(maintenanceBillingApiProvider)
          .updateChargeHead(widget.existing!.id, {'is_active': false}),
      'Charge head removed',
    );
  }

  @override
  Widget build(BuildContext context) {
    final gstFromRules =
        ref.watch(maintenanceRulesProvider(widget.societyId)).valueOrNull?.gstEnabled ?? false;
    return BillingSheetFrame(
      title: _editing ? 'Edit Charge Head' : 'Add Charge Head',
      child: Form(
        key: _formKey,
        child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          if (!_editing) ...[
            ref.watch(maintenanceElementsProvider((societyId: widget.societyId, includeInactive: false))).when(
                  loading: () => const LinearProgressIndicator(),
                  error: (e, _) => Text(friendlyErrorMessage(e), style: TextStyle(color: AppTheme.error)),
                  data: (elements) => FormFieldBox(label: 'Start from element', child: DropdownButtonFormField<String>(
                    initialValue: _elementId,
                    isExpanded: true,
                    decoration: const InputDecoration(
                      helperText: 'Fills in the defaults below — you can still change them',
                    ),
                    items: [
                      for (final el in elements) DropdownMenuItem(value: el.id, child: Text(el.name)),
                    ],
                    onChanged: (id) => setState(() {
                      final el = elements.where((e) => e.id == id).firstOrNull;
                      if (el != null) _applyElement(el);
                    }),
                  )),
                ),
            const SizedBox(height: 14),
          ] else if (widget.existing!.elementName != null) ...[
            Text('Element: ${widget.existing!.elementName}',
                style: TextStyle(fontSize: 12, color: AppTheme.textSecondary)),
            const SizedBox(height: 14),
          ],
          CategoryField(
            label: 'Type',
            societyId: widget.societyId,
            category: _type,
            categoryId: _categoryId,
            onChanged: (type, id) => setState(() {
              _onTypeChanged(type);
              _categoryId = id;
            }),
          ),
          const SizedBox(height: 14),
          FormFieldBox(label: 'Name on bill', required: true, child: TextFormField(
            controller: _nameCtrl,
            decoration: const InputDecoration(hintText: 'e.g. Service Charges'),
            validator: (v) => (v == null || v.trim().isEmpty) ? 'Required' : null,
          )),
          const SizedBox(height: 14),
          FormFieldBox(label: 'How is it calculated?', required: true, child: DropdownButtonFormField<String>(
            key: ValueKey('basis-$_basis'),
            initialValue: _basis,
            isExpanded: true,
            decoration: const InputDecoration(),
            items: [for (final b in kChargeBases) DropdownMenuItem(value: b.$1, child: Text(b.$2))],
            onChanged: (v) => setState(() => _basis = v ?? _basis),
          )),
          const SizedBox(height: 6),
          Text(chargeBasisHint(_basis),
              style: TextStyle(fontSize: 12, color: AppTheme.textSecondary)),
          const SizedBox(height: 14),
          FormFieldBox(label: '${chargeAmountFieldLabel(_basis)} *', child: TextFormField(
            controller: _amountCtrl,
            keyboardType: const TextInputType.numberWithOptions(decimal: true),
            decoration: InputDecoration(),
            validator: _number,
          )),
          if (_basis == 'fixed' || _basis == 'budget_equal') ...[
            const SizedBox(height: 14),
            Consumer(builder: (context, ref, _) {
              final zones = ref.watch(parkingZonesProvider(widget.societyId)).valueOrNull ?? const [];
              if (zones.isEmpty) return const SizedBox.shrink();
              return FormFieldBox(label: 'Only for parking zone', child: DropdownButtonFormField<String?>(
                key: ValueKey('zone-$_zoneId'),
                initialValue: zones.any((z) => z.id == _zoneId) ? _zoneId : null,
                isExpanded: true,
                items: [
                  const DropdownMenuItem<String?>(value: null, child: Text('All flats')),
                  for (final z in zones) DropdownMenuItem<String?>(value: z.id, child: Text('${z.name} slot holders')),
                ],
                onChanged: (v) => setState(() => _zoneId = v),
                decoration: const InputDecoration(
                  helperText: 'Pick the Tower zone for tower parking AMC, meter electricity, wallet or fire AMC: '
                      'only flats holding a slot there pay, per slot held',
                ),
              ));
            }),
          ],
          if (_basis == 'parking') ...[
            const SizedBox(height: 14),
            FormFieldBox(label: 'Two-wheeler rate per slot per month (₹)', child: TextFormField(
              controller: _twoWheelerCtrl,
              keyboardType: const TextInputType.numberWithOptions(decimal: true),
              decoration: const InputDecoration(
                helperText: 'Empty: two-wheelers pay the car rate',
              ),
              validator: (v) => _number(v, required: false),
            )),
          ],
          if (_canAuto) ...[
            const SizedBox(height: 4),
            SwitchListTile(
              contentPadding: EdgeInsets.zero,
              title: const Text('Budget from expenses'),
              subtitle: const Text('Bill what this element cost recently on its linked expense ledgers. '
                  'The amount above is used when nothing has been spent.'),
              value: _auto,
              onChanged: (v) => setState(() => _auto = v),
            ),
            if (_auto) ...[
              FormFieldBox(label: 'Which expenses', child: DropdownButtonFormField<String>(
                key: const ValueKey('expense-mode'),
                initialValue: _expenseMode,
                isExpanded: true,
                items: const [
                  DropdownMenuItem(value: 'trailing', child: Text('Recent average (last few months, scaled to a year)')),
                  DropdownMenuItem(value: 'period', child: Text('Actual expenses of each billing cycle')),
                ],
                onChanged: (v) => setState(() => _expenseMode = v ?? 'trailing'),
                decoration: InputDecoration(
                  helperText: _expenseMode == 'period'
                      ? 'Bills exactly the approved expenses dated inside the cycle, shared '
                          '${_basis == 'per_sqft' || _basis == 'budget_area' ? 'by flat area' : 'equally'}. '
                          'Nothing is billed when nothing was spent; the typed amount is not used.'
                      : 'Bills an estimate from recent spend; the amount above is used when nothing has been spent.',
                  helperMaxLines: 4,
                ),
              )),
              const SizedBox(height: 10),
            ],
            if (_auto && _expenseMode == 'trailing')
              FormFieldBox(label: 'Months of expenses to look back', required: true, child: TextFormField(
                controller: _monthsCtrl,
                keyboardType: TextInputType.number,
                inputFormatters: [FilteringTextInputFormatter.digitsOnly, LengthLimitingTextInputFormatter(2)],
                decoration: const InputDecoration(
                  helperText: '1 to 36 — spend is scaled up to a year',
                ),
                validator: (v) {
                  final n = int.tryParse((v ?? '').trim());
                  return n == null || n < 1 || n > 36 ? 'Enter 1 to 36' : null;
                },
              )),
          ],
          const SizedBox(height: 4),
          SwitchListTile(
            contentPadding: EdgeInsets.zero,
            title: const Text('Service charge'),
            subtitle: const Text('Non-occupancy charges for let-out flats are a % of these'),
            value: _service,
            onChanged: (v) => setState(() => _service = v),
          ),
          if (gstFromRules)
            SwitchListTile(
              contentPadding: EdgeInsets.zero,
              title: const Text('GST applicable'),
              subtitle: const Text('Included when checking the monthly GST threshold'),
              value: _gst,
              onChanged: (v) => setState(() => _gst = v),
            )
          else
            FormFieldBox(label: 'Tax %', child: TextFormField(
              controller: _taxCtrl,
              keyboardType: const TextInputType.numberWithOptions(decimal: true),
              decoration: const InputDecoration(
                hintText: '0',
                helperText: 'Or turn on GST in Rules to apply the ₹7,500 threshold automatically',
              ),
              validator: (v) => _number(v),
            )),
          if (_elementId == null) ...[
            const SizedBox(height: 14),
            CreditLedgerField(
              societyId: widget.societyId,
              value: _ledger,
              kind: _fundType ? 'fund' : null,
              helper: 'Needed for an "Other" or fund charge; set by an admin or committee member',
              onChanged: (v) => setState(() => _ledger = v),
            ),
          ],
          const SizedBox(height: 14),
          FormFieldBox(
            label: 'Starts on',
            helper: 'Optional. Billed for cycles that reach this date',
            child: FormDateField(
              key: const ValueKey('head-starts'),
              value: _starts,
              hint: context.tr('No start date'),
              format: formatBillDate,
              onTap: () => _pickDate(_starts, (d) => _starts = d),
              onClear: () => setState(() => _starts = null),
            ),
          ),
          const SizedBox(height: 14),
          FormFieldBox(
            label: 'Ends on',
            helper: 'Optional. The end date is included',
            child: FormField<void>(
              validator: (_) => _starts != null && _ends != null && _ends!.isBefore(_starts!)
                  ? context.tr('The end date is before the start date')
                  : null,
              builder: (field) => Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                FormDateField(
                  key: const ValueKey('head-ends'),
                  value: _ends,
                  hint: context.tr('No end date'),
                  format: formatBillDate,
                  onTap: () => _pickDate(_ends, (d) => _ends = d),
                  onClear: () => setState(() => _ends = null),
                ),
                if (field.errorText != null)
                  Padding(
                    padding: const EdgeInsets.only(top: 5),
                    child: Text(field.errorText!, style: TextStyle(fontSize: 12, color: AppTheme.error)),
                  ),
              ]),
            ),
          ),
          const SizedBox(height: 24),
          ElevatedButton(
            onPressed: _saving ? null : _save,
            child: _saving
                ? const SizedBox(width: 20, height: 20, child: CircularProgressIndicator(strokeWidth: 2))
                : Text(_editing ? 'Save Changes' : 'Add Charge Head'),
          ),
          if (_editing) ...[
            const SizedBox(height: 8),
            TextButton.icon(
              onPressed: _saving ? null : _remove,
              style: TextButton.styleFrom(foregroundColor: AppTheme.error),
              icon: const Icon(Icons.delete_outline_rounded),
              label: const Text('Remove Charge Head'),
            ),
          ],
        ]),
      ),
    );
  }
}

// ── Load charge heads from elements ───────────────────────────────────────────

class _LoadFromElementsSheet extends ConsumerStatefulWidget {
  final String societyId;
  final List<ChargeHead> existing;
  const _LoadFromElementsSheet({required this.societyId, required this.existing});

  @override
  ConsumerState<_LoadFromElementsSheet> createState() => _LoadFromElementsSheetState();
}

class _LoadFromElementsSheetState extends ConsumerState<_LoadFromElementsSheet> {
  // The bye-law minimum set is pre-ticked.
  static const _preselected = {'service_charges', 'repair_fund', 'sinking_fund'};
  final Set<String> _selected = {};
  final Map<String, TextEditingController> _amounts = {};
  bool _initialised = false;
  bool _saving = false;

  @override
  void dispose() {
    for (final c in _amounts.values) {
      c.dispose();
    }
    super.dispose();
  }

  TextEditingController _ctrl(MaintenanceElement el) =>
      _amounts.putIfAbsent(el.id, () => TextEditingController(text: el.defaultAmount ?? ''));

  Future<void> _save(List<MaintenanceElement> elements) async {
    final chosen = elements.where((e) => _selected.contains(e.id)).toList();
    final missing = chosen.where((e) => _ctrl(e).text.trim().isEmpty).map((e) => e.name).toList();
    if (chosen.isEmpty) {
      AppToast.warning(context, 'Tick at least one element');
      return;
    }
    if (missing.isNotEmpty) {
      AppToast.error(context, 'Enter an amount for: ${missing.join(', ')}');
      return;
    }
    if (chosen.any((e) => double.tryParse(_ctrl(e).text.trim()) == null)) {
      AppToast.error(context, 'Amounts must be numbers');
      return;
    }
    setState(() => _saving = true);
    try {
      final created = await ref.read(maintenanceBillingApiProvider).createChargesFromElements(
            widget.societyId, [for (final e in chosen) (e.id, _ctrl(e).text.trim())]);
      ref.invalidate(chargeHeadsProvider(widget.societyId));
      if (mounted) {
        AppToast.success(context, '${created.length} charge head${created.length == 1 ? '' : 's'} added');
        Navigator.pop(context);
      }
    } catch (e) {
      if (mounted) showErrorToast(context, e);
    } finally {
      if (mounted) setState(() => _saving = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final inUse = {for (final c in widget.existing) if (c.elementId != null) c.elementId!};
    final elementsAsync =
        ref.watch(maintenanceElementsProvider((societyId: widget.societyId, includeInactive: false)));
    return BillingSheetFrame(
      title: 'Add Charge Heads from Elements',
      child: elementsAsync.when(
        loading: () => const Padding(
          padding: EdgeInsets.all(24),
          child: const AppLoader(),
        ),
        error: (e, _) => Text(friendlyErrorMessage(e), style: TextStyle(color: AppTheme.error)),
        data: (elements) {
          if (!_initialised) {
            _initialised = true;
            _selected.addAll(elements
                .where((e) => _preselected.contains(e.code) && !inUse.contains(e.id))
                .map((e) => e.id));
          }
          return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
            Text(
              'Tick the elements your society charges and enter each amount. '
              'Sinking and repair fund rates follow the bye-laws — set the construction cost in Rules.',
              style: TextStyle(fontSize: 12, color: AppTheme.textSecondary),
            ),
            const SizedBox(height: 8),
            for (final el in elements)
              _ElementPickRow(
                element: el,
                added: inUse.contains(el.id),
                selected: _selected.contains(el.id),
                amountCtrl: _ctrl(el),
                onChanged: (v) => setState(() => v ? _selected.add(el.id) : _selected.remove(el.id)),
              ),
            const SizedBox(height: 16),
            ElevatedButton(
              onPressed: _saving ? null : () => _save(elements),
              child: _saving
                  ? const SizedBox(width: 20, height: 20, child: CircularProgressIndicator(strokeWidth: 2))
                  : Text('Add ${_selected.length} Charge Head${_selected.length == 1 ? '' : 's'}'),
            ),
          ]);
        },
      ),
    );
  }
}

class _ElementPickRow extends StatelessWidget {
  final MaintenanceElement element;
  final bool added;
  final bool selected;
  final TextEditingController amountCtrl;
  final ValueChanged<bool> onChanged;
  const _ElementPickRow({
    required this.element,
    required this.added,
    required this.selected,
    required this.amountCtrl,
    required this.onChanged,
  });

  @override
  Widget build(BuildContext context) {
    return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
      CheckboxListTile(
        contentPadding: EdgeInsets.zero,
        controlAffinity: ListTileControlAffinity.leading,
        value: added || selected,
        onChanged: added ? null : (v) => onChanged(v ?? false),
        title: Text(element.name, style: const TextStyle(fontWeight: FontWeight.w600)),
        subtitle: Text(added ? 'Already added' : chargeBasisLabel(element.defaultBasis),
            style: const TextStyle(fontSize: 12)),
      ),
      if (selected && !added)
        Padding(
          padding: const EdgeInsets.only(left: 48, bottom: 8),
          child: FormFieldBox(label: chargeAmountFieldLabel(element.defaultBasis), child: TextField(
            controller: amountCtrl,
            keyboardType: const TextInputType.numberWithOptions(decimal: true),
            decoration: InputDecoration(isDense: true),
          )),
        ),
    ]);
  }
}

// ── Suggest budget from expenses ──────────────────────────────────────────────

/// Pre-fills charge-head amounts from what the society spent: recent Vendor
/// Bills per category, scaled to a year, plus an optional increase for the
/// coming year. The committee ticks the heads to update and applies them.
class _BudgetSuggestionSheet extends ConsumerStatefulWidget {
  final String societyId;
  const _BudgetSuggestionSheet({required this.societyId});

  @override
  ConsumerState<_BudgetSuggestionSheet> createState() => _BudgetSuggestionSheetState();
}

class _BudgetSuggestionSheetState extends ConsumerState<_BudgetSuggestionSheet> {
  static const _periods = [(6, 'Last 6 months'), (12, 'Last 12 months'), (24, 'Last 24 months')];

  int _months = 12;
  final _increaseCtrl = TextEditingController(text: '0');
  final Set<String> _selected = {};
  int? _initialisedFor;
  bool _saving = false;

  @override
  void dispose() {
    _increaseCtrl.dispose();
    super.dispose();
  }

  double get _increasePct => double.tryParse(_increaseCtrl.text.trim()) ?? 0;

  /// The suggested amount with the expected increase applied, 2 decimals.
  String? _proposed(BudgetSuggestion s) {
    final base = s.suggestedAmount == null ? null : amountOf(s.suggestedAmount!);
    if (base == null) return null;
    return (base * (1 + _increasePct / 100)).toStringAsFixed(2);
  }

  Future<void> _apply(List<BudgetSuggestion> suggestions) async {
    final chosen = suggestions.where((s) => _selected.contains(s.chargeId) && s.suggestedAmount != null).toList();
    if (chosen.isEmpty) {
      AppToast.warning(context, 'Tick at least one charge head');
      return;
    }
    setState(() => _saving = true);
    try {
      final api = ref.read(maintenanceBillingApiProvider);
      for (final s in chosen) {
        await api.updateChargeHead(s.chargeId, {'default_amount': _proposed(s)});
      }
      ref.invalidate(chargeHeadsProvider(widget.societyId));
      if (mounted) {
        AppToast.success(context,
            '${chosen.length} charge head${chosen.length == 1 ? '' : 's'} updated — preview a cycle to check the bills');
        Navigator.pop(context);
      }
    } catch (e) {
      if (mounted) showErrorToast(context, e);
    } finally {
      if (mounted) setState(() => _saving = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final async = ref.watch(budgetSuggestionsProvider((societyId: widget.societyId, months: _months)));
    return BillingSheetFrame(
      title: 'Suggest Budget from Expenses',
      child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        Text(
          'Works out each charge head from what you actually spent on the expense ledgers linked to '
          'its element (vendor bills, payment vouchers), scaled to a full year. Add the increase you '
          'expect for the coming year, review, and apply the ones you want.',
          style: TextStyle(fontSize: 12, color: AppTheme.textSecondary),
        ),
        const SizedBox(height: 14),
        Row(children: [
          Expanded(
            child: FormFieldBox(label: 'Based on', child: DropdownButtonFormField<int>(
              initialValue: _months,
              decoration: const InputDecoration(),
              items: [for (final (m, label) in _periods) DropdownMenuItem(value: m, child: Text(label))],
              onChanged: (v) => setState(() => _months = v ?? _months),
            )),
          ),
          const SizedBox(width: 12),
          SizedBox(
            width: 150,
            child: FormFieldBox(label: 'Expected increase', child: TextField(
              controller: _increaseCtrl,
              keyboardType: const TextInputType.numberWithOptions(decimal: true),
              decoration: const InputDecoration(suffixText: '%'),
              onChanged: (_) => setState(() {}),
            )),
          ),
        ]),
        const SizedBox(height: 12),
        async.when(
          loading: () => const Padding(
            padding: EdgeInsets.all(24),
            child: const AppLoader(),
          ),
          error: (e, _) => Text(friendlyErrorMessage(e), style: TextStyle(color: AppTheme.error)),
          data: (data) {
            if (_initialisedFor != _months) {
              _initialisedFor = _months;
              _selected
                ..clear()
                ..addAll(data.suggestions.where((s) => s.suggestedAmount != null).map((s) => s.chargeId));
            }
            return _body(data);
          },
        ),
      ]),
    );
  }

  Widget _body(BudgetSuggestions data) {
    if (data.suggestions.isEmpty) {
      return const _SuggestionNote(
        icon: Icons.info_outline_rounded,
        text: 'None of your charge heads is made from an element with expenses linked to it. '
            'Suggestions cover heads such as Security, Housekeeping, Lift Maintenance, Common Electricity '
            'and Water Charges that are billed as an annual budget, per flat or per sq ft.',
      );
    }
    final applicable = data.suggestions.where((s) => s.suggestedAmount != null).length;
    return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
      if (data.monthsCovered == 0)
        const _SuggestionNote(
          icon: Icons.receipt_long_rounded,
          text: 'Nothing is recorded on the linked expense ledgers in this period. Record vendor bills or '
              'payment vouchers under Finance, then come back.',
        )
      else
        Text(
          'Expenses from ${formatBillDate(data.periodStart)} to ${formatBillDate(data.periodEnd)} · '
          '${data.monthsCovered} month${data.monthsCovered == 1 ? '' : 's'} with spending, scaled to 12.',
          style: TextStyle(fontSize: 12, fontWeight: FontWeight.w600, color: AppTheme.textSecondary),
        ),
      const SizedBox(height: 4),
      for (final s in data.suggestions) _suggestionRow(s, data.monthsCovered),
      if (data.unlinked.isNotEmpty) ...[
        const SizedBox(height: 8),
        _SuggestionNote(
          icon: Icons.link_off_rounded,
          text: 'Expense ledgers not linked to any maintenance element: '
              '${data.unlinked.map((u) => '${u.$1} ${formatRupees(u.$2)}').join(', ')}. '
              'Link a ledger in Finance → Chart of Accounts if residents should pay for it '
              'through a charge head; repair work is normally met from the repairs fund.',
        ),
      ],
      const SizedBox(height: 16),
      ElevatedButton(
        onPressed: _saving || applicable == 0 ? null : () => _apply(data.suggestions),
        child: _saving
            ? const SizedBox(width: 20, height: 20, child: CircularProgressIndicator(strokeWidth: 2))
            : Text('Apply ${_selected.length} Amount${_selected.length == 1 ? '' : 's'}'),
      ),
    ]);
  }

  Widget _suggestionRow(BudgetSuggestion s, int monthsCovered) {
    final sources = s.expenseHeads.isEmpty ? 'its linked ledgers' : s.expenseHeads.join(', ');
    final proposed = _proposed(s);
    final canApply = proposed != null;
    return CheckboxListTile(
      contentPadding: EdgeInsets.zero,
      controlAffinity: ListTileControlAffinity.leading,
      value: canApply && _selected.contains(s.chargeId),
      onChanged: canApply
          ? (v) => setState(() => v == true ? _selected.add(s.chargeId) : _selected.remove(s.chargeId))
          : null,
      title: Text(s.chargeName, style: const TextStyle(fontWeight: FontWeight.w600)),
      subtitle: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        const SizedBox(height: 2),
        Text(
          canApply
              ? 'Spent ${formatRupees(s.spent)} on $sources in $monthsCovered '
                  'month${monthsCovered == 1 ? '' : 's'} → ${formatRupees(s.annualEstimate)} a year'
              : 'Nothing spent on $sources in this period',
          style: const TextStyle(fontSize: 12),
        ),
        const SizedBox(height: 2),
        Text.rich(TextSpan(style: const TextStyle(fontSize: 12), children: [
          TextSpan(
            text: 'Now: ${s.currentAmount == null ? 'not set' : basisRateLabel(s.basis, s.currentAmount)}',
            style: TextStyle(color: AppTheme.textSecondary),
          ),
          if (canApply) ...[
            const TextSpan(text: '   →   '),
            TextSpan(
              text: basisRateLabel(s.basis, proposed),
              style: TextStyle(fontWeight: FontWeight.w700, color: AppTheme.primary),
            ),
          ],
        ])),
      ]),
    );
  }
}

class _SuggestionNote extends StatelessWidget {
  final IconData icon;
  final String text;
  const _SuggestionNote({required this.icon, required this.text});

  @override
  Widget build(BuildContext context) => Container(
        margin: const EdgeInsets.only(top: 4),
        padding: const EdgeInsets.all(12),
        decoration: BoxDecoration(color: AppTheme.surface, borderRadius: BorderRadius.circular(AppTheme.radiusS)),
        child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Icon(icon, size: 18, color: AppTheme.textSecondary),
          const SizedBox(width: 10),
          Expanded(child: Text(text, style: TextStyle(fontSize: 12, color: AppTheme.textSecondary))),
        ]),
      );
}

// ── Rules tab ─────────────────────────────────────────────────────────────────

class _RulesTab extends ConsumerWidget {
  final String societyId;
  const _RulesTab({required this.societyId});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    return ref.watch(maintenanceRulesProvider(societyId)).when(
          loading: () => const AppLoader(),
          error: (e, _) => Center(
              child: Text(friendlyErrorMessage(e), style: TextStyle(color: AppTheme.error))),
          data: (rules) => _RulesForm(societyId: societyId, rules: rules),
        );
  }
}

class _RulesForm extends ConsumerStatefulWidget {
  final String societyId;
  final MaintenanceRules rules;
  const _RulesForm({required this.societyId, required this.rules});

  @override
  ConsumerState<_RulesForm> createState() => _RulesFormState();
}

class _RulesFormState extends ConsumerState<_RulesForm> {
  final _formKey = GlobalKey<FormState>();
  late final _costCtrl = TextEditingController(text: widget.rules.constructionCostPerSqft ?? '');
  late final _interestCtrl = TextEditingController(text: _trim(widget.rules.interestRatePct));
  late final _graceCtrl = TextEditingController(text: '${widget.rules.interestGraceDays}');
  late final _nocCtrl = TextEditingController(text: _trim(widget.rules.nonOccupancyPct));
  late final _gstRateCtrl = TextEditingController(text: _trim(widget.rules.gstRatePct));
  late final _gstThresholdCtrl = TextEditingController(text: _trim(widget.rules.gstThresholdMonthly));
  late bool _gst = widget.rules.gstEnabled;
  late DateTime? _billingStart = widget.rules.billingStartDate;
  late bool _autoApprove = widget.rules.autoApproveAdminExpenses;
  // How each bill is rounded: off (to the paisa), to the nearest rupee, or up to the next 50.
  late String _rounding = widget.rules.roundUpStep == 50 ? 'up50' : (widget.rules.roundToRupee ? 'rupee' : 'off');
  late String _billLayout = widget.rules.billLayout;
  late String _particularsOrder = widget.rules.particularsOrder;
  late final _accountNameCtrl = TextEditingController(text: widget.rules.bankAccountName ?? '');
  late final _bankNameCtrl = TextEditingController(text: widget.rules.bankName ?? '');
  late final _accountNoCtrl = TextEditingController(text: widget.rules.bankAccountNumber ?? '');
  late final _ifscCtrl = TextEditingController(text: widget.rules.bankIfsc ?? '');
  late final _upiCtrl = TextEditingController(text: widget.rules.upiId ?? '');
  late final _billNotesCtrl = TextEditingController(text: widget.rules.billNotes ?? '');
  bool _saving = false;

  static String _trim(String v) {
    final d = double.tryParse(v);
    if (d == null) return v;
    return d == d.roundToDouble() ? d.toStringAsFixed(0) : '$d';
  }

  @override
  void dispose() {
    for (final c in [_costCtrl, _interestCtrl, _graceCtrl, _nocCtrl, _gstRateCtrl, _gstThresholdCtrl,
      _accountNameCtrl, _bankNameCtrl, _accountNoCtrl, _ifscCtrl, _upiCtrl, _billNotesCtrl]) {
      c.dispose();
    }
    super.dispose();
  }

  String? Function(String?) _range(double max, {bool required = true}) => (v) {
        if (v == null || v.trim().isEmpty) return required ? 'Required' : null;
        final n = double.tryParse(v.trim());
        if (n == null || n < 0) return 'Enter a valid number';
        if (n > max) return 'Maximum is ${_trim('$max')}';
        return null;
      };

  Future<void> _save() async {
    if (!_formKey.currentState!.validate()) return;
    setState(() => _saving = true);
    try {
      final cost = _costCtrl.text.trim();
      await ref.read(maintenanceBillingApiProvider).updateRules(widget.societyId, {
        'construction_cost_per_sqft': cost.isEmpty ? null : cost,
        'interest_rate_pct': _interestCtrl.text.trim(),
        'interest_grace_days': int.parse(_graceCtrl.text.trim()),
        'non_occupancy_pct': _nocCtrl.text.trim(),
        'gst_enabled': _gst,
        'gst_rate_pct': _gstRateCtrl.text.trim(),
        'gst_threshold_monthly': _gstThresholdCtrl.text.trim(),
        // Empty clears the date: every cycle then bills its own period only.
        'billing_start_date': _billingStart == null
            ? null
            : '${_billingStart!.year.toString().padLeft(4, '0')}-${_billingStart!.month.toString().padLeft(2, '0')}-${_billingStart!.day.toString().padLeft(2, '0')}',
        // Empty clears the field on the backend.
        'bank_account_name': _accountNameCtrl.text.trim(),
        'bank_name': _bankNameCtrl.text.trim(),
        'bank_account_number': _accountNoCtrl.text.trim(),
        'bank_ifsc': _ifscCtrl.text.trim().toUpperCase(),
        'upi_id': _upiCtrl.text.trim(),
        'bill_notes': _billNotesCtrl.text.trim(),
        'round_to_rupee': _rounding == 'rupee',
        'round_up_step': _rounding == 'up50' ? 50 : 0,
        'bill_layout': _billLayout,
        'particulars_order': _particularsOrder,
        // Only sent when changed: it is the admin's call alone, and a manager saving other rules must not trip it.
        if (_autoApprove != widget.rules.autoApproveAdminExpenses) 'auto_approve_admin_expenses': _autoApprove,
      });
      ref.invalidate(maintenanceRulesProvider(widget.societyId));
      if (mounted) AppToast.success(context, 'Rules saved — they apply to bills generated from now on');
    } catch (e) {
      if (mounted) showErrorToast(context, e);
    } finally {
      if (mounted) setState(() => _saving = false);
    }
  }

  Widget _section(String title, String help, List<Widget> fields) => Container(
        margin: const EdgeInsets.only(bottom: 14),
        padding: const EdgeInsets.all(16),
        decoration: BoxDecoration(
          color: AppTheme.cardBg,
          borderRadius: BorderRadius.circular(AppTheme.radiusL),
          boxShadow: AppTheme.cardShadow,
        ),
        // A transparent Material under the coloured box, so the switches and radio tiles inside draw their ink on it.
        child: Material(
          type: MaterialType.transparency,
          child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
            Text(title, style: const TextStyle(fontSize: 15, fontWeight: FontWeight.w700)),
            const SizedBox(height: 4),
            Text(help, style: TextStyle(fontSize: 12, color: AppTheme.textSecondary)),
            const SizedBox(height: 12),
            ...fields,
          ]),
        ),
      );

  @override
  Widget build(BuildContext context) {
    const number = TextInputType.numberWithOptions(decimal: true);
    return Form(
      key: _formKey,
      child: ListView(
        padding: const EdgeInsets.fromLTRB(16, 16, 16, 32),
        children: [
          _section(
            'Billing start date',
            'The date billing in this app starts. A flat that has no bill here yet is billed from its possession '
                'date (never before this date); after that every bill runs from the day after the previous one to '
                'the end of the cycle, so a missed cycle is caught up. A part of a month is charged by its days. '
                'Leave empty to bill each cycle for its own period only.',
            [
              InkWell(
                onTap: () async {
                  final d = await showDatePicker(
                    context: context,
                    initialDate: _billingStart ?? DateTime.now(),
                    firstDate: DateTime(1990),
                    lastDate: DateTime.now().add(const Duration(days: 366)),
                  );
                  if (d != null) setState(() => _billingStart = d);
                },
                child: FormFieldBox(label: 'Billing in this app starts on', child: InputDecorator(
                  decoration: InputDecoration(
                    suffixIcon: _billingStart == null
                        ? const Icon(Icons.calendar_today_rounded, size: 18)
                        : IconButton(
                            tooltip: 'Clear',
                            icon: const Icon(Icons.close_rounded, size: 18),
                            onPressed: () => setState(() => _billingStart = null),
                          ),
                  ),
                  child: Text(
                    _billingStart == null
                        ? 'Not set — each cycle bills its own period'
                        : '${_billingStart!.day.toString().padLeft(2, '0')}/${_billingStart!.month.toString().padLeft(2, '0')}/${_billingStart!.year}',
                    style: TextStyle(color: _billingStart == null ? AppTheme.textSecondary : AppTheme.textPrimary),
                  ),
                )),
              ),
            ],
          ),
          _section(
            'How the bill prints',
            'Standard groups the charges under a fixed list of heads (Maintenance Charges, Water Charges, Sinking Fund, Repair & '
                'Maintenance Fund...). Classic prints every maintenance element on its own line (a charge head appears under the '
                'name of its element, and heads of one element add up), with the totals and the amount in '
                'words, numbered notes, and the last receipt at the foot above the signature line. Boxed '
                'prints one framed page: the member and bill details side by side, only the heads charged this time, the '
                'bank details beside the billing-period note, numbered terms, and the last receipt. '
                '"Boxed, plain header" is the same page under a plain letterhead: the society\'s name, '
                'address and e-mail, and registration number. It '
                'applies to every bill printed from now on, including bills already made.',
            [
              FormFieldBox(
                label: 'Bill layout',
                child: DropdownButtonFormField<String>(
                  key: const ValueKey('bill-layout'),
                  initialValue: _billLayout,
                  isExpanded: true,
                  items: const [
                    DropdownMenuItem(value: 'standard', child: Text('Standard: heads grouped')),
                    DropdownMenuItem(value: 'classic', child: Text('Classic: element by element')),
                    DropdownMenuItem(value: 'boxed', child: Text('Boxed: one framed page with receipt')),
                    DropdownMenuItem(value: 'boxed_plain', child: Text('Boxed, plain header: name, address, e-mail')),
                    DropdownMenuItem(value: 'adda', child: Text('ADDA: accounts with rate and comments')),
                  ],
                  onChanged: (v) => setState(() => _billLayout = v ?? 'standard'),
                ),
              ),
              const SizedBox(height: 12),
              FormFieldBox(
                label: 'Order of the particulars (Boxed and ADDA bills)',
                child: DropdownButtonFormField<String>(
                  key: const ValueKey('particulars-order'),
                  initialValue: _particularsOrder,
                  isExpanded: true,
                  items: const [
                    DropdownMenuItem(value: 'amount', child: Text('Amount: largest first')),
                    DropdownMenuItem(value: 'elements', child: Text('Element list: the order set on Maintenance Elements')),
                  ],
                  onChanged: (v) => setState(() => _particularsOrder = v ?? 'amount'),
                ),
              ),
            ],
          ),
          _section(
            'Round each bill',
            'Choose how a bill\'s amount is rounded. The difference is shown on the bill as "Round off" and is booked '
                'to the Rounding Off ledger. It applies to bills generated from now on; bills already made are not '
                'changed.',
            [
              for (final (value, title, subtitle) in const [
                ('off', 'Do not round', 'The bill runs to the paisa.'),
                ('rupee', 'Nearest rupee', '50 paise and above goes up. 1,234.56 becomes 1,235.'),
                ('up50', 'Up to the next 50',
                    'Up to 50 goes to 50, past that to 100. 1,234.56 becomes 1,250 and 1,260 becomes 1,300; '
                        '1,250 stays.'),
              ])
                RadioListTile<String>(
                  key: ValueKey('round-$value'),
                  contentPadding: EdgeInsets.zero,
                  title: Text(title),
                  subtitle: Text(subtitle),
                  value: value,
                  groupValue: _rounding,
                  onChanged: (v) => setState(() => _rounding = v ?? _rounding),
                ),
            ],
          ),
          _section(
            'Who approves payments',
            'By default a payment or expense waits for a second admin or committee member to approve it, and only '
                'approved expenses reach the books and the bills. If your treasurer is also the admin and there is '
                'no one else to approve, you can let payments entered by an admin or committee member post at once.',
            [
              SwitchListTile(
                key: const ValueKey('auto-approve-admin-expenses'),
                contentPadding: EdgeInsets.zero,
                title: const Text('Post admin and committee payments without a second approver'),
                subtitle: const Text('Payments entered by a manager or others still wait for approval.'),
                value: _autoApprove,
                onChanged: (v) => setState(() => _autoApprove = v),
              ),
            ],
          ),
          _section(
            'Construction cost',
            'Architect-certified construction cost per sq ft, excluding land. Used for '
                'charge heads calculated as a % of construction cost (sinking fund, repair fund).',
            [
              FormFieldBox(label: 'Construction cost per sq ft (₹)', child: TextFormField(
                controller: _costCtrl,
                keyboardType: number,
                decoration: const InputDecoration(),
                validator: _range(1e7),
              )),
            ],
          ),
          _section(
            'Interest on late payment',
            'Simple interest on unpaid bills, from the due date until paid, added to the next bill. '
                'Maharashtra caps it at 12% p.a. (2026 amendment); older bye-laws allowed 21%.',
            [
              FormFieldBox(label: 'Interest rate (% per year)', child: TextFormField(
                controller: _interestCtrl,
                keyboardType: number,
                decoration: const InputDecoration(),
                validator: _range(21),
              )),
              const SizedBox(height: 12),
              FormFieldBox(label: 'Grace period after due date (days)', child: TextFormField(
                controller: _graceCtrl,
                keyboardType: TextInputType.number,
                decoration: const InputDecoration(),
                validator: (v) {
                  final base = _range(90)(v);
                  if (base != null) return base;
                  return int.tryParse(v!.trim()) == null ? 'Whole days only' : null;
                },
              )),
            ],
          ),
          _section(
            'Non-occupancy charges',
            'Extra charge for flats marked Tenant occupied, as a % of service charges only. '
                'Capped at 10% by law. Set 0 to turn off.',
            [
              FormFieldBox(label: 'Non-occupancy (% of service charges)', child: TextFormField(
                controller: _nocCtrl,
                keyboardType: number,
                decoration: const InputDecoration(),
                validator: _range(10),
              )),
            ],
          ),
          _section(
            'GST',
            'Turn on only if the society is GST-registered (annual turnover above ₹20 lakh). '
                'GST then applies to the whole bill once a flat\'s monthly maintenance crosses the '
                'threshold — nothing below it.',
            [
              SwitchListTile(
                contentPadding: EdgeInsets.zero,
                title: const Text('Society is GST-registered'),
                value: _gst,
                onChanged: (v) => setState(() => _gst = v),
              ),
              if (_gst) ...[
                FormFieldBox(label: 'GST rate (%)', child: TextFormField(
                  controller: _gstRateCtrl,
                  keyboardType: number,
                  decoration: const InputDecoration(),
                  validator: _range(28),
                )),
                const SizedBox(height: 12),
                FormFieldBox(label: 'Monthly threshold per flat (₹)', child: TextFormField(
                  controller: _gstThresholdCtrl,
                  keyboardType: number,
                  decoration: const InputDecoration(),
                  validator: _range(1e7),
                )),
              ],
            ],
          ),
          _section(
            'Payment details on bills',
            'Printed on every maintenance bill so members know where to pay. '
                'Leave blank what doesn\'t apply.',
            [
              FormFieldBox(label: 'Account name', child: TextFormField(
                controller: _accountNameCtrl,
                decoration: const InputDecoration(
                    hintText: 'e.g. Green Park Co-operative Housing Society Ltd'),
              )),
              const SizedBox(height: 12),
              FormFieldBox(label: 'Bank and branch', child: TextFormField(
                controller: _bankNameCtrl,
                decoration: const InputDecoration(),
              )),
              const SizedBox(height: 12),
              FormFieldBox(label: 'Account number', child: TextFormField(
                controller: _accountNoCtrl,
                keyboardType: TextInputType.number,
                decoration: const InputDecoration(),
                validator: (v) {
                  final t = (v ?? '').replaceAll(' ', '');
                  if (t.isEmpty) return null;
                  return RegExp(r'^\d{6,20}$').hasMatch(t) ? null : '6-20 digits';
                },
              )),
              const SizedBox(height: 12),
              FormFieldBox(label: 'IFSC', child: TextFormField(
                controller: _ifscCtrl,
                textCapitalization: TextCapitalization.characters,
                decoration: const InputDecoration(hintText: 'e.g. SBIN0001234'),
                validator: (v) {
                  final t = (v ?? '').trim().toUpperCase();
                  if (t.isEmpty) return null;
                  return RegExp(r'^[A-Z]{4}0[A-Z0-9]{6}$').hasMatch(t) ? null : 'e.g. SBIN0001234';
                },
              )),
              const SizedBox(height: 12),
              FormFieldBox(label: 'UPI ID', child: TextFormField(
                controller: _upiCtrl,
                decoration: const InputDecoration(hintText: 'e.g. society@okaxis'),
                validator: (v) {
                  final t = (v ?? '').trim();
                  if (t.isEmpty) return null;
                  return RegExp(r'^[\w.\-]{2,}@[A-Za-z][\w.]*$').hasMatch(t) ? null : 'e.g. society@okaxis';
                },
              )),
              const SizedBox(height: 12),
              FormFieldBox(label: 'Extra notes on bills (optional)', child: TextFormField(
                controller: _billNotesCtrl,
                maxLines: 3,
                maxLength: 1000,
                decoration: const InputDecoration(
                  hintText: 'One per line, e.g. "Cheques in the office drop box by the 10th"',
                ),
              )),
            ],
          ),
          ElevatedButton(
            onPressed: _saving ? null : _save,
            child: _saving
                ? const SizedBox(width: 20, height: 20, child: CircularProgressIndicator(strokeWidth: 2))
                : const Text('Save Rules'),
          ),
        ],
      ),
    );
  }
}

// ── Shared sheet pieces ───────────────────────────────────────────────────────

class _DateField extends StatelessWidget {
  final String label;
  final String value;
  final VoidCallback onTap;
  const _DateField({required this.label, required this.value, required this.onTap});

  @override
  Widget build(BuildContext context) => InkWell(
        onTap: onTap,
        child: FormFieldBox(label: label, child: InputDecorator(
          decoration: InputDecoration(
            suffixIcon: const Icon(Icons.calendar_today_rounded, size: 18),
          ),
          child: Text(value),
        )),
      );
}
