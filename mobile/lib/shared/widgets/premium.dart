import 'package:flutter/material.dart';
import 'package:ar_society_app/core/theme/app_theme.dart';

/// [tint] at [opacity] laid over the white card colour, as one solid colour. A see-through fill on a box with a
/// shadow lets the shadow show through it and turns the fill a muddy grey.
Color solidTint(Color tint, [double opacity = 0.08]) => Color.alphaBlend(tint.withOpacity(opacity), AppTheme.cardBg);

/// A colour with a lighter partner, for gradient icon badges and accents. [AccentBadge] draws its icon white where
/// white reaches 3:1 over the whole icon area and dark navy where it does not (DD-023).
class AppAccent {
  final Color light;
  final Color dark;
  const AppAccent(this.light, this.dark);

  LinearGradient get gradient => LinearGradient(colors: [light, dark], begin: Alignment.topLeft, end: Alignment.bottomRight);
}

/// The palette that tells services apart at a glance (instead of one blue for everything).
const List<AppAccent> kAccents = [
  AppAccent(Color(0xFF4D9BFF), Color(0xFF0057D9)), // blue
  AppAccent(Color(0xFF9B8CFF), Color(0xFF5B43D6)), // violet
  AppAccent(Color(0xFF3DD6C0), Color(0xFF0B8577)), // teal
  AppAccent(Color(0xFFFFB454), Color(0xFFC25E00)), // amber
  AppAccent(Color(0xFFFF8FB1), Color(0xFFC72A63)), // rose
  AppAccent(Color(0xFF5BD98B), Color(0xFF168A47)), // green
  AppAccent(Color(0xFF6C8CFF), Color(0xFF2B3FB8)), // indigo
  AppAccent(Color(0xFFFF8A6B), Color(0xFFC2371B)), // coral
];

/// What [accentFor] returns in place of the four `kAccents` whose hue reads as a status colour (amber, rose, green and
/// coral): sky, fuchsia, slate and purple (decisions 11 and 12). Services on the other four slots keep their colour.
const Map<int, AppAccent> _serviceAccentOverrides = {
  3: AppAccent(Color(0xFF4FB3F0), Color(0xFF0369A1)), // sky
  4: AppAccent(Color(0xFFD96BE8), Color(0xFFA21CAF)), // fuchsia
  5: AppAccent(Color(0xFF8A9BB5), Color(0xFF475569)), // slate
  7: AppAccent(Color(0xFFB07CF5), Color(0xFF6D28D9)), // purple
};

/// The same label always gets the same accent, so a service keeps its colour wherever it appears. A service never gets
/// a hue that reads as success, warning or error.
AppAccent accentFor(String key) {
  var h = 0;
  for (final c in key.codeUnits) {
    h = (h * 31 + c) & 0x7fffffff;
  }
  final slot = h % kAccents.length;
  return _serviceAccentOverrides[slot] ?? kAccents[slot];
}

double _contrastRatio(Color a, Color b) {
  final x = a.computeLuminance(), y = b.computeLuminance();
  return (x > y ? x + 0.05 : y + 0.05) / (x > y ? y + 0.05 : x + 0.05);
}

/// A rounded square with a gradient fill and an icon: white if white reaches 3:1 over the whole icon area, otherwise
/// the DuxOS navy (DD-023).
class AccentBadge extends StatelessWidget {
  final IconData icon;
  final AppAccent accent;
  final double size;
  const AccentBadge({super.key, required this.icon, required this.accent, this.size = 44});

  /// The icon sits in a box of half the tile, centred, on a top-left to bottom-right gradient: on a square tile that
  /// box covers gradient positions 0.25 to 0.75. White is lowest at the light end, so every sampled position must reach 3:1.
  Color get _iconColor {
    for (var i = 0; i <= 8; i++) {
      final under = Color.lerp(accent.light, accent.dark, 0.25 + 0.5 * i / 8)!;
      if (_contrastRatio(Colors.white, under) < 3.0) return AppTheme.brandNavy;
    }
    return Colors.white;
  }

  @override
  Widget build(BuildContext context) => Container(
        width: size,
        height: size,
        decoration: BoxDecoration(
          gradient: accent.gradient,
          borderRadius: BorderRadius.circular(size * 0.32),
          boxShadow: [BoxShadow(color: accent.dark.withOpacity(0.28), blurRadius: 10, offset: const Offset(0, 4))],
        ),
        child: Icon(icon, color: _iconColor, size: size * 0.5),
      );
}

