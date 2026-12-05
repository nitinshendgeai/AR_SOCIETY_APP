import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:ar_society_app/core/api/api_client.dart';
import 'package:ar_society_app/core/motion/loading.dart';
import 'package:ar_society_app/core/theme/app_theme.dart';
import 'package:ar_society_app/features/agm/data/agm_api.dart';
import 'package:ar_society_app/features/agm/presentation/providers/agm_providers.dart';
import 'package:ar_society_app/features/agm/presentation/widgets/proxy_sheet.dart';
import 'package:ar_society_app/features/governance/data/governance_api.dart';
import 'package:ar_society_app/features/share_register/data/share_register_api.dart' show apiDate;
import 'package:ar_society_app/features/maintenance_billing/data/maintenance_billing_api.dart' show formatBillDate;
import 'package:ar_society_app/features/vendor/presentation/widgets/procurement_widgets.dart' show DateField;
import 'package:ar_society_app/core/layout/app_sheet.dart';
import 'package:ar_society_app/shared/utils/file_saver.dart';
import 'package:ar_society_app/shared/widgets/app_data_table.dart' show StatusPill;
import 'package:ar_society_app/shared/widgets/app_form.dart';
import 'package:ar_society_app/shared/widgets/app_widgets.dart';

/// One AGM / SGM: its notice, who has been served, the proxies received, and the quorum.
class AgmMeetingScreen extends ConsumerStatefulWidget {
  final Meeting meeting;
  const AgmMeetingScreen({super.key, required this.meeting});

  @override
  ConsumerState<AgmMeetingScreen> createState() => _AgmMeetingScreenState();
}

class _AgmMeetingScreenState extends ConsumerState<AgmMeetingScreen> with SingleTickerProviderStateMixin {
  late final TabController _tabs = TabController(length: 4, vsync: this);

  @override
  void dispose() {
    _tabs.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final m = widget.meeting;
    return AppPage(
      title: m.title,
      bottom: TabBar(
          controller: _tabs,
          isScrollable: true,
          tabs: const [Tab(text: 'Notice'), Tab(text: 'Served'), Tab(text: 'Proxies'), Tab(text: 'Quorum')]),
      body: TabBarView(controller: _tabs, children: [
        _NoticeTab(meeting: m),
        _ServedTab(meeting: m),
        _ProxiesTab(meeting: m),
        _QuorumTab(meeting: m),
      ]),
    );
  }
}

const _pad = EdgeInsets.fromLTRB(16, 12, 16, 96);

Widget _error(Object e) => ListView(children: [
      Padding(padding: const EdgeInsets.all(24), child: Text(friendlyErrorMessage(e), style: TextStyle(color: AppTheme.error))),
    ]);

Widget _banner(IconData icon, Color color, String text) => Container(
      margin: const EdgeInsets.only(bottom: 8),
      padding: const EdgeInsets.all(12),
      decoration: BoxDecoration(color: color.withValues(alpha: 0.12), borderRadius: BorderRadius.circular(10)),
      child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Icon(icon, size: 18, color: color),
        const SizedBox(width: 8),
        Expanded(child: Text(text, style: const TextStyle(fontSize: 13))),
      ]),
    );

// ── Notice ───────────────────────────────────────────────────────────────────

class _NoticeTab extends ConsumerStatefulWidget {
  final Meeting meeting;
  const _NoticeTab({required this.meeting});

  @override
  ConsumerState<_NoticeTab> createState() => _NoticeTabState();
}

class _NoticeTabState extends ConsumerState<_NoticeTab> {
  final _signed = TextEditingController();
  final _designation = TextEditingController(text: 'Hon. Secretary');
  NoticeDraft? _draft;
  Object? _error;
  bool _busy = false;

  @override
  void initState() {
    super.initState();
    _preview();
  }

  @override
  void dispose() {
    _signed.dispose();
    _designation.dispose();
    super.dispose();
  }

  Map<String, dynamic> get _body => {
        if (_signed.text.trim().isNotEmpty) 'signed_by': _signed.text.trim(),
        if (_designation.text.trim().isNotEmpty) 'designation': _designation.text.trim(),
      };

