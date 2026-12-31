import 'package:ar_society_app/core/config/edition.dart';
import 'package:flutter/material.dart';
import 'package:ar_society_app/core/motion/loading.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:ar_society_app/core/api/api_client.dart';
import 'package:ar_society_app/core/l10n/app_locale.dart';
import 'package:ar_society_app/core/layout/app_shell.dart' show isDesktopLayout;
import 'package:ar_society_app/core/theme/app_theme.dart';
import 'package:ar_society_app/features/accounts/data/accounts_api.dart';
import 'package:ar_society_app/features/accounts/presentation/providers/accounts_providers.dart';
import 'package:ar_society_app/features/accounts/presentation/screens/accounts_screen.dart' show chooseNewVoucher;
import 'package:ar_society_app/features/accounts/presentation/widgets/accounts_widgets.dart';
import 'package:ar_society_app/features/accounts/presentation/widgets/register_widgets.dart';
import 'package:ar_society_app/features/accounts/presentation/widgets/voucher_hotkeys.dart';
import 'package:ar_society_app/features/auth/presentation/providers/auth_provider.dart';
import 'package:ar_society_app/features/duplicates/data/duplicates_api.dart';
import 'package:ar_society_app/features/duplicates/presentation/duplicate_tag.dart';
import 'package:ar_society_app/features/duplicates/presentation/mark_duplicate.dart';
import 'package:ar_society_app/shared/widgets/app_data_table.dart';
import 'package:ar_society_app/shared/widgets/app_widgets.dart';
import 'package:ar_society_app/shared/widgets/app_form.dart';

/// Every voucher, latest first, filtered by type and month: receipts,
/// payments, contras and journals the society entered, and the member
/// bills, receipts and vendor bills posted automatically.
class DayBookScreen extends ConsumerStatefulWidget {
  const DayBookScreen({super.key});

  @override
  ConsumerState<DayBookScreen> createState() => _DayBookScreenState();
}

class _DayBookScreenState extends ConsumerState<DayBookScreen> {
  String? _type;
  String? _scope; // null: every voucher; members: the residents'; society: the society's own (operations)
  late DateTime _month = DateTime(DateTime.now().year, DateTime.now().month);
  bool _allDates = false; // the whole financial year, not one month of it
  // Cancelled vouchers, and those reversed in a closed year with their reversal entries, are out of the list, its figures
  // and the printout unless asked for: they are not in the books.
  bool _showReversed = false;
  String _q = '';

