import 'package:flutter/material.dart';
import 'package:ar_society_app/features/maintenance_billing/data/maintenance_billing_api.dart';

/// Asks whether interest on arrears should be charged on the bills about to be made, and says how much it is. Returns
/// true (charge it), false (carry the arrears without interest) or null (cancel). Where no interest would be charged
/// there is nothing to ask: true is returned without a dialog, so the caller carries on.
Future<bool?> askChargeInterest(BuildContext context, InterestFigures interest) async {
  if (interest.total <= 0) return true;
  return showDialog<bool>(
    context: context,
    builder: (ctx) => AlertDialog(
      title: const Text('Charge interest on arrears?'),
      content: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.start, children: [
        Text(
          '${formatRupees(interest.total.toStringAsFixed(2))} of interest'
          '${interest.ratePct == null ? '' : ' at ${interest.ratePct}% a year'} would be added to the bills of '
          '${interest.flats} flat${interest.flats == 1 ? '' : 's'} with unpaid earlier bills.',
          style: const TextStyle(fontSize: 14, fontWeight: FontWeight.w600),
        ),
        const SizedBox(height: 10),
        const Text(
          'If you leave it out, the arrears still come forward on the bills, and no interest is lost: a later cycle can '
          'charge the interest for the whole period.',
          style: TextStyle(fontSize: 12.5),
        ),
      ]),
      actions: [
        TextButton(key: const Key('interest-cancel'), onPressed: () => Navigator.pop(ctx), child: const Text('Cancel')),
        OutlinedButton(
            key: const Key('interest-no'), onPressed: () => Navigator.pop(ctx, false), child: const Text('No, leave it out')),
        ElevatedButton(
            key: const Key('interest-yes'), onPressed: () => Navigator.pop(ctx, true), child: const Text('Yes, charge it')),
      ],
    ),
  );
}