  Future<void> _preview() async {
    setState(() => _busy = true);
    try {
      final d = await ref.read(agmApiProvider).draft(widget.meeting.id, _body);
      if (mounted) {
        setState(() {
          _draft = d;
          _error = null;
          _busy = false;
        });
      }
    } catch (e) {
      if (mounted) {
        setState(() {
          _error = e;
          _busy = false;
        });
      }
    }
  }

  Future<void> _download(IssuedNotice n) async {
    try {
      final bytes = await ref.read(agmApiProvider).noticePdf(n.id);
      final name = 'notice-${apiDate(n.noticeDate)}${n.revision == 1 ? '' : '-rev${n.revision}'}.pdf';
      final saved = await saveFileBytes(bytes, name, mimeType: 'application/pdf');
      if (mounted && saved) AppToast.success(context, 'Saved $name');
    } catch (e) {
      if (mounted) showErrorToast(context, e);
    }
  }

  Future<void> _issue() async {
    setState(() => _busy = true);
    try {
      await ref.read(agmApiProvider).issue(widget.meeting.id, _body);
      ref.invalidate(agmNoticesProvider(widget.meeting.id));
      if (mounted) {
        setState(() => _busy = false);
        AppToast.success(context, 'Notice issued. Record who it is served on in the Served tab.');
      }
    } catch (e) {
      if (mounted) {
        setState(() => _busy = false);
        showErrorToast(context, e);
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    final d = _draft;
    final issued = ref.watch(agmNoticesProvider(widget.meeting.id)).valueOrNull ?? const <IssuedNotice>[];
    final scheduled = widget.meeting.status == 'scheduled';
    return ListView(padding: _pad, children: [
      FormFieldBox(label: 'Signed by', child: TextField(controller: _signed, maxLength: 200, decoration: const InputDecoration(hintText: 'e.g. Meena Rao'))),
      FormFieldBox(label: 'Designation', child: TextField(controller: _designation, maxLength: 100)),
      Align(
        alignment: Alignment.centerLeft,
        child: TextButton.icon(onPressed: _busy ? null : _preview, icon: const Icon(Icons.refresh_rounded, size: 18), label: const Text('Update preview')),
      ),
      if (_error != null) Text(friendlyErrorMessage(_error!), style: TextStyle(color: AppTheme.error)),
      if (d == null && _error == null) const Padding(padding: EdgeInsets.all(24), child: Center(child: CircularProgressIndicator())),
      if (d != null) ...[
        d.compliant
            ? _banner(Icons.check_circle_outline_rounded, AppTheme.success, '${d.daysGiven} days\' notice: ${d.requiredDays} are required.')
            : _banner(Icons.error_outline_rounded, AppTheme.error,
                'Only ${d.daysGiven < 0 ? 0 : d.daysGiven} day(s) of notice: ${d.requiredDays} are required. Issue it by ${formatBillDate(d.latestNoticeDate)} or move the meeting.'),
        for (final w in d.warnings.where((w) => !w.startsWith('Only '))) _banner(Icons.warning_amber_rounded, AppTheme.warning, w),
        Card(
          child: Padding(padding: const EdgeInsets.all(14), child: SelectableText(d.body, style: const TextStyle(fontSize: 13, height: 1.4))),
        ),
        const SizedBox(height: 8),
        Row(children: [
          Expanded(
            child: OutlinedButton.icon(
                onPressed: () async {
                  await Clipboard.setData(ClipboardData(text: d.body));
                  if (context.mounted) AppToast.success(context, 'Notice copied');
                },
                icon: const Icon(Icons.copy_rounded, size: 18),
                label: const Text('Copy text')),
          ),
          const SizedBox(width: 8),
          Expanded(
            child: AppPrimaryButton(
                label: issued.isEmpty ? 'Issue notice' : 'Issue revised notice',
                isLoading: _busy,
                onPressed: _busy || !scheduled ? null : _issue),
          ),
        ]),
        if (!scheduled)
          Padding(
            padding: const EdgeInsets.only(top: 6),
            child: Text('This meeting is ${widget.meeting.status}, so no new notice can be issued.', style: TextStyle(fontSize: 12, color: AppTheme.textSecondary)),
          ),
      ],
      if (issued.isNotEmpty) ...[
        const SizedBox(height: 20),
        Text('Notices issued', style: TextStyle(fontSize: 13, fontWeight: FontWeight.w700, color: AppTheme.primary)),
        const SizedBox(height: 6),
        for (final n in issued)
          Card(
            child: ExpansionTile(
              title: Text('Notice ${n.revision == 1 ? '' : '(revision ${n.revision}) '}dated ${formatBillDate(n.noticeDate)}'),
              subtitle: Text('${n.served} of ${n.members} flats served'),
              childrenPadding: const EdgeInsets.all(14),
              children: [
                Align(alignment: Alignment.centerLeft, child: SelectableText(n.body, style: const TextStyle(fontSize: 13, height: 1.4))),
                Align(
                  alignment: Alignment.centerLeft,
                  child: TextButton.icon(
                      onPressed: () => _download(n), icon: const Icon(Icons.picture_as_pdf_rounded, size: 18), label: const Text('Download PDF')),
                ),
              ],
            ),
          ),
      ],
    ]);
  }
}

// ── Served (dispatch tracker) ────────────────────────────────────────────────

class _ServedTab extends ConsumerWidget {
  final Meeting meeting;
  const _ServedTab({required this.meeting});

  Future<(String, DateTime)?> _askMode(BuildContext context, String title) async {
    var mode = 'hand';
    DateTime? on = DateTime.now();
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => StatefulBuilder(
        builder: (ctx, setLocal) => AlertDialog(
          title: Text(title),
          content: Column(mainAxisSize: MainAxisSize.min, children: [
            DropdownButtonFormField<String>(
              initialValue: mode,
              decoration: const InputDecoration(labelText: 'How it was served'),
              items: [for (final m in kDispatchModes) DropdownMenuItem(value: m.$1, child: Text(m.$2))],
              onChanged: (v) => setLocal(() => mode = v ?? 'hand'),
            ),
            DateField(label: 'Served on', value: on, required: true, lastDate: DateTime.now(), onChanged: (d) => setLocal(() => on = d)),
          ]),
          actions: [
            TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Back')),
            FilledButton(onPressed: on == null ? null : () => Navigator.pop(ctx, true), child: const Text('Record')),
          ],
        ),
      ),
    );
    return ok == true && on != null ? (mode, on!) : null;
  }

  Future<void> _run(BuildContext context, WidgetRef ref, Future<void> Function() step, String done) async {
    try {
      await step();
      ref.invalidate(agmNoticesProvider(meeting.id));
      if (context.mounted) AppToast.success(context, done);
    } catch (e) {
      if (context.mounted) showErrorToast(context, e);
    }
  }

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final async = ref.watch(agmNoticesProvider(meeting.id));
    return RefreshIndicator(
      onRefresh: () async => ref.invalidate(agmNoticesProvider(meeting.id)),
      child: async.when(
        loading: () => const SkeletonList(),
        error: (e, _) => _error(e),
        data: (notices) {
          if (notices.isEmpty) {
            return ListView(padding: _pad, children: const [
              AppEmptyState(icon: Icons.mark_email_read_outlined, title: 'No notice issued yet', subtitle: 'Issue the notice first, then record who it was served on.'),
            ]);
          }
          final n = notices.last; // the latest revision is the one being served
          final api = ref.read(agmApiProvider);
          return ListView(padding: _pad, children: [
            KpiGrid(cards: [
              KpiCard(icon: Icons.send_rounded, label: 'Served', value: '${n.served} / ${n.members}', color: n.served == n.members ? AppTheme.success : AppTheme.primary),
              KpiCard(icon: Icons.mark_email_read_rounded, label: 'Acknowledged', value: '${n.acknowledged}', color: AppTheme.primary),
              KpiCard(icon: Icons.schedule_rounded, label: 'Served late', value: '${n.late}', color: n.late == 0 ? AppTheme.success : AppTheme.error),
            ]),
            const SizedBox(height: 12),
            if (n.served < n.members)
              AppPrimaryButton(
                  label: 'Serve all ${n.members - n.served} remaining flats',
                  onPressed: () async {
                    final a = await _askMode(context, 'Serve the remaining flats');
                    if (a != null && context.mounted) {
                      await _run(context, ref, () => api.dispatch(n.id, mode: a.$1, on: a.$2), 'Recorded');
                    }
                  }),
            const SizedBox(height: 8),
            for (final r in n.rows)
              Card(
                margin: const EdgeInsets.only(bottom: 6),
                child: ListTile(
                  dense: true,
                  title: Text(r.flatLabel, style: const TextStyle(fontWeight: FontWeight.w600)),
                  subtitle: Text(r.served
                      ? '${dispatchModeLabel(r.mode)} on ${formatBillDate(r.dispatchedOn!)}${r.acknowledgedOn != null ? ' · acknowledged ${formatBillDate(r.acknowledgedOn!)}' : ''}'
                      : 'Not served yet'),
                  trailing: r.served
                      ? (r.onTime == false
                          ? StatusPill('Late', AppTheme.error)
                          : (r.acknowledgedOn != null ? StatusPill('Acknowledged', AppTheme.success) : StatusPill('Served', AppTheme.primary)))
                      : StatusPill('Pending', AppTheme.warning),
                  onTap: () async {
                    if (!r.served) {
                      final a = await _askMode(context, 'Served on ${r.flatLabel}');
                      if (a != null && context.mounted) {
                        await _run(context, ref, () => api.dispatch(n.id, mode: a.$1, on: a.$2, flatIds: [r.flatId]), 'Recorded');
                      }
                    } else if (r.acknowledgedOn == null) {
                      final on = await showDatePicker(
                          context: context,
                          initialDate: DateTime.now(),
                          firstDate: r.dispatchedOn!,
                          lastDate: DateTime.now(),
                          helpText: 'Acknowledged on');
                      if (on != null && context.mounted) {
                        await _run(context, ref, () => api.acknowledge(n.id, r.flatId, on), 'Acknowledgement recorded');
                      }
                    }
                  },
                ),
              ),
          ]);
        },
      ),
    );
  }
}

