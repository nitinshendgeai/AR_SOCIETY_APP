import 'package:flutter/material.dart';
import 'package:go_router/go_router.dart';
import 'package:ar_society_app/core/l10n/app_locale.dart';
import 'package:ar_society_app/core/theme/app_theme.dart';
import 'package:ar_society_app/core/theme/design_tokens.dart';
import 'package:ar_society_app/features/accounts_agent/data/chat_api.dart';

const kChatDisclaimer = 'Explanations and references only. This is not legal advice, and nothing here changes your books: '
    'corrections go through Findings → proposal → approval.';

/// One message. The assistant's sources and the findings / proposals it looked at sit under its text.
class ChatBubble extends StatelessWidget {
  final ChatMessage message;
  final VoidCallback? onRetry;
  const ChatBubble({super.key, required this.message, this.onRetry});

  @override
  Widget build(BuildContext context) {
    final mine = message.isUser;
    final theme = Theme.of(context).textTheme;
    final failed = message.status == 'failed';
    final bg = mine ? AppTheme.primary : AppTheme.cardBg;
    final fg = mine ? AppTheme.onPrimary : AppTheme.textPrimary;
    return Align(
      alignment: mine ? Alignment.centerRight : Alignment.centerLeft,
      child: ConstrainedBox(
        constraints: BoxConstraints(maxWidth: MediaQuery.sizeOf(context).width < 700 ? double.infinity : 640),
        child: Semantics(
          label: mine ? context.tr('You said') : context.tr('Assistant said'),
          child: Container(
            margin: const EdgeInsets.symmetric(vertical: 6),
            padding: const EdgeInsets.all(12),
            decoration: BoxDecoration(
              color: bg,
              borderRadius: BorderRadius.circular(14),
              border: Border.all(color: failed ? AppTheme.error : AppTheme.border),
            ),
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              SelectableText(message.content, style: theme.bodyMedium!.copyWith(color: fg, height: 1.45)),
              if (message.withheld)
                Padding(padding: const EdgeInsets.only(top: 6), child: Text(context.tr('Hidden: your access changed.'),
                    style: theme.bodySmall!.copyWith(color: AppTheme.textSecondary))),
              if (failed) ...[
                const SizedBox(height: 8),
                Row(children: [
                  Icon(Icons.error_outline, size: 18, color: AppTheme.error),
                  const SizedBox(width: 6),
                  Expanded(child: Text(context.tr('Not answered.'), style: theme.bodySmall!.copyWith(color: fg))),
                  if (onRetry != null) TextButton.icon(onPressed: onRetry, icon: const Icon(Icons.refresh), label: Text(context.tr('Retry'))),
                ]),
              ],
              if (!mine && message.references.isNotEmpty) ...[
                const SizedBox(height: 8),
                Wrap(spacing: 8, runSpacing: 4, children: [
                  for (final r in message.references.where((r) => r.route != null))
                    ActionChip(
                      key: ValueKey('ref-${r.type}-${r.id}'),
                      avatar: Icon(r.type == 'finding' ? Icons.fact_check_outlined : Icons.approval_outlined, size: 16),
                      label: Text(r.label.isEmpty ? context.tr(r.type == 'finding' ? 'Finding' : 'Proposal') : r.label,
                          overflow: TextOverflow.ellipsis),
                      onPressed: () => context.push(r.route!),
                    ),
                ]),
              ],
              if (!mine && message.citations.isNotEmpty) ChatCitations(citations: message.citations),
              if (!mine && !failed && message.answeredBy != null)
                Padding(
                  padding: const EdgeInsets.only(top: 6),
                  child: Text(
                    message.answeredBy == 'local'
                        ? context.tr('Answered without AI · 0 tokens')
                        : context.trf('AI-assisted · {n} tokens', {'n': formatTokens(message.totalTokens ?? 0)}),
                    key: ValueKey('answer-source-${message.id}'),
                    style: theme.bodySmall!.copyWith(color: AppTheme.textSecondary),
                  ),
                ),
            ]),
          ),
        ),
      ),
    );
  }
}

/// The approved sources an answer relies on: title, kind, version, section / clause, source and the quoted passage.
/// A society's own policy is labelled as the society's rule, never as law.
class ChatCitations extends StatelessWidget {
  final List<ChatCitation> citations;
  const ChatCitations({super.key, required this.citations});

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context).textTheme;
    return Material(
      type: MaterialType.transparency,
      child: Theme(
      data: Theme.of(context).copyWith(dividerColor: Colors.transparent),
      child: ExpansionTile(
        key: const ValueKey('citations'),
        tilePadding: EdgeInsets.zero,
        childrenPadding: EdgeInsets.zero,
        dense: true,
        title: Text('${context.tr('Sources')} (${citations.length})',
            style: theme.labelLarge!.copyWith(color: AppTheme.primaryText, fontWeight: FontWeight.w600)),
        children: [for (final c in citations) _CitationCard(c)],
      ),
    ));
  }
}

