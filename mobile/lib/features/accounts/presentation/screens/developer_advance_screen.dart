import 'package:file_picker/file_picker.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:ar_society_app/core/api/api_client.dart';
import 'package:ar_society_app/core/motion/loading.dart';
import 'package:ar_society_app/core/theme/app_theme.dart';
import 'package:ar_society_app/features/accounts/data/developer_advance_api.dart';
import 'package:ar_society_app/features/auth/presentation/providers/auth_provider.dart';
import 'package:ar_society_app/shared/utils/file_saver.dart';
import 'package:ar_society_app/shared/widgets/app_form.dart';
import 'package:ar_society_app/shared/widgets/app_widgets.dart';

/// Developer Maintenance Advance: the guide, the dashboard, the migration workflow, the flat-wise register, the
/// adjustment register, developer recovery and the reconciliation. Everything is read from, and posted through, the
/// server; this screen never calculates a balance. Each step says why it exists, and every server message is explained.
class DeveloperAdvanceScreen extends ConsumerStatefulWidget {
  const DeveloperAdvanceScreen({super.key});

  @override
  ConsumerState<DeveloperAdvanceScreen> createState() => _DeveloperAdvanceScreenState();
}

class _DeveloperAdvanceScreenState extends ConsumerState<DeveloperAdvanceScreen> {
  static const _tabs = ['Guide', 'Dashboard', 'Migration', 'Flat-wise register', 'Adjustments', 'Recovery', 'Reconciliation'];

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
          _Guide(societyId: sid),
          _Dashboard(societyId: sid),
          _Migration(societyId: sid),
          _Registers(societyId: sid),
          _Adjustments(societyId: sid),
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

/// An information icon that explains a field or a figure in plain words. Shows nothing until the help text has loaded.
class AdvanceHint extends ConsumerWidget {
  final String field;
  const AdvanceHint(this.field, {super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final help = ref.watch(developerAdvanceHelpProvider).valueOrNull;
    final entry = (help?['field_help'] as Map?)?[field] as Map?;
    if (entry == null) return const SizedBox.shrink();
    final label = '${entry['label']}', text = '${entry['text']}';
    return Tooltip(
      message: text,
      triggerMode: TooltipTriggerMode.tap,
      child: IconButton(
        key: Key('advance-hint-$field'),
        visualDensity: VisualDensity.compact,
        iconSize: 18,
        tooltip: 'What is $label?',
        icon: const Icon(Icons.info_outline_rounded),
        onPressed: () => showDialog<void>(
          context: context,
          builder: (c) => AlertDialog(
            title: Text(label),
            content: Text(text),
            actions: [TextButton(onPressed: () => Navigator.pop(c), child: const Text('OK'))],
          ),
        ),
      ),
    );
  }
}

/// Explains a failed action in plain words: what happened, why, how to correct it, and whether approval is needed.
Future<void> explainAdvanceError(BuildContext context, WidgetRef ref, Object error) async {
  final message = friendlyErrorMessage(error);
  Map<String, dynamic>? guide;
  try {
    guide = await ref.read(developerAdvanceApiProvider).explainError(message);
  } catch (_) {}
  if (!context.mounted) return;
  if (guide == null || guide['why'] == null) {
    ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(message)));
    return;
  }
  Widget row(String head, Object? body) => body == null
      ? const SizedBox.shrink()
      : Padding(
          padding: const EdgeInsets.only(bottom: 8),
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Text(head, style: const TextStyle(fontWeight: FontWeight.w700)),
            Text('$body'),
          ]),
        );
  await showDialog<void>(
    context: context,
    builder: (c) => AlertDialog(
      title: Text('${guide!['title']}'),
      content: SingleChildScrollView(
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          row('What happened', guide['what']),
          row('Why it happened', guide['why']),
          row('How to correct it', guide['fix']),
          row('Is approval needed?', guide['approval']),
          Text(message, style: TextStyle(fontSize: 12, color: AppTheme.textSecondary)),
        ]),
      ),
      actions: [TextButton(onPressed: () => Navigator.pop(c), child: const Text('OK'))],
    ),
  );
}

