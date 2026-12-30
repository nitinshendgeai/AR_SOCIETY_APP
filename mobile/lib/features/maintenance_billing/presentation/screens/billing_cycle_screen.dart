import 'package:flutter/material.dart';
import 'package:ar_society_app/features/maintenance_billing/data/bill_email_api.dart';
import 'package:ar_society_app/features/maintenance_billing/presentation/widgets/bill_email_bulk.dart';
import 'package:ar_society_app/features/maintenance_billing/presentation/widgets/wing_filter.dart';
import 'package:ar_society_app/features/maintenance_billing/presentation/screens/payment_check_screen.dart';
import 'package:ar_society_app/features/maintenance_billing/presentation/widgets/charge_interest_question.dart';
import 'package:ar_society_app/features/maintenance_billing/presentation/widgets/bill_date_row.dart';
import 'package:ar_society_app/features/maintenance_billing/presentation/screens/maintenance_billing_screen.dart' show deleteBillingCycle;
import 'package:ar_society_app/core/motion/loading.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:ar_society_app/core/api/api_client.dart';
import 'package:ar_society_app/core/l10n/app_locale.dart';
import 'package:ar_society_app/core/theme/app_theme.dart';
import 'package:ar_society_app/core/theme/design_tokens.dart' show AppSpacing, AppTone, kToneColors;
import 'package:ar_society_app/features/accounts/presentation/widgets/accounts_widgets.dart' show PdfActions;
import 'package:ar_society_app/features/maintenance_billing/data/maintenance_billing_api.dart';
import 'package:ar_society_app/features/maintenance_billing/presentation/providers/maintenance_billing_providers.dart';
import 'package:ar_society_app/features/maintenance_billing/presentation/screens/maintenance_bill_detail_screen.dart';
import 'package:ar_society_app/features/maintenance_billing/presentation/screens/cycle_preview_screen.dart';
import 'package:ar_society_app/shared/widgets/app_widgets.dart';
import 'package:ar_society_app/shared/widgets/app_data_table.dart';
import 'package:ar_society_app/core/layout/app_shell.dart' show isDesktopLayout;
import 'package:ar_society_app/shared/widgets/app_form.dart';
import 'package:ar_society_app/shared/utils/file_saver.dart' show saveFileBytes;

enum _BillFilter { all, unpaid, overdue, paid, notIssued }

class BillingCycleScreen extends ConsumerStatefulWidget {
  final String cycleId;
  final String societyId;
  const BillingCycleScreen({super.key, required this.cycleId, required this.societyId});

  @override
  ConsumerState<BillingCycleScreen> createState() => _BillingCycleScreenState();
}

class _BillingCycleScreenState extends ConsumerState<BillingCycleScreen> {
  _BillFilter _filter = _BillFilter.all;
  String _search = '';
  bool _busy = false;
  bool _zipping = false; // the ZIP of every bill is being made
  bool _exporting = false; // the Excel sheet is being made
  bool _withReceipts = true; // print each bill with the receipts towards the previous one

  void _refresh() {
    invalidateCycle(ref, widget.societyId, widget.cycleId);
    ref.invalidate(billEmailLogProvider(widget.cycleId));
  }

  Future<bool> _confirm(String title, String body, String action) async =>
      await showDialog<bool>(
        context: context,
        builder: (ctx) => AlertDialog(
          title: Text(title),
          content: Text(body),
          actions: [
            TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancel')),
            ElevatedButton(onPressed: () => Navigator.pop(ctx, true), child: Text(action)),
          ],
        ),
      ) ==
      true;

  Future<void> _generate() async {
    final List<ChargeHead> charges;
    try {
      charges = await ref.read(maintenanceBillingApiProvider).listChargeHeads(widget.societyId);
    } catch (e) {
      if (mounted) showErrorToast(context, e);
      return;
    }
    if (!mounted) return;
    if (charges.isEmpty) {
      AppToast.warning(context, 'Add charge heads first — Maintenance Billing → Charge Heads');
      return;
    }
    final cycle = ref.read(billingCycleProvider(widget.cycleId)).valueOrNull;
    final generated = await Navigator.push<bool>(context, MaterialPageRoute(
      builder: (_) => CyclePreviewScreen(cycleId: widget.cycleId, cycleName: cycle?.name ?? 'Cycle'),
    ));
    if (generated == true) _refresh();
  }

  /// Bill the flats of this cycle that have no bill yet.
  Future<void> _billOthers(BillingCycle cycle) async {
    final made = await Navigator.push<bool>(context, MaterialPageRoute(
      builder: (_) => CyclePreviewScreen(cycleId: widget.cycleId, cycleName: cycle.name, billOthers: true),
    ));
    if (made == true) _refresh();
  }

  /// Delete the bills that were never issued; the cycle stays.
  Future<void> _deleteBills(BillingCycle cycle) async {
    final ok = await _confirm(
      context.trf('Delete {n} unissued bills?', {'n': cycle.generatedCount}),
      context.tr('The cycle stays, so you can make the bills again.'),
      context.tr('Delete bills'),
    );
    if (!ok || !mounted) return;
    await _run(() async {
      final n = await ref.read(maintenanceBillingApiProvider).deleteBills(widget.cycleId);
      if (mounted) AppToast.success(context, context.trf('{n} bills deleted', {'n': n}));
    });
  }

  bool _canDeleteBills(BillingCycle c) => c.isFinalized && c.canDelete && c.generatedCount > 0;

