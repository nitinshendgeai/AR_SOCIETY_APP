import 'package:flutter/material.dart';
import 'package:ar_society_app/core/l10n/app_locale.dart';
import 'package:ar_society_app/core/theme/app_theme.dart';
import 'package:ar_society_app/features/duplicates/data/duplicates_api.dart';

/// "Duplicate", "Possible duplicate" or "Marked duplicate": the small tag on a row the Duplicate Check has flagged.
/// Colour is never the only signal: the words say it too.
class DuplicateTag extends StatelessWidget {
  final DuplicateLevel level;
  const DuplicateTag(this.level, {super.key});

  static String words(DuplicateLevel l) => switch (l) {
        DuplicateLevel.confirmed => 'Duplicate',
        DuplicateLevel.possible => 'Possible duplicate',
        DuplicateLevel.marked => 'Marked duplicate',
      };

  static Color colour(DuplicateLevel l) => l == DuplicateLevel.possible ? AppTheme.warning : AppTheme.error;

  @override
  Widget build(BuildContext context) {
    final c = colour(level);
    return Semantics(
      label: context.tr(words(level)),
      child: Container(
        padding: const EdgeInsets.symmetric(horizontal: 7, vertical: 2),
        decoration: BoxDecoration(
          color: c.withValues(alpha: 0.12),
          borderRadius: BorderRadius.circular(6),
          border: Border.all(color: c.withValues(alpha: 0.5)),
        ),
        child: Row(mainAxisSize: MainAxisSize.min, children: [
          Icon(Icons.content_copy_rounded, size: 11, color: c),
          const SizedBox(width: 4),
          Text(context.tr(words(level)), style: TextStyle(fontSize: 11, fontWeight: FontWeight.w700, color: c)),
        ]),
      ),
    );
  }
}

/// The tint a flagged row carries, or null for an ordinary one.
Color? duplicateRowTint(DuplicateLevel? level) =>
    level == null ? null : DuplicateTag.colour(level).withValues(alpha: 0.07);
