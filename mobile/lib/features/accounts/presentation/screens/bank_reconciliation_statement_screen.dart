import 'dart:io';
import 'dart:typed_data';

import 'package:file_picker/file_picker.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:ar_society_app/core/api/api_client.dart';
import 'package:ar_society_app/core/l10n/app_locale.dart';
import 'package:ar_society_app/core/layout/app_sheet.dart';
import 'package:ar_society_app/core/motion/loading.dart';
import 'package:ar_society_app/core/theme/app_theme.dart';
import 'package:ar_society_app/features/accounts/data/accounts_api.dart'
    show LedgerAccount, formatAccountsDate, formatInr;
import 'package:ar_society_app/features/accounts/data/bank_reconciliation_api.dart';
import 'package:ar_society_app/features/accounts/data/more_registers_api.dart' show MoreRegister;
import 'package:ar_society_app/features/accounts/presentation/providers/accounts_providers.dart';
import 'package:ar_society_app/features/accounts/presentation/providers/bank_reconciliation_providers.dart';
import 'package:ar_society_app/features/accounts/presentation/widgets/accounts_widgets.dart' show deliverPdf;
import 'package:ar_society_app/features/accounts/presentation/widgets/register_widgets.dart' show RegisterTotals;
import 'package:ar_society_app/features/auth/presentation/providers/auth_provider.dart';
import 'package:ar_society_app/features/vendor/presentation/widgets/procurement_widgets.dart' show askReason;
import 'package:ar_society_app/shared/utils/file_saver.dart' show saveFileBytes;
import 'package:ar_society_app/shared/widgets/app_data_table.dart' show StatusPill;
import 'package:ar_society_app/shared/widgets/app_form.dart';
import 'package:ar_society_app/shared/widgets/app_widgets.dart';

/// The two sides are told apart by colour everywhere they appear: the society's own entries (the books) are blue, the
/// bank's statement rows are purple. Money in keeps its green amount on either side.
final _appColor = AppTheme.primary;
final _appSoft = AppTheme.primarySoft;
final _bankColor = AppTheme.secondary;
Color get _bankSoft => AppTheme.isDeck ? const Color(0xFF1C1A3A) : const Color(0xFFEFEEFB);

/// Which lines each Receipts / Payments tab lists.
enum _View { pending, cleared, all }

/// The reports the bank is tallied with: (kind, title, what it shows).
const _reports = [
  ('brs', 'Bank Reconciliation Statement', 'Books balance, cheques not presented, deposits not credited, bank balance'),
  ('uncleared', 'Uncleared items', 'Cheques not presented and deposits not credited, oldest first, with their age'),
  ('bank-only', 'Bank entries not in books', 'Charges, interest and direct credits to record in the books'),
  ('monthly', 'Monthly bank tally', 'Each month: books and bank side by side, and whether it tallies'),
];

/// The treasurer's bank reconciliation, kept simple: one row of actions (Upload bank statement, Auto reconcile, Start
/// over) and three tabs.
///
///  * **Bank Receipts** — receipts in the books next to the credits in the bank statement.
///  * **Bank Payments** — payments in the books next to the debits in the bank statement.
///    Each shows *Pending* (not yet cleared / matched), *Cleared* or *All*, with a search box on each side. Tick an
///    entry and the bank row it belongs to and *Match*; or tick entries alone and *Mark cleared* with the bank's date.
///  * **BRS Summary** — the Bank Reconciliation Statement as on a date, checked against the bank statement's balance,
///    the bank's own items still to record, and the reports to tally the bank with (PDF and Excel).
class BankReconciliationStatementScreen extends ConsumerStatefulWidget {
  const BankReconciliationStatementScreen({super.key});

  @override
  ConsumerState<BankReconciliationStatementScreen> createState() => _BankReconciliationStatementScreenState();
}

class _BankReconciliationStatementScreenState extends ConsumerState<BankReconciliationStatementScreen> {
  String? _accountId;
  DateTime _asOn = DateTime.now();
  // until a date is picked, the screen follows the last statement's date
  bool _asOnChosen = false;
  // lines of the books and rows of the bank statement ticked by hand
  final _pickedEntries = <String>{};
  final _pickedRows = <String>{};
  // one search box on each side of each tab (receipts: true, payments: false)
  final _entrySearch = <bool, String>{};
  final _rowSearch = <bool, String>{};
  _View _view = _View.pending;
  bool _busy = false;

  BrsKey _brsKey(String societyId) => (societyId: societyId, accountId: _accountId, asOn: _asOn);
  BrsAccountKey _acctKey(String societyId) => (societyId: societyId, accountId: _accountId);

  /// Everything a clearing or a match can change.
  void _refresh(String societyId) {
    ref.invalidate(bankReconciliationProvider);
    ref.invalidate(clearedLinesProvider);
    ref.invalidate(statementRowsProvider);
    ref.invalidate(rowSuggestionsProvider);
    setState(() {
      _pickedEntries.clear();
      _pickedRows.clear();
    });
  }

  Future<void> _run(String societyId, Future<String> Function() action) async {
    setState(() => _busy = true);
    try {
      final message = await action();
      _refresh(societyId);
      if (mounted) AppToast.success(context, message);
    } catch (e) {
      if (mounted) showErrorToast(context, e);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _pickAsOn() async {
    final d = await showDatePicker(
        context: context, initialDate: _asOn, firstDate: DateTime(DateTime.now().year - 5), lastDate: DateTime.now());
    if (d != null) {
      setState(() {
        _asOn = d;
        _asOnChosen = true;
        _pickedEntries.clear();
        _pickedRows.clear();
      });
    }
  }

  /// Opens the screen on the day the bank's last statement closed, where its balance is checked.
  void _followLastStatement(String societyId) {
    final key = _brsKey(societyId);
    final on = ref.watch(bankReconciliationProvider(key)).valueOrNull?.latestStatementAsOn;
    if (on == null || DateUtils.isSameDay(on, _asOn) || on.isAfter(DateTime.now())) return;
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (mounted && !_asOnChosen) setState(() => _asOn = on);
    });
  }

  /// Marks the ticked entries as cleared on the day the bank cleared them (not before the latest voucher date).
  Future<void> _clearPicked(String societyId, List<BrsLine> lines) async {
    if (lines.isEmpty) return;
    final earliest = lines.map((l) => l.date).reduce((a, c) => a.isAfter(c) ? a : c);
    final today = DateTime.now();
    final on = await showDatePicker(
      context: context,
      helpText: context.tr('Day the bank cleared it'),
      initialDate: today.isBefore(earliest) ? earliest : today,
      firstDate: earliest,
      lastDate: today,
    );
    if (on == null || !mounted) return;
    await _run(societyId, () async {
      final n = await ref.read(bankReconciliationApiProvider).clear(societyId, [for (final l in lines) l.entryId], on);
      return '$n ${n == 1 ? 'entry' : 'entries'} marked as cleared on ${formatAccountsDate(on)}';
    });
  }

  Future<void> _import(String societyId) async {
    final result = await FilePicker.platform
        .pickFiles(type: FileType.custom, allowedExtensions: ['pdf', 'csv'], withData: true);
    final picked = result?.files.single;
    if (picked == null) return;
    final bytes = picked.bytes ?? (picked.path != null ? await File(picked.path!).readAsBytes() : null);
    if (bytes == null) return;
    await _run(societyId, () async {
      final api = ref.read(bankReconciliationApiProvider);
      final imported = await api.importStatement(societyId, bytes: bytes, fileName: picked.name, accountId: _accountId);
      var message = imported.message(formatAccountsDate);
      // reconcile as on the day the statement closes, and match what can only mean one entry of the books
      final on = imported.statementDate;
      if (on != null && mounted) {
        final today = DateTime.now();
        setState(() {
          _asOn = on.isAfter(today) ? today : DateTime(on.year, on.month, on.day);
          _asOnChosen = true;
        });
      }
      if (imported.imported > 0) {
        final r = await api.autoMatch(societyId, accountId: _accountId);
        if (r.matched > 0) message += ' · ${r.matched} matched with your books automatically';
      }
      return message;
    });
  }