  Future<void> _issueAll(int count, {String? wing, String? wingId}) async {
    final ok = await _confirm(
      wing == null ? 'Issue $count bills?' : context.trf('Issue {n} bills of {wing}?', {'n': count, 'wing': wing}),
      'Residents will be notified and can see their bill in the app.',
      'Issue All',
    );
    if (!ok) return;
    await _run(() async {
      final n = await ref.read(maintenanceBillingApiProvider).issueAll(widget.cycleId, wingId: wingId);
      if (mounted) AppToast.success(context, '$n bills issued to residents');
    });
  }

  Future<void> _changeDueDate(BillingCycle cycle) async {
    final picked = await showDatePicker(
      context: context,
      helpText: 'Due date for every bill of ${cycle.name}',
      initialDate: cycle.dueDate,
      firstDate: DateTime(2020),
      lastDate: DateTime(DateTime.now().year + 2, 12, 31),
    );
    if (picked == null || picked == cycle.dueDate) return;
    await _run(() async {
      await ref.read(maintenanceBillingApiProvider).setCycleDueDate(widget.cycleId, picked);
      if (mounted) AppToast.success(context, 'Due date changed to ${formatBillDate(picked)}');
    });
  }

  /// Correct the cycle's name and period (a cycle made under the wrong month).
  Future<void> _editCycle(BillingCycle cycle) async {
    if (await editBillingCycle(context, ref, widget.societyId, cycle)) _refresh();
  }

  Future<void> _deleteCycle(BillingCycle cycle) async {
    final deleted = await deleteBillingCycle(context, ref, widget.societyId, cycle);
    if (deleted && mounted) Navigator.of(context).pop();
  }