Future<String?> _askText(BuildContext context, String title, String label, {String? hint, bool required = true}) {
  final ctl = TextEditingController();
  return showDialog<String>(
    context: context,
    builder: (c) => AlertDialog(
      title: Text(title),
      content: Column(mainAxisSize: MainAxisSize.min, children: [
        TextField(controller: ctl, autofocus: true, decoration: InputDecoration(labelText: label, helperText: hint), maxLines: 2),
      ]),
      actions: [
        TextButton(onPressed: () => Navigator.pop(c), child: const Text('Cancel')),
        FilledButton(
            onPressed: () => Navigator.pop(c, !required || ctl.text.trim().isNotEmpty ? ctl.text.trim() : null),
            child: const Text('Continue')),
      ],
    ),
  );
}

class _Guide extends ConsumerWidget {
  final String societyId;
  const _Guide({required this.societyId});

  static const _icons = {
    'done': Icons.check_circle_rounded,
    'current': Icons.play_circle_fill_rounded,
    'ongoing': Icons.autorenew_rounded,
    'optional': Icons.visibility_outlined,
    'locked': Icons.lock_outline_rounded,
  };

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final p = developerAdvanceGuideProvider(societyId);
    final help = ref.watch(developerAdvanceHelpProvider).valueOrNull;
    return _async<Map<String, dynamic>>(ref.watch(p), () => ref.invalidate(p), (g) {
      final steps = [for (final s in g['steps'] as List) Map<String, dynamic>.from(s as Map)];
      final prog = Map<String, dynamic>.from(g['progress'] as Map);
      final batch = g['batch'] == null ? null : Map<String, dynamic>.from(g['batch'] as Map);
      final tabs = ['Guide', 'Dashboard', 'Migration', 'Flat-wise register', 'Adjustments', 'Recovery', 'Reconciliation'];
      return RefreshIndicator(
        onRefresh: () async => ref.invalidate(p),
        child: ListView(padding: const EdgeInsets.all(16), children: [
          Text('${prog['done']} of ${prog['total']} steps complete', key: const Key('advance-progress'),
              style: const TextStyle(fontWeight: FontWeight.w700, fontSize: 16)),
          if (batch != null) Text('Batch ${batch['batch_number']} · ${batch['status']}', style: TextStyle(color: AppTheme.textSecondary)),
          const SizedBox(height: 4),
          Text('Steps must be done in order. A step stays locked until the one before it is finished, because each one is a control on '
              'the figures that reach the books.', style: TextStyle(color: AppTheme.textSecondary, fontSize: 13)),
          const SizedBox(height: 8),
          for (final s in steps)
            Card(
              key: Key('advance-step-${s['key']}'),
              child: ExpansionTile(
                initiallyExpanded: s['status'] == 'current',
                leading: Icon(_icons['${s['status']}'] ?? Icons.circle_outlined,
                    color: s['status'] == 'done' ? AppTheme.success : s['status'] == 'locked' ? AppTheme.textSecondary : AppTheme.primary),
                title: Text('${s['title']}'),
                subtitle: Text({
                      'done': 'Done',
                      'current': 'Current step',
                      'ongoing': 'Keep monitoring',
                      'optional': 'Optional: check before posting',
                      'locked': 'Locked until the earlier steps are finished',
                    }['${s['status']}'] ??
                    ''),
                childrenPadding: const EdgeInsets.fromLTRB(16, 0, 16, 12),
                expandedCrossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text('Why: ${s['why']}'),
                  if (s['detail'] != null) Padding(padding: const EdgeInsets.only(top: 6), child: Text('${s['detail']}')),
                  if (s['status'] != 'locked' && s['status'] != 'done')
                    Padding(
                      padding: const EdgeInsets.only(top: 8),
                      child: s['can_act'] == true
                          ? OutlinedButton(
                              onPressed: () => DefaultTabController.of(context).animateTo(tabs.indexOf('${s['tab']}')),
                              child: Text('Go to ${s['tab']}'))
                          : Text('Needs a person with permission: ${s['needs']}'.replaceAll('_', ' '),
                              style: TextStyle(color: AppTheme.textSecondary, fontSize: 12.5)),
                    ),
                ],
              ),
            ),
          const SizedBox(height: 16),
          const Text('Why do the numbers differ?', style: TextStyle(fontWeight: FontWeight.w700, fontSize: 16)),
          if (help != null)
            for (final e in (help['explanations'] as List? ?? const []))
              Card(
                child: ExpansionTile(
                  title: Text('${(e as Map)['question']}'),
                  childrenPadding: const EdgeInsets.fromLTRB(16, 0, 16, 12),
                  expandedCrossAxisAlignment: CrossAxisAlignment.start,
                  children: [Text('${e['answer']}')],
                ),
              ),
        ]),
      );
    });
  }
}

