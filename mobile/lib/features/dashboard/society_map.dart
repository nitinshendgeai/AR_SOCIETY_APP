import 'dart:math' as math;

import 'package:flutter/material.dart';
import 'package:ar_society_app/core/motion/motion.dart';
import 'package:ar_society_app/core/theme/app_theme.dart';

// ── Data ─────────────────────────────────────────────────────────────────────

/// How the selected cycle's bills stand, as counts per status: paid | partial | unpaid | not_issued | none (no bill).
/// Counts only: no flat or wing is listed on the dashboard.
class FlatMapBlock {
  final String cycleName;
  final Map<String, int> counts;
  const FlatMapBlock({required this.cycleName, required this.counts});

  factory FlatMapBlock.fromJson(Map<String, dynamic> j) => FlatMapBlock(
        cycleName: j['cycle_name'] as String? ?? '',
        counts: {for (final e in (j['counts'] as Map? ?? const {}).entries) '${e.key}': (e.value as num).toInt()},
      );
}

/// What each status is called and coloured, in the order the legend lists them.
const _statusOrder = ['paid', 'partial', 'unpaid', 'not_issued', 'none'];
const _statusLabel = {
  'paid': 'Paid',
  'partial': 'Part paid',
  'unpaid': 'Owing',
  'not_issued': 'Not issued',
  'none': 'No bill',
};

Color statusColor(String status) => switch (status) {
      'paid' => AppTheme.success,
      'partial' => AppTheme.warning,
      'unpaid' => AppTheme.error,
      _ => AppTheme.textSecondary,
    };

// ── The collection ring ──────────────────────────────────────────────────────

/// A ring that fills to the share of the billed amount that has been collected.
class CollectionRing extends StatelessWidget {
  final int percent;
  final double size;
  final String caption;
  const CollectionRing({super.key, required this.percent, this.size = 168, this.caption = 'collected'});

  @override
  Widget build(BuildContext context) {
    final target = (percent / 100).clamp(0.0, 1.0);
    final color = percent >= 80 ? AppTheme.success : percent >= 50 ? AppTheme.warning : AppTheme.error;
    return TweenAnimationBuilder<double>(
      tween: Tween(begin: 0, end: target),
      duration: AppMotion.reduced(context) ? Duration.zero : const Duration(milliseconds: 900),
      curve: Curves.easeOutCubic,
      builder: (context, v, _) => SizedBox(
        width: size,
        height: size,
        child: CustomPaint(
          painter: _RingPainter(fraction: v, color: color, track: AppTheme.border),
          child: Center(
            child: Column(mainAxisSize: MainAxisSize.min, children: [
              Text('$percent%',
                  key: const Key('ring-percent'),
                  style: TextStyle(fontSize: size * 0.22, fontWeight: FontWeight.w800, color: AppTheme.textPrimary)),
              Text(caption, style: TextStyle(fontSize: 12, color: AppTheme.textSecondary)),
            ]),
          ),
        ),
      ),
    );
  }
}

class _RingPainter extends CustomPainter {
  final double fraction;
  final Color color, track;
  const _RingPainter({required this.fraction, required this.color, required this.track});

  @override
  void paint(Canvas canvas, Size size) {
    final stroke = size.width * 0.095;
    final rect = Rect.fromLTWH(stroke / 2, stroke / 2, size.width - stroke, size.height - stroke);
    final base = Paint()
      ..style = PaintingStyle.stroke
      ..strokeWidth = stroke
      ..color = track;
    canvas.drawArc(rect, 0, math.pi * 2, false, base);
    if (fraction <= 0) return;
    final arc = Paint()
      ..style = PaintingStyle.stroke
      ..strokeWidth = stroke
      ..strokeCap = StrokeCap.round
      ..shader = SweepGradient(
        startAngle: -math.pi / 2,
        endAngle: math.pi * 3 / 2,
        colors: [color.withOpacity(0.55), color],
      ).createShader(rect);
    canvas.drawArc(rect, -math.pi / 2, math.pi * 2 * fraction, false, arc);
  }

