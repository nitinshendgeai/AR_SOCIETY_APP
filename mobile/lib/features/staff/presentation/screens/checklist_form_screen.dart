import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:ar_society_app/core/api/api_client.dart';
import 'package:ar_society_app/core/motion/loading.dart';
import 'package:ar_society_app/core/theme/app_theme.dart';
import 'package:ar_society_app/features/society_structure/presentation/providers/structure_providers.dart';
import 'package:ar_society_app/features/staff/data/checklist_forms_api.dart';
import 'package:ar_society_app/features/staff/presentation/widgets/staff_widgets.dart';
import 'package:ar_society_app/shared/widgets/app_form.dart' show AppPage;
import 'package:ar_society_app/shared/widgets/app_widgets.dart';

/// "Checklist forms" block of My Duties: the floor-wise and common-area checklists the manager set up for
/// this staff member's trade. Shows nothing when there are none.
class ChecklistFormsSection extends ConsumerWidget {
  final String societyId;
  const ChecklistFormsSection({super.key, required this.societyId});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final forms = ref.watch(checklistFormsProvider(societyId)).valueOrNull ?? const <ChecklistFormInfo>[];
    if (forms.isEmpty) return const SizedBox.shrink();
    return Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
      const SectionHeader(title: 'Checklist forms'),
      const SizedBox(height: 12),
      for (final f in forms)
        Padding(
          padding: const EdgeInsets.only(bottom: 10),
          child: Card(
            margin: EdgeInsets.zero,
            child: ListTile(
              key: Key('form-${f.templateId}'),
              leading: Icon(f.isFloorWise ? Icons.layers_rounded : Icons.meeting_room_rounded, color: AppTheme.primary),
              title: Text(f.name),
              subtitle: Text([
                f.isFloorWise ? 'Floor-wise' : 'Common area',
                '${f.itemCount} points',
                if (f.submittedToday > 0) 'done ${f.submittedToday}× today',
                if (f.lastSubmittedAt != null) 'last ${formStamp(f.lastSubmittedAt!)}',
              ].join(' · ')),
              trailing: const Icon(Icons.chevron_right_rounded),
              onTap: () => Navigator.of(context)
                  .push(MaterialPageRoute<void>(builder: (_) => ChecklistFormScreen(societyId: societyId, form: f)))
                  .then((_) => ref.invalidate(checklistFormsProvider(societyId))),
            ),
          ),
        ),
      const SizedBox(height: 8),
    ]);
  }
}

/// Fill in one form: pick the floor (wing, then floor) or the common area, then mark every point.
class ChecklistFormScreen extends ConsumerStatefulWidget {
  final String societyId;
  final ChecklistFormInfo form;
  const ChecklistFormScreen({super.key, required this.societyId, required this.form});

  @override
  ConsumerState<ChecklistFormScreen> createState() => _ChecklistFormScreenState();
}

class _ChecklistFormScreenState extends ConsumerState<ChecklistFormScreen> {
  String? _wingId, _areaId;
  int? _floor;
  final _results = <String, String>{};
  final _notes = <String, TextEditingController>{};
  final _overall = TextEditingController();
  bool _saving = false;

  @override
  void dispose() {
    for (final c in _notes.values) {
      c.dispose();
    }
    _overall.dispose();
    super.dispose();
  }

  TextEditingController _noteFor(String id) => _notes.putIfAbsent(id, TextEditingController.new);

  void _reset() {
    _results.clear();
    for (final c in _notes.values) {
      c.clear();
    }
    _overall.clear();
  }

  bool get _hasTarget => widget.form.isFloorWise ? (_wingId != null && _floor != null) : _areaId != null;

  void _snack(String m, {bool error = false}) => ScaffoldMessenger.of(context).showSnackBar(SnackBar(
        content: Text(m),
        backgroundColor: error ? AppTheme.error : null,
        behavior: SnackBarBehavior.floating,
      ));

  Future<void> _submit(FormSheet sheet) async {
    for (final l in sheet.items) {
      final r = _results[l.itemId];
      if (r == null) {
        _snack('Mark "${l.title}" first.', error: true);
        return;
      }
      if (r == 'na' && l.isRequired) {
        _snack('"${l.title}" cannot be skipped.', error: true);
        return;
      }
      if (r == 'issue' && _noteFor(l.itemId).text.trim().isEmpty) {
        _snack('Write what is wrong with "${l.title}".', error: true);
        return;
      }
    }
    setState(() => _saving = true);
    try {
      final issues = await ref.read(checklistFormsApiProvider).submit(
            widget.societyId,
            widget.form.templateId,
            wingId: _wingId,
            floor: _floor,
            areaId: _areaId,
            results: [
              for (final l in sheet.items)
                {
                  'item_id': l.itemId,
                  'result': _results[l.itemId],
                  if (_results[l.itemId] == 'issue') 'note': _noteFor(l.itemId).text.trim(),
                },
            ],
            note: _overall.text,
          );
      if (!mounted) return;
      _snack(issues == 0 ? 'Saved - all fine.' : 'Saved - $issues issue(s) reported.');
      _invalidate();
      setState(_reset);
    } catch (e) {
      if (mounted) _snack(friendlyErrorMessage(e), error: true);
    } finally {
      if (mounted) setState(() => _saving = false);
    }
  }