  /// The closing balance the bank statement shows on the "as on" day, typed in (a PDF import stores it by itself).
  Future<void> _enterBalance(String societyId, BankReconciliation b) async {
    final accountId = _accountId;
    if (accountId == null) return;
    final c = TextEditingController(text: b.statementBalance?.toStringAsFixed(2) ?? '');
    final value = await showDialog<double>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: Text(ctx.tr('Balance on the bank statement')),
        content: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.start, children: [
          Text('The closing balance the bank\'s statement shows on ${formatAccountsDate(_asOn)}.',
              style: TextStyle(fontSize: 13, color: AppTheme.textSecondary)),
          const SizedBox(height: 12),
          TextField(
            key: const ValueKey('statement-balance-field'),
            controller: c,
            autofocus: true,
            keyboardType: const TextInputType.numberWithOptions(decimal: true),
            decoration: const InputDecoration(prefixText: '₹ '),
          ),
        ]),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx), child: Text(ctx.tr('Cancel'))),
          TextButton(
            onPressed: () {
              final n = double.tryParse(c.text.replaceAll(',', '').trim());
              if (n != null) Navigator.pop(ctx, n);
            },
            child: Text(ctx.tr('Save')),
          ),
        ],
      ),
    );
    if (value == null || !mounted) return;
    await _run(societyId, () async {
      await ref.read(bankReconciliationApiProvider).setStatementBalance(societyId,
          accountId: accountId, asOn: DateTime(_asOn.year, _asOn.month, _asOn.day), balance: value);
      return 'Statement balance saved';
    });
  }

  Future<void> _autoMatch(String societyId) => _run(societyId, () async {
        final r = await ref.read(bankReconciliationApiProvider).autoMatch(societyId, accountId: _accountId);
        final why = [
          if (r.leftNoEntry > 0) '${r.leftNoEntry} with no entry in the books',
          if (r.leftMoreThanOne > 0) '${r.leftMoreThanOne} could be more than one entry',
        ];
        final reasons = why.isEmpty ? '' : ' (${why.join(', ')})';
        return r.matched == 0
            ? 'Nothing could be matched on its own — choose the lines yourself$reasons'
            : '${r.matched} matched on their own${r.leftForAPerson > 0 ? ' · ${r.leftForAPerson} left for you$reasons' : ''}';
      });

  /// Undo every clearing of this bank ledger so the reconciliation can be done again. Nothing is deleted.
  Future<void> _startOver(String societyId) async {
    final api = ref.read(bankReconciliationApiProvider);
    final ResetResult preview;
    try {
      preview = await api.reset(societyId, accountId: _accountId, dryRun: true);
    } catch (e) {
      if (mounted) ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(friendlyErrorMessage(e))));
      return;
    }
    if (!mounted) return;
    if (preview.isEmpty) {
      ScaffoldMessenger.of(context).showSnackBar(const SnackBar(content: Text('Nothing is reconciled yet — nothing to start over')));
      return;
    }
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: Text(ctx.tr('Start the reconciliation over?')),
        content: Text('${preview.lines} cleared line(s) will go back to "not cleared", '
            '${preview.rows} matched bank row(s) will be unmatched'
            '${preview.ignored > 0 ? ' and ${preview.ignored} ignored row(s) brought back' : ''}.\n\n'
            'Nothing is deleted: your vouchers, the imported statement and the balance you typed stay. '
            'Then run Auto reconcile or match by hand again.'),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx, false), child: Text(ctx.tr('Cancel'))),
          TextButton(
              key: const ValueKey('start-over-confirm'),
              onPressed: () => Navigator.pop(ctx, true),
              child: Text(ctx.tr('Start over'))),
        ],
      ),
    );
    if (ok != true) return;
    await _run(societyId, () async {
      final r = await api.reset(societyId, accountId: _accountId);
      return 'Started over: ${r.lines} line(s) and ${r.rows} bank row(s) released';
    });
  }

  @override
  Widget build(BuildContext context) {
    final societyId = ref.watch(currentUserProvider)?.societyId;
    if (societyId == null) return Scaffold(body: Center(child: Text(context.tr('No society context'))));
    final ledgers = ref.watch(ledgersProvider(societyId));
    final banks = (ledgers.valueOrNull ?? const <LedgerAccount>[]).where((l) => l.isBank && l.isActive).toList();
    if (_accountId == null && banks.isNotEmpty) {
      _accountId = (banks.where((l) => l.isDefaultBank).firstOrNull ?? banks.first).id;
    }
    if (!_asOnChosen && _accountId != null) _followLastStatement(societyId);

    return DefaultTabController(
      length: 3,
      child: AppPage(
        title: context.tr('Bank Reconciliation'),
        subtitle: context.tr('Bank receipts and payments against the bank statement'),
        bottom: TabBar(tabs: [
          Tab(key: const ValueKey('tab-receipts'), text: context.tr('Bank Receipts')),
          Tab(key: const ValueKey('tab-payments'), text: context.tr('Bank Payments')),
          Tab(key: const ValueKey('tab-summary'), text: context.tr('BRS Summary')),
        ]),
        actions: [
          IconButton(
              icon: const Icon(Icons.refresh_rounded), tooltip: context.tr('Refresh'), onPressed: () => _refresh(societyId)),
        ],
        body: ledgers.when(
          loading: () => const AppLoader(),
          error: (e, _) =>
              AppErrorState(message: friendlyErrorMessage(e), onRetry: () => ref.invalidate(ledgersProvider(societyId))),
          data: (_) => banks.isEmpty
              ? AppEmptyState(
                  icon: Icons.account_balance_rounded,
                  title: context.tr('No bank account yet'),
                  subtitle: context.tr('Add your bank account as a ledger in the Chart of Accounts, then reconcile it here.'),
                )
              : Column(children: [
                  _controls(banks),
                  _actionBar(societyId),
                  Expanded(
                    child: TabBarView(children: [
                      _sideTab(societyId, receipts: true),
                      _sideTab(societyId, receipts: false),
                      _summaryTab(societyId),
                    ]),
                  ),
                ]),
        ),
      ),
    );
  }

  Widget _controls(List<LedgerAccount> banks) => Padding(
        padding: const EdgeInsets.fromLTRB(16, 12, 16, 4),
        child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Expanded(
            flex: 3,
            child: FormFieldBox(
              label: context.tr('Bank account'),
              child: DropdownButtonFormField<String>(
                key: ValueKey('bank-$_accountId'),
                initialValue: _accountId,
                isExpanded: true,
                items: [
                  for (final b in banks)
                    DropdownMenuItem(value: b.id, child: Text(b.name, overflow: TextOverflow.ellipsis))
                ],
                onChanged: (v) => setState(() {
                  _accountId = v;
                  _asOn = DateTime.now();
                  _asOnChosen = false;
                  _pickedEntries.clear();
                  _pickedRows.clear();
                }),
              ),
            ),
          ),
          const SizedBox(width: 12),
          Expanded(
            flex: 2,
            child: FormFieldBox(
              label: context.tr('As on'),
              child: FormDateField(value: _asOn, hint: context.tr('Pick a date'), format: formatAccountsDate, onTap: _pickAsOn),
            ),
          ),
        ]),
      );

  /// The only actions of the screen, in the order they are done: upload the statement, reconcile automatically,
  /// and (if a reconciliation went wrong) start over.
  Widget _actionBar(String societyId) => Padding(
        padding: const EdgeInsets.fromLTRB(16, 4, 16, 4),
        child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          Wrap(spacing: 8, runSpacing: 6, children: [
            FilledButton.tonalIcon(
              key: const ValueKey('upload-statement'),
              onPressed: _busy ? null : () => _import(societyId),
              icon: const Icon(Icons.upload_file_rounded, size: 18),
              label: Text(context.tr('Upload bank statement')),
            ),
            FilledButton.icon(
              key: const ValueKey('auto-reconcile'),
              onPressed: _busy ? null : () => _autoMatch(societyId),
              icon: const Icon(Icons.auto_fix_high_rounded, size: 18),
              label: Text(context.tr('Auto reconcile')),
            ),
            OutlinedButton.icon(
              key: const ValueKey('start-over'),
              onPressed: _busy ? null : () => _startOver(societyId),
              icon: const Icon(Icons.restart_alt_rounded, size: 18),
              label: Text(context.tr('Start over')),
            ),
          ]),
          const SizedBox(height: 4),
          Text(
              context.tr('Auto reconcile matches the same amount on the same side when the cheque no. / UTR or the '
                  'payer\'s name agrees, or when only one entry is possible within 3 days. The rest you match by hand.'),
              key: const ValueKey('auto-reconcile-hint'),
              style: TextStyle(fontSize: 11.5, color: AppTheme.textSecondary)),
        ]),
      );

  // ── Bank Receipts / Bank Payments ──────────────────────────────────────────

  bool _hit(String? search, List<String?> parts, double amount) {
    final q = (search ?? '').trim().toLowerCase();
    if (q.isEmpty) return true;
    return parts.any((p) => (p ?? '').toLowerCase().contains(q)) || amount.toStringAsFixed(2).contains(q);
  }

  Widget _sideTab(String societyId, {required bool receipts}) {
    final brs = ref.watch(bankReconciliationProvider(_brsKey(societyId)));
    final rowsA = ref.watch(statementRowsProvider(_acctKey(societyId)));
    final clearedA = _view == _View.pending
        ? const AsyncData<List<BrsLine>>([])
        : ref.watch(clearedLinesProvider(_acctKey(societyId)));
    final failure = brs.error ?? rowsA.error ?? clearedA.error;
    if (failure != null) {
      return AppErrorState(
          message: friendlyErrorMessage(failure),
          onRetry: () {
            ref.invalidate(bankReconciliationProvider(_brsKey(societyId)));
            ref.invalidate(statementRowsProvider(_acctKey(societyId)));
            ref.invalidate(clearedLinesProvider(_acctKey(societyId)));
          });
    }
    final b = brs.valueOrNull;
    final all = rowsA.valueOrNull;
    final clearedLines = clearedA.valueOrNull;
    if (b == null || all == null || clearedLines == null) return const AppLoader();

    final pendingEntries = [...(receipts ? b.depositsNotCleared : b.paymentsNotCleared)]
      ..sort((a, c) => a.date.compareTo(c.date));
    final clearedEntries = clearedLines.where((l) => l.isDeposit == receipts).toList();
    final bankRows = all
        .where((r) => (r.bankAccountId == null || r.bankAccountId == _accountId) && r.isCredit == receipts)
        .toList()
      ..sort((a, c) => a.txnDate.compareTo(c.txnDate));
    final pendingRows = bankRows.where((r) => r.isUnmatched).toList();
    final doneRows = bankRows.where((r) => !r.isUnmatched).toList();

    final entries = switch (_view) {
      _View.pending => pendingEntries,
      _View.cleared => clearedEntries,
      _View.all => [...pendingEntries, ...clearedEntries],
    };
    final rows = switch (_view) {
      _View.pending => pendingRows,
      _View.cleared => doneRows,
      _View.all => bankRows,
    };
    final shownEntries = entries
        .where((l) => _hit(_entrySearch[receipts], [l.voucherNumber, l.party, l.narration, l.reference], l.amount))
        .toList();
    final shownRows =
        rows.where((r) => _hit(_rowSearch[receipts], [r.description, r.reference], r.amount)).toList();
    final pendingIds = {for (final l in pendingEntries) l.entryId};

    final entriesPanel = _GridPanel(
      title: context.tr(receipts ? 'Receipts in our books' : 'Payments in our books'),
      subtitle: context.tr('From your books'),
      search: TextField(
        key: ValueKey('entry-search-${receipts ? 'receipts' : 'payments'}'),
        decoration: InputDecoration(
            hintText: context.tr('Search: amount, voucher, name, cheque no.'),
            prefixIcon: const Icon(Icons.search_rounded),
            isDense: true),
        onChanged: (v) => setState(() => _entrySearch[receipts] = v),
      ),
      icon: Icons.menu_book_rounded,
      accent: _appColor,
      soft: _appSoft,
      count: entries.length,
      empty: context.tr(_view == _View.cleared ? 'Nothing cleared in the last 90 days' : 'Nothing waiting: every entry is cleared'),
      children: [
        for (final l in shownEntries)
          pendingIds.contains(l.entryId) ? _pendingEntryTile(l) : _clearedEntryTile(societyId, l),
      ],
    );
    final rowsPanel = _GridPanel(
      title: context.tr(receipts ? 'Credits in the bank statement' : 'Debits in the bank statement'),
      subtitle: context.tr('From the bank statement'),
      search: TextField(
        key: ValueKey('row-search-${receipts ? 'receipts' : 'payments'}'),
        decoration: InputDecoration(
            hintText: context.tr('Search: amount, description, UTR'),
            prefixIcon: const Icon(Icons.search_rounded),
            isDense: true),
        onChanged: (v) => setState(() => _rowSearch[receipts] = v),
      ),
      icon: Icons.account_balance_rounded,
      accent: _bankColor,
      soft: _bankSoft,
      count: rows.length,
      empty: context.tr(_view == _View.cleared ? 'No bank row matched yet' : 'No bank rows waiting: upload the bank statement'),
      children: [
        for (final r in shownRows) r.isUnmatched ? _pendingRowTile(societyId, r) : _doneRowTile(societyId, r),
      ],
    );
    return Column(children: [
      _viewChips(pendingEntries.length + pendingRows.length),
      Expanded(
        child: Padding(
          padding: const EdgeInsets.symmetric(horizontal: 12),
          child: LayoutBuilder(
            builder: (_, c) => c.maxWidth >= 720
                ? Row(children: [Expanded(child: entriesPanel), const SizedBox(width: 8), Expanded(child: rowsPanel)])
                : Column(children: [Expanded(child: entriesPanel), const SizedBox(height: 8), Expanded(child: rowsPanel)]),
          ),
        ),
      ),
      if (_view != _View.cleared) _matchBar(societyId, pendingEntries, pendingRows),
    ]);
  }

  Widget _viewChips(int pending) => Padding(
        padding: const EdgeInsets.fromLTRB(16, 6, 16, 6),
        child: Wrap(spacing: 8, children: [
          for (final (value, label) in [
            (_View.pending, '${context.tr('Pending')} ($pending)'),
            (_View.cleared, context.tr('Cleared')),
            (_View.all, context.tr('All')),
          ])
            ChoiceChip(
              key: ValueKey('view-${value.name}'),
              label: Text(label, style: const TextStyle(fontSize: 12.5)),
              selected: _view == value,
              onSelected: (_) => setState(() {
                _view = value;
                _pickedEntries.clear();
                _pickedRows.clear();
              }),
            ),
        ]),
      );

  Widget _pendingEntryTile(BrsLine l) => CheckboxListTile(
        key: ValueKey('match-entry-${l.entryId}'),
        dense: true,
        activeColor: _appColor,
        value: _pickedEntries.contains(l.entryId),
        onChanged: (v) => setState(() => v == true ? _pickedEntries.add(l.entryId) : _pickedEntries.remove(l.entryId)),
        controlAffinity: ListTileControlAffinity.leading,
        title: Text('${l.voucherNumber}${l.party == null ? '' : ' · ${l.party}'}',
            maxLines: 1, overflow: TextOverflow.ellipsis, style: const TextStyle(fontWeight: FontWeight.w600)),
        subtitle: Text(
            [
              formatAccountsDate(l.date),
              if ((l.reference ?? '').isNotEmpty) l.reference!,
              if (l.daysPending > 0) '${l.daysPending} days',
              if ((l.narration ?? '').isNotEmpty) l.narration!,
            ].join(' · '),
            maxLines: 2,
            overflow: TextOverflow.ellipsis),
        secondary: Text(formatInr(l.amount),
            style: TextStyle(fontWeight: FontWeight.w700, color: l.isDeposit ? AppTheme.success : AppTheme.textPrimary)),
      );

  Widget _clearedEntryTile(String societyId, BrsLine l) => ListTile(
        key: ValueKey('cleared-${l.entryId}'),
        dense: true,
        title: Text('${l.voucherNumber}${l.party == null ? '' : ' · ${l.party}'}',
            maxLines: 1, overflow: TextOverflow.ellipsis, style: const TextStyle(fontWeight: FontWeight.w600)),
        subtitle: Text('${formatInr(l.amount)} · ${context.tr('Cleared')} '
            '${l.clearedDate == null ? '' : formatAccountsDate(l.clearedDate!)}'),
        trailing: TextButton(
          key: ValueKey('undo-${l.entryId}'),
          style: TextButton.styleFrom(foregroundColor: _appColor),
          onPressed: _busy
              ? null
              : () => _run(societyId, () async {
                    await ref.read(bankReconciliationApiProvider).unclear(societyId, [l.entryId]);
                    return '${l.voucherNumber} is not cleared again';
                  }),
          child: Text(context.tr('Undo')),
        ),
      );

  Widget _pendingRowTile(String societyId, StatementRow r) => CheckboxListTile(
        key: ValueKey('match-row-${r.id}'),
        dense: true,
        activeColor: _bankColor,
        value: _pickedRows.contains(r.id),
        onChanged: (v) => setState(() => v == true ? _pickedRows.add(r.id) : _pickedRows.remove(r.id)),
        controlAffinity: ListTileControlAffinity.leading,
        title: Text(r.description, maxLines: 2, overflow: TextOverflow.ellipsis),
        subtitle: Text([formatAccountsDate(r.txnDate), if ((r.reference ?? '').isNotEmpty) r.reference!].join(' · ')),
        secondary: Row(mainAxisSize: MainAxisSize.min, children: [
          Text(formatInr(r.amount),
              style: TextStyle(fontWeight: FontWeight.w700, color: r.isCredit ? AppTheme.success : AppTheme.textPrimary)),
          IconButton(
            key: ValueKey('row-open-${r.id}'),
            tooltip: context.tr('Find the entry, or record it in the books'),
            icon: const Icon(Icons.more_horiz_rounded),
            onPressed: () => _openRow(societyId, r),
          ),
        ]),
      );

  Widget _doneRowTile(String societyId, StatementRow r) => ListTile(
        key: ValueKey('row-${r.id}'),
        dense: true,
        onTap: () => _openRow(societyId, r),
        title: Text(r.description, maxLines: 2, overflow: TextOverflow.ellipsis),
        subtitle: Text([formatAccountsDate(r.txnDate), if ((r.reference ?? '').isNotEmpty) r.reference!].join(' · ')),
        trailing: Column(mainAxisAlignment: MainAxisAlignment.center, crossAxisAlignment: CrossAxisAlignment.end, children: [
          Text(formatInr(r.amount), style: const TextStyle(fontWeight: FontWeight.w700)),
          const SizedBox(height: 2),
          StatusPill(context.tr(r.isMatched ? 'Matched' : 'Ignored'), r.isMatched ? AppTheme.success : AppTheme.textSecondary),
        ]),
      );

  /// The totals of what is ticked on each side: *Match* once they agree, or *Mark cleared* for entries alone.
  Widget _matchBar(String societyId, List<BrsLine> entries, List<StatementRow> rows) {
    final selE = entries.where((l) => _pickedEntries.contains(l.entryId)).toList();
    final selR = rows.where((r) => _pickedRows.contains(r.id)).toList();
    int cents(double v) => (v * 100).round();
    final eTotal = selE.fold<int>(0, (s, l) => s + cents(l.amount));
    final rTotal = selR.fold<int>(0, (s, r) => s + cents(r.amount));
    final clearOnly = selE.isNotEmpty && selR.isEmpty;
    String? problem;
    if (selE.isEmpty && selR.isEmpty) {
      problem = context.tr('Tick an entry and the bank row it belongs to, then Match.');
    } else if (clearOnly) {
      problem = context.tr('No bank row ticked: Mark cleared with the bank\'s date, or tick the bank row too.');
    } else if (selE.isEmpty) {
      problem = context.tr('Tick the entry in your books that this bank row belongs to.');
    } else if (selE.length > 1 && selR.length > 1) {
      problem = context.tr('Match one bank row to several entries, or several bank rows to one entry.');
    } else if (eTotal != rTotal) {
      problem = context.trf('The totals differ by {amount}.', {'amount': formatInr((eTotal - rTotal).abs() / 100)});
    }
    final ok = problem == null;
    return Material(
      elevation: 8,
      color: AppTheme.cardBg,
      child: SafeArea(
        top: false,
        child: Padding(
          padding: const EdgeInsets.fromLTRB(16, 10, 16, 10),
          child: Row(children: [
            Expanded(
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                Text.rich(
                  TextSpan(children: [
                    TextSpan(
                        text: '${context.tr('Books')} ${selE.length} · ${formatInr(eTotal / 100)}',
                        style: TextStyle(color: _appColor)),
                    const TextSpan(text: '    '),
                    TextSpan(
                        text: '${context.tr('Bank')} ${selR.length} · ${formatInr(rTotal / 100)}',
                        style: TextStyle(color: _bankColor)),
                  ]),
                  key: const ValueKey('match-totals'),
                  style: const TextStyle(fontSize: 13, fontWeight: FontWeight.w600),
                ),
                const SizedBox(height: 2),
                Text(problem ?? context.tr('Totals agree: ready to match.'),
                    key: const ValueKey('match-hint'),
                    style: TextStyle(fontSize: 12, color: ok ? AppTheme.success : AppTheme.textSecondary)),
              ]),
            ),
            const SizedBox(width: 12),
            if (clearOnly)
              FilledButton(
                key: const ValueKey('mark-cleared'),
                onPressed: _busy ? null : () => _clearPicked(societyId, selE),
                child: Text(context.tr('Mark cleared')),
              )
            else
              FilledButton(
                key: const ValueKey('match-selected'),
                onPressed: !ok || _busy
                    ? null
                    : () => _run(societyId, () async {
                          await ref.read(bankReconciliationApiProvider).matchSelected(societyId,
                              rowIds: [for (final r in selR) r.id], entryIds: [for (final l in selE) l.entryId]);
                          return '${selE.length} ${selE.length == 1 ? 'entry' : 'entries'} matched with '
                              '${selR.length} bank ${selR.length == 1 ? 'row' : 'rows'}';
                        }),
                child: Text(context.tr('Match')),
              ),
          ]),
        ),
      ),
    );
  }

  // ── BRS Summary ────────────────────────────────────────────────────────────

  Widget _summaryTab(String societyId) {
    final key = _brsKey(societyId);
    return ref.watch(bankReconciliationProvider(key)).when(
          loading: () => const AppLoader(),
          error: (e, _) =>
              AppErrorState(message: friendlyErrorMessage(e), onRetry: () => ref.invalidate(bankReconciliationProvider(key))),
          data: (b) => ListView(padding: const EdgeInsets.fromLTRB(16, 8, 16, 24), children: [
            _SummaryCard(b, onEnterBalance: _busy ? null : () => _enterBalance(societyId, b)),
            Align(
              alignment: Alignment.centerLeft,
              child: TextButton.icon(
                key: const ValueKey('opening-items'),
                onPressed: _accountId == null ? null : () => _openOpeningItems(societyId),
                icon: const Icon(Icons.history_edu_rounded, size: 18),
                label: Text(context.tr('Opening uncleared items')),
              ),
            ),
            if (b.isFullyCleared)
              Padding(
                padding: const EdgeInsets.only(top: 4),
                child: AppEmptyState(
                  icon: Icons.check_circle_outline_rounded,
                  title: context.tr('Everything is cleared'),
                  subtitle: context.tr('Every payment and deposit up to this date has been through the bank.'),
                ),
              ),
            if (b.bankOnlyRows.isNotEmpty)
              Padding(
                padding: const EdgeInsets.only(top: 14),
                child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                  // rows of the bank statement: the bank colour (purple)
                  Text(context.tr('In the bank, not in your books'),
                      style: TextStyle(fontSize: 15, fontWeight: FontWeight.w700, color: _bankColor)),
                  const SizedBox(height: 2),
                  Text(
                      context.tr('Charges, interest or credits the bank made on its own. Tap one to record it in the '
                          'books, or to match it to an entry.'),
                      style: TextStyle(fontSize: 12, color: AppTheme.textSecondary)),
                  const SizedBox(height: 8),
                  for (final r in b.bankOnlyRows) _RowTile(row: r, onTap: () => _openRow(societyId, r)),
                ]),
              ),
            const SizedBox(height: 18),
            Text(context.tr('Reports to tally the bank'),
                style: const TextStyle(fontSize: 15, fontWeight: FontWeight.w700)),
            const SizedBox(height: 2),
            Text(context.trf('As on {date}, for {bank}', {'date': formatAccountsDate(_asOn), 'bank': b.accountName}),
                style: TextStyle(fontSize: 12, color: AppTheme.textSecondary)),
            const SizedBox(height: 8),
            for (final (kind, title, hint) in _reports) _reportTile(societyId, kind, context.tr(title), context.tr(hint)),
          ]),
        );
  }

  Widget _reportTile(String societyId, String kind, String title, String hint) {
    final api = ref.read(bankReconciliationApiProvider);
    final accountId = _accountId;
    final asOn = _asOn;
    final name = '${title.replaceAll(' ', '-')}-${formatAccountsDate(asOn).replaceAll(' ', '-')}';
    return Card(
      margin: const EdgeInsets.only(bottom: 8),
      child: ListTile(
        key: ValueKey('report-$kind'),
        leading: Icon(kind == 'monthly' ? Icons.calendar_month_rounded : Icons.description_rounded, color: _appColor),
        title: Text(title, style: const TextStyle(fontWeight: FontWeight.w600)),
        subtitle: Text(hint, style: const TextStyle(fontSize: 12)),
        onTap: () => showAppSheet(
            context: context,
            fullScreen: true,
            builder: (_) => _ReportSheet(
                load: () => api.report(societyId, kind, accountId: accountId, asOn: asOn),
                pdf: () => api.reportFile(societyId, kind, 'pdf', accountId: accountId, asOn: asOn),
                xlsx: () => api.reportFile(societyId, kind, 'xlsx', accountId: accountId, asOn: asOn),
                fileName: name)),
        trailing: Row(mainAxisSize: MainAxisSize.min, children: [
          IconButton(
            key: ValueKey('report-pdf-$kind'),
            tooltip: context.tr('Download PDF'),
            icon: const Icon(Icons.picture_as_pdf_rounded),
            onPressed: () => _download(() => api.reportFile(societyId, kind, 'pdf', accountId: accountId, asOn: asOn),
                '$name.pdf', pdf: true),
          ),
          IconButton(
            key: ValueKey('report-xlsx-$kind'),
            tooltip: context.tr('Download Excel'),
            icon: const Icon(Icons.table_chart_rounded),
            onPressed: () => _download(() => api.reportFile(societyId, kind, 'xlsx', accountId: accountId, asOn: asOn),
                '$name.xlsx', pdf: false),
          ),
        ]),
      ),
    );
  }

  Future<void> _download(Future<Uint8List> Function() load, String fileName, {required bool pdf}) =>
      _saveReport(context, load, fileName, pdf: pdf);

  /// Cheques and deposits from before the books started in the app that the bank had not cleared by then.
  Future<void> _openOpeningItems(String societyId) async {
    final accountId = _accountId;
    if (accountId == null) return;
    await showAppSheet(context: context, fullScreen: true, builder: (_) => _OpeningItemsSheet(societyId: societyId, accountId: accountId));
    if (mounted) _refresh(societyId);
  }

  Future<void> _openRow(String societyId, StatementRow row) async {
    if (row.isUnmatched) {
      await showAppSheet(
        context: context,
        fullScreen: true,
        builder: (_) => _RowSheet(societyId: societyId, row: row, onChanged: () => _refresh(societyId)),
      );
      return;
    }
    if (row.isMatched && row.matchedEntryId != null) {
      final back = await showDialog<bool>(
        context: context,
        builder: (ctx) => AlertDialog(
          title: Text(ctx.tr('Matched to the books')),
          content: Text(ctx.tr('Take the match back? The entry goes back to pending.')),
          actions: [
            TextButton(onPressed: () => Navigator.pop(ctx, false), child: Text(ctx.tr('Keep'))),
            TextButton(onPressed: () => Navigator.pop(ctx, true), child: Text(ctx.tr('Take back'))),
          ],
        ),
      );
      if (back == true) {
        await _run(societyId, () async {
          await ref.read(bankReconciliationApiProvider).unmatch(societyId, row.id);
          return 'Match taken back';
        });
      }
      return;
    }
    if (!mounted) return;
    await showDialog<void>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: Text(ctx.tr(row.isMatched ? 'Matched' : 'Ignored')),
        content: Text(row.isMatched
            ? 'Linked to resident payment ${row.matchedReceiptNumber ?? ''}. Use Online Payments to review it.'
            : ctx.tr('This row was set aside as not belonging to the books.')),
        actions: [
          if (!row.isMatched)
            TextButton(
              onPressed: () async {
                Navigator.pop(ctx);
                await _run(societyId, () async {
                  await ref.read(bankReconciliationApiProvider).unignore(societyId, row.id);
                  return 'Row brought back — match it or book it';
                });
              },
              child: Text(ctx.tr('Bring back')),
            ),
          TextButton(onPressed: () => Navigator.pop(ctx), child: Text(ctx.tr('Close'))),
        ],
      ),
    );
  }
}

