import 'dart:math' as math;

import 'package:flutter/material.dart';
import 'package:ar_society_app/core/motion/motion.dart';
import 'package:ar_society_app/core/theme/app_theme.dart';

// ── Data ─────────────────────────────────────────────────────────────────────

/// One flat on the dashboard's map: how its bill in the latest cycle stands.
/// [status]: paid | partial | unpaid | not_issued | none.
class MapFlat {
  final String id, number, status;
  final String? billId, outstanding;
  const MapFlat({required this.id, required this.number, required this.status, this.billId, this.outstanding});

  factory MapFlat.fromJson(Map<String, dynamic> j) => MapFlat(
        id: j['id'] as String,
        number: '${j['number'] ?? ''}',
        status: j['status'] as String? ?? 'none',
        billId: j['bill_id'] as String?,
        outstanding: j['outstanding'] as String?,
      );
}

class MapWing {
  final String name;
  final List<MapFlat> flats;
  const MapWing(this.name, this.flats);
}

class FlatMapBlock {
  final String cycleName;
  final Map<String, int> counts;
  final List<MapWing> wings;
  const FlatMapBlock({required this.cycleName, required this.counts, required this.wings});

  factory FlatMapBlock.fromJson(Map<String, dynamic> j) => FlatMapBlock(
        cycleName: j['cycle_name'] as String? ?? '',
        counts: {for (final e in (j['counts'] as Map? ?? const {}).entries) '${e.key}': (e.value as num).toInt()},
        wings: [
          for (final w in (j['wings'] as List? ?? const []))
            MapWing(
              (w as Map)['name'] as String? ?? '',
              [for (final f in (w['flats'] as List? ?? const [])) MapFlat.fromJson(f as Map<String, dynamic>)],
            )
        ],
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

// ── The map ──────────────────────────────────────────────────────────────────

/// Every flat of the society, wing by wing, as a small tile coloured by how its bill stands. The legend counts each
/// status and, tapped, picks that status out (the others fade). [onTapFlat] decides what a tap does.
class SocietyMap extends StatefulWidget {
  final FlatMapBlock map;
  final void Function(MapFlat flat) onTapFlat;
  const SocietyMap({super.key, required this.map, required this.onTapFlat});

  @override
  State<SocietyMap> createState() => _SocietyMapState();
}

class _SocietyMapState extends State<SocietyMap> {
  String? _picked; // a status, or null for all

  @override
  Widget build(BuildContext context) {
    final m = widget.map;
    return Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
      Wrap(spacing: 8, runSpacing: 8, children: [
        for (final s in _statusOrder)
          if ((m.counts[s] ?? 0) > 0)
            _LegendChip(
              key: Key('map-legend-$s'),
              status: s,
              count: m.counts[s]!,
              selected: _picked == s,
              onTap: () => setState(() => _picked = _picked == s ? null : s),
            ),
      ]),
      const SizedBox(height: 14),
      for (final w in m.wings) ...[
        Row(children: [
          Text(w.name.isEmpty ? 'Flats' : w.name, style: const TextStyle(fontSize: 13, fontWeight: FontWeight.w700)),
          const SizedBox(width: 8),
          Text('${w.flats.where((f) => f.status == 'paid').length} of ${w.flats.length} paid',
              style: TextStyle(fontSize: 11.5, color: AppTheme.textSecondary)),
        ]),
        const SizedBox(height: 6),
        Wrap(spacing: 5, runSpacing: 5, children: [
          for (final f in w.flats)
            _FlatTile(
              key: Key('map-flat-${f.id}'),
              flat: f,
              wing: w.name,
              faded: _picked != null && f.status != _picked,
              onTap: () => widget.onTapFlat(f),
            ),
        ]),
        const SizedBox(height: 14),
      ],
    ]);
  }
}

class _LegendChip extends StatelessWidget {
  final String status;
  final int count;
  final bool selected;
  final VoidCallback onTap;
  const _LegendChip({super.key, required this.status, required this.count, required this.selected, required this.onTap});

  @override
  Widget build(BuildContext context) {
    final c = statusColor(status);
    return InkWell(
      borderRadius: BorderRadius.circular(20),
      onTap: onTap,
      child: Container(
        padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 5),
        decoration: BoxDecoration(
          color: selected ? c.withOpacity(0.18) : Colors.transparent,
          borderRadius: BorderRadius.circular(20),
          border: Border.all(color: selected ? c : AppTheme.border),
        ),
        child: Row(mainAxisSize: MainAxisSize.min, children: [
          Container(width: 9, height: 9, decoration: BoxDecoration(color: c, borderRadius: BorderRadius.circular(3))),
          const SizedBox(width: 6),
          Text('${_statusLabel[status]} $count', style: const TextStyle(fontSize: 12, fontWeight: FontWeight.w600)),
        ]),
      ),
    );
  }
}

class _FlatTile extends StatelessWidget {
  final MapFlat flat;
  final String wing;
  final bool faded;
  final VoidCallback onTap;
  const _FlatTile({super.key, required this.flat, required this.wing, required this.faded, required this.onTap});

  @override
  Widget build(BuildContext context) {
    final c = statusColor(flat.status);
    final none = flat.status == 'none';
    final hint = '${wing.isEmpty ? '' : '$wing / '}${flat.number} · ${_statusLabel[flat.status]}'
        '${flat.outstanding == null ? '' : ' · owes ₹${flat.outstanding}'}';
    return Tooltip(
      message: hint,
      child: Opacity(
        opacity: faded ? 0.18 : 1,
        child: InkWell(
          borderRadius: BorderRadius.circular(6),
          onTap: onTap,
          child: Container(
            width: 38,
            height: 28,
            alignment: Alignment.center,
            decoration: BoxDecoration(
              color: none ? Colors.transparent : c.withOpacity(flat.status == 'paid' ? 0.2 : 0.28),
              borderRadius: BorderRadius.circular(6),
              border: Border.all(color: none ? AppTheme.border : c.withOpacity(0.8)),
            ),
            child: Text(flat.number,
                maxLines: 1,
                overflow: TextOverflow.clip,
                style: TextStyle(fontSize: 10.5, fontWeight: FontWeight.w700, color: none ? AppTheme.textSecondary : c)),
          ),
        ),
      ),
    );
  }
}
