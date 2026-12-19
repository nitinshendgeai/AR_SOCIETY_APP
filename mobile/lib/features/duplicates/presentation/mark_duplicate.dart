import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:ar_society_app/core/l10n/app_locale.dart';
import 'package:ar_society_app/core/theme/app_theme.dart';
import 'package:ar_society_app/features/duplicates/data/duplicates_api.dart';
import 'package:ar_society_app/shared/widgets/app_form.dart';
import 'package:ar_society_app/shared/widgets/app_widgets.dart';

/// The Society Admin's own word on an entry: "this is a duplicate". It only flags the entry (so it is highlighted in the
/// registers and listed in the Duplicate Check, where it can be reversed); it changes no money record.
Future<void> markAsDuplicate(BuildContext context, WidgetRef ref,
    {required String societyId, required String type, required String id, required String label}) async {
  final reason = TextEditingController();
  final ok = await showDialog<bool>(
    context: context,
    builder: (ctx) => AlertDialog(
      title: Text('${ctx.tr('Mark as duplicate')}: $label'),
      content: Column(mainAxisSize: MainAxisSize.min, children: [
        Text(ctx.tr('It is highlighted in the registers and listed in Duplicate Check, where you can reverse it. Nothing is changed in the books yet.'),
            style: TextStyle(fontSize: 13, color: AppTheme.textSecondary)),
        const SizedBox(height: 12),
        FormFieldBox(label: ctx.tr('Reason'), required: true, child: TextField(controller: reason, maxLines: 2)),
      ]),
      actions: [
        TextButton(onPressed: () => Navigator.pop(ctx, false), child: Text(ctx.tr('Cancel'))),
        FilledButton(onPressed: () => Navigator.pop(ctx, true), child: Text(ctx.tr('Mark'))),
      ],
    ),
  );
  if (ok != true || !context.mounted) return;
  if (reason.text.trim().length < 3) {
    showErrorToast(context, Exception(context.tr('Give a reason')));
    return;
  }
  try {
    await duplicatesApi.mark(societyId, type, id, reason.text.trim());
    ref.invalidate(duplicateFlagsProvider(societyId));
    ref.invalidate(duplicateGroupsProvider(societyId));
    if (context.mounted) AppToast.success(context, context.tr('Marked as a duplicate'));
  } catch (e) {
    if (context.mounted) showErrorToast(context, e);
  }
}