/// Saves a report: the PDF through the app's usual PDF delivery (viewer on the web, save/share elsewhere), the Excel
/// sheet as a file.
Future<void> _saveReport(BuildContext context, Future<Uint8List> Function() load, String fileName,
    {required bool pdf}) async {
  try {
    if (pdf) {
      await deliverPdf(context, load, fileName, share: false);
    } else {
      final bytes = await load();
      final saved = await saveFileBytes(bytes, fileName,
          mimeType: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet');
      if (saved && context.mounted) AppToast.success(context, context.tr('Excel saved'));
    }
  } catch (e) {
    if (context.mounted) showErrorToast(context, e);
  }
}

/// One report on screen: its totals, then a card per row (the columns that have a value), with PDF and Excel.
class _ReportSheet extends StatefulWidget {
  final Future<MoreRegister> Function() load;
  final Future<Uint8List> Function() pdf;
  final Future<Uint8List> Function() xlsx;
  final String fileName;
  const _ReportSheet({required this.load, required this.pdf, required this.xlsx, required this.fileName});

  @override
  State<_ReportSheet> createState() => _ReportSheetState();
}

class _ReportSheetState extends State<_ReportSheet> {
  late Future<MoreRegister> _future = widget.load();

  @override
  Widget build(BuildContext context) {
    final pdf = widget.pdf, xlsx = widget.xlsx, fileName = widget.fileName;
    return FutureBuilder<MoreRegister>(
      future: _future,
      builder: (context, snap) {
        final reg = snap.data;
        return AppSheetFrame(
          title: reg?.title ?? context.tr('Report'),
          subtitle: reg?.subtitle,
          footer: Row(children: [
            Expanded(
              child: OutlinedButton.icon(
                key: const ValueKey('report-sheet-pdf'),
                onPressed: () => _saveReport(context, pdf, '$fileName.pdf', pdf: true),
                icon: const Icon(Icons.picture_as_pdf_rounded, size: 18),
                label: Text(context.tr('PDF')),
              ),
            ),
            const SizedBox(width: 8),
            Expanded(
              child: OutlinedButton.icon(
                key: const ValueKey('report-sheet-xlsx'),
                onPressed: () => _saveReport(context, xlsx, '$fileName.xlsx', pdf: false),
                icon: const Icon(Icons.table_chart_rounded, size: 18),
                label: Text(context.tr('Excel')),
              ),
            ),
          ]),
          child: snap.hasError
              ? AppErrorState(
                  compact: true,
                  message: friendlyErrorMessage(snap.error!),
                  onRetry: () => setState(() => _future = widget.load()))
              : reg == null
                  ? const Padding(padding: EdgeInsets.symmetric(vertical: 24), child: AppLoader())
                  : Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
                      RegisterTotals(figures: reg.totals),
                      const SizedBox(height: 10),
                      for (final row in reg.rows)
                        Card(
                          margin: const EdgeInsets.only(bottom: 6),
                          child: Padding(
                            padding: const EdgeInsets.fromLTRB(12, 8, 12, 8),
                            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                              for (final c in reg.columns)
                                if ((row[c.key] ?? '').isNotEmpty)
                                  Text(c == reg.columns.first || c.key == 'particulars'
                                      ? row[c.key]!
                                      : '${c.label}: ${row[c.key]}',
                                      style: TextStyle(
                                          fontSize: 12.5,
                                          fontWeight: c.key == 'particulars' || c == reg.columns.first
                                              ? FontWeight.w600
                                              : FontWeight.w400)),
                            ]),
                          ),
                        ),
                    ]),
        );
      },
    );
  }
}

