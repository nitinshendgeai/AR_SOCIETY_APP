import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'package:ar_society_app/core/api/api_client.dart' show friendlyErrorMessage;
import 'package:ar_society_app/core/l10n/app_locale.dart';
import 'package:ar_society_app/core/layout/app_shell.dart' show isDesktopLayout;
import 'package:ar_society_app/core/motion/loading.dart';
import 'package:ar_society_app/core/theme/app_theme.dart';
import 'package:ar_society_app/features/accounts/presentation/widgets/accounts_widgets.dart' show PdfActions;
import 'package:ar_society_app/features/accounts/presentation/widgets/register_widgets.dart';
import 'package:ar_society_app/features/auth/presentation/providers/auth_provider.dart';
import 'package:ar_society_app/features/shifting/data/shifting_api.dart';
import 'package:ar_society_app/shared/utils/file_saver.dart' show saveFileBytes;
import 'package:ar_society_app/shared/widgets/app_form.dart' show AppPage;
import 'package:ar_society_app/shared/widgets/app_widgets.dart';
import 'package:intl/intl.dart';

const _views = <(String, String)>[('date', 'Date-wise'), ('flat', 'Flat-wise'), ('ledger', 'Ledger-wise')];
const _statuses = <(String, String)>[
  ('awaiting_approval', 'Awaiting approval'),
  ('awaiting_collection', 'Not collected'),
  ('on_bill', 'On maintenance bill'),
  ('collected', 'Payment received'),
  ('pending_verification', 'Collected, pending verification'),
  ('posting_rejected', 'Collected, posting rejected'),
  ('not_posted', 'Collected, pending posting'),
  ('receipt_cancelled', 'Receipt cancelled'),
  ('collected_on_bill', 'Collected on maintenance bill'),
  ('bill_no_longer_paid', 'Closed on a bill no longer paid'),
  ('rejected', 'Request rejected'),
  ('withdrawn', 'Withdrawn'),
];
const _mimes = {
  'csv': 'text/csv',
  'xlsx': 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
};

/// The shifting register, and the older charges raised on maintenance bills. Totals and rows are the server's, so the
/// screen and the PDF, Excel and CSV of the same view always agree.
class ShiftingRegisterScreen extends ConsumerStatefulWidget {
  const ShiftingRegisterScreen({super.key});

  @override
  ConsumerState<ShiftingRegisterScreen> createState() => _ShiftingRegisterScreenState();
}

class _ShiftingRegisterScreenState extends ConsumerState<ShiftingRegisterScreen> {
  bool _billed = false;
  String _view = 'date';
  final _filters = <String, String>{}; // flat_id, wing_id, shifting_type, status, owner, tenant, receipt_number
  Json? _report;
  String? _error, _shown;

  String get _societyId => ref.read(currentUserProvider)?.societyId ?? '';

  Map<String, String> _query() {
    final (from, to) = ref.read(registerPeriodProvider).range;
    final day = DateFormat('yyyy-MM-dd');
    return {
      'view': _view,
      if (from != null) 'date_from': day.format(from),
      if (to != null) 'date_to': day.format(to),
      for (final e in _filters.entries)
        if (e.value.trim().isNotEmpty) e.key: e.value.trim(),
    };
  }

  /// Loads the view on screen; a slower, older answer is thrown away.
  Future<void> _load(String key) async {
    _shown = key;
    final api = ref.read(shiftingApiProvider);
    try {
      final report = _billed ? await api.billedRegister(_societyId) : await api.register(_societyId, _query());
      if (mounted && _shown == key) {
        setState(() {
          _report = report;
          _error = null;
        });
      }
    } catch (e) {
      if (mounted && _shown == key) {
        setState(() {
          _report = null;
          _error = friendlyErrorMessage(e);
        });
      }
    }
  }

  Future<dynamic> _file(String format) {
    final api = ref.read(shiftingApiProvider);
    return _billed ? api.billedRegisterFile(_societyId, format) : api.registerFile(_societyId, _query(), format);
  }

  Future<void> _download(String format) async {
    final name = '${'${_report?['title'] ?? 'Shifting'}'.replaceAll(' ', '-')}.$format';
    try {
      if (await saveFileBytes(await _file(format), name, mimeType: _mimes[format]!) && mounted) {
        AppToast.success(context, '$name downloaded');
      }
    } catch (e) {
      if (mounted) showErrorToast(context, e);
    }
  }

  void _filter(String key, String? value) => setState(() {
        if (value == null || value.isEmpty) {
          _filters.remove(key);
        } else {
          _filters[key] = value;
        }
      });

