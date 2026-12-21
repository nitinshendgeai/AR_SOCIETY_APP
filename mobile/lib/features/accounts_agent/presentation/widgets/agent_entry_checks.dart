import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:ar_society_app/core/theme/design_tokens.dart';
import 'package:ar_society_app/features/accounts/data/accounts_api.dart' show formatInr;
import 'package:ar_society_app/features/accounts_agent/data/assist_api.dart';
import 'package:ar_society_app/features/accounts_agent/presentation/providers/legal_providers.dart';
import 'package:ar_society_app/features/accounts_agent/presentation/widgets/agent_hud.dart';
import 'package:ar_society_app/features/accounts_agent/presentation/widgets/agent_widgets.dart';

AppTone _confidenceTone(String c) => switch (c) { 'high' => AppTone.success, 'medium' => AppTone.info, _ => AppTone.warning };

String _money(String v) => formatInr(double.tryParse(v) ?? 0);

/// The debit and credit totals under the proposed lines, and whether they balance.
class BalanceRow extends StatelessWidget {
  final BalanceTotals balance;
  const BalanceRow({super.key, required this.balance});
  @override
  Widget build(BuildContext context) => Padding(
        padding: const EdgeInsets.only(top: 6),
        child: Row(children: [
          const Expanded(child: Text('Total', style: TextStyle(fontSize: 13, fontWeight: FontWeight.w700, color: Hud.text))),
          Text('Dr ${_money(balance.debit)}   Cr ${_money(balance.credit)}',
              key: const Key('entry-totals'), style: const TextStyle(fontSize: 13, fontWeight: FontWeight.w700, color: Hud.text)),
          const SizedBox(width: 8),
          HudChip(label: balance.balanced ? 'Balanced' : 'Does not balance', tone: balance.balanced ? AppTone.success : AppTone.danger),
        ]),
      );
}

/// The ledger the agent recommends: why, how sure, and the other choices (tap one to use it).
class LedgerSuggestionCard extends StatelessWidget {
  final EntryLedgerSuggestion suggestion;
  final void Function(String ledgerId)? onPick;
  const LedgerSuggestionCard({super.key, required this.suggestion, this.onPick});

  @override
  Widget build(BuildContext context) {
    final s = suggestion;
    final rec = s.agentRecommended;
    return AgentCard(
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Wrap(spacing: 8, runSpacing: 6, crossAxisAlignment: WrapCrossAlignment.center, children: [
          const Text('LEDGER', style: TextStyle(fontSize: 10.5, color: Hud.dim, letterSpacing: 1)),
          if ((s.ledger ?? '').isNotEmpty) Text(s.ledger!, style: const TextStyle(fontSize: 14, fontWeight: FontWeight.w700, color: Hud.text)),
          HudChip(label: '${s.confidence} confidence', tone: _confidenceTone(s.confidence)),
        ]),
        const SizedBox(height: 4),
        Text(s.reason, style: const TextStyle(fontSize: 12.5, color: Hud.dim)),
        if (rec != null && s.source == 'user' && s.followedRecommendation == false)
          Padding(
            padding: const EdgeInsets.only(top: 6),
            child: Text('The agent recommended ${rec.ledger}: ${rec.reason}', style: const TextStyle(fontSize: 12.5, color: Hud.amber)),
          ),
        if (s.alternatives.isNotEmpty) ...[
          const SizedBox(height: 8),
          const Text('OTHER CHOICES', style: TextStyle(fontSize: 10.5, color: Hud.dim, letterSpacing: 1)),
          const SizedBox(height: 4),
          Wrap(spacing: 8, runSpacing: 6, children: [
            for (final a in s.alternatives)
              Tooltip(
                message: a.reason,
                child: ActionChip(label: Text(a.ledger), onPressed: onPick == null ? null : () => onPick!(a.ledgerId)),
              ),
          ]),
        ],
      ]),
    );
  }
}

