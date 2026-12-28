import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:ar_society_app/core/l10n/app_locale.dart';
import 'package:ar_society_app/core/theme/app_theme.dart';

/// Shows the login that was just made for a staff member (their mobile number and
/// temporary password). It is the only time the password is shown.
Future<void> showStaffLoginDialog(BuildContext context, {required String name, required String message}) {
  var copied = false;
  return showDialog<void>(
    context: context,
    barrierDismissible: false,
    builder: (ctx) => AlertDialog(
      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(AppTheme.radiusL)),
      title: Row(
        children: [
          Icon(Icons.check_circle_rounded, color: AppTheme.success, size: 22),
          SizedBox(width: 8),
          Text('Login ready', style: TextStyle(fontSize: 16)),
        ],
      ),
      content: Column(
        mainAxisSize: MainAxisSize.min,
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text('$name can sign in with:', style: TextStyle(fontSize: 13, color: AppTheme.textSecondary)),
          const SizedBox(height: 12),
          SelectableText(message, style: const TextStyle(fontSize: 13, fontWeight: FontWeight.w600)),
        ],
      ),
      actions: [
        StatefulBuilder(
          builder: (_, setState) => TextButton.icon(
            onPressed: () {
              Clipboard.setData(ClipboardData(text: message));
              setState(() => copied = true);
            },
            icon: Icon(copied ? Icons.check_rounded : Icons.copy_rounded, size: 18),
            label: Text(context.tr(copied ? 'Copied' : 'Copy')),
          ),
        ),
        TextButton(onPressed: () => Navigator.of(ctx).pop(), child: const Text('Done')),
      ],
    ),
  );
}