  void _invalidate() {
    ref.invalidate(checklistFormHistoryProvider((societyId: widget.societyId, templateId: widget.form.templateId)));
    if (_wingId != null) {
      ref.invalidate(
          checklistFormFloorsProvider((societyId: widget.societyId, templateId: widget.form.templateId, wingId: _wingId!)));
    }
    ref.invalidate(checklistFormAreasProvider((societyId: widget.societyId, templateId: widget.form.templateId)));
  }

  @override
  Widget build(BuildContext context) {
    final f = widget.form;
    return AppPage(
      title: f.name,
      body: ListView(padding: const EdgeInsets.all(20), children: [
        if ((f.description ?? '').isNotEmpty)
          Padding(padding: const EdgeInsets.only(bottom: 12), child: Text(f.description!)),
        // The date lookup is always on top (not at the bottom, and shown even while there are no entries yet).
        _History(societyId: widget.societyId, templateId: f.templateId, byDate: true),
        ...(f.isFloorWise ? _floorPicker() : _areaPicker()),
        const SizedBox(height: 16),
        if (!_hasTarget)
          AppEmptyState(
            icon: Icons.fact_check_outlined,
            title: f.isFloorWise ? 'Choose a wing and a floor' : 'Choose the area',
            subtitle: 'Then mark each point OK or Issue.',
          )
        else
          _sheet(),
        const SizedBox(height: 24),
        _History(societyId: widget.societyId, templateId: f.templateId, byDate: false),
      ]),
    );
  }

  List<Widget> _floorPicker() {
    final wings = ref.watch(wingsProvider);
    return wings.when(
      loading: () => [const Padding(padding: EdgeInsets.all(24), child: AppLoader())],
      error: (e, _) => [
        AppErrorState(compact: true, message: friendlyErrorMessage(e), onRetry: () => ref.invalidate(wingsProvider))
      ],
      data: (list) {
        final wingList = list.where((w) => w.isActive).toList();
        final floors = _wingId == null
            ? null
            : ref.watch(checklistFormFloorsProvider(
                (societyId: widget.societyId, templateId: widget.form.templateId, wingId: _wingId!)));
        return [
          DropdownButtonFormField<String>(
            key: const Key('form-wing'),
            value: _wingId,
            decoration: const InputDecoration(labelText: 'Wing'),
            items: [for (final w in wingList) DropdownMenuItem(value: w.id, child: Text(w.name))],
            onChanged: (v) => setState(() {
              _wingId = v;
              _floor = null;
              _reset();
            }),
          ),
          const SizedBox(height: 12),
          if (floors != null)
            floors.when(
              loading: () => const Padding(padding: EdgeInsets.all(12), child: LinearProgressIndicator()),
              error: (e, _) => AppErrorState(compact: true, message: friendlyErrorMessage(e), onRetry: () => ref.invalidate(checklistFormFloorsProvider((societyId: widget.societyId, templateId: widget.form.templateId, wingId: _wingId!)))),
              data: (fl) => DropdownButtonFormField<int>(
                key: const Key('form-floor'),
                value: _floor,
                isExpanded: true,
                decoration: const InputDecoration(labelText: 'Floor'),
                items: [
                  for (final t in fl)
                    DropdownMenuItem(
                      value: t.floorNumber,
                      child: Text(t.doneToday ? '${t.name}  ✓ done today' : t.name, overflow: TextOverflow.ellipsis),
                    ),
                ],
                onChanged: (v) => setState(() {
                  _floor = v;
                  _reset();
                }),
              ),
            ),
        ];
      },
    );
  }

  List<Widget> _areaPicker() {
    final key = (societyId: widget.societyId, templateId: widget.form.templateId);
    return ref.watch(checklistFormAreasProvider(key)).when(
          loading: () => [const Padding(padding: EdgeInsets.all(24), child: AppLoader())],
          error: (e, _) => [
            AppErrorState(compact: true, message: friendlyErrorMessage(e), onRetry: () => ref.invalidate(checklistFormAreasProvider(key)))
          ],
          data: (areas) {
            if (areas.isEmpty) {
              return const [
                AppEmptyState(
                  icon: Icons.meeting_room_outlined,
                  title: 'No common areas yet',
                  subtitle: 'Your manager adds the common areas (lobby, terrace, parking...) first.',
                )
              ];
            }
            return [
              DropdownButtonFormField<String>(
                key: const Key('form-area'),
                value: areas.any((a) => a.areaId == _areaId) ? _areaId : null,
                isExpanded: true,
                decoration: const InputDecoration(labelText: 'Area'),
                items: [
                  for (final a in areas)
                    DropdownMenuItem(
                      value: a.areaId,
                      child: Text(a.doneToday ? '${a.name}  ✓ done today' : a.name, overflow: TextOverflow.ellipsis),
                    ),
                ],
                onChanged: (v) => setState(() {
                  _areaId = v;
                  _reset();
                }),
              ),
            ];
          },
        );
  }