  /// Ask before regenerating, with the bill date for the new bills: the date the unissued ones carry now, so it is
  /// not lost. Returns null when cancelled.
  Future<({DateTime? billDate})?> _askRegenerate(BillingCycle cycle) async {
    final bills = ref.read(cycleBillsProvider(widget.cycleId)).valueOrNull ?? const <MaintenanceBill>[];
    final dates = {for (final b in bills) if (b.isGenerated) b.billDate};
    var date = dates.length == 1 ? BillDateRow.clamp(dates.first, cycle.dueDate) : null;
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => StatefulBuilder(
        builder: (ctx, setInner) => AlertDialog(
          title: const Text('Regenerate the unissued bills?'),
          content: SizedBox(
            width: 420,
            child: SingleChildScrollView(
              child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.stretch, children: [
                const Text(
                    'Bills not yet issued, and cancelled bills that were never issued, are deleted and made again from '
                    'the charges, rules and all approved expenses of this period as they are now. Bills already issued '
                    'or paid stay as they are; the new bills share only the expenses those bills did not take. '
                    'Cancelled bills that were issued stay on record.'),
                const SizedBox(height: 8),
                BillDateRow(
                  date: date ?? BillDateRow.clamp(cycle.cycleStart, null),
                  dueDate: cycle.dueDate,
                  onPicked: (d) => setInner(() => date = d),
                ),
              ]),
            ),
          ),
          actions: [
            TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancel')),
            ElevatedButton(onPressed: () => Navigator.pop(ctx, true), child: const Text('Regenerate')),
          ],
        ),
      ),
    );
    return ok == true ? (billDate: date) : null;
  }

  Future<void> _regenerate(BillingCycle cycle) async {
    final asked = await _askRegenerate(cycle);
    if (asked == null || !mounted) return;
    var interest = const InterestFigures();
    try {
      interest = (await ref.read(maintenanceBillingApiProvider).previewCycle(widget.cycleId)).interest;
    } catch (_) {/* the question is skipped when the figures cannot be had; interest is then charged as the rules say */}
    if (!mounted) return;
    final chargeInterest = await askChargeInterest(context, interest);          // null: cancelled
    if (chargeInterest == null || !mounted) return;
    await _run(() async {
      final n = await ref
          .read(maintenanceBillingApiProvider)
          .regenerateBills(widget.cycleId, chargeInterest: chargeInterest, billDate: asked.billDate);
      if (mounted) AppToast.success(context, '$n bills made again — review, then issue them');
    });
  }

  Future<void> _run(Future<void> Function() action) async {
    setState(() => _busy = true);
    try {
      await action();
      _refresh();
    } catch (e) {
      if (mounted) showErrorToast(context, e);
      _refresh(); // the server may have finished even if the answer did not arrive: show what is there now
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  /// Every bill as its own PDF in one ZIP, each named Wing_Flat_Cycle.pdf.
  Future<void> _downloadZip(BillingCycle cycle) async {
    setState(() => _zipping = true);
    try {
      final bytes = await ref
          .read(maintenanceBillingApiProvider)
          .cycleBillsZip(widget.cycleId, withReceipts: _withReceipts);
      final name = 'Bills-${cycle.name.replaceAll(RegExp(r'[^A-Za-z0-9]+'), '-')}.zip';
      if (await saveFileBytes(bytes, name, mimeType: 'application/zip') && mounted) {
        AppToast.success(context, '$name downloaded');
      }
    } catch (e) {
      if (mounted) showErrorToast(context, e);
    } finally {
      if (mounted) setState(() => _zipping = false);
    }
  }

  Future<void> _downloadExcel(BillingCycle cycle) async {
    setState(() => _exporting = true);
    try {
      final bytes = await ref.read(maintenanceBillingApiProvider).cycleBillsExcel(widget.cycleId);
      final name = 'Bills-${cycle.name.replaceAll(RegExp(r'[^A-Za-z0-9]+'), '-')}.xlsx';
      const mime = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet';
      if (await saveFileBytes(bytes, name, mimeType: mime) && mounted) {
        AppToast.success(context, '$name downloaded');
      }
    } catch (e) {
      if (mounted) showErrorToast(context, e);
    } finally {
      if (mounted) setState(() => _exporting = false);
    }
  }

  String? _wingChosen; // null: all wings

  List<MaintenanceBill> get _bills =>
      ref.read(cycleBillsProvider(widget.cycleId)).valueOrNull ?? const <MaintenanceBill>[];

  List<String> get _wings => {
        for (final b in _bills)
          if (b.wingName != null && b.wingName!.isNotEmpty) b.wingName!
      }.toList()..sort();

  /// The chosen wing, forgotten if its bills are gone.
  String? get _wing => _wings.contains(_wingChosen) ? _wingChosen : null;

  Widget _wingFilter() => WingFilter(wings: _wings, value: _wing, onChanged: (w) => setState(() => _wingChosen = w));

  /// The bills the wing filter leaves; the email button and progress speak for these.
  List<MaintenanceBill> get _inWing => [for (final b in _bills) if (_wing == null || b.wingName == _wing) b];

  String? get _wingId => _wing == null ? null : _inWing.firstOrNull?.wingId;

  /// Email the issued, unpaid bills of the cycle or chosen wing. Null when there are none, or this person may not.
  ({String label, VoidCallback? onPressed, String? off})? _email() {
    if (!_inWing.any(emailsInBulk)) return null;
    final settings = ref.watch(billEmailSettingsProvider(widget.societyId));
    if (settings.hasError) return null;
    final enabled = settings.valueOrNull?.isEnabled;
    final wing = _wing;
    return (
      label: wing == null ? context.tr('Email all bills') : context.trf('Email {wing} bills', {'wing': wing}),
      onPressed: enabled == true && !_busy
          ? () => emailCycleBills(context, ref, cycleId: widget.cycleId, wing: wing, wingId: _wingId)
          : null,
      off: enabled == false
          ? context.tr('Bill email is turned off. The Society Admin turns it on in Society Settings.')
          : null,
    );
  }

  Widget _progress() => BulkEmailProgress(
        cycleId: widget.cycleId,
        societyId: widget.societyId,
        bills: _inWing,
        wing: _wing,
        wingId: _wingId,
        onOpen: _openBill,
      );

  bool _matches(MaintenanceBill b) {
    final passes = switch (_filter) {
      _BillFilter.all => true,
      _BillFilter.unpaid => !b.isPaid && !b.isCancelled && !b.isGenerated,
      _BillFilter.overdue => b.isOverdue,
      _BillFilter.paid => b.isPaid,
      _BillFilter.notIssued => b.isGenerated,
    };
    if (!passes || (_wing != null && b.wingName != _wing)) return false;
    if (_search.isEmpty) return true;
    final q = _search.toLowerCase();
    return b.flatLabel.toLowerCase().contains(q) ||
        (b.residentName?.toLowerCase().contains(q) ?? false) ||
        b.invoiceNumber.toLowerCase().contains(q);
  }

  @override
  Widget build(BuildContext context) {
    final cycleAsync = ref.watch(billingCycleProvider(widget.cycleId));
    final billsAsync = ref.watch(cycleBillsProvider(widget.cycleId));
    final cycle = cycleAsync.valueOrNull;
    final desktop = isDesktopLayout(context);
    final action = cycle == null ? null : _action(cycle);
    return AppPage(
      title: cycle?.name ?? 'Billing Cycle',
      actions: desktop ? _desktopActions(cycle, action) : [
          // Print or share every bill of the cycle as one PDF, flat by flat.
          if (cycle != null && cycle.isFinalized) ...[
            IconButton(
              key: const Key('bill-receipts-toggle'),
              tooltip: _withReceipts
                  ? 'Printing with the last receipt (tap to leave them out)'
                  : 'Printing without the last receipt (tap to include them)',
              icon: Icon(_withReceipts ? Icons.receipt_long_rounded : Icons.receipt_long_outlined),
              onPressed: () => setState(() => _withReceipts = !_withReceipts),
            ),
            PdfActions(
              load: () => ref.read(maintenanceBillingApiProvider).cycleBillsPdf(widget.cycleId, withReceipts: _withReceipts),
              fileName: 'Bills-${cycle.name.replaceAll(RegExp(r'[^A-Za-z0-9]+'), '-')}.pdf',
              subject: 'Maintenance bills — ${cycle.name}',
              downloadLabel: 'Print all bills',
            ),
            // One PDF per bill, named Wing_Flat_Cycle.pdf, in a ZIP.
            IconButton(
              key: const Key('bills-zip'),
              tooltip: 'Download every bill as a ZIP (Wing_Flat_Cycle.pdf)',
              icon: _zipping
                  ? const SizedBox(width: 18, height: 18, child: CircularProgressIndicator(strokeWidth: 2))
                  : const Icon(Icons.folder_zip_rounded),
              onPressed: _zipping ? null : () => _downloadZip(cycle),
            ),
          ],
          if (cycle != null && cycle.billsCount > cycle.generatedCount)
            IconButton(
              key: const Key('cycle-payment-check'),
              tooltip: 'Why are some bills paid and others not?',
              icon: const Icon(Icons.fact_check_rounded),
              onPressed: () => Navigator.push(context, MaterialPageRoute(
                builder: (_) => PaymentCheckScreen(cycleId: cycle.id, cycleName: cycle.name, societyId: widget.societyId),
              )),
            ),
          if (cycle != null)
            IconButton(
              key: const Key('cycle-edit'),
              tooltip: 'Correct the name or period of this cycle',
              icon: const Icon(Icons.edit_calendar_rounded),
              onPressed: _busy ? null : () => _editCycle(cycle),
            ),
          if (cycle != null && cycle.canDelete)
            IconButton(
              key: const Key('cycle-delete'),
              tooltip: 'Delete this cycle (not billed)',
              icon: const Icon(Icons.delete_outline_rounded),
              onPressed: _busy ? null : () => _deleteCycle(cycle),
            ),
          if (cycle != null)
            IconButton(
              key: const Key('cycle-due-date'),
              tooltip: 'Change the due date of this cycle and its bills',
              icon: const Icon(Icons.event_rounded),
              onPressed: _busy ? null : () => _changeDueDate(cycle),
            ),
          IconButton(icon: const Icon(Icons.refresh_rounded), tooltip: 'Refresh', onPressed: _refresh),
        ],
      bottomNavigationBar: desktop || cycle == null ? null : _phoneBar(cycle, action),
      body: cycleAsync.when(
        loading: () => const AppLoader(),
        error: (e, _) => AppErrorState(message: friendlyErrorMessage(e), onRetry: _refresh),
        data: (cycle) => RefreshIndicator(
          onRefresh: () async => _refresh(),
          child: CustomScrollView(slivers: [
            SliverPadding(
              padding: const EdgeInsets.fromLTRB(16, 16, 16, 0),
              sliver: SliverToBoxAdapter(
                child: _Header(
                    cycle: cycle,
                    totalDue: billsAsync.valueOrNull
                        ?.fold<double>(0, (sum, b) => sum + amountOf(b.totalDue ?? b.outstanding))),
              ),
            ),
            if (!cycle.isFinalized)
              const SliverFillRemaining(
                hasScrollBody: false,
                child: AppEmptyState(
                  icon: Icons.post_add_rounded,
                  title: 'No bills yet',
                  subtitle: 'Calculate bills to preview each flat\'s amount from your charge heads and rules, then generate.',
                ),
              )
            else if (desktop) ...[
              // Under the summary, not in the header: the header is already full of the cycle's actions.
              SliverToBoxAdapter(child: _desktopBillActions(cycle)),
              SliverToBoxAdapter(
                  child: Padding(padding: const EdgeInsets.fromLTRB(16, 16, 16, 0), child: _progress())),
              SliverToBoxAdapter(child: _billsTable(billsAsync)),
            ]
            else ...[
              SliverToBoxAdapter(
                child: Padding(
                  padding: const EdgeInsets.fromLTRB(16, 16, 16, 0),
                  child: OutlinedButton.icon(
                    key: const Key('bills-excel'),
                    style: OutlinedButton.styleFrom(minimumSize: const Size(0, AppSpacing.minTouch)),
                    onPressed: _exporting ? null : () => _downloadExcel(cycle),
                    icon: const Icon(Icons.table_view_rounded, size: 18),
                    label: Text(context.tr('Download Excel')),
                  ),
                ),
              ),
              SliverToBoxAdapter(
                child: Padding(padding: const EdgeInsets.symmetric(horizontal: 16), child: _wingFilter()),
              ),
              SliverToBoxAdapter(
                  child: Padding(padding: const EdgeInsets.fromLTRB(16, 8, 16, 0), child: _progress())),
              SliverToBoxAdapter(child: _filters()),
              ...billsAsync.when<List<Widget>>(
                loading: () => [
                  const SliverFillRemaining(child: const AppLoader()),
                ],
                error: (e, _) => [
                  SliverFillRemaining(
                    child: AppErrorState(message: friendlyErrorMessage(e), onRetry: _refresh),
                  ),
                ],
                data: (bills) {
                  final shown = bills.where(_matches).toList();
                  if (shown.isEmpty) {
                    return [
                      const SliverFillRemaining(
                        hasScrollBody: false,
                        child: AppEmptyState(icon: Icons.search_off_rounded, title: 'No bills match'),
                      ),
                    ];
                  }
                  return [
                    SliverPadding(
                      padding: const EdgeInsets.fromLTRB(16, 4, 16, 24),
                      sliver: SliverList.builder(
                        itemCount: shown.length,
                        itemBuilder: (_, i) => BillTile(
                          bill: shown[i],
                          showFlat: true,
                          note: amountOf(shown[i].totalDue ?? '0') > amountOf(shown[i].outstanding)
                              ? context.trf('Total due: {amount}', {'amount': formatRupees(shown[i].totalDue!)})
                              : null,
                          onTap: () async {
                            await Navigator.push(context, MaterialPageRoute(
                              builder: (_) => MaintenanceBillDetailScreen(
                                billId: shown[i].id, societyId: widget.societyId, canManage: true),
                            ));
                            _refresh();
                          },
                        ),
                      ),
                    ),
                  ];
                },
              ),
            ],
          ]),
        ),
      ),
    );
  }

  /// Desktop: emailing and billing the other flats, and deleting the unissued bills.
  Widget _desktopBillActions(BillingCycle cycle) => Padding(
        padding: const EdgeInsets.fromLTRB(16, 16, 16, 0),
        child: Wrap(spacing: 8, runSpacing: 8, crossAxisAlignment: WrapCrossAlignment.center, children: [
          if (_email() case final email?)
            FilledButton.tonalIcon(
              key: const Key('email-bills'),
              onPressed: email.onPressed,
              icon: const Icon(Icons.mail_outline_rounded, size: 18),
              label: Text(email.label),
            ),
          OutlinedButton.icon(
            key: const Key('bill-other-flats'),
            onPressed: _busy ? null : () => _billOthers(cycle),
            icon: const Icon(Icons.group_add_rounded, size: 18),
            label: Text(context.tr('Bill other flats')),
          ),
          if (_canDeleteBills(cycle))
            OutlinedButton.icon(
              key: const Key('delete-bills'),
              style: OutlinedButton.styleFrom(foregroundColor: kToneColors[AppTone.danger]!.foreground),
              onPressed: _busy ? null : () => _deleteBills(cycle),
              icon: const Icon(Icons.delete_sweep_rounded, size: 18),
              label: Text(context.tr('Delete bills')),
            ),
          if (_email()?.off case final off?) Text(off, style: TextStyle(fontSize: 12, color: AppTheme.textSecondary)),
        ]),
      );

  /// Desktop header: printing, the next step and refresh stay in view; the rest is under "More", by name. (All of
  /// them as buttons ran past the header's width.)
  List<Widget> _desktopActions(BillingCycle? cycle, (String, IconData, VoidCallback)? action) {
    PopupMenuItem<VoidCallback> item(Key key, IconData icon, String label, VoidCallback? run, {Color? color}) =>
        PopupMenuItem<VoidCallback>(
          key: key,
          value: run,
          enabled: run != null,
          child: Row(children: [
            Icon(icon, size: 20, color: color),
            const SizedBox(width: 12),
            Flexible(child: Text(label, style: TextStyle(color: color))),
          ]),
        );
    final danger = kToneColors[AppTone.danger]!.foreground;
    return [
      if (cycle != null && cycle.isFinalized)
        PdfActions(
          load: () => ref.read(maintenanceBillingApiProvider).cycleBillsPdf(widget.cycleId, withReceipts: _withReceipts),
          fileName: 'Bills-${cycle.name.replaceAll(RegExp(r'[^A-Za-z0-9]+'), '-')}.pdf',
          subject: 'Maintenance bills — ${cycle.name}',
          downloadLabel: 'Print all bills',
        ),
      if (action != null) HeaderActionButton(icon: action.$2, label: action.$1, onPressed: _busy ? null : action.$3),
      IconButton(icon: const Icon(Icons.refresh_rounded), tooltip: 'Refresh', onPressed: _refresh),
      if (cycle != null)
        PopupMenuButton<VoidCallback>(
          key: const Key('cycle-more'),
          tooltip: context.tr('More'),
          icon: const Icon(Icons.more_vert_rounded),
          onSelected: (run) => run(),
          itemBuilder: (_) => [
            if (cycle.isFinalized) ...[
              item(const Key('bills-zip'), Icons.folder_zip_rounded, context.tr('Download ZIP'),
                  _zipping ? null : () => _downloadZip(cycle)),
              item(const Key('bills-excel'), Icons.table_view_rounded, context.tr('Download Excel'),
                  _exporting ? null : () => _downloadExcel(cycle)),
              CheckedPopupMenuItem<VoidCallback>(
                key: const Key('bill-receipts-toggle'),
                checked: _withReceipts,
                value: () => setState(() => _withReceipts = !_withReceipts),
                child: Text(context.tr('Include the last receipt when printing')),
              ),
            ],
            if (cycle.canRegenerate)
              item(const Key('regenerate-bills'), Icons.restart_alt_rounded, context.tr('Regenerate bills'),
                  _busy ? null : () => _regenerate(cycle)),
            if (cycle.billsCount > cycle.generatedCount)
              item(const Key('cycle-payment-check'), Icons.fact_check_rounded,
                  context.tr('Why are some bills paid and others not?'), () => _paymentCheck(cycle)),
            item(const Key('cycle-due-date'), Icons.event_rounded, context.tr('Change due date'),
                _busy ? null : () => _changeDueDate(cycle)),
            item(const Key('cycle-edit'), Icons.edit_calendar_rounded, context.tr('Correct name or period'),
                _busy ? null : () => _editCycle(cycle)),
            if (cycle.canDelete) ...[
              const PopupMenuDivider(),
              item(const Key('cycle-delete'), Icons.delete_outline_rounded, context.tr('Delete this cycle'),
                  _busy ? null : () => _deleteCycle(cycle), color: danger),
            ],
          ],
        ),
    ];
  }

  void _paymentCheck(BillingCycle cycle) => Navigator.push(context, MaterialPageRoute(
        builder: (_) => PaymentCheckScreen(cycleId: cycle.id, cycleName: cycle.name, societyId: widget.societyId),
      ));

  /// The phone's bottom bar: the next step, regenerating, and billing other flats or deleting the unissued bills.
  Widget? _phoneBar(BillingCycle cycle, (String, IconData, VoidCallback)? action) {
    final regenerate = cycle.canRegenerate
        ? ('Regenerate Bills', Icons.restart_alt_rounded, () => _regenerate(cycle))
        : null;
    // Every bill cancelled: nothing to issue, but they can be made again. Not promoted just because the chosen wing
    // has nothing to issue: regenerating is for the whole cycle.
    final email = _email();
    final emailMain = action == null && email != null;
    final main = action ??
        (emailMain
            ? (email.label, Icons.mail_outline_rounded, email.onPressed ?? () {})
            : (cycle.awaitingIssue ? null : regenerate));
    final extras = <Widget>[
      if (cycle.isFinalized)
        Expanded(
          child: OutlinedButton(
            key: const Key('bill-other-flats'),
            style: OutlinedButton.styleFrom(minimumSize: const Size(0, AppSpacing.minTouch)),
            onPressed: _busy ? null : () => _billOthers(cycle),
            child: Text(context.tr('Bill other flats'), textAlign: TextAlign.center),
          ),
        ),
      if (_canDeleteBills(cycle))
        Expanded(
          child: OutlinedButton(
            key: const Key('delete-bills'),
            style: OutlinedButton.styleFrom(
              minimumSize: const Size(0, AppSpacing.minTouch),
              foregroundColor: kToneColors[AppTone.danger]!.foreground,
            ),
            onPressed: _busy ? null : () => _deleteBills(cycle),
            child: Text(context.tr('Delete bills'), textAlign: TextAlign.center),
          ),
        ),
    ];
    final below = <Widget>[
      if (email != null && !emailMain)
        OutlinedButton.icon(
          key: const Key('email-bills'),
          style: OutlinedButton.styleFrom(minimumSize: const Size(0, AppSpacing.minTouch)),
          onPressed: email.onPressed,
          icon: const Icon(Icons.mail_outline_rounded, size: 18),
          label: Text(email.label),
        ),
      // Email is the main button, so regenerating moves below it.
      if (emailMain && regenerate != null)
        OutlinedButton.icon(
          key: const Key('regenerate-bills'),
          style: OutlinedButton.styleFrom(minimumSize: const Size(0, AppSpacing.minTouch)),
          onPressed: _busy ? null : regenerate.$3,
          icon: Icon(regenerate.$2),
          label: Text(regenerate.$1),
        ),
      if (email?.off != null)
        Text(email!.off!,
            textAlign: TextAlign.center, style: TextStyle(fontSize: 12, color: AppTheme.textSecondary)),
    ];
    if (main == null && extras.isEmpty) return null;
    return _bar(main,
        mainKey: emailMain ? const Key('email-bills') : null,
        mainOff: emailMain && email.onPressed == null,
        secondary: main != null && action == null ? null : regenerate,
        below: below,
        extras: extras);
  }

  /// The cycle's next step: a bottom bar on phones, a header button on desktop.
  (String, IconData, VoidCallback)? _action(BillingCycle cycle) {
    if (!cycle.isFinalized) {
      return ('Calculate & Preview Bills', Icons.calculate_rounded, _generate);
    }
    final wing = _wing;
    if (cycle.awaitingIssue && wing != null) {
      final waiting = [for (final b in _bills) if (b.isGenerated && b.wingName == wing) b];
      if (waiting.isEmpty) return null;
      return (context.trf('Issue {n} bills of {wing}', {'n': waiting.length, 'wing': wing}), Icons.send_rounded,
          () => _issueAll(waiting.length, wing: wing, wingId: waiting.first.wingId));
    }
    if (cycle.awaitingIssue) {
      return ('Issue ${cycle.generatedCount} Bills to Residents', Icons.send_rounded,
          () => _issueAll(cycle.generatedCount));
    }
    return null;
  }

  Future<void> _openBill(MaintenanceBill b) async {
    await Navigator.push(context, MaterialPageRoute(
      builder: (_) => MaintenanceBillDetailScreen(billId: b.id, societyId: widget.societyId, canManage: true),
    ));
    _refresh();
  }

  /// Desktop: the cycle's bills as a sortable register, filters in its toolbar.
  Widget _billsTable(AsyncValue<List<MaintenanceBill>> billsAsync) => Padding(
        padding: const EdgeInsets.fromLTRB(16, 16, 16, 32),
        child: AppDataTable<MaintenanceBill>(
          toolbar: Row(children: [
            TableSearchField(
              hint: 'Search flat, resident or bill no.',
              onChanged: (v) => setState(() => _search = v.trim()),
            ),
            const SizedBox(width: 12),
            _wingFilter(),
            const SizedBox(width: 12),
            Expanded(child: Wrap(spacing: 8, children: _filterChips())),
          ]),
          rows: (billsAsync.valueOrNull ?? const []).where(_matches).toList(),
          loading: billsAsync.isLoading && !billsAsync.hasValue,
          error: billsAsync.hasError ? friendlyErrorMessage(billsAsync.error!) : null,
          onRowTap: _openBill,
          pageSize: 50,
          empty: const AppEmptyState(icon: Icons.search_off_rounded, title: 'No bills match'),
          columns: [
            AppDataColumn.text('Bill no.', (b) => b.invoiceNumber, flex: 2, bold: true),
            AppDataColumn.text('Flat', (b) => b.flatLabel, flex: 2),
            AppDataColumn.text('Resident', (b) => b.residentName ?? '—', flex: 3),
            AppDataColumn.text('Total', (b) => formatRupees(b.totalAmount),
                flex: 2, numeric: true, sortKey: (b) => amountOf(b.totalAmount)),
            AppDataColumn.text('Paid', (b) => formatRupees(b.paidAmount),
                flex: 2, numeric: true, sortKey: (b) => amountOf(b.paidAmount)),
            AppDataColumn.text('Outstanding', (b) => formatRupees(b.outstanding),
                flex: 2, numeric: true, bold: true, sortKey: (b) => amountOf(b.outstanding)),
            AppDataColumn.text(context.tr('Total due'), (b) => formatRupees(b.totalDue ?? b.outstanding),
                flex: 2, numeric: true, bold: true, sortKey: (b) => amountOf(b.totalDue ?? b.outstanding)),
            AppDataColumn(
              label: 'Status',
              flex: 2,
              sortKey: (b) => billStatusLabel(b.displayStatus),
              cell: (b) => StatusPill(billStatusLabel(b.displayStatus), billStatusColor(b.displayStatus)),
            ),
          ],
        ),
      );

  List<Widget> _filterChips() => [
        for (final (f, label) in const [
          (_BillFilter.all, 'All'),
          (_BillFilter.unpaid, 'Unpaid'),
          (_BillFilter.overdue, 'Overdue'),
          (_BillFilter.paid, 'Paid'),
          (_BillFilter.notIssued, 'Not Issued'),
        ])
          ChoiceChip(
            label: Text(label, style: const TextStyle(fontSize: 12)),
            selected: _filter == f,
            onSelected: (_) => setState(() => _filter = f),
          ),
      ];

  Widget _bar((String, IconData, VoidCallback)? main,
          {(String, IconData, VoidCallback)? secondary,
          Key? mainKey,
          bool mainOff = false,
          List<Widget> below = const [],
          List<Widget> extras = const []}) =>
      SafeArea(
        child: Padding(
          padding: const EdgeInsets.fromLTRB(16, 8, 16, 12),
          child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.stretch, children: [
            if (main != null)
              ElevatedButton.icon(
                key: mainKey,
                onPressed: _busy || mainOff ? null : main.$3,
                icon: _busy
                    ? const SizedBox(width: 18, height: 18, child: CircularProgressIndicator(strokeWidth: 2))
                    : Icon(main.$2),
                label: Text(main.$1),
              ),
            if (secondary != null) ...[
              const SizedBox(height: 10),
              Text(
                'Not issued yet: if something is wrong, delete these bills and make them again.',
                textAlign: TextAlign.center,
                style: TextStyle(fontSize: 12, color: AppTheme.textSecondary),
              ),
              const SizedBox(height: 6),
              FilledButton.tonalIcon(
                key: const Key('regenerate-bills'),
                onPressed: _busy ? null : secondary.$3,
                icon: Icon(secondary.$2),
                label: Text(secondary.$1),
              ),
            ],
            for (final w in below) ...[const SizedBox(height: 8), w],
            if (extras.isNotEmpty) ...[
              const SizedBox(height: 8),
              Row(children: [
                for (var i = 0; i < extras.length; i++) ...[
                  if (i > 0) const SizedBox(width: 8),
                  extras[i],
                ],
              ]),
            ],
          ]),
        ),
      );

  Widget _filters() => Column(children: [
        Padding(
          padding: const EdgeInsets.fromLTRB(16, 16, 16, 4),
          child: TextField(
            decoration: const InputDecoration(
              prefixIcon: Icon(Icons.search_rounded),
              hintText: 'Search flat, resident or bill no.',
              isDense: true,
            ),
            onChanged: (v) => setState(() => _search = v.trim()),
          ),
        ),
        SizedBox(
          height: 48,
          child: ListView(
            scrollDirection: Axis.horizontal,
            padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 6),
            children: [
              for (final (f, label) in const [
                (_BillFilter.all, 'All'),
                (_BillFilter.unpaid, 'Unpaid'),
                (_BillFilter.overdue, 'Overdue'),
                (_BillFilter.paid, 'Paid'),
                (_BillFilter.notIssued, 'Not Issued'),
              ])
                Padding(
                  padding: const EdgeInsets.only(right: 8),
                  child: ChoiceChip(
                    label: Text(label, style: const TextStyle(fontSize: 12)),
                    selected: _filter == f,
                    onSelected: (_) => setState(() => _filter = f),
                  ),
                ),
            ],
          ),
        ),
      ]);
}