class _Dashboard extends ConsumerWidget {
  final String societyId;
  const _Dashboard({required this.societyId});

  static const _hints = {
    'Pending verification': 'verification',
    'Pending handover acceptance': 'handover_acceptance',
    'Resident advance balance': 'resident_advance_balance',
    'Developer outstanding': 'developer_recoverable',
    'Unapplied bulk recoveries': 'unapplied',
  };

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final p = developerAdvanceDashboardProvider(societyId);
    return _async<Map<String, dynamic>>(ref.watch(p), () => ref.invalidate(p), (d) {
      final amounts = Map<String, dynamic>.from(d['amounts'] as Map? ?? const {});
      return RefreshIndicator(
        onRefresh: () async => ref.invalidate(p),
        child: ListView(padding: const EdgeInsets.all(16), children: [
          for (final e in amounts.entries)
            Card(
              child: ListTile(
                title: Row(children: [Flexible(child: Text(e.key)), if (_hints[e.key] != null) AdvanceHint(_hints[e.key]!)]),
                trailing: Text(advMoney(e.value), style: const TextStyle(fontWeight: FontWeight.w700)),
              ),
            ),
          Padding(
            padding: const EdgeInsets.only(top: 8),
            child: Text('Bill adjustments reduce the resident advance balance. Only money received from the developer, or an authorised '
                'settlement, reduces what the developer owes.', style: TextStyle(color: AppTheme.textSecondary, fontSize: 13)),
          ),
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

/// The flat-wise register, with a list to switch to the other reports.
class _Registers extends StatefulWidget {
  final String societyId;
  const _Registers({required this.societyId});

  @override
  State<_Registers> createState() => _RegistersState();
}

class _RegistersState extends State<_Registers> {
  String _key = 'flat_reconciliation';

  @override
  Widget build(BuildContext context) {
    return Column(children: [
      Padding(
        padding: const EdgeInsets.fromLTRB(16, 8, 16, 0),
        child: DropdownButton<String>(
          key: const Key('advance-report-picker'),
          isExpanded: true,
          value: _key,
          items: [for (final e in kAdvanceReports.entries) DropdownMenuItem(value: e.key, child: Text(e.value))],
          onChanged: (v) => setState(() => _key = v ?? _key),
        ),
      ),
      Expanded(child: _ReportTable(societyId: widget.societyId, reportKey: _key)),
    ]);
  }
}

class _Adjustments extends ConsumerWidget {
  final String societyId;
  const _Adjustments({required this.societyId});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final p = developerAdvanceReportProvider((societyId: societyId, key: 'adjustment_register'));
    final can = ref.watch(developerAdvanceGuideProvider(societyId)).valueOrNull?['permissions'] as Map?;
    final canReverse = can?['reverse_developer_advance'] == true;
    return _async<Map<String, dynamic>>(ref.watch(p), () => ref.invalidate(p), (r) {
      final rows = [for (final x in r['rows'] as List? ?? const []) Map<String, dynamic>.from(x as Map)];
      if (rows.isEmpty) return const Center(child: Text('No bill has been adjusted against a developer advance yet.'));
      return RefreshIndicator(
        onRefresh: () async => ref.invalidate(p),
        child: ListView(padding: const EdgeInsets.all(16), children: [
          Padding(
            padding: const EdgeInsets.only(bottom: 8),
            child: Row(children: [
              const Flexible(child: Text('An adjustment settles a bill from the resident\'s advance. No money is received by the society.')),
              const AdvanceHint('adjustment_status'),
            ]),
          ),
          for (final a in rows)
            Card(
              child: ListTile(
                title: Text('${a['flat']} · bill ${a['bill_number']} · ${advMoney(a['adjusted_amount'])}'),
                subtitle: Text('${a['adjusted_on']} · advance ref ${a['advance_reference']} · voucher ${a['voucher_number']}'
                    '${a['reversed'] == 'Yes' ? ' · REVERSED: ${a['reversal_reason']}' : ''}'),
                trailing: (a['reversed'] != 'Yes' && canReverse && a['id'] != null)
                    ? TextButton(
                        child: const Text('Reverse'),
                        onPressed: () async {
                          final reason = await _askText(context, 'Reverse this adjustment', 'Reason for reversal',
                              hint: 'The bill becomes payable again and the advance is given back.');
                          if (reason == null || !context.mounted) return;
                          try {
                            await ref.read(developerAdvanceApiProvider).reverseAdjustment('${a['id']}', reason);
                            ref.invalidate(p);
                            ref.invalidate(developerAdvanceDashboardProvider(societyId));
                          } catch (e) {
                            if (context.mounted) await explainAdvanceError(context, ref, e);
                          }
                        })
                    : null,
              ),
            ),
        ]),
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
      ref.invalidate(developerAdvanceGuideProvider(societyId));
      messenger.showSnackBar(SnackBar(content: Text(done)));
    } catch (e) {
      if (context.mounted) await explainAdvanceError(context, ref, e);
    }
  }

  /// Shows what posting will create. With [confirmLabel] it also asks the person to go ahead, and returns whether they did.
  Future<bool> _preview(BuildContext context, WidgetRef ref, String batchId, {String? confirmLabel}) async {
    try {
      final r = await ref.read(developerAdvanceApiProvider).preview(batchId);
      if (!context.mounted) return false;
      final cons = [for (final c in r['consolidated'] as List) Map<String, dynamic>.from(c as Map)];
      final go = await showDialog<bool>(
        context: context,
        builder: (c) => AlertDialog(
          title: const Text('Accounting entries that Post will create'),
          content: SingleChildScrollView(
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              for (final x in cons)
                Text('${x['account']}: Dr ${advMoney(x['debit'])}  Cr ${advMoney(x['credit'])}'),
              const SizedBox(height: 8),
              Text('${(r['lines'] as List).length} flat entries · total ${advMoney(r['total_debit'])}'),
              const SizedBox(height: 8),
              Text('${r['note']}'),
              if (confirmLabel != null) ...[
                const SizedBox(height: 8),
                const Text('Posting cannot be undone for the whole batch; corrections are made per advance by reversing it.'),
              ],
            ]),
          ),
          actions: [
            TextButton(onPressed: () => Navigator.pop(c, false), child: Text(confirmLabel == null ? 'Close' : 'Cancel')),
            if (confirmLabel != null)
              FilledButton(key: const Key('advance-confirm-approve-post'), onPressed: () => Navigator.pop(c, true), child: Text(confirmLabel)),
          ],
        ),
      );
      return go == true;
    } catch (e) {
      if (context.mounted) await explainAdvanceError(context, ref, e);
      return false;
    }
  }

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final api = ref.read(developerAdvanceApiProvider);
    final p = developerAdvanceBatchesProvider(societyId);
    final can = ref.watch(developerAdvanceGuideProvider(societyId)).valueOrNull?['permissions'] as Map? ?? const {};
    bool allowed(String code) => can[code] == true;
    return _async<List<Map<String, dynamic>>>(ref.watch(p), () => ref.invalidate(p), (batches) {
      return ListView(padding: const EdgeInsets.all(16), children: [
        const Text('Imports stay provisional. Nothing is posted until a batch is verified, submitted, accepted at handover, '
            'approved by someone other than the person who prepared it, and then posted.'),
        const SizedBox(height: 8),
        Align(
          alignment: Alignment.centerLeft,
          child: OutlinedButton.icon(
            icon: const Icon(Icons.download_rounded),
            label: const Text('Download template'),
            onPressed: () async {
              final messenger = ScaffoldMessenger.of(context);
              try {
                final bytes = await api.templateCsv();
                final ok = await saveFileBytes(bytes, 'developer_advance_template.csv', mimeType: 'text/csv');
                messenger.showSnackBar(SnackBar(content: Text(ok ? 'Template saved' : 'Template not saved')));
              } catch (e) {
                if (context.mounted) await explainAdvanceError(context, ref, e);
              }
            },
          ),
        ),
        const SizedBox(height: 8),
        if (allowed('import_developer_advance')) _ImportCard(societyId: societyId) else const Text('You can view batches here. Importing needs permission to import developer advances.'),
        const SizedBox(height: 12),
        if (batches.isEmpty) const Text('No batches yet. Download the template, fill it in and upload it above.'),
        for (final b in batches) _batchCard(context, ref, api, b, allowed),
      ]);
    });
  }

  /// "Prepared by A · Submitted by B · Approved by C": who did each step, by name.
  static String _people(Map<String, dynamic> b) => [
        if (b['created_by_name'] != null) 'Prepared by ${b['created_by_name']}',
        if (b['submitted_by_name'] != null) 'Submitted by ${b['submitted_by_name']}',
        if (b['approved_by_name'] != null) 'Approved by ${b['approved_by_name']}',
      ].join(' · ');

  Widget _batchCard(BuildContext context, WidgetRef ref, DeveloperAdvanceApi api, Map<String, dynamic> b, bool Function(String) allowed) {
    final status = '${b['status']}';
    final id = '${b['id']}';
    final accepted = b['handover_acceptance'] == 'accepted';
    final inFlight = const ['IMPORTED', 'UNDER_REVIEW', 'PENDING_ACCEPTANCE', 'APPROVED'].contains(status);
    Widget btn(String label, bool enabled, VoidCallback onTap, {bool filled = false}) => filled
        ? FilledButton(onPressed: enabled ? onTap : null, child: Text(label))
        : OutlinedButton(onPressed: enabled ? onTap : null, child: Text(label));
    return Card(
      key: Key('advance-batch-$id'),
      child: Padding(
        padding: const EdgeInsets.all(12),
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Text('${b['batch_number'] ?? ''} · $status', style: const TextStyle(fontWeight: FontWeight.w700)),
          Text('Total ${advMoney(b['total_amount'])} · ${b['record_count'] ?? ''} flats'),
          Text(accepted ? 'Handover accepted: ${b['handover_reference'] ?? ''}' : 'Handover not yet accepted'),
          if (_people(b).isNotEmpty) Text(_people(b), key: Key('advance-people-$id')),
          if (b['you_prepared'] == true && (status == 'PENDING_ACCEPTANCE' || status == 'UNDER_REVIEW'))
            Padding(
              padding: const EdgeInsets.only(top: 4),
              child: Text('You prepared or submitted this batch, so another approver has to approve it.',
                  key: Key('advance-maker-note-$id'), style: TextStyle(color: AppTheme.warning, fontSize: 12)),
            ),
          const SizedBox(height: 8),
          Wrap(spacing: 8, runSpacing: 4, children: [
            btn('Verify', allowed('verify_developer_advance') && (status == 'IMPORTED' || status == 'UNDER_REVIEW'),
                () => _step(context, ref, () => api.verify(id), 'Verified')),
            btn('Submit', allowed('import_developer_advance') && status == 'UNDER_REVIEW', () async {
              final total = await _askText(context, 'Submit for approval', 'Control total (₹)',
                  hint: 'Type the total from your own sheet. It must match ${advMoney(b['total_amount'])}.');
              if (total == null || !context.mounted) return;
              await _step(context, ref, () => api.submit(id, total), 'Submitted');
            }),
            btn('Handover', allowed('approve_developer_advance') && (status == 'UNDER_REVIEW' || status == 'PENDING_ACCEPTANCE'), () async {
              final ref0 = await _askText(context, 'Record handover acceptance', 'Resolution or letter reference',
                  hint: 'Confirm the society has verified the developer records and accepts the recovery claim.');
              if (ref0 == null || !context.mounted) return;
              await _step(context, ref, () => api.handover(id, true, ref0), 'Handover recorded');
            }),
            // Approve, Preview and Post in one: shows the entries first, then approves and posts in a single step.
            // A person who may only approve (or only post) still gets that one step.
            if (allowed('approve_developer_advance') && allowed('post_developer_advance'))
              btn('Approve & post', (status == 'PENDING_ACCEPTANCE' && accepted) || status == 'APPROVED', () async {
                if (!await _preview(context, ref, id, confirmLabel: 'Approve & post') || !context.mounted) return;
                await _step(context, ref, () => api.approveAndPost(id, note: 'Approved'), 'Approved and posted');
              }, filled: true)
            else ...[
              btn('Approve', allowed('approve_developer_advance') && status == 'PENDING_ACCEPTANCE' && accepted,
                  () => _step(context, ref, () => api.approve(id, 'Approved'), 'Approved')),
              btn('Preview', allowed('view_developer_advance') && (status == 'APPROVED' || status == 'PENDING_ACCEPTANCE'),
                  () => _preview(context, ref, id)),
              btn('Post', allowed('post_developer_advance') && status == 'APPROVED', () => _step(context, ref, () => api.post(id), 'Posted'),
                  filled: true),
            ],
            btn('Reject', allowed('approve_developer_advance') && inFlight, () async {
              final reason = await _askText(context, 'Reject this batch', 'Reason',
                  hint: 'Nothing is posted. Import the corrected sheet as a new batch.');
              if (reason == null || !context.mounted) return;
              await _step(context, ref, () => api.reject(id, reason), 'Batch rejected');
            }),
          ]),
        ]),
      ),
    );
  }
}

class _Recovery extends ConsumerWidget {
  final String societyId;
  const _Recovery({required this.societyId});

  Future<void> _after(WidgetRef ref) async {
    ref.invalidate(developerAdvanceRecoveriesProvider(societyId));
    ref.invalidate(developerAdvanceDashboardProvider(societyId));
    ref.invalidate(developerAdvanceGuideProvider(societyId));
  }

  Future<void> _record(BuildContext context, WidgetRef ref) async {
    final api = ref.read(developerAdvanceApiProvider);
    final devs = await api.developers(societyId);
    if (!context.mounted) return;
    if (devs.isEmpty) {
      ScaffoldMessenger.of(context).showSnackBar(const SnackBar(content: Text('No developer is on record yet. Import the advances first.')));
      return;
    }
    final amount = TextEditingController(), reference = TextEditingController(), notes = TextEditingController();
    var devId = '${devs.first['id']}';
    var date = DateTime.now();
    final ok = await showDialog<bool>(
      context: context,
      builder: (c) => StatefulBuilder(
        builder: (c, set) => AlertDialog(
          title: const Text('Record developer payment'),
          content: SingleChildScrollView(
            child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.start, children: [
              DropdownButton<String>(
                isExpanded: true,
                value: devId,
                items: [for (final d in devs) DropdownMenuItem(value: '${d['id']}', child: Text('${d['name']}'))],
                onChanged: (v) => set(() => devId = v ?? devId),
              ),
              Row(children: [
                Expanded(child: TextField(controller: amount, keyboardType: TextInputType.number,
                    decoration: const InputDecoration(labelText: 'Amount received (₹)'))),
                const AdvanceHint('recovery_amount'),
              ]),
              Row(children: [
                Expanded(child: TextField(controller: reference, decoration: const InputDecoration(labelText: 'Bank reference (UTR / cheque)'))),
                const AdvanceHint('recovery_reference'),
              ]),
              TextField(controller: notes, decoration: const InputDecoration(labelText: 'Notes (optional)')),
              const SizedBox(height: 8),
              OutlinedButton(
                onPressed: () async {
                  final d = await showDatePicker(context: c, initialDate: date, firstDate: DateTime(2000), lastDate: DateTime.now());
                  if (d != null) set(() => date = d);
                },
                child: Text('Received on ${date.toIso8601String().substring(0, 10)}'),
              ),
              const SizedBox(height: 8),
              Text('The payment is held as Unapplied until you allocate it to flats.', style: TextStyle(fontSize: 12.5, color: AppTheme.textSecondary)),
            ]),
          ),
          actions: [
            TextButton(onPressed: () => Navigator.pop(c, false), child: const Text('Cancel')),
            FilledButton(onPressed: () => Navigator.pop(c, true), child: const Text('Save')),
          ],
        ),
      ),
    );
    if (ok != true || !context.mounted) return;
    try {
      await api.recordRecovery(societyId, {
        'developer_id': devId,
        'received_on': date.toIso8601String().substring(0, 10),
        'amount': amount.text.trim(),
        'reference': reference.text.trim(),
        if (notes.text.trim().isNotEmpty) 'notes': notes.text.trim(),
        'allocations': <Map<String, dynamic>>[],
      });
      await _after(ref);
    } catch (e) {
      if (context.mounted) await explainAdvanceError(context, ref, e);
    }
  }

  Future<void> _allocate(BuildContext context, WidgetRef ref, Map<String, dynamic> rc) async {
    final api = ref.read(developerAdvanceApiProvider);
    List<Map<String, dynamic>> owed;
    try {
      final all = await api.advances(societyId);
      owed = [for (final a in all) if ((paiseOf('${a['developer_recoverable']}') ?? 0) > 0 && a['developer_id'] == rc['developer_id']) a];
    } catch (e) {
      if (context.mounted) await explainAdvanceError(context, ref, e);
      return;
    }
    if (!context.mounted) return;
    if (owed.isEmpty) {
      ScaffoldMessenger.of(context).showSnackBar(const SnackBar(content: Text('No flat has an amount left to recover from this developer.')));
      return;
    }
    final ctls = {for (final a in owed) '${a['id']}': TextEditingController()};
    final unapplied = paiseOf('${rc['unapplied']}') ?? 0;
    final ok = await showDialog<bool>(
      context: context,
      builder: (c) => AlertDialog(
        title: Text('Allocate ${advMoney(rc['unapplied'])} to flats'),
        content: SizedBox(
          width: 420,
          child: ListView(shrinkWrap: true, children: [
            const Padding(padding: EdgeInsets.only(bottom: 8), child: Text('A flat cannot be allocated more than the developer still owes for it.')),
            for (final a in owed)
              TextField(
                controller: ctls['${a['id']}'],
                keyboardType: TextInputType.number,
                decoration: InputDecoration(labelText: '${a['flat_label']} (owed ${advMoney(a['developer_recoverable'])})'),
              ),
          ]),
        ),
        actions: [
          TextButton(onPressed: () => Navigator.pop(c, false), child: const Text('Cancel')),
          FilledButton(onPressed: () => Navigator.pop(c, true), child: const Text('Allocate')),
        ],
      ),
    );
    if (ok != true || !context.mounted) return;
    final lines = [
      for (final e in ctls.entries)
        if (e.value.text.trim().isNotEmpty) {'advance_id': e.key, 'amount': e.value.text.trim()}
    ];
    final total = lines.fold<int>(0, (s, l) => s + (paiseOf('${l['amount']}') ?? 0));
    if (lines.isEmpty || total > unapplied) {
      ScaffoldMessenger.of(context).showSnackBar(SnackBar(
          content: Text(lines.isEmpty ? 'Enter an amount for at least one flat.' : 'The amounts are more than the unapplied ${advMoney(rc['unapplied'])}.')));
      return;
    }
    try {
      await api.allocate('${rc['id']}', lines);
      await _after(ref);
    } catch (e) {
      if (context.mounted) await explainAdvanceError(context, ref, e);
    }
  }

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final p = developerAdvanceRecoveriesProvider(societyId);
    final can = ref.watch(developerAdvanceGuideProvider(societyId)).valueOrNull?['permissions'] as Map? ?? const {};
    return _async<List<Map<String, dynamic>>>(ref.watch(p), () => ref.invalidate(p), (items) {
      return ListView(padding: const EdgeInsets.all(16), children: [
        Row(children: [
          if (can['record_developer_recovery'] == true)
            FilledButton.icon(icon: const Icon(Icons.add_rounded), label: const Text('Record developer payment'),
                onPressed: () => _record(context, ref)),
          const AdvanceHint('unapplied'),
        ]),
        const SizedBox(height: 8),
        if (items.isEmpty) const Text('No developer recoveries recorded yet.'),
        for (final r in items)
          Card(
            child: ListTile(
              title: Text('${r['reference'] ?? ''} · ${advMoney(r['amount'])}'),
              subtitle: Text('${r['recovery_number'] ?? ''} · ${r['allocation_status'] ?? ''} · Unapplied ${advMoney(r['unapplied'])}'),
              trailing: Wrap(spacing: 4, children: [
                if (can['allocate_developer_recovery'] == true && (paiseOf('${r['unapplied']}') ?? 0) > 0 && r['reversed'] != true)
                  TextButton(child: const Text('Allocate'), onPressed: () => _allocate(context, ref, r)),
                if (can['reverse_developer_advance'] == true && r['reversed'] != true)
                  TextButton(
                      child: const Text('Reverse'),
                      onPressed: () async {
                        final reason = await _askText(context, 'Reverse this payment', 'Reason for reversal',
                            hint: 'The original entry stays; a mirror entry cancels it.');
                        if (reason == null || !context.mounted) return;
                        try {
                          await ref.read(developerAdvanceApiProvider).reverseRecovery('${r['id']}', reason);
                          await _after(ref);
                        } catch (e) {
                          if (context.mounted) await explainAdvanceError(context, ref, e);
                        }
                      }),
              ]),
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
          Row(children: [
            Flexible(
              child: Text(d['ok'] == true ? 'All controls reconcile.' : 'Differences found. Nothing is corrected automatically.',
                  style: const TextStyle(fontWeight: FontWeight.w700)),
            ),
            const AdvanceHint('reconciliation'),
          ]),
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
      if (mounted) {
        setState(() => _error = friendlyErrorMessage(e));
        await explainAdvanceError(context, ref, e);
      }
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
          Row(children: [
            Expanded(child: TextField(controller: _developer, decoration: const InputDecoration(labelText: 'Developer name'))),
            const AdvanceHint('developer_name'),
          ]),
          const SizedBox(height: 4),
          Text('About the columns of the sheet:', style: TextStyle(fontSize: 12.5, color: AppTheme.textSecondary)),
          Wrap(spacing: 0, runSpacing: 0, crossAxisAlignment: WrapCrossAlignment.center, children: [
            for (final f in const [
              ['advance_amount', 'Amount'],
              ['payment_date', 'Payment date'],
              ['payment_reference', 'Reference'],
              ['advance_start', 'Start period'],
              ['advance_end', 'End period'],
              ['already_consumed', 'Already consumed'],
            ])
              Row(mainAxisSize: MainAxisSize.min, children: [Text(f[1], style: const TextStyle(fontSize: 12.5)), AdvanceHint(f[0])]),
          ]),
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
