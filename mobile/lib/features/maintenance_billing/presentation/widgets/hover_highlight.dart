import 'package:flutter/material.dart';
import 'package:ar_society_app/core/theme/app_theme.dart';

/// Highlights its row while the pointer is over it (web and desktop), so on a long list of charges it is easy to
/// follow a name across to its amount. Touch screens have no hover and show it plain.
class HoverHighlight extends StatefulWidget {
  final Widget child;
  const HoverHighlight({super.key, required this.child});

  @override
  State<HoverHighlight> createState() => _HoverHighlightState();
}

class _HoverHighlightState extends State<HoverHighlight> {
  bool _hover = false;

  @override
  Widget build(BuildContext context) {
    return MouseRegion(
      onEnter: (_) => setState(() => _hover = true),
      onExit: (_) => setState(() => _hover = false),
      child: AnimatedContainer(
        duration: const Duration(milliseconds: 120),
        padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 5),
        decoration: BoxDecoration(
          color: _hover ? AppTheme.primary.withValues(alpha: 0.16) : Colors.transparent,
          borderRadius: BorderRadius.circular(6),
        ),
        child: widget.child,
      ),
    );
  }
}

/// A small label saying where a charge's amount comes from, next to its name on the preview.
class SourceTag extends StatelessWidget {
  final String source;
  const SourceTag(this.source, {super.key});

  @override
  Widget build(BuildContext context) {
    final (label, color) = switch (source) {
      'actual' => ('Actual expenses', AppTheme.primary),
      'average' => ('Recent average', AppTheme.warning),
      _ => ('', AppTheme.textSecondary),
    };
    if (label.isEmpty) return const SizedBox.shrink();
    return Container(
      margin: const EdgeInsets.only(left: 8),
      padding: const EdgeInsets.symmetric(horizontal: 6, vertical: 1),
      decoration: BoxDecoration(color: color.withValues(alpha: 0.14), borderRadius: BorderRadius.circular(4)),
      child: Text(label, style: TextStyle(fontSize: 10, fontWeight: FontWeight.w600, color: color)),
    );
  }
}
