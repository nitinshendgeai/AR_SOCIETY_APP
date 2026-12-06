import 'package:file_picker/file_picker.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:ar_society_app/core/api/api_client.dart';
import 'package:ar_society_app/core/motion/loading.dart';
import 'package:ar_society_app/core/theme/app_theme.dart';
import 'package:ar_society_app/features/accounts/data/developer_advance_api.dart';
import 'package:ar_society_app/features/auth/presentation/providers/auth_provider.dart';
import 'package:ar_society_app/shared/widgets/app_form.dart';
import 'package:ar_society_app/shared/widgets/app_widgets.dart';

/// Developer Maintenance Advance: the dashboard, the migration workflow, the flat-wise register, the adjustment
/// register, developer recovery and the reconciliation. Everything is read from, and posted through, the server;
/// this screen never calculates a balance.
class DeveloperAdvanceScreen extends ConsumerStatefulWidget {
  const DeveloperAdvanceScreen({super.key});

  @override
  ConsumerState<DeveloperAdvanceScreen> createState() => _DeveloperAdvanceScreenState();
}

class _DeveloperAdvanceScreenState extends ConsumerState<DeveloperAdvanceScreen> {
  static const _tabs = ['Dashboard', 'Migration', 'Flat-wise register', 'Adjustments', 'Recovery', 'Reconciliation'];

  @override
  Widget build(BuildContext context) {
    final sid = ref.watch(currentUserProvider)?.societyId ?? '';
    return DefaultTabController(
      length: _tabs.length,
      child: AppPage(
        title: 'Developer Maintenance Advance',
        subtitle: 'Advances paid to the developer, used against maintenance bills',
        bottom: TabBar(isScrollable: true, tabs: [for (final t in _tabs) Tab(text: t)]),
        body: TabBarView(children: [
          _Dashboard(societyId: sid),
          _Migration(societyId: sid),
          _ReportTable(societyId: sid, reportKey: 'flat_reconciliation'),
          _ReportTable(societyId: sid, reportKey: 'adjustment_register'),
          _Recovery(societyId: sid),
          _Reconciliation(societyId: sid),
        ]),
      ),
    );
  }
}

Widget _async<T>(AsyncValue<T> v, VoidCallback retry, Widget Function(T) build) => v.when(
      loading: () => const AppLoader(),
      error: (e, _) => AppErrorState(compact: true, message: friendlyErrorMessage(e), onRetry: retry),
      data: build,
    );

class _Dashboard extends ConsumerWidget {
  final String societyId;
  const _Dashboard({required this.societyId});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final p = developerAdvanceDashboardProvider(societyId);
    return _async<Map<String, dynamic>>(ref.watch(p), () => ref.invalidate(p), (d) {
      final amounts = Map<String, dynamic>.from(d['amounts'] as Map? ?? const {});
      return RefreshIndicator(
        onRefresh: () async => ref.invalidate(p),
        child: ListView(padding: const EdgeInsets.all(16), children: [
          for (final e in amounts.entries)
            Card(child: ListTile(title: Text(e.key), trailing: Text(advMoney(e.value), style: const TextStyle(fontWeight: FontWeight.w700)))),
          if ((d['alerts'] as List? ?? const []).isNotEmpty) ...[
            const SizedBox(height: 12),
            for (final a in d['alerts'] as List)
              Card(child: ListTile(leading: Icon(Icons.warning_amber_rounded, color: AppTheme.warning), title: Text('$a'))),
          ],
        ]),
      );
    });
  }
}

class _ReportTable extends ConsumerWidget {
  final String societyId, reportKey;
  const _ReportTable({required this.societyId, required this.reportKey});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final p = developerAdvanceReportProvider((societyId: societyId, key: reportKey));
    return _async<Map<String, dynamic>>(ref.watch(p), () => ref.invalidate(p), (r) {
      final cols = [for (final c in r['columns'] as List? ?? const []) Map<String, dynamic>.from(c as Map)];
      final rows = [for (final x in r['rows'] as List? ?? const []) Map<String, dynamic>.from(x as Map)];
      if (rows.isEmpty) return const Center(child: Text('Nothing to show yet.'));
      return RefreshIndicator(
        onRefresh: () async => ref.invalidate(p),
        child: SingleChildScrollView(
          physics: const AlwaysScrollableScrollPhysics(),
          scrollDirection: Axis.vertical,
          child: SingleChildScrollView(
            scrollDirection: Axis.horizontal,
            child: DataTable(
              columns: [for (final c in cols) DataColumn(label: Text('${c['label']}'), numeric: c['type'] == 'money')],
              rows: [
                for (final row in rows)
                  DataRow(cells: [
                    for (final c in cols)
                      DataCell(Text(c['type'] == 'money' ? advMoney(row[c['key']]) : '${row[c['key']] ?? ''}')),
                  ]),
              ],
            ),
          ),
        ),
      );
    });
  }
}