  @override
  Widget build(BuildContext context) {
    final societyId = ref.watch(currentUserProvider)?.societyId;
    if (societyId == null) return const Scaffold(body: Center(child: Text('No society context')));
    final period = ref.watch(registerPeriodProvider);
    final (yearFrom, yearTo) = period.range;
    final month = monthWithinPeriod(period, _month);
    final from = _allDates ? yearFrom : month;
    final to = _allDates ? yearTo : DateTime(month.year, month.month + 1, 0);
    final canPrev = yearFrom == null || month.isAfter(DateTime(yearFrom.year, yearFrom.month));
    final canNext = yearTo == null || month.isBefore(DateTime(yearTo.year, yearTo.month));
    final key = (societyId: societyId, type: _type, scope: _scope, from: from, to: to);
    final async = ref.watch(vouchersProvider(key));
    // Entries the Duplicate Check flags are highlighted for everyone; only the Society Admin can act on them.
    final flags = ref.watch(duplicateFlagsProvider(societyId)).valueOrNull ?? DuplicateFlags.none;
    final mayMark = ref.watch(currentUserProvider)?.isAdmin ?? false;
    final desktop = isDesktopLayout(context);
    final q = _q.toLowerCase();
    bool reversed(Voucher v) => v.isCancelled || v.isReversed || v.reversalOfId != null;
    bool matches(Voucher v) =>
        (_showReversed || !reversed(v)) &&
        (q.isEmpty ||
        v.voucherNumber.toLowerCase().contains(q) ||
        (v.narration ?? '').toLowerCase().contains(q) ||
        (v.reference ?? '').toLowerCase().contains(q) ||
        (v.vendorName ?? '').toLowerCase().contains(q) ||
        v.entries.any((e) => e.title.toLowerCase().contains(q)));

    return VoucherHotkeys(child: AppPage(
      title: 'Day Book',
      actions: [
        PdfActions(
          load: () => ref.read(accountsApiProvider).dayBookPdf(societyId,
              type: _type, scope: _scope, from: from, to: to, showReversed: _showReversed),
          fileName: 'Day-Book${_scope == null ? '' : '-$_scope'}-${_allDates ? 'FY-${period.isCustom ? 'dates' : period.fyLabel}' : apiDate(month).substring(0, 7)}.pdf',
          subject: 'Day Book — ${_allDates ? (period.isCustom ? 'selected dates' : 'FY ${period.fyLabel}') : _monthLabel(month)}',
        ),
        if (desktop && !AppEdition.isField)
          HeaderActionButton(icon: Icons.add_rounded, label: 'New Voucher', onPressed: () => chooseNewVoucher(context)),
      ],
      floatingActionButton: desktop || AppEdition.isField
          ? null
          : FloatingActionButton.extended(
              onPressed: () => chooseNewVoucher(context),
              icon: const Icon(Icons.add_rounded),
              label: const Text('New Voucher'),
            ),
      body: RefreshIndicator(
        onRefresh: () async => ref.invalidate(vouchersProvider(key)),
        child: ResponsiveBody(
          maxWidth: 1200,
          child: ListView(
            padding: const EdgeInsets.fromLTRB(16, 12, 16, 96),
            children: [
              const RegisterPeriodBar(),
              const SizedBox(height: 6),
              Row(children: [
                IconButton(
                  tooltip: 'Previous month',
                  onPressed: _allDates || !canPrev ? null : () => setState(() => _month = DateTime(month.year, month.month - 1)),
                  icon: const Icon(Icons.chevron_left_rounded),
                ),
                Text(_allDates ? (period.isCustom ? 'Selected dates' : 'Whole year') : _monthLabel(month),
                    style: const TextStyle(fontSize: 15, fontWeight: FontWeight.w700)),
                IconButton(
                  tooltip: 'Next month',
                  onPressed: _allDates || !canNext ? null : () => setState(() => _month = DateTime(month.year, month.month + 1)),
                  icon: const Icon(Icons.chevron_right_rounded),
                ),
                const Spacer(),
                FilterChip(
                  label: const Text('Whole year'),
                  selected: _allDates,
                  onSelected: (v) => setState(() => _allDates = v),
                ),
              ]),
              Align(
                alignment: Alignment.centerRight,
                child: FilterChip(
                  key: const Key('show-reversed'),
                  label: Text(context.tr('Show cancelled & reversed')),
                  selected: _showReversed,
                  onSelected: (v) => setState(() => _showReversed = v),
                ),
              ),
              const SizedBox(height: 6),
              // Residents' vouchers (bills, what they paid, anything against a flat) and the society's own operations.
              Wrap(spacing: 8, runSpacing: 8, children: [
                for (final (value, label) in [(null, 'All vouchers'), ...kVoucherScopes])
                  AppFilterPill(
                      key: Key('scope-${value ?? 'all'}'),
                      label: label,
                      selected: _scope == value,
                      onTap: () => setState(() => _scope = value)),
              ]),
              const SizedBox(height: 10),
              SingleChildScrollView(
                scrollDirection: Axis.horizontal,
                child: Row(children: [
                  for (final t in [null, ...kVoucherTypes.keys])
                    Padding(
                      padding: const EdgeInsets.only(right: 8),
                      child: ChoiceChip(
                        label: Text(t == null ? 'All' : voucherTypeLabel(t)),
                        selected: _type == t,
                        onSelected: (_) => setState(() => _type = t),
                      ),
                    ),
                ]),
              ),
              const SizedBox(height: 10),
              TableSearchField(hint: 'Search number, narration, ledger, flat', onChanged: (v) => setState(() => _q = v)),
              const SizedBox(height: 12),
              ...async.when(
                loading: () => [const AppLoader()],
                error: (e, _) => [AppErrorState(compact: true, message: friendlyErrorMessage(e), onRetry: () => ref.invalidate(vouchersProvider(key)))],
                data: (all) {
                  final rows = all.where(matches).toList();
                  if (rows.isEmpty) {
                    return [
                      const AppEmptyState(
                        icon: Icons.receipt_long_outlined,
                        title: 'No vouchers',
                        subtitle: 'Nothing was posted for these filters.',
                      ),
                    ];
                  }
                  final live = rows.where((v) => !reversed(v)); // what is in the books
                  final total = live.fold<double>(0, (s, v) => s + v.amount);
                  return [
                    Padding(
                      padding: const EdgeInsets.only(left: 2, bottom: 8),
                      child: Text('${live.length} vouchers · ${formatInr(total)}',
                          style: TextStyle(fontSize: 12.5, color: AppTheme.textSecondary)),
                    ),
                    if (desktop)
                      AppDataTable<Voucher>(
                        rows: rows,
                        pageSize: 50,
                        onRowTap: (v) => showVoucherSheet(context, v.id),
                        actionsWidth: mayMark ? 48 : 0,
                        actions: !mayMark
                            ? null
                            : (v) => [
                                  if (!v.isCancelled && flags.of('voucher', v.id) != DuplicateLevel.marked)
                                    IconButton(
                                      tooltip: context.tr('Mark as duplicate'),
                                      icon: const Icon(Icons.content_copy_rounded, size: 18),
                                      onPressed: () => markAsDuplicate(context, ref,
                                          societyId: societyId, type: 'voucher', id: v.id, label: v.voucherNumber),
                                    ),
                                ],
                        columns: [
                          AppDataColumn.text('Date', (v) => formatAccountsDate(v.voucherDate),
                              width: 110, sortKey: (v) => v.voucherDate),
                          AppDataColumn(
                            label: 'Voucher',
                            width: 180,
                            sortKey: (v) => v.voucherNumber,
                            cell: (v) => Column(crossAxisAlignment: CrossAxisAlignment.start, mainAxisSize: MainAxisSize.min, children: [
                              Text(v.voucherNumber,
                                  style: TextStyle(
                                      fontSize: 13,
                                      fontWeight: FontWeight.w600,
                                      decoration: v.isCancelled ? TextDecoration.lineThrough : null)),
                              const SizedBox(height: 2),
                              Wrap(spacing: 4, runSpacing: 2, children: [
                                VoucherTypeChip(v.voucherType),
                                VoucherScopeChip(v.scope),
                                if (flags.of('voucher', v.id) case final level?) DuplicateTag(level),
                              ]),
                            ]),
                          ),
                          AppDataColumn(
                            label: 'Particulars',
                            flex: 4,
                            cell: (v) => TwoLineCell(_particulars(v), v.narration),
                          ),
                          AppDataColumn(
                              label: 'Entered by',
                              flex: 2,
                              sortKey: (v) => v.createdByName ?? '',
                              cell: (v) => TwoLineCell(v.createdByName ?? (v.isAuto ? 'System' : '—'),
                                  v.approvedByName == null ? null : 'Approved by ${v.approvedByName}')),
                          AppDataColumn(
                            label: 'Amount',
                            numeric: true,
                            width: 150,
                            sortKey: (v) => v.amount,
                            cell: (v) => Column(crossAxisAlignment: CrossAxisAlignment.end, mainAxisSize: MainAxisSize.min, children: [
                              Text(formatInr(v.amount),
                                  style: TextStyle(
                                      fontSize: 13.5,
                                      fontWeight: FontWeight.w600,
                                      fontFeatures: const [FontFeature.tabularFigures()],
                                      decoration: v.isCancelled ? TextDecoration.lineThrough : null,
                                      color: v.isCancelled ? AppTheme.textTertiary : AppTheme.textPrimary)),
                              if (v.isCancelled) StatusPill('Cancelled', AppTheme.error),
                              if (v.isPending && !v.isCancelled) StatusPill('Waiting approval', AppTheme.warning),
                              if (v.isRejected && !v.isCancelled) StatusPill('Rejected', AppTheme.error),
                            ]),
                          ),
                        ],
                      )
                    else
                      Container(
                        decoration: BoxDecoration(
                            color: AppTheme.cardBg, borderRadius: BorderRadius.circular(AppTheme.radiusM)),
                        child: Column(children: [
                          for (final (i, v) in rows.indexed) ...[
                            if (i > 0) const Divider(height: 1),
                            _VoucherTile(
                              v: v,
                              duplicate: flags.of('voucher', v.id),
                              onTap: () => showVoucherSheet(context, v.id),
                              onLongPress: !mayMark || v.isCancelled
                                  ? null
                                  : () => markAsDuplicate(context, ref,
                                      societyId: societyId, type: 'voucher', id: v.id, label: v.voucherNumber),
                            ),
                          ],
                        ]),
                      ),
                  ];
                },
              ),
            ],
          ),
        ),
      ),
    ));
  }