class _Header extends StatelessWidget {
  final BillingCycle cycle;

  /// What the billed flats owe in all, arrears included; null until the bills have loaded.
  final double? totalDue;
  const _Header({required this.cycle, this.totalDue});

  @override
  Widget build(BuildContext context) {
    return Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
      Text(
        '${formatBillDate(cycle.cycleStart)} – ${formatBillDate(cycle.cycleEnd)} · Due ${formatBillDate(cycle.dueDate)}',
        style: TextStyle(color: AppTheme.textSecondary, fontSize: 13),
      ),
      if (cycle.isFinalized) ...[
        const SizedBox(height: 12),
        KpiGrid(cards: [
          KpiCard(icon: Icons.receipt_long_rounded, label: 'Billed',
              value: formatRupees(cycle.totalBilled), color: AppTheme.primary,
              note: '${cycle.billsCount} flats'),
          KpiCard(icon: Icons.account_balance_wallet_rounded, label: 'Collected',
              value: formatRupees(cycle.totalCollected), color: AppTheme.success,
              note: '${cycle.paidCount} fully paid'),
          KpiCard(icon: Icons.pending_actions_rounded, label: 'Outstanding',
              value: formatRupees(cycle.totalOutstanding), color: AppTheme.warning,
              note: totalDue == null
                  ? null
                  : context.trf('With arrears: {amount}', {'amount': formatRupees(totalDue!.toStringAsFixed(2))})),
          KpiCard(icon: Icons.warning_amber_rounded, label: 'Overdue',
              value: '${cycle.overdueCount}', color: AppTheme.error, note: 'flats past due'),
        ]),
      ],
    ]);
  }
}