/// One side of a Receipts / Payments tab: a titled card with a scrolling list of tick rows.
class _GridPanel extends StatelessWidget {
  /// The grid's own search box (each grid is searched on its own).
  final Widget? search;
  final String title;
  final String subtitle;
  final IconData icon;
  final Color accent;
  final Color soft;
  final int count;
  final String empty;
  final List<Widget> children;
  const _GridPanel({
    required this.title,
    required this.subtitle,
    required this.icon,
    required this.accent,
    required this.soft,
    required this.count,
    required this.empty,
    required this.children,
    this.search,
  });

  @override
  Widget build(BuildContext context) {
    return Card(
      margin: EdgeInsets.zero,
      clipBehavior: Clip.antiAlias,
      shape: RoundedRectangleBorder(
          borderRadius: BorderRadius.circular(12), side: BorderSide(color: accent.withValues(alpha: 0.5))),
      child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        Container(
          color: soft,
          padding: const EdgeInsets.fromLTRB(14, 10, 14, 8),
          child: Row(children: [
            Icon(icon, size: 20, color: accent),
            const SizedBox(width: 8),
            Expanded(
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                Text('$title ($count)', style: TextStyle(fontSize: 14, fontWeight: FontWeight.w700, color: accent)),
                Text(subtitle, style: TextStyle(fontSize: 11.5, color: AppTheme.textSecondary)),
              ]),
            ),
          ]),
        ),
        if (search != null) Container(color: soft, padding: const EdgeInsets.fromLTRB(10, 0, 10, 8), child: search),
        Divider(height: 1, color: accent.withValues(alpha: 0.5)),
        Expanded(
          child: children.isEmpty
              ? Center(
                  child: Padding(
                      padding: const EdgeInsets.all(16),
                      child: Text(empty,
                          textAlign: TextAlign.center,
                          style: TextStyle(fontSize: 12.5, color: AppTheme.textSecondary))))
              : ListView(children: [
                  for (final c in children)
                    DecoratedBox(
                        decoration: BoxDecoration(border: Border(left: BorderSide(color: accent, width: 3))), child: c),
                ]),
        ),
      ]),
    );
  }
}

