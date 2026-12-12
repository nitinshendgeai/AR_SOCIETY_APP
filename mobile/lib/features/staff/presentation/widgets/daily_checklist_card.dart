import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:ar_society_app/core/l10n/app_locale.dart';
import 'package:ar_society_app/core/theme/app_theme.dart';
import 'package:ar_society_app/features/staff/data/daily_checklist_api.dart';

/// "Today's checklist": the checklists the manager made for this person's role, on their home screen. Draws nothing
/// while loading, on a failure, or when there are none, so a role without a checklist sees no empty box.
class DailyChecklistCard extends ConsumerWidget {
  const DailyChecklistCard({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final lists = ref.watch(myDailyChecklistsProvider).valueOrNull ??
        const <DailyChecklist>[];
    if (lists.isEmpty) return const SizedBox.shrink();
    return Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
      for (final c in lists) _ChecklistBox(checklist: c),
    ]);
  }
}

class _ChecklistBox extends ConsumerWidget {
  final DailyChecklist checklist;
  const _ChecklistBox({required this.checklist});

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
        Text(context.tr("Today's checklist. It starts fresh every day."),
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
                onChanged: (v) => _tick(context, ref, item, v ?? false),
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