// ── Proxies ──────────────────────────────────────────────────────────────────

class _ProxiesTab extends ConsumerWidget {
  final Meeting meeting;
  const _ProxiesTab({required this.meeting});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final async = ref.watch(agmProxiesProvider(meeting.id));
    return RefreshIndicator(
      onRefresh: () async => ref.invalidate(agmProxiesProvider(meeting.id)),
      child: async.when(
        loading: () => const SkeletonList(),
        error: (e, _) => _error(e),
        data: (all) {
          final live = all.where((p) => !p.revoked).toList();
          return ListView(padding: _pad, children: [
            FilledButton.icon(
                onPressed: () => showAppSheet(context: context, builder: (_) => ProxySheet(meetingId: meeting.id)),
                icon: const Icon(Icons.add_rounded),
                label: const Text('Record a proxy')),
            const SizedBox(height: 12),
            if (all.isEmpty)
              const AppEmptyState(icon: Icons.how_to_reg_outlined, title: 'No proxies received', subtitle: 'Record each written proxy a member lodges before the meeting.')
            else
              for (final p in [...live, ...all.where((p) => p.revoked)])
                Card(
                  margin: const EdgeInsets.only(bottom: 8),
                  child: ListTile(
                    title: Text('${p.flatLabel}: ${p.givenBy} → ${p.holderName}${p.holderFlatLabel == null ? '' : ' (${p.holderFlatLabel})'}',
                        style: TextStyle(decoration: p.revoked ? TextDecoration.lineThrough : null)),
                    subtitle: Text('Received ${formatBillDate(p.receivedOn)}${p.revoked ? ' · revoked' : ''}'),
                    trailing: p.revoked
                        ? null
                        : TextButton(
                            onPressed: () async {
                              try {
                                await ref.read(agmApiProvider).revokeProxy(p.id);
                                ref.invalidate(agmProxiesProvider(meeting.id));
                                ref.invalidate(agmQuorumProvider(meeting.id));
                                if (context.mounted) AppToast.success(context, 'Proxy revoked');
                              } catch (e) {
                                if (context.mounted) showErrorToast(context, e);
                              }
                            },
                            child: const Text('Revoke')),
                  ),
                ),
          ]);
        },
      ),
    );
  }
}