  @override
  Widget build(BuildContext context) {
    ref.watch(registerPeriodProvider);
    final me = ref.watch(shiftingMeProvider).valueOrNull;
    final flats = [for (final f in (me?['flats'] as List?) ?? const []) Map<String, dynamic>.from(f as Map)];
    final wings = {for (final f in flats) '${f['wing_id']}': '${f['wing']}'};
    final key = _billed ? 'billed' : _query().toString();
    if (key != _shown) {
      _report = null;
      _error = null;
      _load(key);
    }
    final report = _report;
    final desktop = isDesktopLayout(context);

    Widget choose(String field, String label, Map<String, String> options) => SizedBox(
          width: desktop ? 200 : double.infinity,
          child: DropdownButtonFormField<String?>(
            key: ValueKey('shifting-filter-$field'),
            value: _filters[field],
            isExpanded: true,
            decoration: InputDecoration(labelText: context.tr(label), isDense: true),
            items: [
              DropdownMenuItem(value: null, child: Text(context.tr('All'))),
              for (final e in options.entries) DropdownMenuItem(value: e.key, child: Text(e.value)),
            ],
            onChanged: (v) => _filter(field, v),
          ),
        );
    Widget typed(String field, String label) => SizedBox(
          width: desktop ? 200 : double.infinity,
          child: TextFormField(
            key: ValueKey('shifting-filter-$field'),
            initialValue: _filters[field],
            decoration: InputDecoration(labelText: context.tr(label), isDense: true),
            onFieldSubmitted: (v) => _filter(field, v),
          ),
        );

    final filters = <Widget>[
      choose('wing_id', 'Wing', wings),
      choose('flat_id', 'Flat', {for (final f in flats) '${f['id']}': '${f['label']}'}),
      choose('shifting_type', 'Type', {'inward': context.tr('Inward'), 'outward': context.tr('Outward')}),
      choose('status', 'Status', {for (final (v, label) in _statuses) v: context.tr(label)}),
      typed('owner', 'Owner'),
      typed('tenant', 'Tenant'),
      typed('receipt_number', 'Receipt number'),
    ];

    return AppPage(
      title: 'Shifting register',
      actions: [
        IconButton(
            key: const ValueKey('shifting-xlsx'),
            tooltip: context.tr('Download Excel'),
            icon: const Icon(Icons.grid_on_rounded),
            onPressed: report == null ? null : () => _download('xlsx')),
        IconButton(
            key: const ValueKey('shifting-csv'),
            tooltip: context.tr('Download CSV'),
            icon: const Icon(Icons.table_view_rounded),
            onPressed: report == null ? null : () => _download('csv')),
        PdfActions(
          load: report == null ? null : () async => await _file('pdf'),
          fileName: '${'${report?['title'] ?? 'Shifting'}'.replaceAll(' ', '-')}.pdf',
          subject: '${report?['title'] ?? ''}',
        ),
      ],
      body: RefreshIndicator(
        onRefresh: () => _load(key),
        child: ListView(padding: const EdgeInsets.fromLTRB(16, 12, 16, 96), children: [
          Wrap(spacing: 8, runSpacing: 8, children: [
            AppFilterPill(
                label: context.tr('Register'),
                selected: !_billed,
                onTap: () => setState(() => _billed = false)),
            AppFilterPill(
                key: const ValueKey('shifting-billed-tab'),
                label: context.tr('On maintenance bills'),
                selected: _billed,
                onTap: () => setState(() => _billed = true)),
          ]),
          const SizedBox(height: 10),
          if (!_billed) ...[
            const RegisterPeriodBar(),
            const SizedBox(height: 10),
            Wrap(spacing: 8, runSpacing: 8, children: [
              for (final (value, label) in _views)
                AppFilterPill(
                    key: ValueKey('shifting-view-$value'),
                    label: context.tr(label),
                    selected: _view == value,
                    onTap: () => setState(() => _view = value)),
            ]),
            const SizedBox(height: 10),
            // A phone folds the filters away so the totals and rows are in view.
            if (desktop)
              Wrap(spacing: 10, runSpacing: 10, children: filters)
            else
              ExpansionTile(
                key: const ValueKey('shifting-filters'),
                tilePadding: EdgeInsets.zero,
                childrenPadding: const EdgeInsets.only(top: 8),
                maintainState: true,
                title: Text(_filters.isEmpty
                    ? context.tr('Filters')
                    : context.trf('Filters ({n})', {'n': '${_filters.length}'})),
                children: [Wrap(spacing: 10, runSpacing: 10, children: filters)],
              ),
            const SizedBox(height: 12),
          ],
          if (_error != null)
            AppErrorState(message: _error!, onRetry: () => _load(key))
          else if (report == null)
            const SizedBox(height: 420, child: SkeletonList(padding: EdgeInsets.zero))
          else
            ..._results(context, report, desktop),
        ]),
      ),
    );
  }

