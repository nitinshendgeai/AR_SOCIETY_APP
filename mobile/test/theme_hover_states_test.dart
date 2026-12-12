import 'package:flutter/gestures.dart' show PointerDeviceKind;
import 'package:flutter/material.dart';
import 'package:flutter/services.dart' show LogicalKeyboardKey;
import 'package:flutter_test/flutter_test.dart';
import 'package:ar_society_app/core/theme/app_theme.dart';
import 'package:ar_society_app/shared/widgets/app_widgets.dart' show AppFilterPill;

double _contrast(Color a, Color b) {
  final la = a.computeLuminance(), lb = b.computeLuminance();
  final hi = la > lb ? la : lb, lo = la > lb ? lb : la;
  return (hi + 0.05) / (lo + 0.05);
}

// ---- Phase 3, E9/E10 (DD-022, approved 2026-12-12, implemented): SegmentedButton ---------------------------------
// Phase 3 doc §6.7. Additions only; no existing assertion is touched.
Color _primaryText() => AppTheme.primaryText;

/// Opaque surfaces a segmented control can sit on (Light: AppTheme values; deck: the composites of Phase 3 doc §4.4).
List<Color> _segmentParents() => AppTheme.look == AppLook.light
    ? [
        AppTheme.cardBg,
        AppTheme.surface,
        Color.alphaBlend(AppTheme.primarySoft.withValues(alpha: 0.5), AppTheme.cardBg), // hovered table row
        AppTheme.inputFill,
        AppTheme.primarySoft,
      ]
    : [
        const Color(0xFF0B1224), const Color(0xFF0B1427), // card, darkest / lightest backdrop
        const Color(0xFF060915), const Color(0xFF0D1A2E), // canvas, darkest / lightest backdrop
        const Color(0xFF0D1F31), // hovered table row (lightest backdrop)
        AppTheme.inputFill,
      ];

/// Per-segment states Flutter resolves for fill, overlay and label (the outline is resolved per control, see G7).
List<Set<WidgetState>> _segmentStates() => [
      for (final selected in [false, true])
        for (final extra in <Set<WidgetState>>[
          {},
          {WidgetState.hovered},
          {WidgetState.pressed},
          {WidgetState.focused},
        ])
          {...extra, if (selected) WidgetState.selected},
    ];

/// What the eye sees inside a segment: its fill over the parent surface, then the state overlay over that.
Color _segmentFill(ButtonStyle s, Set<WidgetState> st, Color parent) {
  final base = Color.alphaBlend(s.backgroundColor!.resolve(st)!, parent);
  final overlay = s.overlayColor?.resolve(st);
  return overlay == null ? base : Color.alphaBlend(overlay, base);
}

String _stateName(Set<WidgetState> st) => st.isEmpty ? 'rest' : (st.map((e) => e.name).toList()..sort()).join('+');

