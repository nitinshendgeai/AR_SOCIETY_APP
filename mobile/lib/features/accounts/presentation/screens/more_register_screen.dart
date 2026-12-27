import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:intl/intl.dart';
import 'package:ar_society_app/core/api/api_client.dart';
import 'package:ar_society_app/core/layout/app_shell.dart' show isDesktopLayout;
import 'package:ar_society_app/core/motion/loading.dart';
import 'package:ar_society_app/core/router/app_router.dart' show AppRoutes;
import 'package:ar_society_app/core/theme/app_theme.dart';
import 'package:ar_society_app/features/accounts/data/more_registers_api.dart';
import 'package:ar_society_app/features/accounts/presentation/widgets/accounts_widgets.dart';
import 'package:ar_society_app/features/accounts/presentation/widgets/register_widgets.dart';
import 'package:ar_society_app/features/auth/presentation/providers/auth_provider.dart';
import 'package:ar_society_app/features/duplicates/data/duplicates_api.dart' show DuplicateLevel;
import 'package:ar_society_app/features/duplicates/presentation/duplicate_tag.dart' show duplicateRowTint;
import 'package:ar_society_app/features/resident_master/data/repositories/resident_master_repository.dart';
import 'package:ar_society_app/features/resident_master/presentation/providers/resident_master_providers.dart' show residentMasterRepositoryProvider;
import 'package:ar_society_app/shared/utils/file_saver.dart' show saveFileBytes;
import 'package:ar_society_app/shared/widgets/app_form.dart';
import 'package:ar_society_app/shared/widgets/app_widgets.dart';

/// Any register in the shared shape (rental, receipts, staff attendance): filters, totals, the rows as a table on a
/// computer and cards on a phone, a printout and a spreadsheet of the same view.
/// The level behind a register row's "Duplicate?" words (the server's text, so it also reads right in exports).
DuplicateLevel _levelOf(String words) => switch (words) {
      'Duplicate' => DuplicateLevel.confirmed,
      'Marked duplicate' => DuplicateLevel.marked,
      _ => DuplicateLevel.possible,
    };

class MoreRegisterScreen extends ConsumerStatefulWidget {
  /// `rental`, `receipts` or `attendance`.
  final String kind;
  const MoreRegisterScreen({super.key, required this.kind});

  @override
  ConsumerState<MoreRegisterScreen> createState() => _MoreRegisterScreenState();
}

class _MoreRegisterScreenState extends ConsumerState<MoreRegisterScreen> {
  late DateTime _month = DateTime(DateTime.now().year, DateTime.now().month);
  String? _status;
  String _search = '';
  String? _scope; // the expenses register only: null all, members the residents', society the operations

  DateTime _monthFor(RegisterPeriod p) => monthWithinPeriod(p, _month);

  MoreRegisterKey _key(String societyId, MoreRegister? reg) {
    final period = ref.watch(registerPeriodProvider);
    final (from, to) = period.range;
    final usesMonth = reg?.usesMonth ?? widget.kind == 'attendance';
    final usesPeriod = reg?.usesPeriod ?? widget.kind == 'receipts' || widget.kind == 'petty_cash' || widget.kind == 'expenses';
    return (
      kind: widget.kind,
      societyId: societyId,
      from: usesPeriod ? from : null,
      to: usesPeriod ? to : null,
      month: usesMonth ? DateFormat('yyyy-MM').format(_monthFor(period)) : null,
      status: _status,
      search: _search,
      scope: widget.kind == 'expenses' ? _scope : null,
    );
  }

  Future<void> _csv(MoreRegisterKey key, MoreRegister reg) async {
    try {
      final bytes = await ref.read(moreRegistersApiProvider).file(key, 'csv');
      final name = '${reg.title.replaceAll(' ', '-')}.csv';
      if (await saveFileBytes(bytes, name, mimeType: 'text/csv') && mounted) AppToast.success(context, '$name downloaded');
    } catch (e) {
      if (mounted) showErrorToast(context, e);
    }
  }