/// One bill row — shared by the society's cycle view (showFlat) and the
/// resident's My Bills list (shows the cycle name instead).
class BillTile extends StatelessWidget {
  final MaintenanceBill bill;
  final bool showFlat;
  final VoidCallback onTap;

  /// An extra line under the bill number (for a resident: "Overdue by 4 days", "Due in 3 days", what is paid so far).
  final String? note;
  final Color? noteColor;
  const BillTile({super.key, required this.bill, required this.onTap, this.showFlat = false, this.note, this.noteColor});

  @override
  Widget build(BuildContext context) {
    final status = bill.displayStatus;
    final color = kToneColors[billStatusTone(status)]!.foreground;
    final title = showFlat ? bill.flatLabel : (bill.cycleName ?? bill.invoiceNumber);
    final subtitle = showFlat
        ? [if (bill.residentName != null) bill.residentName!, bill.invoiceNumber].join(' · ')
        : '${bill.invoiceNumber} · Due ${formatBillDate(bill.dueDate)}';
    final showBalance = !bill.isPaid && !bill.isCancelled && amountOf(bill.outstanding) > 0;

    return Card(
      margin: const EdgeInsets.only(bottom: 10),
      child: ListTile(
        onTap: onTap,
        title: Text(title, style: const TextStyle(fontWeight: FontWeight.w600)),
        subtitle: note == null
            ? Text(subtitle, maxLines: 2, overflow: TextOverflow.ellipsis)
            : Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                Text(subtitle, maxLines: 2, overflow: TextOverflow.ellipsis),
                const SizedBox(height: 2),
                Text(note!,
                    style: TextStyle(fontSize: 12, fontWeight: FontWeight.w600, color: noteColor ?? AppTheme.textSecondary)),
              ]),
        trailing: Column(
          mainAxisAlignment: MainAxisAlignment.center,
          crossAxisAlignment: CrossAxisAlignment.end,
          children: [
            // What is still to pay says "due"; a settled or cancelled bill shows what it was for.
            Text(
              showBalance ? '${formatRupees(bill.outstanding)} due' : formatRupees(bill.totalAmount),
              style: const TextStyle(fontWeight: FontWeight.w700),
            ),
            const SizedBox(height: 4),
            Text(billStatusLabel(status),
                style: TextStyle(fontSize: 11, fontWeight: FontWeight.w600, color: color)),
          ],
        ),
      ),
    );
  }
}