class _CitationCard extends StatelessWidget {
  final ChatCitation c;
  const _CitationCard(this.c);

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context).textTheme;
    final tone = kToneColors[c.isSocietyRule ? AppTone.warning : AppTone.info]!;
    final where = [
      if (c.section != null && c.section!.isNotEmpty) c.section!,
      if (c.clauseRef != null && c.clauseRef!.isNotEmpty) '${context.tr('Clause')} ${c.clauseRef}',
    ].join(' · ');
    return Container(
      margin: const EdgeInsets.only(bottom: 8),
      padding: const EdgeInsets.all(10),
      decoration: BoxDecoration(color: AppTheme.surface, borderRadius: BorderRadius.circular(10), border: Border.all(color: AppTheme.border)),
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Text('[${c.marker}] ${c.documentTitle}', style: theme.titleSmall!.copyWith(fontWeight: FontWeight.w700, color: AppTheme.textPrimary)),
        const SizedBox(height: 4),
        Wrap(spacing: 6, runSpacing: 4, children: [
          Container(
            padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 2),
            decoration: BoxDecoration(color: tone.background, borderRadius: BorderRadius.circular(8)),
            child: Text(context.tr(c.categoryLabel), style: theme.labelSmall!.copyWith(color: tone.foreground, fontWeight: FontWeight.w600)),
          ),
          Text('${context.tr('Version')} ${c.version}${c.scope == 'society' ? ' · ${context.tr("This society")}' : ''}',
              style: theme.labelSmall!.copyWith(color: AppTheme.textSecondary)),
        ]),
        if (where.isNotEmpty) Padding(padding: const EdgeInsets.only(top: 4), child: Text(where, style: theme.bodySmall!.copyWith(color: AppTheme.textSecondary))),
        if (c.sourceRef != null && c.sourceRef!.isNotEmpty)
          Text('${context.tr('Source')}: ${c.sourceRef}', style: theme.bodySmall!.copyWith(color: AppTheme.textSecondary)),
        const SizedBox(height: 6),
        SelectableText(c.excerpt, style: theme.bodySmall!.copyWith(color: AppTheme.textPrimary, height: 1.4)),
      ]),
    );
  }
}

/// 12345 → "12,345".
String formatTokens(int n) {
  final s = n.abs().toString();
  final b = StringBuffer(n < 0 ? '-' : '');
  for (var i = 0; i < s.length; i++) {
    if (i > 0 && (s.length - i) % 3 == 0) b.write(',');
    b.write(s[i]);
  }
  return b.toString();
}

/// Compact usage: this conversation, this month and the latest answer. Shown above the question box. The server enforces
/// every limit; this only tells the reader where they stand.
class ChatUsageStrip extends StatelessWidget {
  final ChatMonthlyUsage? month;
  final ChatConversationUsage? conversation;
  final ChatLastAnswer? last;
  const ChatUsageStrip({super.key, this.month, this.conversation, this.last});

  @override
  Widget build(BuildContext context) {
    if (month == null && conversation == null) return const SizedBox.shrink();
    final style = Theme.of(context).textTheme.bodySmall!.copyWith(color: AppTheme.textSecondary);
    final c = conversation;
    final m = month;
    return Container(
      width: double.infinity,
      padding: const EdgeInsets.fromLTRB(16, 6, 16, 6),
      color: AppTheme.surface,
      child: Wrap(spacing: 16, runSpacing: 2, children: [
        if (c != null)
          Text(
            context.trf('This conversation: {used} / {limit} tokens · {q} / {ql} questions',
                {'used': formatTokens(c.tokens), 'limit': formatTokens(c.tokenLimit), 'q': c.questions, 'ql': c.questionLimit}),
            key: const ValueKey('usage-session'),
            style: style,
          ),
        if (m != null && m.budget > 0)
          Text(
            context.trf('This month: {used} / {budget} tokens · {left} left',
                {'used': formatTokens(m.spent), 'budget': formatTokens(m.budget), 'left': formatTokens(m.remaining)}),
            key: const ValueKey('usage-month'),
            style: style,
          ),
        if (last != null && last!.source != null)
          Text(
            last!.source == 'local'
                ? context.tr('Latest answer: from your records · 0 tokens')
                : context.trf('Latest answer: {n} tokens', {'n': formatTokens(last!.tokens)}),
            key: const ValueKey('usage-last'),
            style: style,
          ),
      ]),
    );
  }
}

/// A calm banner: the assistant is off, or a request failed. Everything else in the Accounts Agent keeps working.
class ChatNotice extends StatelessWidget {
  final String text;
  final AppTone tone;
  final IconData icon;
  final Widget? action;
  const ChatNotice({super.key, required this.text, this.tone = AppTone.warning, this.icon = Icons.info_outline, this.action});

  @override
  Widget build(BuildContext context) {
    final c = kToneColors[tone]!;
    return Container(
      margin: const EdgeInsets.symmetric(vertical: 6),
      padding: const EdgeInsets.all(12),
      decoration: BoxDecoration(color: c.background, borderRadius: BorderRadius.circular(12)),
      child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Icon(icon, color: c.foreground, size: 20),
        const SizedBox(width: 10),
        Expanded(child: Text(text, style: Theme.of(context).textTheme.bodyMedium!.copyWith(color: c.foreground))),
        if (action != null) action!,
      ]),
    );
  }
}