  Widget _sheet() {
    final sheetFuture = ref.watch(_sheetProvider((
      societyId: widget.societyId,
      templateId: widget.form.templateId,
      wingId: widget.form.isFloorWise ? _wingId : null,
      floor: widget.form.isFloorWise ? _floor : null,
      areaId: widget.form.isFloorWise ? null : _areaId,
    )));
    return sheetFuture.when(
      loading: () => const Padding(padding: EdgeInsets.all(24), child: AppLoader()),
      error: (e, _) => AppErrorState(compact: true, message: friendlyErrorMessage(e), onRetry: () => ref.invalidate(_sheetProvider)),
      data: (sheet) {
        return Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Text(sheet.target, style: const TextStyle(fontSize: 16, fontWeight: FontWeight.w700)),
          if (sheet.lastSubmittedAt != null)
            Padding(
              padding: const EdgeInsets.only(top: 4),
              child: Text(
                'Last done ${formStamp(sheet.lastSubmittedAt!)}${sheet.lastSubmittedBy == null ? '' : ' by ${sheet.lastSubmittedBy}'}',
                style: TextStyle(color: AppTheme.textSecondary, fontSize: 12),
              ),
            ),
          const SizedBox(height: 12),
          if (sheet.items.isEmpty)
            const AppEmptyState(
                icon: Icons.list_alt_rounded, title: 'No points in this form', subtitle: 'Ask your manager to add the points.')
          else ...[
            for (final l in sheet.items) _line(l),
            const SizedBox(height: 8),
            TextField(
              key: const Key('form-note'),
              controller: _overall,
              maxLines: 2,
              decoration: const InputDecoration(labelText: 'Overall remark (optional)'),
            ),
            const SizedBox(height: 16),
            FilledButton.icon(
              key: const Key('form-submit'),
              onPressed: _saving ? null : () => _submit(sheet),
              icon: const Icon(Icons.check_rounded),
              label: Text(_saving ? 'Saving...' : 'Submit'),
            ),
          ],
        ]);
      },
    );
  }

  Widget _line(FormLine l) {
    final r = _results[l.itemId];
    return Card(
      margin: const EdgeInsets.only(bottom: 10),
      child: Padding(
        padding: const EdgeInsets.all(12),
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Text(l.isRequired ? '${l.title} *' : l.title, style: const TextStyle(fontWeight: FontWeight.w600)),
          if ((l.description ?? '').isNotEmpty)
            Padding(
              padding: const EdgeInsets.only(top: 2),
              child: Text(l.description!, style: TextStyle(color: AppTheme.textSecondary, fontSize: 12)),
            ),
          const SizedBox(height: 8),
          Wrap(spacing: 8, children: [
            for (final (value, label) in const [('ok', 'OK'), ('issue', 'Issue'), ('na', 'N/A')])
              if (value != 'na' || !l.isRequired)
                ChoiceChip(
                  key: Key('line-${l.itemId}-$value'),
                  label: Text(label),
                  selected: r == value,
                  onSelected: (_) => setState(() => _results[l.itemId] = value),
                ),
          ]),
          if (r == 'issue')
            Padding(
              padding: const EdgeInsets.only(top: 8),
              child: TextField(
                key: Key('line-note-${l.itemId}'),
                controller: _noteFor(l.itemId),
                decoration: const InputDecoration(labelText: 'What is wrong?'),
              ),
            ),
        ]),
      ),
    );
  }
}

typedef _SheetKey = ({String societyId, String templateId, String? wingId, int? floor, String? areaId});
final _sheetProvider = FutureProvider.autoDispose.family<FormSheet, _SheetKey>(
  (ref, k) => ref
      .watch(checklistFormsApiProvider)
      .sheet(k.societyId, k.templateId, wingId: k.wingId, floor: k.floor, areaId: k.areaId),
);

/// The entries already made: the latest ones, or, once a date is picked, everything filled in on that day with every
/// line as it was marked. Entries are records: they are only ever read.
class _History extends ConsumerStatefulWidget {
  final String societyId, templateId;

  /// true: the date row (always shown) and, once a day is picked, that day's entries. false: the latest entries.
  final bool byDate;
  const _History({required this.societyId, required this.templateId, required this.byDate});