/// The tone of a bill's status when it is written as text: the bright status colours are too faint for words
/// (green 2.2:1, red 3.6:1 on white), the tone colours are not. [billStatusColor] stays for fills and pills.
AppTone billStatusTone(String status) => switch (status) {
      'paid' => AppTone.success,
      'overdue' => AppTone.danger,
      'partially_paid' => AppTone.warning,
      'issued' => AppTone.info,
      _ => AppTone.neutral,
    };

Color billStatusColor(String status) => switch (status) {
      'paid' => AppTheme.success,
      'overdue' => AppTheme.error,
      'partially_paid' => AppTheme.warning,
      'issued' => AppTheme.primary,
      _ => AppTheme.textSecondary,
    };


/// Correct a cycle's name and period: ask, send, refresh the lists. True when it was changed.
Future<bool> editBillingCycle(BuildContext context, WidgetRef ref, String societyId, BillingCycle cycle) async {
  final result = await showDialog<({String name, DateTime start, DateTime end})>(
    context: context,
    builder: (_) => _EditCycleDialog(cycle: cycle),
  );
  if (result == null || !context.mounted) return false;
  final sameDates = result.start == cycle.cycleStart && result.end == cycle.cycleEnd;
  final sameName = result.name == cycle.name;
  if (sameDates && sameName) return false;
  try {
    final r = await ref.read(maintenanceBillingApiProvider).updateCycle(
          cycle.id,
          name: sameName ? null : result.name,
          cycleStart: sameDates ? null : result.start,
          cycleEnd: sameDates ? null : result.end,
        );
    invalidateCycle(ref, societyId, cycle.id);
    if (context.mounted) {
      AppToast.success(context,
          sameDates ? 'Cycle renamed' : 'Cycle updated: ${r.billsMoved} bill${r.billsMoved == 1 ? '' : 's'} moved to the new period');
    }
    return true;
  } catch (e) {
    invalidateCycle(ref, societyId, cycle.id);       // the server may have done it even if the answer was lost
    if (context.mounted) showErrorToast(context, e);
    return false;
  }
}