class _Migration extends ConsumerWidget {
  final String societyId;
  const _Migration({required this.societyId});

  Future<void> _step(BuildContext context, WidgetRef ref, Future<Object?> Function() run, String done) async {
    final messenger = ScaffoldMessenger.of(context);
    try {
      await run();
      ref.invalidate(developerAdvanceBatchesProvider(societyId));
      ref.invalidate(developerAdvanceDashboardProvider(societyId));
      messenger.showSnackBar(SnackBar(content: Text(done)));
    } catch (e) {
      messenger.showSnackBar(SnackBar(content: Text(friendlyErrorMessage(e))));
    }
  }

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final api = ref.read(developerAdvanceApiProvider);
    final p = developerAdvanceBatchesProvider(societyId);
    return _async<List<Map<String, dynamic>>>(ref.watch(p), () => ref.invalidate(p), (batches) {
      return ListView(padding: const EdgeInsets.all(16), children: [
        const Text('Imports stay provisional. Nothing is posted until a batch is verified, submitted, accepted at handover, '
            'approved by someone other than the importer, and then posted.'),
        const SizedBox(height: 12),
        _ImportCard(societyId: societyId),
        const SizedBox(height: 12),
        if (batches.isEmpty) const Text('No batches yet. Upload a sheet above to start.'),
        for (final b in batches)
          Card(
            child: Padding(
              padding: const EdgeInsets.all(12),
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                Text('${b['batch_number'] ?? ''} · ${b['status'] ?? ''}', style: const TextStyle(fontWeight: FontWeight.w700)),
                Text('Total ${advMoney(b['total_amount'])} · ${b['record_count'] ?? ''} flats'),
                const SizedBox(height: 8),
                Wrap(spacing: 8, children: [
                  OutlinedButton(onPressed: () => _step(context, ref, () => api.verify('${b['id']}'), 'Verified'), child: const Text('Verify')),
                  OutlinedButton(
                      onPressed: () => _step(context, ref, () => api.submit('${b['id']}', '${b['total_amount']}'), 'Submitted'),
                      child: const Text('Submit')),
                  OutlinedButton(onPressed: () => _step(context, ref, () => api.approve('${b['id']}', 'Approved'), 'Approved'), child: const Text('Approve')),
                  FilledButton(onPressed: () => _step(context, ref, () => api.post('${b['id']}'), 'Posted'), child: const Text('Post')),
                ]),
              ]),
            ),
          ),
      ]);
    });
  }
}

class _Recovery extends ConsumerWidget {
  final String societyId;
  const _Recovery({required this.societyId});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final p = developerAdvanceRecoveriesProvider(societyId);
    return _async<List<Map<String, dynamic>>>(ref.watch(p), () => ref.invalidate(p), (items) {
      if (items.isEmpty) return const Center(child: Text('No developer recoveries recorded yet.'));
      return ListView(padding: const EdgeInsets.all(16), children: [
        for (final r in items)
          Card(
            child: ListTile(
              title: Text('${r['reference'] ?? ''} · ${advMoney(r['amount'])}'),
              subtitle: Text('${r['allocation_status'] ?? ''} · Unapplied ${advMoney(r['unapplied'])}'),
            ),
          ),
      ]);
    });
  }
}

class _Reconciliation extends ConsumerWidget {
  final String societyId;
  const _Reconciliation({required this.societyId});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final p = developerAdvanceReconciliationProvider(societyId);
    return _async<Map<String, dynamic>>(ref.watch(p), () => ref.invalidate(p), (d) {
      final controls = [for (final c in d['controls'] as List? ?? const []) Map<String, dynamic>.from(c as Map)];
      return RefreshIndicator(
        onRefresh: () async => ref.invalidate(p),
        child: ListView(padding: const EdgeInsets.all(16), children: [
          Text(d['ok'] == true ? 'All controls reconcile.' : 'Differences found. Nothing is corrected automatically.',
              style: const TextStyle(fontWeight: FontWeight.w700)),
          const SizedBox(height: 8),
          for (final c in controls)
            Card(
              child: ListTile(
                leading: Icon(c['ok'] == true ? Icons.check_circle_rounded : Icons.error_rounded,
                    color: c['ok'] == true ? AppTheme.success : AppTheme.error),
                title: Text('${c['code'] ?? ''} · ${c['title'] ?? ''}'),
                subtitle: (c['exceptions'] as List? ?? const []).isEmpty ? null : Text('${(c['exceptions'] as List).length} exception(s)'),
              ),
            ),
        ]),
      );
    });
  }
}

