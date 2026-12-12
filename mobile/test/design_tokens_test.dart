import 'dart:math' as math;
import 'package:flutter/rendering.dart' show RenderRepaintBoundary;
import 'dart:typed_data' show ByteData;
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:ar_society_app/core/theme/app_theme.dart';
import 'package:ar_society_app/core/theme/design_tokens.dart';
import 'package:ar_society_app/shared/widgets/app_status.dart';
import 'package:ar_society_app/shared/widgets/premium.dart' show HeroBanner, AppAccent, AccentBadge, accentFor, kAccents;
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

  test('the cautionary button fill carries white text at 4.5:1', () {
    expect(_contrast(Colors.white, kWarningFill), greaterThanOrEqualTo(4.5));
    expect(_contrast(Colors.white, AppTheme.warning), greaterThanOrEqualTo(4.5));
  });

  test('the affirmative button fill carries white text at 4.5:1', () {
    expect(_contrast(Colors.white, kSuccessFill), greaterThanOrEqualTo(4.5));
    expect(_contrast(Colors.white, AppTheme.success), greaterThanOrEqualTo(4.5));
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

  // Regression pin for Phase 3 (DD-018): service accents on slots 0, 1, 2 and 6 (blue, violet, teal, indigo) keep
  // exactly these colours. The keys below hash to those slots today (see accentFor).
  group('service accents on slots 0, 1, 2 and 6 keep their colours', () {
    const pinned = <int, AppAccent>{
      0: AppAccent(Color(0xFF4D9BFF), Color(0xFF0057D9)), // blue
      1: AppAccent(Color(0xFF9B8CFF), Color(0xFF5B43D6)), // violet
      2: AppAccent(Color(0xFF3DD6C0), Color(0xFF0B8577)), // teal
      6: AppAccent(Color(0xFF6C8CFF), Color(0xFF2B3FB8)), // indigo
    };
    const keyForSlot = <int, String>{0: 'Complaints', 1: 'Events', 2: 'Flats', 6: 'Accounts'};
    pinned.forEach((slot, want) {
      test('slot $slot', () {
        expect(kAccents[slot].light, want.light);
        expect(kAccents[slot].dark, want.dark);
        final got = accentFor(keyForSlot[slot]!);
        expect(got.light, want.light, reason: '${keyForSlot[slot]} resolves to slot $slot');
        expect(got.dark, want.dark);
      });
    });
  });

  // Phase 3 (decisions 11 and 12, DD-024): accentFor returns sky, fuchsia, slate and purple for the four slots whose hue
  // reads as a status (amber, rose, green, coral); kAccents itself keeps those four gradients (E7).
  group('accentFor re-hues slots 3, 4, 5 and 7 to sky, fuchsia, slate and purple', () {
    const replaced = <int, ({String key, AppAccent want, AppAccent kept})>{
      3: (key: 'Notices', want: AppAccent(Color(0xFF4FB3F0), Color(0xFF0369A1)), kept: AppAccent(Color(0xFFFFB454), Color(0xFFC25E00))), // amber -> sky
      4: (key: 'Polls', want: AppAccent(Color(0xFFD96BE8), Color(0xFFA21CAF)), kept: AppAccent(Color(0xFFFF8FB1), Color(0xFFC72A63))), // rose -> fuchsia
      5: (key: 'Visitors', want: AppAccent(Color(0xFF8A9BB5), Color(0xFF475569)), kept: AppAccent(Color(0xFF5BD98B), Color(0xFF168A47))), // green -> slate
      7: (key: 'Amenities', want: AppAccent(Color(0xFFB07CF5), Color(0xFF6D28D9)), kept: AppAccent(Color(0xFFFF8A6B), Color(0xFFC2371B))), // coral -> purple
    };
    replaced.forEach((slot, r) {
      test('slot $slot (${r.key})', () {
        final got = accentFor(r.key);
        expect(got.light, r.want.light);
        expect(got.dark, r.want.dark);
        // The direct kAccents entry is untouched (DD-024; E7).
        expect(kAccents[slot].light, r.kept.light);
        expect(kAccents[slot].dark, r.kept.dark);
        expect(got.light == kAccents[slot].light, isFalse);
      });
    });

    test('no service accent is a status hue: the four replacements differ from amber, rose, green and coral', () {
      final statusHued = {for (final i in [3, 4, 5, 7]) kAccents[i].light};
      for (final key in ['Notices', 'Polls', 'Visitors', 'Amenities']) {
        expect(statusHued.contains(accentFor(key).light), isFalse, reason: key);
      }
    });
  });

  // Phase 3 C1 (DD-023, APPROVED 2026-12-12, implemented): the icon on an accent tile is white only when
  // white reaches 3:1 over the WHOLE icon footprint, otherwise dark ink (AppTheme.brandNavy). Gradients never change.
  // The footprint is the icon box: half the tile, centred, so on the topLeft-to-bottomRight gradient it spans the
  // positions 0.25 to 0.75 (checked against real rendered pixels below).
  group('C1 accent tile icon: white only if the whole icon footprint reaches 3:1, else dark ink (DD-023, approved)', () {
    Color at(AppAccent a, double t) => Color.lerp(a.light, a.dark, t)!;
    final footprint = [for (var i = 0; i <= 50; i++) 0.25 + i * 0.01];
    double worst(Color icon, AppAccent a) => footprint.map((t) => _contrast(icon, at(a, t))).reduce(math.min);

    // Every tile Phase 3 can show: the eight kAccents (all keep today's gradients; the amber and green darkening of
    // decision 4 was withdrawn) and the four accentFor replacements of decision 4. `ink` = the tile needs the dark icon.
    final tiles = <String, ({AppAccent accent, bool ink})>{
      'slot 0 blue': (accent: const AppAccent(Color(0xFF4D9BFF), Color(0xFF0057D9)), ink: false),
      'slot 1 violet': (accent: const AppAccent(Color(0xFF9B8CFF), Color(0xFF5B43D6)), ink: false),
      'slot 2 teal (unchanged)': (accent: const AppAccent(Color(0xFF3DD6C0), Color(0xFF0B8577)), ink: true),
      'slot 3 amber': (accent: const AppAccent(Color(0xFFFFB454), Color(0xFFC25E00)), ink: true),
      'slot 4 rose': (accent: const AppAccent(Color(0xFFFF8FB1), Color(0xFFC72A63)), ink: true),
      'slot 5 green': (accent: const AppAccent(Color(0xFF5BD98B), Color(0xFF168A47)), ink: true),
      'slot 6 indigo': (accent: const AppAccent(Color(0xFF6C8CFF), Color(0xFF2B3FB8)), ink: false),
      'slot 7 coral': (accent: const AppAccent(Color(0xFFFF8A6B), Color(0xFFC2371B)), ink: true),
      'accentFor sky': (accent: const AppAccent(Color(0xFF4FB3F0), Color(0xFF0369A1)), ink: true),
      'accentFor fuchsia': (accent: const AppAccent(Color(0xFFD96BE8), Color(0xFFA21CAF)), ink: false),
      'accentFor slate': (accent: const AppAccent(Color(0xFF8A9BB5), Color(0xFF475569)), ink: false),
      'accentFor purple': (accent: const AppAccent(Color(0xFFB07CF5), Color(0xFF6D28D9)), ink: false),
    };

    test('the rule: white wherever it clears 3:1 over the whole footprint, dark ink everywhere else', () {
      tiles.forEach((name, t) {
        final whiteOk = worst(Colors.white, t.accent) >= 3.0;
        expect(!whiteOk, t.ink, reason: '$name: white worst ${worst(Colors.white, t.accent).toStringAsFixed(2)}');
      });
    });

    test('the chosen icon colour reaches 3:1 over the whole footprint on every tile (no tile is left without one)', () {
      tiles.forEach((name, t) {
        final chosen = t.ink ? AppTheme.brandNavy : Colors.white;
        expect(worst(chosen, t.accent), greaterThanOrEqualTo(3.0), reason: name);
      });
    });

    test('exactly teal, amber, rose, green, coral and sky need the dark icon; the other tiles keep white', () {
      final ink = tiles.entries.where((e) => e.value.ink).map((e) => e.key.split(' ')[e.key.startsWith('accentFor') ? 1 : 2]).toSet();
      expect(ink, {'teal', 'amber', 'rose', 'green', 'coral', 'sky'});
    });

    test('white fails 3:1 at the light end of teal, amber, rose, green, coral and sky (why the centre check was not enough)', () {
      for (final name in ['slot 2 teal (unchanged)', 'slot 3 amber', 'slot 4 rose', 'slot 5 green', 'slot 7 coral', 'accentFor sky']) {
        expect(_contrast(Colors.white, at(tiles[name]!.accent, 0.25)), lessThan(3.0), reason: name);
      }
    });

    test('every kAccents gradient is untouched: the rule changes icons only (teal, amber and green keep their values)', () {
      final want = [for (final t in tiles.entries.where((e) => e.key.startsWith('slot'))) t.value.accent];
      expect(kAccents.length, want.length);
      for (var i = 0; i < kAccents.length; i++) {
        expect(kAccents[i].light, want[i].light, reason: 'slot $i light');
        expect(kAccents[i].dark, want[i].dark, reason: 'slot $i dark');
      }
    });

    for (final look in AppLook.values) {
      for (final size in const [38.0, 44.0]) {
        testWidgets('rendered AccentBadge ($look, ${size.toInt()} px): icon colour and every painted glyph pixel clear 3:1', (tester) async {
          AppTheme.look = look;
          addTearDown(() => AppTheme.look = AppLook.light);
          for (final entry in tiles.entries) {
            final accent = entry.value.accent;
            final badgeKey = GlobalKey(), bgKey = GlobalKey();
            await tester.pumpWidget(MaterialApp(
              theme: AppTheme.lightTheme,
              home: Scaffold(
                body: Center(
                  child: Column(mainAxisSize: MainAxisSize.min, children: [
                    RepaintBoundary(key: badgeKey, child: AccentBadge(icon: Icons.circle, accent: accent, size: size)),
                    // The same gradient and rounding with no icon: what is behind the glyph.
                    RepaintBoundary(
                      key: bgKey,
                      child: SizedBox(
                        width: size,
                        height: size,
                        child: DecoratedBox(
                          decoration: BoxDecoration(gradient: accent.gradient, borderRadius: BorderRadius.circular(size * 0.32)),
                        ),
                      ),
                    ),
                  ]),
                ),
              ),
            ));
            final icon = tester.widget<Icon>(find.byIcon(Icons.circle));
            final want = entry.value.ink ? AppTheme.brandNavy : Colors.white;
            expect(icon.color, want, reason: entry.key);

            Future<ByteData> pixels(GlobalKey k) async => (await tester.runAsync(() async {
                  final b = k.currentContext!.findRenderObject()! as RenderRepaintBoundary;
                  final img = await b.toImage();
                  return (await img.toByteData())!;
                }))!;
            final fg = await pixels(badgeKey), bg = await pixels(bgKey);
            final iconRgb = [(want.r * 255).round(), (want.g * 255).round(), (want.b * 255).round()];
            var glyph = 0;
            for (var o = 0; o < fg.lengthInBytes; o += 4) {
              final same = fg.getUint8(o) == iconRgb[0] && fg.getUint8(o + 1) == iconRgb[1] && fg.getUint8(o + 2) == iconRgb[2] && fg.getUint8(o + 3) == 255;
              final behind = Color.fromARGB(255, bg.getUint8(o), bg.getUint8(o + 1), bg.getUint8(o + 2));
              if (same && bg.getUint8(o + 3) == 255 && behind != want) {
                glyph++;
                expect(_contrast(want, behind), greaterThanOrEqualTo(3.0), reason: '${entry.key} pixel ${o ~/ 4}');
              }
            }
            expect(glyph, greaterThan(40), reason: '${entry.key}: found the painted glyph');
          }
        });
      }
    }
  });

  group('Phase 3 tokens (both looks)', () {
    tearDown(() => AppTheme.look = AppLook.light);

    test('Light palette values', () {
      AppTheme.look = AppLook.light;
      expect(AppTheme.surface, const Color(0xFFF3F5F9));
      expect(AppTheme.primary, const Color(0xFF0066FF));
      expect(AppTheme.primaryText, const Color(0xFF0057D9));
      expect(AppTheme.success, const Color(0xFF157535));
      expect(AppTheme.warning, const Color(0xFFA85200));
      expect(AppTheme.error, const Color(0xFFC8281C));
      expect(AppTheme.fieldBorder, const Color(0xFF747B8B));
      expect(AppTheme.hairline, AppTheme.fieldBorder);
    });

    test('deck keeps its colours except the control boundaries', () {
      AppTheme.look = AppLook.deck;
      expect(AppTheme.primary, const Color(0xFF22D3EE));
      expect(AppTheme.primaryText, AppTheme.primary);
      expect(AppTheme.success, const Color(0xFF34D399));
      expect(AppTheme.fieldBorder, const Color(0xFF5B7096));
      expect(AppTheme.hairline, AppTheme.fieldBorder);
    });

    test('text colours, semantic colours and primaryText read at 4.5:1 on every Light surface', () {
      AppTheme.look = AppLook.light;
      for (final c in {
        'textPrimary': AppTheme.textPrimary, 'textSecondary': AppTheme.textSecondary, 'textTertiary': AppTheme.textTertiary,
        'primaryText': AppTheme.primaryText, 'success': AppTheme.success, 'warning': AppTheme.warning,
        'error': AppTheme.error, 'info': AppTheme.info,
      }.entries) {
        for (final bg in [AppTheme.cardBg, AppTheme.surface, AppTheme.inputFill]) {
          expect(_contrast(c.value, bg), greaterThanOrEqualTo(4.5), reason: c.key);
        }
      }
    });

    test('field and button boundaries clear 3:1 against card and canvas in both looks', () {
      for (final look in AppLook.values) {
        AppTheme.look = look;
        // Deck surfaces are translucent: composite over the darkest and lightest backdrop (design doc §4.4).
        final backdrops = look == AppLook.light
            ? [Colors.white]
            : [const Color(0xFF03050C), const Color(0xFF0D1A2E)];
        for (final back in backdrops) {
          for (final surface in [AppTheme.cardBg, AppTheme.surface, AppTheme.inputFill]) {
            final bg = Color.alphaBlend(surface, back);
            expect(_contrast(AppTheme.fieldBorder, bg), greaterThanOrEqualTo(3.0), reason: '$look $surface over $back');
          }
        }
      }
    });

    test('toneForColor maps status colours to tones and leaves others alone', () {
      for (final look in AppLook.values) {
        AppTheme.look = look;
        expect(toneForColor(AppTheme.success), AppTone.success);
        expect(toneForColor(AppTheme.warning), AppTone.warning);
        expect(toneForColor(AppTheme.error), AppTone.danger);
        expect(toneForColor(AppTheme.primary), AppTone.info);
        expect(toneForColor(AppTheme.textSecondary), AppTone.neutral);
        expect(toneForColor(const Color(0xFF123456)), isNull);
      }
    });

    test('statusPillColors text reads at 4.5:1 over the card and a hovered row, for status and other colours', () {
      for (final look in AppLook.values) {
        AppTheme.look = look;
        final row = Color.alphaBlend(AppTheme.primarySoft.withValues(alpha: 0.5), AppTheme.cardBg);
        final inputs = [
          AppTheme.success, AppTheme.warning, AppTheme.error, AppTheme.primary, AppTheme.textSecondary, AppTheme.secondary,
          const Color(0xFFD97706), const Color(0xFF0EA5E9), const Color(0xFFDC2626), const Color(0xFF16A34A),
          const Color(0xFF6B7280), const Color(0xFFF2B400), const Color(0xFF9B1C1C), Colors.grey,
          for (var h = 0; h < 360; h += 30) HSLColor.fromAHSL(1, h.toDouble(), 0.9, 0.5).toColor(),
        ];
        for (final c in inputs) {
          final r = statusPillColors(c, surface: AppTheme.cardBg, hoveredSurface: row);
          final onCard = Color.alphaBlend(r.background, AppTheme.cardBg);
          final onRow = Color.alphaBlend(r.background, row);
          expect(_contrast(r.foreground, onCard), greaterThanOrEqualTo(4.5), reason: '$look $c card');
          expect(_contrast(r.foreground, onRow), greaterThanOrEqualTo(4.5), reason: '$look $c row');
        }
      }
    });
  });
}