/// Name and period of a cycle, to correct them.
class _EditCycleDialog extends StatefulWidget {
  final BillingCycle cycle;
  const _EditCycleDialog({required this.cycle});

  @override
  State<_EditCycleDialog> createState() => _EditCycleDialogState();
}

class _EditCycleDialogState extends State<_EditCycleDialog> {
  late final TextEditingController _name = TextEditingController(text: widget.cycle.name);
  late DateTime _start = widget.cycle.cycleStart;
  late DateTime _end = widget.cycle.cycleEnd;

  @override
  void dispose() {
    _name.dispose();
    super.dispose();
  }

  Future<void> _pick(bool start) async {
    final picked = await showDatePicker(
      context: context,
      helpText: start ? 'Cycle starts on' : 'Cycle ends on',
      initialDate: start ? _start : _end,
      firstDate: DateTime(2020),
      lastDate: DateTime(DateTime.now().year + 2, 12, 31),
    );
    if (picked != null) setState(() => start ? _start = picked : _end = picked);
  }

  @override
  Widget build(BuildContext context) {
    final bad = _end.isBefore(_start) || _name.text.trim().isEmpty;
    return AlertDialog(
      title: const Text('Correct this cycle'),
      content: SingleChildScrollView(
        child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.start, children: [
          TextField(
            key: const Key('cycle-edit-name'),
            controller: _name,
            decoration: const InputDecoration(labelText: 'Cycle name'),
            onChanged: (_) => setState(() {}),
          ),
          const SizedBox(height: 12),
          Row(children: [
            Expanded(
              child: OutlinedButton(
                key: const Key('cycle-edit-start'),
                onPressed: () => _pick(true),
                child: Text('From ${formatBillDate(_start)}'),
              ),
            ),
            const SizedBox(width: 8),
            Expanded(
              child: OutlinedButton(
                key: const Key('cycle-edit-end'),
                onPressed: () => _pick(false),
                child: Text('To ${formatBillDate(_end)}'),
              ),
            ),
          ]),
          const SizedBox(height: 12),
          Text(
            'Changing the period moves the period of every bill of this cycle with it, so the next cycle bills from the '
            'day after it ends. Amounts, bill dates and due dates stay as they are. A cycle with bills not yet issued '
            'keeps its dates until those are made again.',
            style: TextStyle(fontSize: 12, color: AppTheme.textSecondary),
          ),
        ]),
      ),
      actions: [
        TextButton(onPressed: () => Navigator.pop(context), child: const Text('Cancel')),
        ElevatedButton(
          key: const Key('cycle-edit-save'),
          onPressed: bad ? null : () => Navigator.pop(context, (name: _name.text.trim(), start: _start, end: _end)),
          child: const Text('Save'),
        ),
      ],
    );
  }
}