/// Balance as per the books, plus the payments and less the deposits the bank has not cleared, is the balance the bank
/// statement shows.
class _SummaryCard extends StatelessWidget {
  final BankReconciliation b;
  final VoidCallback? onEnterBalance;
  const _SummaryCard(this.b, {this.onEnterBalance});

  /// The proof: does the balance the bank's statement shows agree with the balance worked out above?
  Widget _check() {
    if (!b.hasStatementBalance) {
      return Padding(
        padding: const EdgeInsets.only(top: 8),
        child: Row(children: [
          Expanded(
              child: Text('Not checked against the bank statement yet — upload it, or enter its closing balance.',
                  style: TextStyle(fontSize: 12, color: AppTheme.textSecondary))),
          TextButton(
              key: const ValueKey('enter-statement-balance'), onPressed: onEnterBalance, child: const Text('Enter balance')),
        ]),
      );
    }
    final (color, soft, icon, text) = switch (b.status) {
      'reconciled' => (
          AppTheme.success,
          AppTheme.successSoft,
          Icons.check_circle_rounded,
          'Reconciled — the books agree with the bank statement.'
        ),
      'bank_items_to_book' => (
          AppTheme.warning,
          AppTheme.warningSoft,
          Icons.pending_rounded,
          (b.difference ?? 0) == 0
              ? 'The balances agree, but the bank\'s own items listed below are not in your books yet. Record them to finish.'
              : 'Differs by ${formatInr((b.difference ?? 0).abs())} — exactly the bank\'s own items. Record the ones listed below in the books to finish.'
        ),
      _ => (
          AppTheme.error,
          AppTheme.errorSoft,
          Icons.error_outline_rounded,
          '${formatInr((b.unexplained ?? 0).abs())} is still unexplained after the bank\'s own items. Check that the whole statement is uploaded and that "As on" is the statement\'s last day.'
        ),
    };
    final hint = b.bankOnlyRows.any((r) => r.matchStatus == 'ignored')
        ? ' Tap a line marked Ignored to bring it back first.'
        : '';
    return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
      const SizedBox(height: 6),
      _row('Balance as per the bank statement', b.statementBalance!),
      Container(
        key: const ValueKey('reconciliation-verdict'),
        margin: const EdgeInsets.only(top: 6),
        padding: const EdgeInsets.all(12),
        decoration: BoxDecoration(color: soft, borderRadius: BorderRadius.circular(10)),
        child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Icon(icon, color: color, size: 20),
          const SizedBox(width: 8),
          Expanded(child: Text('$text$hint', style: const TextStyle(fontSize: 13, height: 1.35))),
        ]),
      ),
      Align(
        alignment: Alignment.centerRight,
        child: TextButton(onPressed: onEnterBalance, child: const Text('Change statement balance')),
      ),
    ]);
  }

  Widget _row(String label, double amount, {bool bold = false, String sign = ''}) => Padding(
        padding: const EdgeInsets.symmetric(vertical: 4),
        child: Row(children: [
          Expanded(child: Text(label, style: TextStyle(fontWeight: bold ? FontWeight.w700 : FontWeight.w400))),
          Text('$sign${formatInr(amount)}', style: TextStyle(fontWeight: bold ? FontWeight.w800 : FontWeight.w500)),
        ]),
      );

  @override
  Widget build(BuildContext context) {
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          Text('${b.accountName} as on ${formatAccountsDate(b.asOn)}',
              style: TextStyle(fontSize: 13, color: AppTheme.textSecondary)),
          const SizedBox(height: 8),
          _row('Balance as per the books', b.balancePerBooks),
          _row('Add: payments not yet cleared', b.paymentsNotClearedTotal, sign: '+ '),
          _row('Less: deposits not yet cleared', b.depositsNotClearedTotal, sign: '− '),
          const Divider(height: 20),
          _row('Balance as per the bank', b.balancePerBank, bold: true),
          const SizedBox(height: 6),
          Text('This should equal the closing balance on the bank\'s statement for the same day.',
              style: TextStyle(fontSize: 12, color: AppTheme.textSecondary)),
          _check(),
        ]),
      ),
    );
  }
}