// ── Quorum ───────────────────────────────────────────────────────────────────

class _QuorumTab extends ConsumerStatefulWidget {
  final Meeting meeting;
  const _QuorumTab({required this.meeting});

  @override
  ConsumerState<_QuorumTab> createState() => _QuorumTabState();
}

class _QuorumTabState extends ConsumerState<_QuorumTab> {
  Map<String, String>? _marks; // flat id -> self | proxy; absent = not present
  bool _saving = false;

  Future<void> _save() async {
    setState(() => _saving = true);
    try {
      await ref.read(agmApiProvider).setAttendance(widget.meeting.id, _marks ?? {});
      ref.invalidate(agmQuorumProvider(widget.meeting.id));
      if (mounted) {
        setState(() {
          _marks = null;
          _saving = false;
        });
        AppToast.success(context, 'Attendance saved');
      }
    } catch (e) {
      if (mounted) {
        setState(() => _saving = false);
        showErrorToast(context, e);
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    final id = widget.meeting.id;
    final q = ref.watch(agmQuorumProvider(id));
    final proxies = ref.watch(agmProxiesProvider(id)).valueOrNull ?? const <Proxy>[];
    final byFlat = {for (final p in proxies.where((p) => !p.revoked)) p.flatId: p};
    return RefreshIndicator(
      onRefresh: () async => ref.invalidate(agmQuorumProvider(id)),
      child: q.when(
        loading: () => const SkeletonList(),
        error: (e, _) => _error(e),
        data: (quorum) {
          final saved = {for (final e in quorum.entries) e.flatId: e.mode};
          final marks = _marks ?? saved;
          final self = marks.values.where((v) => v == 'self').length;
          final prox = marks.values.where((v) => v == 'proxy').length;
          final present = self + prox;
          final met = present >= quorum.required && quorum.members > 0;
          final flats = ref.watch(agmFlatsProvider);
          return ListView(padding: _pad, children: [
            KpiGrid(cards: [
              KpiCard(icon: Icons.groups_rounded, label: 'Members (flats)', value: '${quorum.members}', color: AppTheme.primary),
              KpiCard(icon: Icons.rule_rounded, label: 'Quorum needed', value: '${quorum.required}', color: AppTheme.primary),
              KpiCard(icon: Icons.how_to_reg_rounded, label: 'Present', value: '$present ($self + $prox proxy)', color: met ? AppTheme.success : AppTheme.warning),
            ]),
            const SizedBox(height: 12),
            met
                ? _banner(Icons.check_circle_outline_rounded, AppTheme.success, 'Quorum is met.')
                : _banner(Icons.warning_amber_rounded, AppTheme.warning,
                    '${quorum.required - present} more needed. ${quorum.adjournedNote ?? ''}'.trim()),
            if (quorum.isDefaultRules) _banner(Icons.info_outline_rounded, AppTheme.warning, 'The quorum uses the app\'s default rule: set yours in Rules.'),
            const SizedBox(height: 4),
            Text('Mark who is present', style: TextStyle(fontSize: 13, fontWeight: FontWeight.w700, color: AppTheme.primary)),
            const SizedBox(height: 6),
            flats.when(
              loading: () => const LinearProgressIndicator(),
              error: (e, _) => Text(friendlyErrorMessage(e), style: TextStyle(color: AppTheme.error)),
              data: (list) => Column(children: [
                for (final f in list)
                  Card(
                    margin: const EdgeInsets.only(bottom: 6),
                    child: Padding(
                      padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 6),
                      child: Row(children: [
                        Expanded(child: Text(f.$2, style: const TextStyle(fontWeight: FontWeight.w600))),
                        SegmentedButton<String>(
                          showSelectedIcon: false,
                          emptySelectionAllowed: true,
                          segments: [
                            const ButtonSegment(value: 'self', label: Text('Present')),
                            if (byFlat.containsKey(f.$1)) const ButtonSegment(value: 'proxy', label: Text('Proxy')),
                          ],
                          selected: marks[f.$1] == null ? <String>{} : {marks[f.$1]!},
                          onSelectionChanged: (s) => setState(() {
                            final next = Map<String, String>.of(marks);
                            s.isEmpty ? next.remove(f.$1) : next[f.$1] = s.first;
                            _marks = next;
                          }),
                        ),
                      ]),
                    ),
                  ),
              ]),
            ),
            const SizedBox(height: 8),
            AppPrimaryButton(label: 'Save attendance', isLoading: _saving, onPressed: _saving || _marks == null ? null : _save),
          ]);
        },
      ),
    );
  }
}