/// Upload a CSV or Excel sheet of advances. The sheet is checked first; nothing is imported while any row has an
/// error, and an import stays provisional until it is verified, approved and posted.
class _ImportCard extends ConsumerStatefulWidget {
  final String societyId;
  const _ImportCard({required this.societyId});

  @override
  ConsumerState<_ImportCard> createState() => _ImportCardState();
}

class _ImportCardState extends ConsumerState<_ImportCard> {
  final _developer = TextEditingController(text: 'Developer');
  PlatformFile? _file;
  Map<String, dynamic>? _check;
  bool _busy = false;
  String? _error;

  @override
  void dispose() {
    _developer.dispose();
    super.dispose();
  }

  Future<void> _pick() async {
    final r = await FilePicker.platform.pickFiles(type: FileType.custom, allowedExtensions: ['csv', 'xlsx'], withData: true);
    if (r == null || r.files.isEmpty) return;
    setState(() {
      _file = r.files.first;
      _check = null;
      _error = null;
    });
    await _send(dryRun: true);
  }

  Future<void> _send({required bool dryRun}) async {
    final f = _file;
    if (f?.bytes == null) return;
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      final out = await ref
          .read(developerAdvanceApiProvider)
          .importFile(widget.societyId, _developer.text.trim(), f!.bytes!, f.name, dryRun: dryRun);
      if (!mounted) return;
      if (dryRun) {
        setState(() => _check = out);
      } else {
        ref.invalidate(developerAdvanceBatchesProvider(widget.societyId));
        setState(() {
          _file = null;
          _check = null;
        });
        ScaffoldMessenger.of(context).showSnackBar(const SnackBar(content: Text('Imported. Verify the batch next.')));
      }
    } catch (e) {
      if (mounted) setState(() => _error = friendlyErrorMessage(e));
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final summary = Map<String, dynamic>.from(_check?['summary'] as Map? ?? const {});
    final rows = [for (final r in _check?['rows'] as List? ?? const []) Map<String, dynamic>.from(r as Map)];
    final bad = rows.where((r) => (r['errors'] as List? ?? const []).isNotEmpty).toList();
    final clean = _check != null && (summary['errors'] ?? 0) == 0 && (summary['rows'] ?? 0) > 0;
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(12),
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          const Text('Import advances', style: TextStyle(fontWeight: FontWeight.w700)),
          const SizedBox(height: 8),
          TextField(controller: _developer, decoration: const InputDecoration(labelText: 'Developer name')),
          const SizedBox(height: 8),
          Wrap(spacing: 8, crossAxisAlignment: WrapCrossAlignment.center, children: [
            OutlinedButton.icon(
                onPressed: _busy ? null : _pick, icon: const Icon(Icons.upload_file_rounded), label: const Text('Choose CSV or Excel file')),
            if (_file != null) Text(_file!.name),
          ]),
          if (_busy) const Padding(padding: EdgeInsets.only(top: 8), child: LinearProgressIndicator()),
          if (_error != null) Padding(padding: const EdgeInsets.only(top: 8), child: Text(_error!, style: TextStyle(color: AppTheme.error))),
          if (_check != null) ...[
            const SizedBox(height: 8),
            Text('${summary['rows'] ?? 0} rows · ${summary['ready'] ?? 0} ready · ${summary['errors'] ?? 0} with errors · '
                'total ${advMoney(summary['total_amount'])}'),
            for (final r in bad.take(20))
              Text('Row ${r['line']}: ${(r['errors'] as List).join('; ')}', style: TextStyle(color: AppTheme.error, fontSize: 12.5)),
            if (bad.length > 20) Text('…and ${bad.length - 20} more rows with errors.'),
            const SizedBox(height: 8),
            if (clean)
              FilledButton(onPressed: _busy ? null : () => _send(dryRun: false), child: const Text('Import as a provisional batch'))
            else
              const Text('Fix the rows above and choose the file again. Nothing is imported while any row has an error.'),
          ],
        ]),
      ),
    );
  }
}
