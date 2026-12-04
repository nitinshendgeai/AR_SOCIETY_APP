import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:intl/intl.dart';
import 'package:ar_society_app/core/api/api_client.dart';
import 'package:ar_society_app/core/motion/loading.dart';
import 'package:ar_society_app/core/theme/app_theme.dart';
import 'package:ar_society_app/features/auth/presentation/providers/auth_provider.dart';
import 'package:ar_society_app/features/maintenance_billing/data/advance_report_api.dart';
import 'package:ar_society_app/shared/utils/csv_file.dart';
import 'package:ar_society_app/shared/widgets/app_form.dart' show AppPage;
import 'package:ar_society_app/shared/widgets/app_widgets.dart';

final _inr = NumberFormat.currency(locale: 'en_IN', symbol: '', decimalDigits: 2);
String _rs(double v) => v == 0 ? '–' : _inr.format(v);
String _date(String iso) {
  final d = DateTime.tryParse(iso);
  return d == null ? iso : DateFormat('d MMM yyyy').format(d);
}

/// Advance received per flat and, month by month, what was billed and adjusted against it (and what is still due).
class AdvanceReportScreen extends ConsumerStatefulWidget {
  const AdvanceReportScreen({super.key});

  @override
  ConsumerState<AdvanceReportScreen> createState() => _AdvanceReportScreenState();
}

class _AdvanceReportScreenState extends ConsumerState<AdvanceReportScreen> {
  String? _wing;
  String _q = '';

  List<AdvanceRow> _visible(AdvanceReport r) => _q.trim().isEmpty
      ? r.rows
      : r.rows
          .where((x) => '${x.flatLabel} ${x.memberName}'.toLowerCase().contains(_q.trim().toLowerCase()))
          .toList();

  Future<void> _csv(AdvanceReport r) async {
    String f(double v) => v.toStringAsFixed(2);
    final rows = <List<String>>[
      [
        'Wing-Flat', 'Member', 'Advance amount', 'Advance paid date', 'Advance left',
        for (final m in r.months) ...['${m.label} billed', '${m.label} adjusted', '${m.label} due'],
        'Total billed', 'Total adjusted', 'Total due',
      ],
      for (final x in _visible(r))
        [
          x.flatLabel, x.memberName, f(x.advanceAmount), x.advanceDates.map(_date).join('; '), f(x.advanceLeft),
          for (final m in r.months) ...[
            if (x.months[m.cycleId] case final c?) ...[f(c.billed), f(c.adjusted), f(c.due)] else ...['', '', ''],
          ],
          f(x.totalBilled), f(x.totalAdjusted), f(x.totalDue),
        ],
    ];
    final csv = rows
        .map((row) => row.map((c) => c.contains(',') || c.contains('"') ? '"${c.replaceAll('"', '""')}"' : c).join(','))
        .join('\r\n');
    final name = 'advance-report${_wing == null ? '' : '-${_wing!.replaceAll(RegExp(r'[^A-Za-z0-9]+'), '_')}'}'
        '-${DateFormat('yyyy-MM-dd').format(DateTime.now())}.csv';
    if (await saveCsvFile(csv, name) && mounted) AppToast.success(context, '$name downloaded');
  }

  @override
  Widget build(BuildContext context) {
    final societyId = ref.watch(currentUserProvider)?.societyId;
    if (societyId == null) return const Scaffold(body: Center(child: Text('No society context')));
    final async = ref.watch(advanceReportProvider((societyId: societyId, wing: _wing)));
    final report = async.valueOrNull;
    return AppPage(
      title: 'Advance Report',
      actions: [
        IconButton(
          tooltip: 'Export CSV',
          onPressed: report == null ? null : () => _csv(report),
          icon: const Icon(Icons.table_view_rounded),
        ),
        IconButton(
          tooltip: 'Refresh',
          onPressed: () => ref.invalidate(advanceReportProvider),
          icon: const Icon(Icons.refresh_rounded),
        ),
      ],
      body: async.when(
        loading: () => const AppLoader(),
        error: (e, _) => AppErrorState(
            message: friendlyErrorMessage(e), onRetry: () => ref.invalidate(advanceReportProvider)),
        data: (r) {
          final rows = _visible(r);
          return Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Padding(
              padding: const EdgeInsets.fromLTRB(16, 12, 16, 6),
              child: Wrap(spacing: 12, runSpacing: 8, crossAxisAlignment: WrapCrossAlignment.center, children: [
                SizedBox(
                  width: 240,
                  child: TextField(
                    key: const Key('advance-search'),
                    decoration: const InputDecoration(
                        hintText: 'Search flat or member', prefixIcon: Icon(Icons.search_rounded), isDense: true),
                    onChanged: (v) => setState(() => _q = v),
                  ),
                ),
                if (r.wings.length > 1)
                  DropdownButton<String?>(
                    value: _wing,
                    hint: const Text('All wings'),
                    items: [
                      const DropdownMenuItem<String?>(value: null, child: Text('All wings')),
                      for (final w in r.wings) DropdownMenuItem<String?>(value: w, child: Text(w)),
                    ],
                    onChanged: (v) => setState(() => _wing = v),
                  ),
                Text(
                  'Advance received ${_inr.format(r.advanceAmount)} · adjusted ${_inr.format(r.totalAdjusted)} · '
                  'advance left ${_inr.format(r.advanceLeft)} · due ${_inr.format(r.totalDue)}',
                  key: const Key('advance-summary'),
                  style: TextStyle(fontSize: 12.5, color: AppTheme.textSecondary, fontWeight: FontWeight.w600),
                ),
              ]),
            ),
            Expanded(
              child: rows.isEmpty
                  ? const AppEmptyState(
                      icon: Icons.savings_rounded, title: 'Nothing to show', subtitle: 'No advance or bills recorded yet.')
                  : SingleChildScrollView(
                      scrollDirection: Axis.vertical,
                      child: SingleChildScrollView(
                        scrollDirection: Axis.horizontal,
                        padding: const EdgeInsets.all(16),
                        child: _table(r, rows),
                      ),
                    ),
            ),
          ]);
        },
      ),
    );
  }