class _RowTile extends StatelessWidget {
  final StatementRow row;
  final VoidCallback onTap;
  const _RowTile({required this.row, required this.onTap});

  @override
  Widget build(BuildContext context) {
    final color = switch (row.matchStatus) {
      'matched' => AppTheme.success,
      'ignored' => AppTheme.textSecondary,
      _ => AppTheme.warning,
    };
    return Card(
      margin: const EdgeInsets.only(bottom: 8),
      clipBehavior: Clip.antiAlias,
      child: DecoratedBox(
        decoration: BoxDecoration(border: Border(left: BorderSide(color: _bankColor, width: 3))),
        child: ListTile(
        key: ValueKey('row-${row.id}'),
        onTap: onTap,
        leading: Icon(row.isCredit ? Icons.south_west_rounded : Icons.north_east_rounded,
            color: row.isCredit ? AppTheme.success : AppTheme.error),
        title: Text(row.description, maxLines: 2, overflow: TextOverflow.ellipsis),
        subtitle:
            Text('${formatAccountsDate(row.txnDate)}${(row.reference ?? '').isEmpty ? '' : ' · ${row.reference}'}'),
        trailing:
            Column(mainAxisAlignment: MainAxisAlignment.center, crossAxisAlignment: CrossAxisAlignment.end, children: [
          Text('${row.isCredit ? '' : '− '}${formatInr(row.amount)}',
              style: const TextStyle(fontWeight: FontWeight.w700)),
          const SizedBox(height: 4),
          StatusPill(row.matchStatus[0].toUpperCase() + row.matchStatus.substring(1), color),
        ]),
      ),
      ),
    );
  }
}

