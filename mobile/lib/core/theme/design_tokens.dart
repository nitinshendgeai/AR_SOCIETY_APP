import 'dart:math' as math;
import 'package:flutter/material.dart';
import 'package:ar_society_app/core/theme/app_theme.dart';

/// Spacing on an 8-point grid (with a 4 for tight icon gaps). Use these instead of loose numbers in new phone screens.
class AppSpacing {
  AppSpacing._();
  static const double xs = 4;
  static const double s = 8;
  static const double m = 12;
  static const double l = 16;
  static const double xl = 24;
  static const double xxl = 32;
  static const double xxxl = 48;

  /// Side gutter of a phone page, and of a desktop page (the value `AppFormPage` already uses).
  static const double pageGutter = 16;
  static const double pageGutterDesktop = 32;

  /// Smallest touch target (Material and WCAG 2.5.8 guidance).
  static const double minTouch = 48;

  /// Smallest click target for a mouse pointer on desktop.
  static const double minPointer = 32;
}

/// Corner radii. [AppTheme.radiusS], `radiusM`, `radiusL` and `radiusXl` are aliases of [s], [m], [l] and [xl].
class AppRadius {
  AppRadius._();
  static const double xs = 6;
  static const double sm = 8;
  static const double s = 10;
  static const double md = 12;
  static const double m = 14;
  static const double lg = 16;
  static const double l = 18;
  static const double xl = 24;
  static const double pill = 999;
}

/// Control and table sizes (logical pixels).
class AppSize {
  AppSize._();
  static const double buttonPhone = 52;
  static const double buttonDesktop = 40;
  static const double buttonCompact = 48;
  static const double fieldMinHeight = 48;
  static const double tableRowDesktop = 36;
  static const double tableHeaderDesktop = 44;
  static const double iconS = 16;
  static const double iconM = 20;
  static const double iconL = 22;
}

/// Shadow levels of the look in use (0 flat has no shadow). Cards and surfaces use [card]; menus and dropdowns
/// [raised]; a bar on the page edge [bar]; a desktop side panel [overlay].
class AppElevation {
  AppElevation._();
  static List<BoxShadow> get card => AppTheme.cardShadow;
  static List<BoxShadow> get raised => AppTheme.raisedShadow;
  static List<BoxShadow> get bar => AppTheme.barShadow;
  static List<BoxShadow> get overlay => AppTheme.overlayShadow;
}

/// A button fill that white text can sit on at 4.5:1 or better, for the cautionary action (a guard's Check Out). The
/// bright [AppTheme.warning] orange is only 2.2:1 under white text.
const Color kWarningFill = Color(0xFFB45309);

/// The same for the affirmative action (a guard's Check In): bright [AppTheme.success] green is 2.2:1 under white text.
const Color kSuccessFill = Color(0xFF15803D);

/// The meaning a status carries. Each tone has a soft background and a text colour that meets 4.5:1 contrast on it,
/// which the bright iOS-style [AppTheme.success], [AppTheme.warning] and [AppTheme.error] do not when used as text.
enum AppTone { neutral, info, success, warning, danger }

class AppToneColors {
  final Color background;
  final Color foreground;
  final Color accent;
  const AppToneColors(this.background, this.foreground, this.accent);
}

/// The tone a colour stands for, or null if it is not one of the look's status colours (success, warning, error,
/// primary or info, and the text greys). Matching is exact, against the palette of the look in use.
AppTone? toneForColor(Color color) {
  if (color == AppTheme.success) return AppTone.success;
  if (color == AppTheme.warning) return AppTone.warning;
  if (color == AppTheme.error) return AppTone.danger;
  if (color == AppTheme.primary || color == AppTheme.info) return AppTone.info;
  if (color == AppTheme.textPrimary || color == AppTheme.textSecondary || color == AppTheme.textTertiary) {
    return AppTone.neutral;
  }
  return null;
}

double _ratio(Color a, Color b) {
  final x = a.computeLuminance(), y = b.computeLuminance();
  return (math.max(x, y) + 0.05) / (math.min(x, y) + 0.05);
}

/// What a `StatusPill` drawn in [color] shows, in the look in use: a status colour becomes its tone (opaque
/// background, text 4.5:1 or better); any other colour keeps its hue, drawn at 12% on the pill, with its text lightness
/// moved (darker in Light, lighter in the Command deck, in 1% steps) until the text reaches 4.5:1 against the pill both
/// over [surface] and over [hoveredSurface] (a hovered table row). The loop ends at black or white, which always pass.
/// Both surfaces are opaque: pass the card and the hovered-row colours of the look.
({Color background, Color foreground}) statusPillColors(Color color, {required Color surface, Color? hoveredSurface}) {
  final tone = toneForColor(color);
  if (tone != null) {
    final c = kToneColors[tone]!;
    return (background: c.background, foreground: c.foreground);
  }
  final tint = color.withOpacity(0.12);
  final onCard = Color.alphaBlend(tint, surface);
  final onRow = Color.alphaBlend(tint, hoveredSurface ?? surface);
  bool ok(Color fg) => _ratio(fg, onCard) >= 4.5 && _ratio(fg, onRow) >= 4.5;
  final hsl = HSLColor.fromColor(color.withOpacity(1));
  var fg = color.withOpacity(1);
  final step = AppTheme.isDeck ? 0.01 : -0.01;
  var l = hsl.lightness;
  while (!ok(fg)) {
    l += step;
    if (l <= 0 || l >= 1) {
      fg = AppTheme.isDeck ? Colors.white : Colors.black;
      break;
    }
    fg = hsl.withLightness(l).toColor();
  }
  return (background: tint, foreground: fg);
}

/// The tone colours of the look in use (see [AppTheme.look]).
Map<AppTone, AppToneColors> get kToneColors => AppTheme.isDeck ? _deckTones : _lightTones;

const Map<AppTone, AppToneColors> _lightTones = {
  AppTone.neutral: AppToneColors(Color(0xFFEDEDF2), Color(0xFF48484A), Color(0xFF6C6C70)),
  AppTone.info: AppToneColors(Color(0xFFE8F0FF), Color(0xFF0047B3), Color(0xFF0066FF)),
  AppTone.success: AppToneColors(Color(0xFFE6F9EC), Color(0xFF1B6B33), Color(0xFF34C759)),
  AppTone.warning: AppToneColors(Color(0xFFFFF3E0), Color(0xFF8A4B00), Color(0xFFFF9500)),
  AppTone.danger: AppToneColors(Color(0xFFFFEBEA), Color(0xFFB3261E), Color(0xFFFF3B30)),
};

/// Neon on a dark tint of the same hue.
const Map<AppTone, AppToneColors> _deckTones = {
  AppTone.neutral: AppToneColors(Color(0xFF16203A), Color(0xFFB4C3DB), Color(0xFF9DB0CC)),
  AppTone.info: AppToneColors(Color(0xFF0E2A3A), Color(0xFF67E8F9), Color(0xFF22D3EE)),
  AppTone.success: AppToneColors(Color(0xFF0C2A25), Color(0xFF6EE7B7), Color(0xFF34D399)),
  AppTone.warning: AppToneColors(Color(0xFF2B2310), Color(0xFFFCD34D), Color(0xFFFBBF24)),
  AppTone.danger: AppToneColors(Color(0xFF2E1220), Color(0xFFFDA4AF), Color(0xFFFB7185)),
};