  @override
  ConsumerState<_History> createState() => _HistoryState();
}

class _HistoryState extends ConsumerState<_History> {
  /// Today unless another date was picked: nobody has to pick a date to see today.
  late DateTime _day = _today();

  static DateTime _today() {
    final n = DateTime.now();
    return DateTime(n.year, n.month, n.day);
  }

  bool get _isToday => _day == _today();

  Future<void> _choose() async {
    final now = DateTime.now();
    final d = await showDatePicker(
        context: context, initialDate: _day, firstDate: DateTime(now.year - 1), lastDate: now);
    if (d != null) setState(() => _day = d);
  }

  static String _dayText(DateTime d) =>
      '${d.year.toString().padLeft(4, '0')}-${d.month.toString().padLeft(2, '0')}-${d.day.toString().padLeft(2, '0')}';

  static (IconData, Color, String) _mark(String result) => switch (result) {
        'ok' => (Icons.check_circle_rounded, AppTheme.success, 'OK'),
        'issue' => (Icons.error_rounded, AppTheme.warning, 'Issue'),
        _ => (Icons.remove_circle_outline_rounded, AppTheme.textSecondary, 'N/A'),
      };

  @override
  Widget build(BuildContext context) {
    final key = (societyId: widget.societyId, templateId: widget.templateId);
    final async = widget.byDate
        ? ref.watch(checklistFormDayProvider((societyId: widget.societyId, templateId: widget.templateId, day: _day)))
        : ref.watch(checklistFormHistoryProvider(key));
    final rows = async.valueOrNull ?? const <FormSubmissionInfo>[];
    if (!widget.byDate && rows.isEmpty) return const SizedBox.shrink();
    return Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
      if (widget.byDate) _dateRow() else const SectionHeader(title: 'Recent entries'),
      ..._entries(rows),
    ]);
  }

  Widget _dateRow() => Padding(
        padding: const EdgeInsets.only(bottom: 8),
        child: Row(children: [
          const Icon(Icons.event_note_rounded, size: 18),
          const SizedBox(width: 8),
          const Expanded(child: Text('See entries of a date', style: TextStyle(fontWeight: FontWeight.w600))),
          TextButton.icon(
            key: const Key('form-history-day'),
            icon: const Icon(Icons.calendar_today_rounded, size: 16),
            label: Text(_isToday ? 'Today · ${_dayText(_day)}' : _dayText(_day)),
            onPressed: _choose,
          ),
          if (!_isToday)
            IconButton(
              key: const Key('form-history-clear'),
              tooltip: 'Back to today',
              icon: const Icon(Icons.today_rounded),
              onPressed: () => setState(() => _day = _today()),
            ),
        ]),
      );

  List<Widget> _entries(List<FormSubmissionInfo> rows) {
    return [
      if (widget.byDate && !_isToday)
        Padding(
          padding: const EdgeInsets.only(bottom: 4),
          child: Text('Read only. Entries made on this day cannot be changed.',
              style: TextStyle(fontSize: 11, color: AppTheme.textSecondary)),
        ),
      if (rows.isEmpty)
        Padding(
          padding: const EdgeInsets.symmetric(vertical: 8),
          child: Text(_isToday ? 'Nothing has been filled in today yet.' : 'Nothing was filled in on this day.', style: TextStyle(color: AppTheme.textSecondary)),
        ),
      for (final s in (widget.byDate ? rows : rows.take(10)))
        ExpansionTile(
          tilePadding: EdgeInsets.zero,
          childrenPadding: const EdgeInsets.only(left: 8, bottom: 8),
          dense: true,
          leading: Icon(s.issueCount == 0 ? Icons.check_circle_rounded : Icons.error_rounded,
              color: s.issueCount == 0 ? AppTheme.success : AppTheme.warning),
          title: Text(s.target),
          subtitle: Text([
            if (s.submittedAt != null) formStamp(s.submittedAt!),
            if (s.submittedBy != null) s.submittedBy!,
            if (s.issueCount > 0) '${s.issueCount} issue(s)',
          ].join(' · ')),
          children: [
            for (final l in s.lines)
              Builder(builder: (_) {
                final (icon, color, label) = _mark(l.result);
                return ListTile(
                  dense: true,
                  contentPadding: EdgeInsets.zero,
                  leading: Icon(icon, color: color, size: 18),
                  title: Text(l.title),
                  subtitle: l.note == null || l.note!.isEmpty ? null : Text(l.note!),
                  trailing: Text(label, style: TextStyle(color: color, fontWeight: FontWeight.w600)),
                );
              }),
            if (s.note != null && s.note!.isNotEmpty)
              Padding(padding: const EdgeInsets.only(top: 4), child: Text('Note: ${s.note}')),
          ],
        ),
    ];
  }
}
