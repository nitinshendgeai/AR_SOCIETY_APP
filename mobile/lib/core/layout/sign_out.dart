import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:ar_society_app/core/l10n/app_locale.dart';
import 'package:ar_society_app/core/theme/app_theme.dart';
import 'package:ar_society_app/features/auth/presentation/providers/auth_provider.dart';

/// Asks "Sign out?" and, if confirmed, ends the session. Shared by the desktop account menu, the phone's More sheet,
/// the Staff Portal's header and the platform console.
Future<void> confirmSignOut(BuildContext context, WidgetRef ref) async {
  final ok = await showDialog<bool>(
    context: context,
    builder: (ctx) => AlertDialog(
      title: Text(ctx.tr('Sign out?')),
      content: Text(ctx.tr('You will be returned to the login screen.')),
      actions: [
        TextButton(onPressed: () => Navigator.pop(ctx, false), child: Text(ctx.tr('Cancel'))),
        FilledButton(
          style: FilledButton.styleFrom(backgroundColor: AppTheme.error),
          onPressed: () => Navigator.pop(ctx, true),
          child: Text(ctx.tr('Sign out')),
        ),
      ],
    ),
  );
  if (ok == true) ref.read(authProvider.notifier).logout();
}
