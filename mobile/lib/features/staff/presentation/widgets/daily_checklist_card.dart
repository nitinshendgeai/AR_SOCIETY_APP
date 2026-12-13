import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:ar_society_app/core/l10n/app_locale.dart';
import 'package:ar_society_app/core/theme/app_theme.dart';
import 'package:ar_society_app/features/staff/data/daily_checklist_api.dart';

/// "Today's checklist": the checklists the manager made for this person's role, on their home screen. Draws nothing
/// while loading, on a failure, or when there are none, so a role without a checklist sees no empty box.
/// A date bar lets the person look at an earlier day; those days are read-only, only today can be ticked.
class DailyChecklistCard extends ConsumerStatefulWidget {
  const DailyChecklistCard({super.key});

  @override
  ConsumerState<DailyChecklistCard> createState() => _DailyChecklistCardState();
}

class _DailyChecklistCardState extends ConsumerState<DailyChecklistCard> {
  /// null = today (the server's own idea of today, in the society's time zone).
  DateTime? _day;

  String? get _key => _day == null ? null : dayKey(_day!);

  bool _isToday(DateTime d) {
    final n = DateTime.now();
    return d.year == n.year && d.month == n.month && d.day == n.day;
  }

  void _pick(DateTime? d) => setState(() => _day = d == null || _isToday(d) ? null : DateTime(d.year, d.month, d.day));

  Future<void> _choose() async {
    final now = DateTime.now();
    final d = await showDatePicker(
      context: context,
      initialDate: _day ?? now,
      firstDate: DateTime(now.year - 1),
      lastDate: now,
    );
    if (d != null) _pick(d);
  }

  @override
  Widget build(BuildContext context) {
    final lists = ref.watch(myDailyChecklistsProvider(_key)).valueOrNull ??
        const <DailyChecklist>[];
    if (lists.isEmpty && _day == null) return const SizedBox.shrink();
    final editable = _day == null;
    final shown = _day ?? DateTime.now();
    return Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
      Padding(
        padding: const EdgeInsets.only(bottom: 6),
        child: Row(children: [
          IconButton(
            key: const Key('daily-prev-day'),
            tooltip: context.tr('Previous day'),
            icon: const Icon(Icons.chevron_left_rounded),
            onPressed: () => _pick(shown.subtract(const Duration(days: 1))),
          ),
          TextButton.icon(
            key: const Key('daily-pick-day'),
            icon: const Icon(Icons.calendar_today_rounded, size: 16),
            label: Text(editable ? '${context.tr('Today')} · ${dayKey(shown)}' : dayKey(shown)),
            onPressed: _choose,
          ),
          IconButton(
            key: const Key('daily-next-day'),
            tooltip: context.tr('Next day'),
            icon: const Icon(Icons.chevron_right_rounded),
            onPressed: editable ? null : () => _pick(shown.add(const Duration(days: 1))),
          ),
          const Spacer(),
          if (!editable)
            Chip(
              key: const Key('daily-read-only'),
              visualDensity: VisualDensity.compact,
              avatar: const Icon(Icons.lock_outline_rounded, size: 14),
              label: Text(context.tr('Read only')),
            ),
        ]),
      ),
      if (lists.isEmpty)
        Padding(
          padding: const EdgeInsets.only(bottom: 14),
          child: Text(context.tr('No checklist for this day.'),
              style: TextStyle(color: AppTheme.textSecondary)),
        ),
      for (final c in lists) _ChecklistBox(checklist: c, editable: editable),
    ]);
  }
}

class _ChecklistBox extends ConsumerWidget {
  final DailyChecklist checklist;
  final bool editable;
  const _ChecklistBox({required this.checklist, required this.editable});

  Future<void> _tick(
      BuildContext context, WidgetRef ref, DailyItem item, bool done) async {
    try {
      await ref.read(dailyChecklistApiProvider).tick(item.id, done);
      ref.invalidate(myDailyChecklistsProvider);
    } catch (_) {
      if (context.mounted) {
        ScaffoldMessenger.of(context).showSnackBar(SnackBar(
          content: Text(context.tr("Couldn't save that. Try again.")),
          backgroundColor: AppTheme.error,
        ));
      }
    }
  }

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final total = checklist.items.length;
    final done = checklist.doneCount;
    return Container(
      key: Key('daily-checklist-${checklist.id}'),
      margin: const EdgeInsets.only(bottom: 14),
      padding: const EdgeInsets.fromLTRB(14, 12, 8, 8),
      decoration: BoxDecoration(
        color: AppTheme.cardBg,
        borderRadius: BorderRadius.circular(AppTheme.radiusL),
        boxShadow: AppTheme.cardShadow,
      ),
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Row(children: [
          Icon(Icons.checklist_rounded, color: AppTheme.primary, size: 20),
          const SizedBox(width: 8),
          Expanded(
              child: Text(checklist.name,
                  style: TextStyle(
                      fontWeight: FontWeight.w700,
                      fontSize: 15,
                      color: AppTheme.textPrimary))),
          Text('$done / $total',
              style: TextStyle(
                  fontWeight: FontWeight.w600, color: AppTheme.textSecondary)),
        ]),
        Padding(
          padding: const EdgeInsets.only(top: 6, right: 6),
          child: LinearProgressIndicator(
              value: total == 0 ? 0 : done / total, minHeight: 4),
        ),
        Text(
            editable
                ? context.tr("Today's checklist. It starts fresh every day.")
                : context.tr('An earlier day. It can be read, not changed.'),
            style: TextStyle(fontSize: 11, color: AppTheme.textSecondary)),
        // A transparent Material so the tiles' ink shows over the card's own background.
        Material(
          type: MaterialType.transparency,
          child: Column(children: [
            for (final item in checklist.items)
              CheckboxListTile(
                key: Key('daily-item-${item.id}'),
                dense: true,
                contentPadding: EdgeInsets.zero,
                controlAffinity: ListTileControlAffinity.leading,
                value: item.done,
                onChanged: editable ? (v) => _tick(context, ref, item, v ?? false) : null,
                title: Text(
                    item.title +
                        (item.isRequired ? '' : ' (${context.tr('optional')})'),
                    style: TextStyle(
                        decoration:
                            item.done ? TextDecoration.lineThrough : null)),
                subtitle:
                    item.description == null ? null : Text(item.description!),
              ),
          ]),
        ),
      ]),
    );
  }
}