/// Vouchers that look like this entry. A warning only: a genuine repeat can still be saved.
class DuplicateWarning extends StatelessWidget {
  final List<DuplicateMatch> matches;
  const DuplicateWarning({super.key, required this.matches});
  @override
  Widget build(BuildContext context) => AgentCard(
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          const Row(children: [
            Icon(Icons.content_copy_outlined, size: 16, color: Hud.amber),
            SizedBox(width: 8),
            Expanded(child: Text('This may already be entered', style: TextStyle(fontSize: 13.5, fontWeight: FontWeight.w700, color: Hud.amber))),
          ]),
          const SizedBox(height: 4),
          const Text('Check these before saving. If this is a genuine second payment, go ahead: nothing here stops you.',
              style: TextStyle(fontSize: 12.5, color: Hud.dim)),
          for (final m in matches)
            Padding(
              padding: const EdgeInsets.only(top: 8),
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                Text('${m.voucherNumber} · ${m.voucherDate} · ${_money(m.amount)} · ${m.approvalStatus}'
                    '${m.level == 'likely' ? ' · likely duplicate' : ''}',
                    style: const TextStyle(fontSize: 13, color: Hud.text)),
                if ((m.narration ?? '').isNotEmpty) Text(m.narration!, style: const TextStyle(fontSize: 12.5, color: Hud.dim)),
                Text(m.reasons.join(', '), style: const TextStyle(fontSize: 12, color: Hud.dim)),
              ]),
            ),
        ]),
      );
}

/// GST the agent will not work out: it asks a person to check the invoice.
class GstNotice extends StatelessWidget {
  final GstReview gst;
  const GstNotice({super.key, required this.gst});
  @override
  Widget build(BuildContext context) => AgentCard(
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          const Row(children: [
            Icon(Icons.receipt_long_outlined, size: 16, color: Hud.amber),
            SizedBox(width: 8),
            Expanded(child: Text('GST — needs manual review', style: TextStyle(fontSize: 13.5, fontWeight: FontWeight.w700, color: Hud.amber))),
          ]),
          for (final f in gst.flags) Padding(padding: const EdgeInsets.only(top: 4), child: Text('• $f', style: const TextStyle(fontSize: 12.5, color: Hud.text))),
          const SizedBox(height: 6),
          Text(gst.message, style: const TextStyle(fontSize: 12.5, color: Hud.dim)),
        ]),
      );
}

/// What the person changed from the agent's own reading.
class EditsList extends StatelessWidget {
  final List<EntryEdit> edits;
  const EditsList({super.key, required this.edits});
  @override
  Widget build(BuildContext context) => Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        for (final e in edits)
          Padding(
            padding: const EdgeInsets.only(top: 3),
            child: Text('${e.field}: agent read ${e.agent} → you set ${e.you}', style: const TextStyle(fontSize: 12.5, color: Hud.text)),
          ),
      ]);
}

/// The warnings and recommendation under a previewed entry on the draft screen.
class EntryChecks extends StatelessWidget {
  final EntryDraftResult result;
  final void Function(String ledgerId)? onPickLedger;
  const EntryChecks({super.key, required this.result, this.onPickLedger});
  @override
  Widget build(BuildContext context) {
    final r = result;
    return Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
      if (r.suggestion != null && r.suggestion!.source != 'entry_type') ...[
        const SizedBox(height: 10),
        LedgerSuggestionCard(suggestion: r.suggestion!, onPick: r.saved ? null : onPickLedger),
      ],
      if (r.duplicates.isNotEmpty) ...[const SizedBox(height: 10), DuplicateWarning(matches: r.duplicates)],
      if (r.gst != null) ...[const SizedBox(height: 10), GstNotice(gst: r.gst!)],
      if (r.edits.isNotEmpty) ...[
        const SizedBox(height: 10),
        AgentCard(child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          const Text('CHANGED FROM THE AGENT\'S READING', style: TextStyle(fontSize: 10.5, color: Hud.dim, letterSpacing: 1)),
          EditsList(edits: r.edits),
        ])),
      ],
    ]);
  }
}

final entryDraftRecordProvider = FutureProvider.autoDispose.family<EntryDraftRecord?, String>(
  (ref, voucherId) => ref.watch(assistApiProvider).draftRecord(voucherId),
);

