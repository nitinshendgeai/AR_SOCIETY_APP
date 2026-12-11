import 'dart:math' as math;
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:ar_society_app/core/theme/app_theme.dart';
import 'package:ar_society_app/core/theme/design_tokens.dart';
import 'package:ar_society_app/shared/widgets/app_status.dart';
import 'package:ar_society_app/shared/widgets/premium.dart' show HeroBanner;
import 'package:ar_society_app/features/maintenance_billing/presentation/screens/billing_cycle_screen.dart' show billStatusTone;

double _lum(Color c) {
  double f(double v) => v <= 0.03928 ? v / 12.92 : math.pow((v + 0.055) / 1.055, 2.4).toDouble();
  return 0.2126 * f(c.r) + 0.7152 * f(c.g) + 0.0722 * f(c.b);
}

double _contrast(Color a, Color b) {
  final x = _lum(a), y = _lum(b);
  return (math.max(x, y) + 0.05) / (math.min(x, y) + 0.05);
}

Widget _wrap(Widget child) => MaterialApp(theme: AppTheme.lightTheme, home: Scaffold(body: child));

/// [fg] at [opacity] composited over the opaque [bg], rounded to 8-bit channels as it is drawn on screen.
Color _over(Color fg, double opacity, Color bg) {
  int ch(double f, double b) => ((f * opacity + b * (1 - opacity)) * 255).round();
  return Color.fromARGB(255, ch(fg.r, bg.r), ch(fg.g, bg.g), ch(fg.b, bg.b));
}

/// Points along a gradient: [steps] + 1 samples between each pair of neighbouring stops (the colours drawn between two
/// stops don't depend on where the stops sit, so this covers every colour the gradient shows).
List<Color> _gradientSamples(List<Color> stops, {int steps = 20}) => [
      for (var i = 0; i < stops.length - 1; i++)
        for (var k = 0; k <= steps; k++) Color.lerp(stops[i], stops[i + 1], k / steps)!,
    ];