/// A statement row with the lines of the books it could be. Matching clears that line.
/// The opening uncleared items of one bank ledger: listed (with Remove while not cleared) and added. Once recorded, each
/// is on the statement as a payment or deposit not yet cleared, and is cleared like any line.
class _OpeningItemsSheet extends ConsumerStatefulWidget {
  final String societyId;
  final String accountId;
  const _OpeningItemsSheet({required this.societyId, required this.accountId});

  @override
  ConsumerState<_OpeningItemsSheet> createState() => _OpeningItemsSheetState();
}

class _OpeningItemsSheetState extends ConsumerState<_OpeningItemsSheet> {
  final _amount = TextEditingController();
  final _ref = TextEditingController();
  final _desc = TextEditingController();
  DateTime? _date;
  bool _deposit = false;
  bool _busy = false;

  @override
  void dispose() {
    _amount.dispose();
    _ref.dispose();
    _desc.dispose();
    super.dispose();
  }

  BrsAccountKey get _key => (societyId: widget.societyId, accountId: widget.accountId);

  Future<void> _pickDate() async {
    final now = DateTime.now();
    final d = await showDatePicker(
        context: context, initialDate: _date ?? now, firstDate: DateTime(2000), lastDate: now,
        helpText: _deposit ? 'Day it was deposited' : 'Day the cheque was issued');
    if (d != null) setState(() => _date = d);
  }

  Future<void> _add() async {
    final amount = double.tryParse(_amount.text.replaceAll(',', '').trim());
    if (_date == null || amount == null || amount <= 0) {
      showErrorToast(context, 'Enter the date and an amount more than zero');
      return;
    }
    setState(() => _busy = true);
    try {
      await ref.read(bankReconciliationApiProvider).addOpeningItem(widget.societyId,
          accountId: widget.accountId,
          date: _date!,
          isDeposit: _deposit,
          amount: amount,
          reference: _ref.text,
          description: _desc.text);
      ref.invalidate(openingItemsProvider(_key));
      _amount.clear();
      _ref.clear();
      _desc.clear();
      if (mounted) {
        setState(() => _date = null);
        AppToast.success(context, 'Opening item added');
      }
    } catch (e) {
      if (mounted) showErrorToast(context, e);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _remove(OpeningItem i) async {
    setState(() => _busy = true);
    try {
      await ref.read(bankReconciliationApiProvider).deleteOpeningItem(widget.societyId, i.id);
      ref.invalidate(openingItemsProvider(_key));
    } catch (e) {
      if (mounted) showErrorToast(context, e);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final items = ref.watch(openingItemsProvider(_key));
    return AppSheetFrame(
      title: 'Opening uncleared items',
      subtitle: 'Cheques issued and deposits made before your books started in the app that the bank had not cleared '
          'by then. The opening balance already counts them; until the bank clears them they are on the statement.',
      child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        items.when(
          loading: () => const Padding(padding: EdgeInsets.symmetric(vertical: 16), child: AppLoader()),
          error: (e, _) => AppErrorState(
              compact: true, message: friendlyErrorMessage(e), onRetry: () => ref.invalidate(openingItemsProvider(_key))),
          data: (list) => list.isEmpty
              ? Padding(
                  padding: const EdgeInsets.symmetric(vertical: 8),
                  child: Text('None recorded for this bank.', style: TextStyle(color: AppTheme.textSecondary)))
              : Column(children: [
                  for (final i in list)
                    Card(
                      margin: const EdgeInsets.only(bottom: 8),
                      child: ListTile(
                        key: ValueKey('opening-${i.id}'),
                        title: Text('${i.isDeposit ? 'Deposit' : 'Cheque issued'} ${formatInr(i.amount)}',
                            style: const TextStyle(fontWeight: FontWeight.w600)),
                        subtitle: Text([
                          formatAccountsDate(i.date),
                          if ((i.reference ?? '').isNotEmpty) i.reference!,
                          if ((i.description ?? '').isNotEmpty) i.description!,
                          i.isCleared ? 'cleared ${formatAccountsDate(i.clearedDate!)}' : 'not cleared yet',
                        ].join(' · ')),
                        trailing: i.isCleared
                            ? null
                            : IconButton(
                                key: ValueKey('remove-${i.id}'),
                                tooltip: 'Remove',
                                icon: const Icon(Icons.delete_outline_rounded),
                                onPressed: _busy ? null : () => _remove(i),
                              ),
                      ),
                    ),
                ]),
        ),
        const Divider(height: 24),
        const Text('Add one', style: TextStyle(fontWeight: FontWeight.w700)),
        const SizedBox(height: 8),
        Wrap(spacing: 8, children: [
          ChoiceChip(
            key: const ValueKey('opening-kind-payment'),
            label: const Text('Cheque issued'),
            selected: !_deposit,
            onSelected: (_) => setState(() => _deposit = false),
          ),
          ChoiceChip(
            key: const ValueKey('opening-kind-deposit'),
            label: const Text('Deposit'),
            selected: _deposit,
            onSelected: (_) => setState(() => _deposit = true),
          ),
        ]),
        const SizedBox(height: 8),
        FormFieldBox(
          label: _deposit ? 'Date deposited' : 'Date of the cheque',
          child: FormDateField(
              key: const ValueKey('opening-date'),
              value: _date,
              hint: 'Pick a date',
              format: formatAccountsDate,
              onTap: _pickDate),
        ),
        const SizedBox(height: 8),
        TextField(
          key: const ValueKey('opening-amount'),
          controller: _amount,
          keyboardType: const TextInputType.numberWithOptions(decimal: true),
          decoration: const InputDecoration(labelText: 'Amount', prefixText: '₹ '),
        ),
        const SizedBox(height: 8),
        TextField(
          key: const ValueKey('opening-ref'),
          controller: _ref,
          decoration: const InputDecoration(labelText: 'Cheque no. / reference (helps auto-match)'),
        ),
        const SizedBox(height: 8),
        TextField(
          key: const ValueKey('opening-desc'),
          controller: _desc,
          decoration: const InputDecoration(labelText: 'To / from (optional)'),
        ),
        const SizedBox(height: 12),
        FilledButton(
          key: const ValueKey('opening-add'),
          onPressed: _busy ? null : _add,
          child: const Text('Add opening item'),
        ),
      ]),
    );
  }
}

class _RowSheet extends ConsumerStatefulWidget {
  final String societyId;
  final StatementRow row;
  final VoidCallback onChanged;
  const _RowSheet({required this.societyId, required this.row, required this.onChanged});

