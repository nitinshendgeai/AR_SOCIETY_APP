import 'package:flutter/material.dart';
import 'package:ar_society_app/core/theme/app_theme.dart';
import 'package:ar_society_app/features/levy/data/levy_api.dart';
import 'package:ar_society_app/features/share_register/data/share_register_api.dart' show rupees;

/// How the amount to collect is arrived at, with anything that stops the levy being worked out.
class BreakdownCard extends StatelessWidget {
  final Breakdown b;
  const BreakdownCard({super.key, required this.b});

  Widget _line(String label, double v, {bool minus = false, bool bold = false}) => Padding(
        padding: const EdgeInsets.symmetric(vertical: 2),
        child: Row(children: [
          Expanded(child: Text(label, style: TextStyle(fontSize: 13, color: AppTheme.textSecondary, fontWeight: bold ? FontWeight.w700 : null))),
          Text('${minus && v > 0 ? '− ' : ''}${rupees(v)}', style: TextStyle(fontSize: 13, fontWeight: bold ? FontWeight.w800 : FontWeight.w500)),
        ]),
      );

  @override
  Widget build(BuildContext context) => Card(
        margin: EdgeInsets.zero,
        child: Padding(
          padding: const EdgeInsets.all(14),
          child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
            _line('Cost of works and other costs', b.base),
            if (b.contingency > 0) _line('Contingency', b.contingency),
            if (b.professional > 0) _line('Professional fees', b.professional),
            _line('Total requirement', b.requirement, bold: true),
            if (b.fundAvailable > 0) _line('Already set aside', b.fundAvailable, minus: true),
            const Divider(height: 16),
            _line('To collect from members', b.amountToCollect, bold: true),
            if (b.flatsCharged > 0 && b.blockers.isEmpty)
              Padding(
                padding: const EdgeInsets.only(top: 4),
                child: Text(
                    '${b.flatsCharged} flat${b.flatsCharged == 1 ? '' : 's'} charged, about ${rupees(b.averageShare)} each'
                    '${b.flatsExempt > 0 ? ' · ${b.flatsExempt} exempt' : ''}',
                    style: TextStyle(fontSize: 12, color: AppTheme.textSecondary)),
              ),
            for (final n in b.notes)
              Padding(
                  padding: const EdgeInsets.only(top: 6),
                  child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
                    Icon(Icons.info_outline_rounded, size: 14, color: AppTheme.warning),
                    const SizedBox(width: 6),
                    Expanded(child: Text(n, style: TextStyle(fontSize: 12, color: AppTheme.textSecondary))),
                  ])),
            for (final n in b.blockers)
              Padding(
                  padding: const EdgeInsets.only(top: 6),
                  child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
                    Icon(Icons.error_outline_rounded, size: 14, color: AppTheme.error),
                    const SizedBox(width: 6),
                    Expanded(child: Text(n, style: TextStyle(fontSize: 12, color: AppTheme.error, fontWeight: FontWeight.w600))),
                  ])),
          ]),
        ),
      );
}
