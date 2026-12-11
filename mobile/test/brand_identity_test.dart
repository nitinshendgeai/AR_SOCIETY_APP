import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:ar_society_app/core/theme/app_theme.dart';
import 'package:ar_society_app/features/splash/presentation/screens/splash_screen.dart';
import 'package:ar_society_app/shared/widgets/dux_logo.dart';

// Phase 2 brand identity (docs/ui-ux/phases/02-brand-identity.md §5.2, §5.4, §5.6).

Widget _host(Widget child, {double textScale = 1}) => MaterialApp(
      theme: AppTheme.lightTheme,
      home: MediaQuery(
        data: MediaQueryData(textScaler: TextScaler.linear(textScale)),
        child: Scaffold(body: Center(child: child)),
      ),
    );

/// The app's own font. Without it the test draws every letter as a full-width square, which says nothing about how
/// wide "DuxOS" really is in the 72 px rail (same loader as phone_bar_layout_test.dart).
Future<void> _loadInter() async {
  final loader = FontLoader('Inter')
    ..addFont(Future.value(ByteData.sublistView(File('assets/fonts/Inter-Variable.ttf').readAsBytesSync())));
  await loader.load();
}

void main() {
  setUpAll(_loadInter);
  tearDown(() => AppTheme.look = AppLook.light);

  group('splash background', () {
    test('on Android (web: false) the first frame is the native splash black and it ends on brand navy', () {
      expect(splashBackground(0, web: false), const Color(0xFF000000));
      expect(AppTheme.nativeSplashBlack, const Color(0xFF000000));
      expect(splashBackground(1, web: false), AppTheme.brandNavy);
      expect(AppTheme.brandNavy, const Color(0xFF0A123B));
    });

    test('half-way it is between the two (one fade, no jump)', () {
      final mid = splashBackground(0.5, web: false);
      expect(mid, isNot(const Color(0xFF000000)));
      expect(mid, isNot(AppTheme.brandNavy));
      expect(mid.b, lessThan(AppTheme.brandNavy.b));
    });

    test('on web it is brand navy from the first frame, matching the web loader', () {
      for (final t in const [0.0, 0.3, 1.0]) {
        expect(splashBackground(t, web: true), AppTheme.brandNavy);
      }
    });
  });

  group('DuxOS wordmark', () {
    for (final look in AppLook.values) {
      testWidgets('reads "DuxOS" in the ${look.name} look, in the theme text colour', (t) async {
        AppTheme.look = look;
        await t.pumpWidget(_host(const DuxWordmark()));
        expect(find.text('DuxOS'), findsOneWidget);
        final text = t.widget<Text>(find.text('DuxOS'));
        expect(text.style!.color, AppTheme.textPrimary);
        expect(text.style!.fontWeight, FontWeight.w800);
      });
    }

    // The collapsed sidebar rail is 72 px wide; the wordmark sits in it with 8 px either side (app_shell.dart _Brand).
    Widget rail({double textScale = 1}) => _host(
          const SizedBox(
            width: 72,
            height: 56,
            child: Center(
              child: Padding(
                padding: EdgeInsets.symmetric(horizontal: 8),
                child: DuxWordmark(fontSize: 13, fitWidth: true),
              ),
            ),
          ),
          textScale: textScale,
        );

    testWidgets('in the 72 px collapsed rail the whole word is drawn at a legible size (at least 12 px)', (t) async {
      await t.pumpWidget(rail());
      expect(t.takeException(), isNull);
      expect(find.text('DuxOS'), findsOneWidget);
      final style = t.widget<Text>(find.text('DuxOS')).style!;
      expect(style.fontSize, greaterThanOrEqualTo(DuxWordmark.minFontSize));
      // Not shrunk at the default text size: the drawn box is the full size of the text.
      final drawn = t.getRect(find.text('DuxOS'));
      expect(drawn.size, t.getSize(find.text('DuxOS')));
      expect(drawn.width, lessThanOrEqualTo(72 - 16));
    });

    testWidgets('with enlarged system text it still fits the rail without clipping and stays above 12 px', (t) async {
      await t.pumpWidget(rail(textScale: 1.6));
      expect(t.takeException(), isNull);
      final drawn = t.getRect(find.text('DuxOS'));
      expect(drawn.width, lessThanOrEqualTo(72 - 16 + 0.01));
      // The drawn line height divided by the wordmark's line height (1.15) is the effective font size on screen.
      expect(drawn.height / 1.15, greaterThanOrEqualTo(DuxWordmark.minFontSize));
    });

    test('is never asked to draw below the legible minimum', () {
      expect(() => DuxWordmark(fontSize: DuxWordmark.minFontSize - 1), throwsAssertionError);
    });
  });

  group('logo asset', () {
    testWidgets('DuxLogo still draws the same asset path', (t) async {
      await t.pumpWidget(_host(const DuxLogo(size: 96)));
      final image = t.widget<Image>(find.descendant(of: find.byType(DuxLogo), matching: find.byType(Image)));
      expect((image.image as AssetImage).assetName, 'assets/branding/duxos_logo.png');
      expect(image.semanticLabel, 'DuxOS');
    });

    test('the logo file is a square PNG, large enough for the biggest use (96 px at 4x)', () {
      final bytes = File('assets/branding/duxos_logo.png').readAsBytesSync();
      final header = ByteData.sublistView(bytes, 0, 24);
      expect(bytes.sublist(1, 4), 'PNG'.codeUnits);
      final width = header.getUint32(16), height = header.getUint32(20);
      expect(width, height);
      expect(width, greaterThanOrEqualTo(384));
    });
  });
}