  /// What tapping a row opens: its voucher, the tenant's details (rental register) or the Shops page; null: nothing.
  VoidCallback? _opens(Map<String, String> row) {
    final voucher = row['voucher_id'] ?? '';
    final tenant = row['tenant_id'] ?? '';
    if (voucher.isNotEmpty) return () => showVoucherSheet(context, voucher);
    if (tenant.isNotEmpty) return () => _openTenant(tenant);
    if ((row['shop_id'] ?? '').isNotEmpty) return () => context.push(AppRoutes.shops);
    return null;
  }

  Future<void> _openTenant(String id) async {
    final result = await ref.read(residentMasterRepositoryProvider).getTenant(id);
    if (!mounted) return;
    switch (result) {
      case RmSuccess(:final data):
        await context.push(AppRoutes.tenantDetail, extra: data);
        if (mounted) ref.invalidate(moreRegisterProvider); // the tenant may have been edited or moved out there
      case RmFailure(:final message):
        AppToast.error(context, message);
    }
  }

  @override
  Widget build(BuildContext context) {
    final societyId = ref.watch(currentUserProvider)?.societyId ?? '';
    final key = _key(societyId, null);
    final async = ref.watch(moreRegisterProvider(key));
    final reg = async.valueOrNull;
    final fullKey = _key(societyId, reg);
    return AppPage(
      title: reg?.title ?? 'Register',
      subtitle: reg?.subtitle,
      actions: [
        IconButton(
          key: const ValueKey('register-csv'),
          tooltip: 'Download as a spreadsheet',
          icon: const Icon(Icons.table_view_rounded),
          onPressed: reg == null ? null : () => _csv(fullKey, reg),
        ),
        PdfActions(
          load: reg == null ? null : () => ref.read(moreRegistersApiProvider).file(fullKey, 'pdf'),
          fileName: '${(reg?.title ?? 'Register').replaceAll(' ', '-')}.pdf',
          subject: reg?.title,
        ),
      ],
      body: RefreshIndicator(
        onRefresh: () async => ref.invalidate(moreRegisterProvider(key)),
        child: ListView(
          padding: const EdgeInsets.fromLTRB(16, 12, 16, 96),
          children: [
            if (reg?.usesPeriod ?? false) ...[
              const RegisterPeriodBar(),
              const SizedBox(height: 10),
            ],
            if (reg?.usesMonth ?? false) ...[
              // the month sits inside a financial year, so the year is picked above it
              if (!(reg?.usesPeriod ?? false)) ...[const RegisterPeriodBar(), const SizedBox(height: 6)],
              _monthBar(ref.watch(registerPeriodProvider)),
              const SizedBox(height: 10),
            ],
            if (reg != null && reg.statuses.length > 1) ...[
              Wrap(spacing: 8, runSpacing: 8, children: [
                for (final (value, label) in reg.statuses)
                  ChoiceChip(
                    key: ValueKey('register-status-${value ?? 'all'}'),
                    label: Text(label),
                    selected: _status == value,
                    onSelected: (_) => setState(() => _status = value),
                  ),
              ]),
              const SizedBox(height: 12),
            ],
            if (widget.kind == 'expenses') ...[
              ScopePills(value: _scope, allLabel: 'All expenses', onChanged: (v) => setState(() => _scope = v)),
              const SizedBox(height: 12),
            ],
            TextField(
              key: const ValueKey('register-search'),
              onChanged: (v) => setState(() => _search = v.trim()),
              decoration: const InputDecoration(prefixIcon: Icon(Icons.search_rounded), hintText: 'Search'),
            ),
            const SizedBox(height: 14),
            ...async.when(
              loading: () => [const AppLoader()],
              error: (e, _) => [AppErrorState(compact: true, message: friendlyErrorMessage(e), onRetry: () => ref.invalidate(moreRegisterProvider(key)))],
              data: (r) => [
                RegisterTotals(figures: r.totals),
                const SizedBox(height: 14),
                if (r.rows.isEmpty)
                  const AppEmptyState(
                      icon: Icons.inbox_rounded, title: 'Nothing to show', subtitle: 'Try another filter or period.')
                else if (isDesktopLayout(context))
                  _table(r)
                else
                  _cards(r),
              ],
            ),
          ],
        ),
      ),
    );
  }