void main() {
  test('every status tone has text that meets 4.5:1 on its own background', () {
    for (final tone in AppTone.values) {
      final c = kToneColors[tone]!;
      expect(_contrast(c.foreground, c.background), greaterThanOrEqualTo(4.5), reason: '$tone');
    }
  });

  test('every text colour in the theme meets 4.5:1 on white and on the page background', () {
    final text = {
      'textPrimary': AppTheme.textPrimary,
      'textSecondary': AppTheme.textSecondary,
      'textTertiary': AppTheme.textTertiary,
    };
    text.forEach((name, colour) {
      expect(_contrast(colour, AppTheme.cardBg), greaterThanOrEqualTo(4.5), reason: '$name on cards');
      expect(_contrast(colour, AppTheme.surface), greaterThanOrEqualTo(4.5), reason: '$name on the page');
      expect(_contrast(colour, AppTheme.inputFill), greaterThanOrEqualTo(4.5), reason: '$name on fields');
    });
  });

  test('the cautionary button fill carries white text at 4.5:1 (the bright orange is 2.2:1)', () {
    expect(_contrast(Colors.white, kWarningFill), greaterThanOrEqualTo(4.5));
    expect(_contrast(Colors.white, AppTheme.warning), lessThan(4.5));
  });

  test('the affirmative button fill carries white text at 4.5:1 (the bright green is 2.2:1)', () {
    expect(_contrast(Colors.white, kSuccessFill), greaterThanOrEqualTo(4.5));
    expect(_contrast(Colors.white, AppTheme.success), lessThan(4.5));
  });

  test('every bill status is written in a tone whose words are readable on white', () {
    for (final status in ['paid', 'overdue', 'partially_paid', 'issued', 'draft', 'cancelled', 'unknown']) {
      final c = kToneColors[billStatusTone(status)]!.foreground;
      expect(_contrast(c, AppTheme.cardBg), greaterThanOrEqualTo(4.5), reason: status);
    }
  });

  testWidgets('status chip shows its label and icon', (tester) async {
    await tester.pumpWidget(_wrap(const AppStatusChip(label: 'Overdue', tone: AppTone.danger, icon: Icons.error_outline)));
    expect(find.text('Overdue'), findsOneWidget);
    expect(find.byIcon(Icons.error_outline), findsOneWidget);
  });

  testWidgets('section header action is tappable and at least 48dp', (tester) async {
    var taps = 0;
    await tester.pumpWidget(_wrap(AppSectionHeader(title: 'Recent bills', actionLabel: 'See all', onAction: () => taps++)));
    final size = tester.getSize(find.widgetWithText(TextButton, 'See all'));
    expect(size.height, greaterThanOrEqualTo(AppSpacing.minTouch));
    await tester.tap(find.text('See all'));
    expect(taps, 1);
  });

  testWidgets('success state and connection banner render and call back', (tester) async {
    var done = 0, retried = 0;
    await tester.pumpWidget(_wrap(Column(children: [
      AppConnectionBanner(message: 'You are offline', onRetry: () => retried++),
      Expanded(child: AppSuccessState(title: 'Payment recorded', message: 'Receipt saved', actionLabel: 'Done', onAction: () => done++)),
    ])));
    expect(find.text('Payment recorded'), findsOneWidget);
    await tester.tap(find.text('Done'));
    await tester.tap(find.text('Retry'));
    expect([done, retried], [1, 1]);
  });

  // ── Phase 2 brand contrast (docs/ui-ux/phases/02-brand-identity.md §5.5). These lock the surfaces where the colours
  // are actually used today; they are not a claim about any other surface.

  group('Light secondary on the surfaces it is used on', () {
    setUp(() => AppTheme.look = AppLook.light);
    tearDown(() => AppTheme.look = AppLook.light);

    test('text uses meet 4.5:1', () {
      final s = AppTheme.secondary;
      final white = AppTheme.cardBg;
      final hoverRow = _over(AppTheme.primarySoft, 0.5, white); // AppDataTable row hover
      final cases = <String, Color>{
        'white card (Assign button, complaint note, BRS amounts)': white,
        'hovered table row (voucher type)': hoverRow,
        'own 6% tint (setup wizard step)': _over(s, 0.06, white),
        'own 7% tint (complaint progress)': _over(s, 0.07, white),
        'own 10% tint (voucher chip, parking slot, role chip)': _over(s, 0.10, white),
        'own 12% tint (StatusPill, status/type badges, floor number)': _over(s, 0.12, white),
        'own 12% tint in a hovered row (StatusPill in a table)': _over(s, 0.12, hoverRow),
        'BRS bank panel #EFEEFB': const Color(0xFFEFEEFB),
      };
      cases.forEach((where, bg) => expect(_contrast(s, bg), greaterThanOrEqualTo(4.5), reason: where));
    });

    test('icon uses meet 3:1', () {
      final s = AppTheme.secondary;
      final white = AppTheme.cardBg;
      final cases = <String, Color>{
        'own 10% tint (tenant list icon)': _over(s, 0.10, white),
        'own 12% tint (KpiCard, voucher avatar)': _over(s, 0.12, white),
        'own 16% circle over the 14% card tint (tenant avatar)': _over(s, 0.16, _over(s, 0.14, white)),
      };
      cases.forEach((where, bg) => expect(_contrast(s, bg), greaterThanOrEqualTo(3.0), reason: where));
    });
  });

  group('hero gradient carries white text in both looks', () {
    tearDown(() => AppTheme.look = AppLook.light);

    for (final look in AppLook.values) {
      test('${look.name}: white at every opacity used, and in the 18% chip, with or without a glow disc', () {
        AppTheme.look = look;
        const white = Colors.white;
        final discs = <Color?>[null, AppTheme.signalCyan, AppTheme.signalViolet];
        for (final point in _gradientSamples(AppTheme.heroGradient)) {
          for (final disc in discs) {
            final bg = disc == null ? point : _over(disc, HeroBanner.maxGlowOpacity, point);
            for (final opacity in const [1.0, 0.92, 0.9, 0.88, 0.8, 0.7]) {
              expect(_contrast(_over(white, opacity, bg), bg), greaterThanOrEqualTo(4.5),
                  reason: 'white ${(opacity * 100).round()}% on $bg');
            }
            expect(_contrast(white, _over(white, 0.18, bg)), greaterThanOrEqualTo(4.5), reason: 'chip on $bg');
          }
        }
      });
    }
  });
}
