import 'package:flutter/material.dart';
import 'package:ar_society_app/core/l10n/app_locale.dart';
import 'package:ar_society_app/core/layout/app_shell.dart';
import 'package:ar_society_app/core/theme/app_theme.dart';

/// Opens a form/detail sheet the way the current screen size expects:
/// a bottom sheet on phones, and on desktop widths a full-screen form
/// (DD-037): the sheet fills the window, its body is centred at a readable
/// width ([desktopFormMaxWidth]) and the Close button sits top-right.
/// Esc or the Close button closes it.
///
/// Drop-in for `showModalBottomSheet(isScrollControlled: true,
/// backgroundColor: Colors.transparent, ...)`: the same [builder] is used
/// in both cases and `Navigator.pop(context, result)` returns [T] either way.
///
/// [panelWidth] is kept so older call sites still compile; desktop forms
/// are always full screen now, so it is ignored.
/// The widest a desktop form body grows to inside its full-screen sheet.
const double desktopFormMaxWidth = 1100;

Future<T?> showAppSheet<T>({
  required BuildContext context,
  required WidgetBuilder builder,
  double panelWidth = 520,
  BoxConstraints? constraints,
}) {
  if (!isDesktopLayout(context)) {
    return showModalBottomSheet<T>(
      context: context,
      isScrollControlled: true,
      backgroundColor: Colors.transparent,
      // The sheet bodies ([AppSheetFrame]) draw their own handle; the theme's would float above it as a second one.
      showDragHandle: false,
      constraints: constraints,
      builder: builder,
    );
  }

  return showGeneralDialog<T>(
    context: context,
    barrierDismissible: true,
    barrierLabel: MaterialLocalizations.of(context).modalBarrierDismissLabel,
    barrierColor: AppTheme.scrim,
    transitionDuration: const Duration(milliseconds: 220),
    pageBuilder: (ctx, _, __) => SizedBox.expand(
      child: Material(
        color: AppTheme.cardBg,
        child: SafeArea(
          child: Stack(children: [
            // The sheet bodies size themselves to their content and pin to
            // the bottom on phones; full screen they read top-down, centred
            // at a width a form can still be scanned at.
            Positioned.fill(
              child: Padding(
                padding: const EdgeInsets.symmetric(horizontal: 24),
                child: Align(
                  alignment: Alignment.topCenter,
                  child: ConstrainedBox(
                    constraints: const BoxConstraints(maxWidth: desktopFormMaxWidth),
                    child: Builder(builder: builder),
                  ),
                ),
              ),
            ),
            Positioned(
              top: 12,
              right: 12,
              child: IconButton(
                tooltip: ctx.tr('Close'),
                icon: const Icon(Icons.close_rounded, size: 22),
                onPressed: () => Navigator.of(ctx).maybePop(),
              ),
            ),
          ]),
        ),
      ),
    ),
    transitionBuilder: (_, animation, __, child) {
      final curved = CurvedAnimation(parent: animation, curve: Curves.easeOutCubic);
      return FadeTransition(
        opacity: curved,
        child: SlideTransition(
          position: Tween(begin: const Offset(0, 0.03), end: Offset.zero).animate(curved),
          child: child,
        ),
      );
    },
  );
}