  Widget _table(AdvanceReport r, List<AdvanceRow> rows) {
    const head = TextStyle(fontSize: 12, fontWeight: FontWeight.w700);
    const cell = TextStyle(fontSize: 12.5);
    DataCell num(double v, {Color? color, bool bold = false}) => DataCell(Align(
        alignment: Alignment.centerRight,
        child: Text(_rs(v),
            style: cell.copyWith(color: color, fontWeight: bold ? FontWeight.w700 : FontWeight.w400))));
    DataColumn col(String t) => DataColumn(label: Text(t, style: head), numeric: true);
    return DataTable(
      columnSpacing: 18,
      headingRowHeight: 56,
      dataRowMinHeight: 38,
      dataRowMaxHeight: 48,
      columns: [
        const DataColumn(label: Text('Wing-Flat', style: head)),
        col('Advance amount'),
        const DataColumn(label: Text('Advance paid', style: head)),
        for (final m in r.months) ...[
          col('${m.label}\nBilled'),
          col('Adjusted'),
          col('Due'),
        ],
        col('Advance left'),
      ],
      rows: [
        for (final x in rows)
          DataRow(cells: [
            DataCell(Column(mainAxisAlignment: MainAxisAlignment.center, crossAxisAlignment: CrossAxisAlignment.start, children: [
              Text(x.flatLabel, style: cell.copyWith(fontWeight: FontWeight.w700)),
              if (x.memberName.isNotEmpty)
                Text(x.memberName, style: TextStyle(fontSize: 10.5, color: AppTheme.textSecondary)),
            ])),
            num(x.advanceAmount),
            DataCell(Text(
                x.advanceDates.isEmpty
                    ? '–'
                    : x.advanceDates.length == 1
                        ? _date(x.advanceDates.first)
                        : '${_date(x.advanceDates.first)} +${x.advanceDates.length - 1} more',
                style: cell)),
            for (final m in r.months) ...[
              if (x.months[m.cycleId] case final c?) ...[
                num(c.billed),
                num(c.adjusted, color: AppTheme.success),
                num(c.due, color: c.due > 0 ? AppTheme.error : null),
              ] else ...[
                const DataCell(Text('', style: cell)),
                const DataCell(Text('', style: cell)),
                const DataCell(Text('', style: cell)),
              ],
            ],
            num(x.advanceLeft),
          ]),
        DataRow(color: WidgetStatePropertyAll(AppTheme.cardBg), cells: [
          const DataCell(Text('Total', style: head)),
          num(rows.fold(0.0, (s, x) => s + x.advanceAmount), bold: true),
          const DataCell(Text('')),
          for (final m in r.months) ...[
            num(rows.fold(0.0, (s, x) => s + (x.months[m.cycleId]?.billed ?? 0)), bold: true),
            num(rows.fold(0.0, (s, x) => s + (x.months[m.cycleId]?.adjusted ?? 0)), bold: true),
            num(rows.fold(0.0, (s, x) => s + (x.months[m.cycleId]?.due ?? 0)), bold: true),
          ],
          num(rows.fold(0.0, (s, x) => s + x.advanceLeft), bold: true),
        ]),
      ],
    );
  }
}