  static const _months = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
  String _monthLabel(DateTime m) => '${_months[m.month - 1]} ${m.year}';
}

/// "Dr Bank Account / Cr Members' Dues — A 101"
String _particulars(Voucher v) {
  final dr = v.debits.map((e) => e.title).toSet().join(', ');
  final cr = v.credits.map((e) => e.title).toSet().join(', ');
  return 'Dr $dr  ·  Cr $cr';
}

class _VoucherTile extends StatelessWidget {
  final Voucher v;
  final VoidCallback onTap;
  final VoidCallback? onLongPress;
  final DuplicateLevel? duplicate;
  const _VoucherTile({required this.v, required this.onTap, this.onLongPress, this.duplicate});

  @override
  Widget build(BuildContext context) => InkWell(
        onTap: onTap,
        onLongPress: onLongPress,
        child: Ink(
          color: duplicateRowTint(duplicate),
          child: Padding(
          padding: const EdgeInsets.fromLTRB(14, 10, 14, 10),
          child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Expanded(
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                // Wraps rather than overflows: the two tags and the number do not always fit one line on a narrow phone.
                Wrap(spacing: 6, runSpacing: 4, crossAxisAlignment: WrapCrossAlignment.center, children: [
                  VoucherTypeChip(v.voucherType),
                  VoucherScopeChip(v.scope),
                  if (duplicate != null) DuplicateTag(duplicate!),
                  Text(v.voucherNumber,
                      style: TextStyle(
                          fontSize: 13,
                          fontWeight: FontWeight.w600,
                          decoration: v.isCancelled ? TextDecoration.lineThrough : null)),
                ]),
                const SizedBox(height: 4),
                Text(_particulars(v),
                    maxLines: 2, overflow: TextOverflow.ellipsis, style: const TextStyle(fontSize: 12.5)),
                if ((v.narration ?? '').isNotEmpty)
                  Text(v.narration!,
                      maxLines: 1, overflow: TextOverflow.ellipsis,
                      style: TextStyle(fontSize: 12, color: AppTheme.textSecondary)),
                Text('Entered by ${v.createdByName ?? (v.isAuto ? 'System' : '—')}',
                    style: TextStyle(fontSize: 12, color: AppTheme.textTertiary)),
              ]),
            ),
            const SizedBox(width: 10),
            Column(crossAxisAlignment: CrossAxisAlignment.end, children: [
              Text(formatInr(v.amount),
                  style: TextStyle(
                      fontSize: 13.5,
                      fontWeight: FontWeight.w700,
                      fontFeatures: const [FontFeature.tabularFigures()],
                      decoration: v.isCancelled ? TextDecoration.lineThrough : null,
                      color: v.isCancelled ? AppTheme.textTertiary : AppTheme.textPrimary)),
              const SizedBox(height: 2),
              Text(
                  v.isCancelled
                      ? 'Cancelled'
                      : v.isPending
                          ? 'Waiting approval'
                          : v.isRejected
                              ? 'Rejected'
                              : formatAccountsDate(v.voucherDate),
                  style: TextStyle(
                      fontSize: 11.5,
                      color: v.isCancelled || v.isRejected
                          ? AppTheme.error
                          : v.isPending
                              ? AppTheme.warning
                              : AppTheme.textSecondary)),
            ]),
          ]),
        ),
        ),
      );
}