  Widget _monthBar(RegisterPeriod period) {
    final shown = _monthFor(period);
    final (from, to) = period.range;
    final canPrev = from == null || shown.isAfter(DateTime(from.year, from.month));
    final canNext = to == null || shown.isBefore(DateTime(to.year, to.month));
    return Row(children: [
      IconButton(
        key: const ValueKey('register-month-prev'),
        icon: const Icon(Icons.chevron_left_rounded),
        onPressed: canPrev ? () => setState(() => _month = DateTime(shown.year, shown.month - 1)) : null,
      ),
      Text(DateFormat('MMMM yyyy').format(shown),
          key: const ValueKey('register-month'), style: const TextStyle(fontSize: 15, fontWeight: FontWeight.w700)),
      IconButton(
        key: const ValueKey('register-month-next'),
        icon: const Icon(Icons.chevron_right_rounded),
        onPressed: canNext ? () => setState(() => _month = DateTime(shown.year, shown.month + 1)) : null,
      ),
    ]);
  }

  /// A computer: every column, scrolling sideways when there are many (a month of attendance has 30 and more).
  Widget _table(MoreRegister r) => Container(
        decoration: BoxDecoration(color: AppTheme.cardBg, borderRadius: BorderRadius.circular(AppTheme.radiusM)),
        child: SingleChildScrollView(
          scrollDirection: Axis.horizontal,
          child: DataTable(
            showCheckboxColumn: widget.kind != 'rental', // a rental row opens its details; there is nothing to tick
            columnSpacing: 14,
            horizontalMargin: 12,
            headingRowHeight: 36,
            dataRowMinHeight: 32,
            dataRowMaxHeight: 44,
            columns: [for (final c in r.columns) DataColumn(label: Text(c.label, style: const TextStyle(fontSize: 12, fontWeight: FontWeight.w700)), numeric: c.right)],
            rows: [
              for (final row in r.rows)
                DataRow(
                  // a row the Duplicate Check flagged is tinted (and says so in its "Duplicate?" column)
                  color: (row['duplicate'] ?? '').isEmpty
                      ? null
                      : WidgetStatePropertyAll(duplicateRowTint(_levelOf(row['duplicate']!))),
                  // a row that carries a voucher or a tenant opens it
                  onSelectChanged: _opens(row) == null ? null : (_) => _opens(row)!(),
                  cells: [for (final c in r.columns) DataCell(Text(row[c.key] ?? '', style: const TextStyle(fontSize: 12.5)))],
                ),
            ],
          ),
        ),
      );

  /// A phone: one card per row, headed by the first column a phone shows, then "label: value" for the others.
  Widget _cards(MoreRegister r) {
    final shown = [for (final c in r.columns) if (c.phone) c];
    final head = r.columns.where((c) => c.key == r.phoneHead).firstOrNull ?? (shown.isEmpty ? r.columns.first : shown.first);
    return Container(
      decoration: BoxDecoration(color: AppTheme.cardBg, borderRadius: BorderRadius.circular(AppTheme.radiusM)),
      child: Column(children: [
        for (final (i, row) in r.rows.indexed) ...[
          if (i > 0) const Divider(height: 1),
          InkWell(
            onTap: _opens(row),
            child: Container(
            color: (row['duplicate'] ?? '').isEmpty ? null : duplicateRowTint(_levelOf(row['duplicate']!)),
            padding: const EdgeInsets.fromLTRB(14, 10, 14, 10),
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Text(row[head.key] ?? '', style: const TextStyle(fontSize: 14, fontWeight: FontWeight.w700)),
              const SizedBox(height: 4),
              for (final c in shown.where((c) => c.key != head.key))
                if ((row[c.key] ?? '').isNotEmpty)
                  Padding(
                    padding: const EdgeInsets.only(top: 2),
                    child: Text('${c.label}: ${row[c.key]}', style: TextStyle(fontSize: 12.5, color: AppTheme.textSecondary)),
                  ),
            ]),
          ),
          ),
        ],
      ]),
    );
  }
}