/// A white card lifted off the page by a soft shadow, with ink on a transparent Material inside (a shadow above a
/// coloured Material tints it grey and hides the ink).
class PremiumSurface extends StatelessWidget {
  final Widget child;
  final VoidCallback? onTap;
  final EdgeInsetsGeometry padding;
  final double radius;
  final Color? color; // the card colour of the look in use when not given
  const PremiumSurface({
    super.key,
    required this.child,
    this.onTap,
    this.padding = const EdgeInsets.all(16),
    this.radius = AppTheme.radiusL,
    this.color,
  });

  @override
  Widget build(BuildContext context) => Container(
        decoration: BoxDecoration(
          color: color ?? AppTheme.cardBg,
          borderRadius: BorderRadius.circular(radius),
          boxShadow: AppTheme.cardShadow,
        ),
        child: Material(
          type: MaterialType.transparency,
          child: InkWell(
            onTap: onTap,
            borderRadius: BorderRadius.circular(radius),
            child: Padding(padding: padding, child: child),
          ),
        ),
      );
}

/// The deep-blue banner at the top of a home screen: gradient, soft light circles, and room for any content.
class HeroBanner extends StatelessWidget {
  final Widget child;
  const HeroBanner({super.key, required this.child});

  /// Strongest glow-disc opacity. The hero's text contrast is verified with a disc of this strength over it; raising
  /// it needs a new contrast check.
  static const double maxGlowOpacity = 0.10;

  @override
  Widget build(BuildContext context) => Container(
        width: double.infinity,
        decoration: BoxDecoration(
          gradient: LinearGradient(
            colors: AppTheme.heroGradient,
            stops: const [0, 0.6, 1],
            begin: Alignment.topLeft,
            end: Alignment.bottomRight,
          ),
          borderRadius: BorderRadius.circular(AppTheme.radiusXl),
          border: AppTheme.isDeck ? Border.all(color: AppTheme.primary.withOpacity(0.35)) : null,
          boxShadow: [
            BoxShadow(
                color: (AppTheme.isDeck ? AppTheme.primary : AppTheme.brandBlue).withOpacity(AppTheme.isDeck ? 0.18 : 0.32),
                blurRadius: 24,
                offset: const Offset(0, 10)),
          ],
        ),
        child: ClipRRect(
          borderRadius: BorderRadius.circular(AppTheme.radiusXl),
          child: Stack(children: [
            Positioned(right: -34, top: -44, child: _disc(150, AppTheme.signalCyan, maxGlowOpacity)),
            Positioned(right: 46, bottom: -52, child: _disc(104, AppTheme.signalViolet, 0.08)),
            Positioned(left: -30, bottom: -60, child: _disc(120, AppTheme.signalCyan, 0.06)),
            Padding(padding: const EdgeInsets.fromLTRB(18, 16, 18, 16), child: child),
            // The logo ring's signal sweep as a thin edge line (decorative, never carries text or meaning).
            Positioned(
              left: 0,
              right: 0,
              bottom: 0,
              child: IgnorePointer(
                child: Container(key: const ValueKey('hero-signal-sweep'), height: 3, decoration: BoxDecoration(gradient: AppTheme.signalSweep)),
              ),
            ),
          ]),
        ),
      );

  static Widget _disc(double d, Color color, double opacity) => IgnorePointer(
        child: Container(width: d, height: d, decoration: BoxDecoration(shape: BoxShape.circle, color: color.withOpacity(opacity))),
      );
}

/// A section title with a short accent bar, in place of a plain grey label.
class SectionHeading extends StatelessWidget {
  final String text;
  const SectionHeading(this.text, {super.key});

  @override
  Widget build(BuildContext context) => Row(children: [
        Container(
          width: 4,
          height: 16,
          decoration: BoxDecoration(color: AppTheme.primary, borderRadius: BorderRadius.circular(2)),
        ),
        const SizedBox(width: 8),
        Expanded(
          child: Text(text,
              style: Theme.of(context).textTheme.bodyMedium!.copyWith(fontWeight: FontWeight.w700, color: AppTheme.textPrimary, letterSpacing: -0.1, height: 1.2)),
        ),
      ]);
}