  @override
  bool shouldRepaint(_RingPainter old) => old.fraction != fraction || old.color != color || old.track != track;
}

// ── The breakdown: a status donut with counts (no flat or wing is named) ────

/// How the cycle's bills stand, as a chart only: a donut of the statuses with a legend of counts. No flat is listed or
/// tappable here; flat-level detail lives in Maintenance Billing.
class CollectionBreakdown extends StatelessWidget {
  final FlatMapBlock map;
  const CollectionBreakdown({super.key, required this.map});

  @override
  Widget build(BuildContext context) {
    final total = _statusOrder.fold<int>(0, (n, s) => n + (map.counts[s] ?? 0));
    final paid = map.counts['paid'] ?? 0;
    return Row(crossAxisAlignment: CrossAxisAlignment.center, children: [
      _StatusDonut(key: const Key('status-donut'), counts: map.counts, total: total, paid: paid),
      const SizedBox(width: 18),
      Expanded(
        child: Wrap(spacing: 14, runSpacing: 8, children: [
          for (final s in _statusOrder)
            if ((map.counts[s] ?? 0) > 0)
              Row(key: Key('legend-$s'), mainAxisSize: MainAxisSize.min, children: [
                Container(width: 10, height: 10, decoration: BoxDecoration(color: statusColor(s), borderRadius: BorderRadius.circular(3))),
                const SizedBox(width: 6),
                Text('${_statusLabel[s]} ${map.counts[s]}', style: const TextStyle(fontSize: 12.5, fontWeight: FontWeight.w600)),
              ]),
        ]),
      ),
    ]);
  }
}

class _StatusDonut extends StatelessWidget {
  final Map<String, int> counts;
  final int total, paid;
  const _StatusDonut({super.key, required this.counts, required this.total, required this.paid});

  @override
  Widget build(BuildContext context) {
    return Semantics(
      label: '$paid of $total bills paid',
      child: SizedBox(
        width: 116,
        height: 116,
        child: CustomPaint(
          painter: _DonutPainter(
            slices: [for (final s in _statusOrder) if ((counts[s] ?? 0) > 0) (statusColor(s), counts[s]!)],
            track: AppTheme.border,
          ),
          child: Center(
            child: Column(mainAxisSize: MainAxisSize.min, children: [
              Text('$paid', style: TextStyle(fontSize: 22, fontWeight: FontWeight.w800, color: AppTheme.textPrimary)),
              Text('of $total paid', style: TextStyle(fontSize: 11, color: AppTheme.textSecondary)),
            ]),
          ),
        ),
      ),
    );
  }
}

class _DonutPainter extends CustomPainter {
  final List<(Color, int)> slices;
  final Color track;
  const _DonutPainter({required this.slices, required this.track});

  @override
  void paint(Canvas canvas, Size size) {
    final stroke = size.width * 0.14;
    final rect = Rect.fromLTWH(stroke / 2, stroke / 2, size.width - stroke, size.height - stroke);
    final base = Paint()
      ..style = PaintingStyle.stroke
      ..strokeWidth = stroke
      ..color = track;
    canvas.drawArc(rect, 0, math.pi * 2, false, base);
    final total = slices.fold<int>(0, (n, e) => n + e.$2);
    if (total == 0) return;
    var start = -math.pi / 2;
    for (final (color, n) in slices) {
      final sweep = math.pi * 2 * n / total;
      final gap = slices.length > 1 ? 0.03 : 0.0;
      canvas.drawArc(
          rect, start, math.max(sweep - gap, 0.001), false,
          Paint()
            ..style = PaintingStyle.stroke
            ..strokeWidth = stroke
            ..color = color);
      start += sweep;
    }
  }

  @override
  bool shouldRepaint(_DonutPainter old) => old.slices != slices || old.track != track;
}