  @override
  ConsumerState<_RowSheet> createState() => _RowSheetState();
}

class _RowSheetState extends ConsumerState<_RowSheet> {
  bool _busy = false;

  Future<void> _do(Future<void> Function() action, String done) async {
    setState(() => _busy = true);
    try {
      await action();
      widget.onChanged();
      if (mounted) {
        AppToast.success(context, done);
        Navigator.pop(context);
      }
    } catch (e) {
      if (mounted) showErrorToast(context, e);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final row = widget.row;
    final api = ref.read(bankReconciliationApiProvider);
    final suggestions = ref.watch(rowSuggestionsProvider((societyId: widget.societyId, rowId: row.id)));
    return AppSheetFrame(
      title: '${row.isCredit ? 'Received' : 'Paid'} ${formatInr(row.amount)}',
      subtitle: '${formatAccountsDate(row.txnDate)} · ${row.description}',
      footer: TextButton(
        onPressed: _busy
            ? null
            : () async {
                final reason = await askReason(
                  context,
                  title: 'Ignore this row?',
                  message:
                      'Use this only for a row that is not the society\'s money. Bank charges and interest belong in the books: record them instead. It stays on record.',
                  action: 'Ignore',
                );
                if (reason == null || !mounted) return;
                await _do(() => api.ignore(row.id, reason), 'Row ignored');
              },
        child: const Text('Not in the books — ignore this row'),
      ),
      child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        _suggestionList(suggestions, api, row),
        _BookIt(
          societyId: widget.societyId,
          row: row,
          busy: _busy,
          onBook: (ledgerId) => _do(() => api.book(widget.societyId, row.id, ledgerId), 'Recorded in the books and cleared'),
        ),
      ]),
    );
  }

  Widget _suggestionList(AsyncValue<List<BrsLine>> suggestions, BankReconciliationApi api, StatementRow row) {
    return suggestions.when(
        loading: () => const Padding(padding: EdgeInsets.symmetric(vertical: 24), child: AppLoader()),
        error: (e, _) => AppErrorState(compact: true, message: friendlyErrorMessage(e), onRetry: () => ref.invalidate(rowSuggestionsProvider((societyId: widget.societyId, rowId: row.id)))),
        data: (list) => list.isEmpty
            ? Padding(
                padding: EdgeInsets.symmetric(vertical: 12),
                child: Text(
                  'No payment or deposit of this amount is waiting in the books. Check that the voucher is entered and '
                  'approved, or ignore the row if it is not a transaction of the society.',
                  style: TextStyle(color: AppTheme.textSecondary, height: 1.4),
                ),
              )
            : Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
                Text('Could be', style: TextStyle(fontWeight: FontWeight.w700, color: _appColor)),
                Text('Entries in your books', style: TextStyle(fontSize: 11.5, color: AppTheme.textSecondary)),
                const SizedBox(height: 8),
                for (final l in list)
                  Card(
                    margin: const EdgeInsets.only(bottom: 8),
                    clipBehavior: Clip.antiAlias,
                    child: DecoratedBox(
                      decoration: BoxDecoration(border: Border(left: BorderSide(color: _appColor, width: 3))),
                      child: ListTile(
                      title: Text('${l.voucherNumber}${l.party == null ? '' : ' · ${l.party}'}',
                          style: const TextStyle(fontWeight: FontWeight.w600)),
                      subtitle:
                          Text('${formatAccountsDate(l.date)}${(l.reference ?? '').isEmpty ? '' : ' · ${l.reference}'}'
                              '${l.referenceMatches ? ' · reference agrees' : ''}'),
                      trailing: FilledButton(
                        key: ValueKey('match-${l.voucherNumber}'),
                        onPressed: _busy
                            ? null
                            : () =>
                                _do(() => api.match(widget.societyId, row.id, l.entryId), '${l.voucherNumber} cleared'),
                        child: const Text('Match'),
                      ),
                    ),
                    ),
                  ),
              ]),
    );
  }
}

/// Records a row the bank made on its own (charges, interest, a direct credit) in the books, against the ledger it
/// belongs to. The bank has already done it, so the entry is cleared at once.
class _BookIt extends ConsumerStatefulWidget {
  final String societyId;
  final StatementRow row;
  final bool busy;
  final ValueChanged<String> onBook;
  const _BookIt({required this.societyId, required this.row, required this.busy, required this.onBook});

  @override
  ConsumerState<_BookIt> createState() => _BookItState();
}

class _BookItState extends ConsumerState<_BookIt> {
  String? _ledgerId;

  @override
  Widget build(BuildContext context) {
    final credit = widget.row.isCredit;
    final all = ref.watch(ledgersProvider(widget.societyId)).valueOrNull ?? const <LedgerAccount>[];
    final options = all
        .where((l) =>
            l.isActive && !l.isBank && !l.isCash && l.systemKey != 'members_dues' && l.systemKey != 'sundry_creditors')
        .toList()
      ..sort((a, b) => a.name.toLowerCase().compareTo(b.name.toLowerCase()));
    if (options.isEmpty) return const SizedBox.shrink();
    // the usual home of a bank's own debit is bank charges, and of its own credit the savings interest
    _ledgerId ??= options.where((l) => l.systemKey == (credit ? 'interest_sb' : 'bank_charges')).firstOrNull?.id;
    return Padding(
      padding: const EdgeInsets.only(top: 16),
      child: Card(
        child: Padding(
          padding: const EdgeInsets.all(14),
          child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
            const Text('Not in your books yet?', style: TextStyle(fontWeight: FontWeight.w700)),
            const SizedBox(height: 4),
            Text(
                credit
                    ? 'Interest or a credit the bank made on its own. Record it as received into:'
                    : 'Charges or a payment the bank made on its own. Record it as paid to:',
                style: TextStyle(fontSize: 12.5, color: AppTheme.textSecondary, height: 1.35)),
            const SizedBox(height: 8),
            DropdownButtonFormField<String>(
              key: ValueKey('book-ledger-$_ledgerId'),
              initialValue: _ledgerId,
              isExpanded: true,
              menuMaxHeight: 320,
              hint: const Text('Choose a ledger'),
              items: [for (final l in options) DropdownMenuItem(value: l.id, child: Text(l.name, overflow: TextOverflow.ellipsis))],
              onChanged: (v) => setState(() => _ledgerId = v),
            ),
            const SizedBox(height: 10),
            FilledButton(
              key: const ValueKey('book-row'),
              onPressed: widget.busy || _ledgerId == null ? null : () => widget.onBook(_ledgerId!),
              child: const Text('Record in books'),
            ),
          ]),
        ),
      ),
    );
  }
}
