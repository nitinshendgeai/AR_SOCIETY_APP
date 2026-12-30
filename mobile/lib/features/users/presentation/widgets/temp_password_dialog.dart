import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:ar_society_app/core/l10n/app_locale.dart';
import 'package:ar_society_app/core/theme/app_theme.dart';

/// A temporary password for the admin to hand over — tap to copy. Shown
/// once, when a user is created or their password is reset; the user must
/// change it at first login.
Future<void> showTempPasswordDialog(BuildContext context, String pwd, {String? who}) {
  var copied = false;
  return showDialog(
    context: context,
    barrierDismissible: false,
    builder: (ctx) => StatefulBuilder(builder: (ctx, setState) {
      // Said inside the dialog: a snack bar would be hidden behind it.
      void copy() {
        Clipboard.setData(ClipboardData(text: pwd));
        setState(() => copied = true);
      }

      return AlertDialog(
        title: const Text('Temporary Password'),
        content: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text('Share this with ${who ?? 'the user'}. They must change it on login.',
                style: TextStyle(fontSize: 13, color: AppTheme.textSecondary)),
            const SizedBox(height: 12),
            Container(
              width: double.infinity,
              padding: const EdgeInsets.all(12),
              decoration: BoxDecoration(
                color: AppTheme.surface,
                borderRadius: BorderRadius.circular(8),
                boxShadow: AppTheme.cardShadow,
              ),
              // onTap on the text itself: it takes the tap, so a detector around it never hears it.
              child: SelectableText(pwd,
                  onTap: copy, style: const TextStyle(fontFamily: 'monospace', fontWeight: FontWeight.w700, fontSize: 16)),
            ),
            const SizedBox(height: 8),
            TextButton.icon(
              onPressed: copy,
              icon: Icon(copied ? Icons.check_rounded : Icons.copy_rounded, size: 18),
              label: Text(context.tr(copied ? 'Copied' : 'Copy password')),
            ),
            const SizedBox(height: 6),
            Text('It is shown only now. If it is lost, reset the password from the user\'s page.',
                style: TextStyle(fontSize: 12, color: AppTheme.textSecondary)),
          ],
        ),
        actions: [
          ElevatedButton(
            onPressed: () => Navigator.pop(ctx),
            child: const Text('Done'),
          ),
        ],
      );
    }),
  );
}
