import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'package:ar_society_app/core/l10n/app_locale.dart';
import 'package:ar_society_app/features/shifting/data/shifting_api.dart';
import 'package:ar_society_app/features/shifting/presentation/widgets/shifting_widgets.dart';
import 'package:ar_society_app/shared/widgets/app_widgets.dart';

const _states = <String, String>{
  'outstanding': 'Unpaid',
  'part_paid': 'Part paid',
  'paid_unverified': 'Paid, not yet verified',
  'paid': 'Paid and verified',
  'bill_cancelled': 'Bill cancelled',
};

/// Shifting charges on the flat's maintenance bills, for one request: each is this request's or it is not. Bills are
/// never changed here. Shows nothing when there is nothing to settle.
class BilledPanel extends ConsumerWidget {
  final Json request;
  final Json billed;
  final bool canCollect;

  /// Called after a decision, so the request is read again.
  final VoidCallback onChanged;
  const BilledPanel(
      {super.key, required this.request, required this.billed, required this.canCollect, required this.onChanged});

  Future<void> _do(BuildContext context, WidgetRef ref, String action, Json body) async {
    try {
      await ref.read(shiftingApiProvider).settle('${request['id']}', action, body);
    } catch (e) {
      if (context.mounted) showErrorToast(context, e);
    }
    onChanged();
  }

  Future<void> _dismiss(BuildContext context, WidgetRef ref, Json key) async {
    final reason = await askShiftingText(context,
        title: 'Not this charge', label: 'Why is it not this charge?', confirm: 'Dismiss');
    if (reason != null && context.mounted) await _do(context, ref, 'dismiss', {...key, 'reason': reason});
  }

  /// A part-paid bill: Accounts says, with a note, whether the part paid covered this charge.
  Future<void> _closePartPaid(BuildContext context, WidgetRef ref) async {
    final covered = await showDialog<bool>(
      context: context,
      builder: (ctx) => SimpleDialog(title: Text(ctx.tr('Did the part paid cover the shifting charge?')), children: [
        SimpleDialogOption(
            key: const ValueKey('shifting-covered'),
            onPressed: () => Navigator.pop(ctx, true),
            child: Text(ctx.tr('Yes, it is covered'))),
        SimpleDialogOption(onPressed: () => Navigator.pop(ctx, false), child: Text(ctx.tr('No, it is still unpaid'))),
      ]),
    );
    if (covered == null || !context.mounted) return;
    final note = await askShiftingText(context, title: 'Accounts note', label: 'Note', confirm: 'Save');
    if (note != null && context.mounted) await _do(context, ref, 'close', {'charge_paid': covered, 'note': note});
  }

  /// Why it cannot be collected yet, in the app's language. The server decides and gives the reason in English; the
  /// same order of reasons is followed here, and its own words are shown for anything not known.
  String _blocker(BuildContext context, Json? link, List<Json> candidates, List<Json> waiting) {
    if (link != null && link['state'] != 'bill_cancelled') {
      return context.trf(
          'This charge is on maintenance bill {bill}, so it is not collected here. Close the request once that bill is '
          'paid and verified',
          {'bill': '${link['invoice_number']}'});
    }
    if (candidates.isNotEmpty) {
      return context.trf(
          "Maintenance bill {bill} has a line '{line}'. Link it to this request or dismiss it before collecting",
          {'bill': '${candidates.first['invoice_number']}', 'line': '${candidates.first['description']}'});
    }
    if (waiting.isNotEmpty) {
      return context.trf(
          "A charge '{title}' is waiting for this flat's next bill. Cancel it in Billing or dismiss it before collecting",
          {'title': '${waiting.first['title']}'});
    }
    return '${billed['blocks_collection']}';
  }

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final link = billed['linked'] == null ? null : Map<String, dynamic>.from(billed['linked'] as Map);
    final candidates = [for (final c in (billed['candidates'] as List?) ?? const []) Map<String, dynamic>.from(c as Map)];
    final waiting = [
      for (final c in (billed['waiting_charges'] as List?) ?? const []) Map<String, dynamic>.from(c as Map)
    ];
    final settle = request['can_settle'] == true;
    final reopen = request['can_reopen'] == true;
    if (link == null && candidates.isEmpty && waiting.isEmpty) return const SizedBox.shrink();

    String state(Json line) => context.tr(_states[line['state']] ?? '${line['state']}');
    String words(Json line) => '${context.tr('Bill')} ${line['invoice_number']} · ${line['description']} · '
        '${shiftingAmount(line['amount'])} · ${state(line)}';

    Widget entry(String text, List<Widget> buttons) => Padding(
          padding: const EdgeInsets.only(top: 10),
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Text(text),
            if (buttons.isNotEmpty) Wrap(spacing: 8, runSpacing: 8, children: buttons),
          ]),
        );

    return Card(
      margin: const EdgeInsets.only(top: 12),
      child: Padding(
        padding: const EdgeInsets.all(14),
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Text(context.tr('On maintenance bills'), style: Theme.of(context).textTheme.titleMedium),
          if (billed['blocks_collection'] != null && request['status'] == 'approved') ...[
            const SizedBox(height: 8),
            ShiftingNotice(_blocker(context, link, candidates, waiting)),
          ],
          if (link != null)
            entry(words(link), [
              if (settle && link['state'] == 'paid')
                FilledButton(
                    key: const ValueKey('shifting-close'),
                    onPressed: () => _do(context, ref, 'close', {}),
                    child: Text(context.tr('Close as collected'))),
              if (settle && link['state'] == 'part_paid' && canCollect)
                FilledButton(
                    key: const ValueKey('shifting-close'),
                    onPressed: () => _closePartPaid(context, ref),
                    child: Text(context.tr('Reconcile part payment'))),
              if (settle)
                TextButton(
                    onPressed: () => _dismiss(context, ref, {'line_item_id': link['line_item_id']}),
                    child: Text(context.tr('Not this charge'))),
              if (reopen)
                OutlinedButton(
                    onPressed: () async {
                      final reason = await askShiftingText(context,
                          title: 'Reopen request', label: 'Reason', confirm: 'Reopen');
                      if (reason != null && context.mounted) await _do(context, ref, 'reopen', {'reason': reason});
                    },
                    child: Text(context.tr('Reopen'))),
            ]),
          for (final c in candidates)
            entry(words(c), [
              if (settle && link == null)
                FilledButton.tonal(
                    key: ValueKey('shifting-link-${c['line_item_id']}'),
                    onPressed: () => _do(context, ref, 'link', {'line_item_id': c['line_item_id']}),
                    child: Text(context.tr('It is this charge'))),
              if (settle)
                TextButton(
                    key: ValueKey('shifting-dismiss-${c['line_item_id']}'),
                    onPressed: () => _dismiss(context, ref, {'line_item_id': c['line_item_id']}),
                    child: Text(context.tr('Not this charge'))),
            ]),
          for (final w in waiting)
            entry(
                '${context.tr('Waiting for the next bill')}: ${w['title']} · ${shiftingAmount(w['amount'])}', [
              if (settle)
                TextButton(
                    onPressed: () => _dismiss(context, ref, {'flat_charge_id': w['flat_charge_id']}),
                    child: Text(context.tr('Not this charge'))),
            ]),
        ]),
      ),
    );
  }
}