/// For the approver, under a pending voucher: what the person typed, how the agent read it, the ledger it recommended and
/// why, the warnings, the supporting documents and what the preparer changed. Shows nothing for a voucher the agent did
/// not draft, or when the record cannot be read (approval never depends on it).
class AgentDraftPanel extends ConsumerWidget {
  final String voucherId;
  const AgentDraftPanel({super.key, required this.voucherId});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final rec = ref.watch(entryDraftRecordProvider(voucherId)).valueOrNull;
    if (rec == null) return const SizedBox.shrink();
    final read = rec.reading?.fields ?? const <String, dynamic>{};
    final readText = [
      for (final e in read.entries)
        if (e.value is String) '${e.key.replaceAll('_', ' ')} ${e.value}' else if (e.value is Map) '${e.key} ${(e.value as Map)['name']}',
    ].join(' · ');
    final s = rec.suggestion;
    return Container(
      key: const Key('agent-draft-panel'),
      margin: const EdgeInsets.only(top: 10),
      padding: const EdgeInsets.all(12),
      decoration: BoxDecoration(border: Border.all(color: Hud.dim.withValues(alpha: 0.4)), borderRadius: BorderRadius.circular(6)),
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        const Text('DRAFTED BY THE ACCOUNTS AGENT', style: TextStyle(fontSize: 10.5, letterSpacing: 1, fontWeight: FontWeight.w700)),
        if ((rec.originalText ?? '').isNotEmpty) ...[
          const SizedBox(height: 6),
          Text('Described as: “${rec.originalText}”', style: const TextStyle(fontSize: 12.5)),
        ],
        if (readText.isNotEmpty) ...[
          const SizedBox(height: 4),
          Text('Agent read (${rec.readBy ?? 'the app'}): $readText', style: const TextStyle(fontSize: 12.5)),
        ],
        if (s != null) ...[
          const SizedBox(height: 4),
          Text('${s.ledger ?? ''} — ${s.confidence} confidence. ${s.reason}', style: const TextStyle(fontSize: 12.5)),
          if (s.source == 'user' && s.agentRecommended != null && s.followedRecommendation == false)
            Text('The agent recommended ${s.agentRecommended!.ledger}; the preparer chose ${s.ledger}.',
                style: const TextStyle(fontSize: 12.5, fontWeight: FontWeight.w600)),
        ],
        if (rec.balance != null)
          Padding(
            padding: const EdgeInsets.only(top: 4),
            child: Text('Total Dr ${_money(rec.balance!.debit)} · Cr ${_money(rec.balance!.credit)} · '
                '${rec.balance!.balanced ? 'balanced' : 'DOES NOT BALANCE'}', style: const TextStyle(fontSize: 12.5)),
          ),
        if (rec.changedByPreparer.isNotEmpty) ...[
          const SizedBox(height: 6),
          const Text('Changed by the preparer', style: TextStyle(fontSize: 12.5, fontWeight: FontWeight.w700)),
          for (final e in rec.changedByPreparer)
            Text('${e.field}: agent read ${e.agent} → set to ${e.you}', style: const TextStyle(fontSize: 12.5)),
        ],
        if (rec.duplicates.isNotEmpty) ...[
          const SizedBox(height: 6),
          const Text('Possible duplicate — check before approving', style: TextStyle(fontSize: 12.5, fontWeight: FontWeight.w700)),
          for (final m in rec.duplicates)
            Text('${m.voucherNumber} · ${m.voucherDate} · ${_money(m.amount)} · ${m.approvalStatus} (${m.reasons.join(', ')})',
                style: const TextStyle(fontSize: 12.5)),
        ],
        if (rec.gst != null) ...[
          const SizedBox(height: 6),
          const Text('GST — needs manual review', style: TextStyle(fontSize: 12.5, fontWeight: FontWeight.w700)),
          for (final f in rec.gst!.flags) Text('• $f', style: const TextStyle(fontSize: 12.5)),
          Text(rec.gst!.message, style: const TextStyle(fontSize: 12.5)),
        ],
        Padding(
          padding: const EdgeInsets.only(top: 6),
          child: Text(rec.documents.isEmpty ? 'No supporting document attached yet.' : 'Documents: ${rec.documents.join(', ')}',
              style: const TextStyle(fontSize: 12.5)),
        ),
      ]),
    );
  }
}
