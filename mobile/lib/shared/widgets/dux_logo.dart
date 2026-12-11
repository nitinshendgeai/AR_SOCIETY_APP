import 'package:flutter/material.dart';
import 'package:ar_society_app/core/theme/app_theme.dart';

/// The DuxOS mark (`assets/branding/duxos_logo.png`, a round badge), clipped to a circle at [size].
///
/// Use it only where it reads well (72 px and up: splash, sign-in). At small sizes use [DuxWordmark] (DD-013).
class DuxLogo extends StatelessWidget {
  final double size;
  const DuxLogo({super.key, this.size = 36});

  @override
  Widget build(BuildContext context) => ClipOval(
        child: Image.asset(
          'assets/branding/duxos_logo.png',
          width: size,
          height: size,
          fit: BoxFit.cover,
          filterQuality: FilterQuality.medium,
          semanticLabel: 'DuxOS',
        ),
      );
}

/// The product name as a text wordmark, used wherever the full logo would be too small to read (≤ 40 px: phone app
/// bar, desktop sidebar, More sheet). Always the whole word "DuxOS": never a monogram or an abbreviation (DD-013).
class DuxWordmark extends StatelessWidget {
  /// Size of the word. Never below [minFontSize].
  final double fontSize;

  /// For narrow slots such as the collapsed sidebar rail: if the user's text-size setting makes the word wider than
  /// the slot, it is scaled down to fit rather than clipped or wrapped. At the default text size it is drawn at
  /// [fontSize] unchanged.
  final bool fitWidth;

  const DuxWordmark({super.key, this.fontSize = 17, this.fitWidth = false})
      : assert(fontSize >= minFontSize, 'The wordmark must stay legible');

  /// The smallest size the wordmark is drawn at (the collapsed 72 px sidebar).
  static const double minFontSize = 12;

  static const String text = 'DuxOS';

  @override
  Widget build(BuildContext context) {
    final word = Text(
      text,
      maxLines: 1,
      softWrap: false,
      style: TextStyle(
        fontSize: fontSize,
        fontWeight: FontWeight.w800,
        letterSpacing: 0.2,
        height: 1.15,
        color: AppTheme.textPrimary,
      ),
    );
    return fitWidth ? FittedBox(fit: BoxFit.scaleDown, child: word) : word;
  }
}
