import 'package:flutter/material.dart';
import 'package:ar_society_app/core/l10n/app_locale.dart';
import 'package:ar_society_app/core/layout/app_shell.dart';
import 'package:ar_society_app/core/theme/app_theme.dart';

/// Opens a form/detail sheet the way the current screen size expects:
/// a bottom sheet on phones, and on desktop widths a full-height side panel
/// sliding in from the right (the web ERP pattern for create/edit forms —
/// the list stays visible behind it, Esc or a click outside closes it).
///
/// Drop-in for `showModalBottomSheet(isScrollControlled: true,
/// backgroundColor: Colors.transparent, ...)`: the same [builder] is used
/// in both cases and `Navigator.pop(context, result)` returns [T] either way.
///
/// [fullScreen] (desktop only, DD-037): the sheet fills the window instead
/// of the side panel, its body centred at up to [desktopFormMaxWidth]. Used
/// for the Bank Reconciliation sheets, which hold wide tables.
/// The widest a full-screen desktop sheet's body grows to.
const double desktopFormMaxWidth = 1100;

Future<T?> showAppSheet<T>({
  required BuildContext context,
  required WidgetBuilder builder,
  double panelWidth = 520,
  bool fullScreen = false,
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

  if (fullScreen) return _showFullScreenSheet<T>(context, builder);

  return showGeneralDialog<T>(
    context: context,
    barrierDismissible: true,
    barrierLabel: MaterialLocalizations.of(context).modalBarrierDismissLabel,
    barrierColor: AppTheme.scrim,
    transitionDuration: const Duration(milliseconds: 220),
    pageBuilder: (ctx, _, __) => Align(
      alignment: Alignment.centerRight,
      child: SizedBox(
        width: panelWidth,
        height: double.infinity,
        child: Material(
          color: AppTheme.cardBg,
          elevation: 16,
          shadowColor: AppTheme.overlayShadow.first.color,
          child: Stack(children: [
            // The sheet bodies size themselves to their content and pin to
            // the bottom on phones; in a panel they read top-down.
            Positioned.fill(
              child: Align(alignment: Alignment.topCenter, child: Builder(builder: builder)),
            ),
            Positioned(
              top: 10,
              right: 10,
              child: IconButton(
                tooltip: ctx.tr('Close'),
                icon: const Icon(Icons.close_rounded, size: 20),
                onPressed: () => Navigator.of(ctx).maybePop(),
              ),
            ),
          ]),
        ),
      ),
    ),
    transitionBuilder: (_, animation, __, child) => SlideTransition(
      position: Tween(begin: const Offset(1, 0), end: Offset.zero)
          .animate(CurvedAnimation(parent: animation, curve: Curves.easeOutCubic)),
      child: child,
    ),
  );
}

Future<T?> _showFullScreenSheet<T>(BuildContext context, WidgetBuilder builder) => showGeneralDialog<T>(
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