void main() {
  tearDown(() => AppTheme.look = AppLook.light);

  for (final look in AppLook.values) {
    group('$look', () {
      setUp(() => AppTheme.look = look);

      test('filled buttons darken under the pointer and keep readable text', () {
        for (final t in [AppTheme.lightTheme, AppTheme.desktopTheme(AppTheme.lightTheme)]) {
          for (final style in [t.elevatedButtonTheme.style!, t.filledButtonTheme.style!]) {
            final rest = style.backgroundColor!.resolve({})!;
            final hover = style.backgroundColor!.resolve({WidgetState.hovered})!;
            final text = style.foregroundColor!.resolve({WidgetState.hovered})!;
            expect(rest, AppTheme.primary);
            expect(hover, AppTheme.primaryDark);
            expect(text, AppTheme.onPrimary);
            expect(_contrast(text, hover), greaterThanOrEqualTo(4.5));
          }
        }
      });

      test('outlined buttons take the accent and a tint on hover (desktop)', () {
        final s = AppTheme.desktopTheme(AppTheme.lightTheme).outlinedButtonTheme.style!;
        expect(s.side!.resolve({WidgetState.hovered})!.color, AppTheme.primary);
        expect(s.side!.resolve({})!.color, AppTheme.hairline);
        expect(s.foregroundColor!.resolve({WidgetState.hovered}), AppTheme.primaryText);
        expect(s.backgroundColor!.resolve({WidgetState.hovered}), AppTheme.hoverFill);
      });

      test('icon buttons and segments turn the accent on hover', () {
        final t = AppTheme.lightTheme;
        expect(t.iconButtonTheme.style!.foregroundColor!.resolve({WidgetState.hovered}), AppTheme.primary);
        expect(t.segmentedButtonTheme.style!.foregroundColor!.resolve({WidgetState.hovered}), AppTheme.primaryText);
        expect(t.segmentedButtonTheme.style!.foregroundColor!.resolve({WidgetState.selected}), AppTheme.primaryText);
      });

      test('snackbars, tooltips and checkbox ticks stay readable', () {
        final t = AppTheme.lightTheme;
        final snackText = t.snackBarTheme.contentTextStyle!.color!;
        expect(_contrast(snackText, t.snackBarTheme.backgroundColor!), greaterThanOrEqualTo(4.5));
        final tip = t.tooltipTheme.decoration as BoxDecoration;
        expect(_contrast(t.tooltipTheme.textStyle!.color!, tip.color!), greaterThanOrEqualTo(4.5));
        expect(_contrast(t.checkboxTheme.checkColor!.resolve({WidgetState.selected})!, AppTheme.primary),
            greaterThanOrEqualTo(4.5));
      });
    });
  }

  for (final look in AppLook.values) {
    group('E9/E10 segmented button (DD-022, approved) — $look', () {
      setUp(() => AppTheme.look = look);

      List<ThemeData> themes() => [AppTheme.lightTheme, AppTheme.desktopTheme(AppTheme.lightTheme)];

      test('G1 the outline is hairline in every state, primary and 2 px when focused, border only when disabled', () {
        for (final t in themes()) {
          final side = t.segmentedButtonTheme.style!.side!;
          for (final st in <Set<WidgetState>>[
            {}, {WidgetState.selected}, {WidgetState.hovered, WidgetState.selected},
          ]) {
            expect(side.resolve(st)!.color, AppTheme.hairline, reason: _stateName(st));
            expect(side.resolve(st)!.color, isNot(AppTheme.border));
          }
          final focused = side.resolve({WidgetState.focused, WidgetState.selected})!;
          expect(focused.color, AppTheme.primary);
          expect(focused.width, greaterThanOrEqualTo(2));
          expect(side.resolve({WidgetState.disabled})!.color, AppTheme.border);
        }
      });

      test('G2 the outline is 3:1 against the fill inside every segment state, on every parent surface', () {
        for (final t in themes()) {
          final s = t.segmentedButtonTheme.style!;
          final outline = s.side!.resolve({WidgetState.selected})!.color;
          for (final parent in _segmentParents()) {
            for (final st in _segmentStates()) {
              final fill = _segmentFill(s, st, parent);
              expect(_contrast(outline, fill), greaterThanOrEqualTo(3.0), reason: '${_stateName(st)} on $parent');
            }
          }
        }
      });

      test('G3 the outline and the focus ring are 3:1 against every parent surface', () {
        for (final t in themes()) {
          final side = t.segmentedButtonTheme.style!.side!;
          final outline = side.resolve({WidgetState.selected})!.color;
          final ring = side.resolve({WidgetState.focused, WidgetState.selected})!.color;
          for (final parent in _segmentParents()) {
            expect(_contrast(outline, parent), greaterThanOrEqualTo(3.0), reason: 'outline on $parent');
            expect(_contrast(ring, parent), greaterThanOrEqualTo(3.0), reason: 'focus ring on $parent');
          }
        }
      });

      test('G3b the focus ring is 3:1 against the fill inside every segment state', () {
        for (final t in themes()) {
          final s = t.segmentedButtonTheme.style!;
          final ring = s.side!.resolve({WidgetState.focused, WidgetState.selected})!.color;
          for (final parent in _segmentParents()) {
            for (final st in _segmentStates()) {
              expect(_contrast(ring, _segmentFill(s, st, parent)), greaterThanOrEqualTo(3.0),
                  reason: '${_stateName(st)} on $parent');
            }
          }
        }
      });

      test('G4 labels are 4.5:1 on their fill in every state; hovered and selected labels are primaryText', () {
        for (final t in themes()) {
          final s = t.segmentedButtonTheme.style!;
          for (final parent in _segmentParents()) {
            for (final st in _segmentStates()) {
              final label = s.foregroundColor!.resolve(st)!;
              expect(_contrast(label, _segmentFill(s, st, parent)), greaterThanOrEqualTo(4.5),
                  reason: '${_stateName(st)} on $parent');
              if (st.contains(WidgetState.selected) || st.contains(WidgetState.hovered)) {
                expect(label, _primaryText(), reason: _stateName(st));
              }
            }
          }
        }
      });

      test('G5 the selected fill is primary 6% over inputFill (not primarySoft) and needs no isDeck branch', () {
        for (final t in themes()) {
          final s = t.segmentedButtonTheme.style!;
          final want = Color.alphaBlend(AppTheme.primary.withValues(alpha: 0.06), AppTheme.inputFill);
          expect(s.backgroundColor!.resolve({WidgetState.selected}), want);
          expect(s.backgroundColor!.resolve({WidgetState.selected}), isNot(AppTheme.primarySoft));
          expect(s.backgroundColor!.resolve({}), AppTheme.cardBg);
        }
      });

      test('G6 the selected label is heavier than the unselected one (a cue that does not rely on colour)', () {
        for (final t in themes()) {
          final s = t.segmentedButtonTheme.style!;
          final on = s.textStyle!.resolve({WidgetState.selected})!;
          final off = s.textStyle!.resolve({})!;
          expect(on.fontWeight!.value, greaterThan(off.fontWeight!.value));
          // Noto Sans Devanagari ships only Regular (400) and SemiBold (600): the two weights must straddle them,
          // otherwise Hindi and Marathi show no difference.
          expect(on.fontWeight!.value, 600);
          expect(off.fontWeight!.value, lessThan(600));
          expect(on.fontSize, off.fontSize);
          expect(on.fontSize, t.textTheme.labelLarge!.fontSize, reason: 'a theme textStyle replaces the default, so it must carry the role size (16 phone, 14 desktop)');
        }
      });

      testWidgets('G7 the border Flutter paints follows rest, hover and keyboard focus', (tester) async {
        for (final t in themes()) {
          await tester.pumpWidget(const SizedBox()); // a fresh control for each theme: no hover or focus carried over
          await tester.pumpWidget(MaterialApp(
            theme: t,
            home: Scaffold(
              body: Center(
                child: SegmentedButton<int>(
                  segments: const [ButtonSegment(value: 1, label: Text('A')), ButtonSegment(value: 2, label: Text('B'))],
                  selected: const {1},
                  onSelectionChanged: (_) {},
                ),
              ),
            ),
          ));
          BorderSide painted() {
            final w = tester.widget(find.byWidgetPredicate((w) => w.runtimeType.toString().startsWith('_SegmentedButtonRenderWidget')));
            return (w as dynamic).enabledBorder.side as BorderSide;
          }

          expect(painted().color, AppTheme.hairline, reason: 'rest');

          final mouse = await tester.createGesture(kind: PointerDeviceKind.mouse);
          await mouse.addPointer(location: Offset.zero);
          await mouse.moveTo(tester.getCenter(find.text('B')));
          await tester.pump();
          expect(painted().color, AppTheme.hairline, reason: 'hover');
          await mouse.moveTo(Offset.zero);
          await tester.pump();

          await tester.sendKeyEvent(LogicalKeyboardKey.tab);
          await tester.pump();
          expect(painted().color, AppTheme.primary, reason: 'keyboard focus');
          expect(painted().width, greaterThanOrEqualTo(2));
          await mouse.removePointer();
        }
      });
    });
  }

  // AppFilterPill keeps its compact 30 px look (the 48 px default target clipped the 34 px strips) but must still be
  // hittable over a 48 x 48 px area; the hit area is limited only by a parent too small to contain it.
  group('AppFilterPill hit target', () {
    for (final look in AppLook.values) {
      testWidgets('is at least 48 x 48 px to hit, with no growth of the visual pill ($look)', (t) async {
        AppTheme.look = look;
        addTearDown(() => AppTheme.look = AppLook.light);
        var taps = 0;
        await t.pumpWidget(MaterialApp(
          theme: AppTheme.lightTheme,
          home: Scaffold(body: Center(child: AppFilterPill(label: 'A', selected: true, onTap: () => taps++))),
        ));
        final rect = t.getRect(find.byType(ChoiceChip));
        expect(rect.height, lessThanOrEqualTo(34), reason: 'the visual pill stays inside a 34 px strip');
        final c = rect.center;
        // The hit area is 48 x 48 at least: half the larger of the pill and 48, in each direction.
        final halfW = (rect.width < 48 ? 48 : rect.width) / 2, halfH = (rect.height < 48 ? 48 : rect.height) / 2;
        for (final d in [Offset(0, halfH - 1), Offset(0, -(halfH - 1)), Offset(halfW - 1, 0), Offset(-(halfW - 1), 0)]) {
          await t.tapAt(c + d);
          await t.pump();
        }
        expect(taps, 4, reason: 'each edge of the 48 x 48 (or larger pill) area hits');
        for (final d in [Offset(0, halfH + 2), Offset(0, -(halfH + 2)), Offset(halfW + 2, 0), Offset(-(halfW + 2), 0)]) {
          await t.tapAt(c + d);
          await t.pump();
        }
        expect(taps, 4, reason: 'outside that area does not hit');
        expect(halfH * 2, greaterThanOrEqualTo(48), reason: 'the vertical hit height is at least 48 px');
      });
    }

    testWidgets('in a fixed 34 px strip it does not overflow or clip, and still hits across the strip', (t) async {
      var taps = 0;
      await t.pumpWidget(MaterialApp(
        theme: AppTheme.lightTheme,
        home: Scaffold(
          body: Center(
            child: SizedBox(
              height: 34,
              child: ListView(scrollDirection: Axis.horizontal, children: [
                for (final l in ['Residents', 'Owners', 'Tenants'])
                  Padding(padding: const EdgeInsets.only(right: 8), child: AppFilterPill(label: l, selected: l == 'Owners', onTap: () => taps++)),
              ]),
            ),
          ),
        ),
      ));
      expect(t.takeException(), isNull);
      final strip = t.getRect(find.byType(ListView));
      for (final chip in t.widgetList(find.byType(ChoiceChip)).map((w) => find.byWidget(w))) {
        final r = t.getRect(chip);
        expect(r.top, greaterThanOrEqualTo(strip.top));
        expect(r.bottom, lessThanOrEqualTo(strip.bottom), reason: 'the pill is not clipped by the strip');
      }
      final r = t.getRect(find.byType(ChoiceChip).first);
      await t.tapAt(Offset(r.center.dx, strip.top + 1));
      await t.tapAt(Offset(r.center.dx, strip.bottom - 1));
      expect(taps, 2, reason: 'the whole strip height is a target');
    });
  });
}