  List<Widget> _results(BuildContext context, Json report, bool desktop) {
    // Everything here is one society's; its name stays on the downloaded files.
    final columns = [
      for (final c in report['columns'] as List)
        if ((c as Map)['key'] != 'society') Map<String, dynamic>.from(c)
    ];
    final rows = [for (final r in report['rows'] as List) Map<String, dynamic>.from(r as Map)];
    // Counts and amounts are tiles; each ledger's balance is a line beside its check (its name is too long for a tile).
    final all = [for (final t in (report['totals'] as List?) ?? const []) Map<String, dynamic>.from(t as Map)];
    bool ledger(Json t) => '${t['label']}'.endsWith('ledger Rs.');
    final tiles = [for (final t in all) if (!ledger(t)) t];
    final balances = [for (final t in all) if (ledger(t)) '${_totalLabel(context, '${t['label']}')}: ${t['value']}'];
    final checks = [for (final c in (report['checks'] as List?) ?? const []) Map<String, dynamic>.from(c as Map)];
    final empty = AppEmptyState(icon: Icons.summarize_outlined, title: context.tr('Nothing to show'));

    return [
      if (tiles.isNotEmpty) ...[
        KpiGrid(cards: [
          for (final t in tiles)
            KpiCard(
                icon: '${t['label']}'.contains('receipts') ? Icons.receipt_long_outlined : Icons.payments_outlined,
                label: _totalLabel(context, '${t['label']}'),
                value: '${t['value']}',
                color: AppTheme.primary),
        ]),
        const SizedBox(height: 12),
      ],
      Card(
        margin: EdgeInsets.zero,
        child: Padding(
          padding: const EdgeInsets.all(14),
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Wrap(spacing: 20, runSpacing: 6, children: [
              for (final t in balances) Text(t, style: Theme.of(context).textTheme.titleSmall),
            ]),
            for (final c in checks)
              Padding(
                padding: const EdgeInsets.only(top: 6),
                child: num.tryParse('${c['difference']}') == 0
                    ? Text(context.trf('{ledger}: agrees with the ledger', {'ledger': '${c['ledger']}'}),
                        style: TextStyle(color: AppTheme.textSecondary))
                    : Text(
                        context.trf('{ledger}: differs from the ledger by {amount}',
                            {'ledger': '${c['ledger']}', 'amount': '₹${c['difference']}'}),
                        style: TextStyle(color: AppTheme.error)),
              ),
          ]),
        ),
      ),
      const SizedBox(height: 12),
      if (desktop)
        // The server's order is kept (it groups and subtotals), so the columns do not sort.
        SingleChildScrollView(
          scrollDirection: Axis.horizontal,
          child: rows.isEmpty
              ? empty
              : DataTable(
                  columns: [for (final c in columns) DataColumn(label: Text(context.tr('${c['label']}')), numeric: c['right'] == true)],
                  rows: [
                    for (final r in rows)
                      DataRow(cells: [
                        for (final c in columns)
                          DataCell(Text(_cell(context, c, r),
                              style: r['is_total'] == true ? const TextStyle(fontWeight: FontWeight.w700) : null)),
                      ]),
                  ],
                ),
        )
      else if (rows.isEmpty)
        empty
      else
        for (final r in rows)
          r['is_total'] == true
              ? Padding(
                  padding: const EdgeInsets.fromLTRB(4, 2, 4, 14),
                  child: Text('${_cell(context, const {'key': 'request_no'}, r)}: ₹${r['amount']}', style: Theme.of(context).textTheme.titleSmall),
                )
              : Card(
                  margin: const EdgeInsets.only(bottom: 8),
                  child: Padding(
                    padding: const EdgeInsets.all(12),
                    child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                      for (final c in columns)
                        if ('${r[c['key']] ?? ''}'.isNotEmpty)
                          Text('${context.tr('${c['label']}')}: ${_cell(context, c, r)}'),
                    ]),
                  ),
                ),
    ];
  }
}

/// The server words the register in English; the screen shows its fixed words in the app's language.
String _totalLabel(BuildContext context, String label) {
  for (final (suffix, template) in const [
    (': register less ledger Rs.', '{ledger}: register less ledger Rs.'),
    (': other entries in the ledger Rs.', '{ledger}: other entries in the ledger Rs.'),
    (' ledger Rs.', '{ledger} ledger Rs.'),
  ]) {
    if (label.endsWith(suffix)) {
      return context.trf(template, {'ledger': label.substring(0, label.length - suffix.length)});
    }
  }
  return context.tr(label);
}

/// A row's value as shown: types, statuses and modes are words to translate, everything else is the society's own.
String _cell(BuildContext context, Map<dynamic, dynamic> column, Map<String, dynamic> row) {
  final value = '${row[column['key']] ?? ''}';
  const subtotal = 'Collected: ';
  if (row['is_total'] == true && value.startsWith(subtotal)) {
    return context.trf('Collected: {name}', {'name': value.substring(subtotal.length)});
  }
  return const {'type', 'status', 'mode', 'bill_state'}.contains(column['key']) ? context.tr(value) : value;
}
