import 'package:flutter/material.dart';
import 'package:ar_society_app/core/theme/design_tokens.dart';
import 'package:ar_society_app/features/accounts_agent/data/assist_api.dart';
import 'package:ar_society_app/features/accounts_agent/presentation/widgets/agent_hud.dart';
import 'package:ar_society_app/features/accounts_agent/presentation/widgets/agent_widgets.dart';

/// How the agent sorted the entry: the entry type, why it is the right entry, what to check before approving it, and a
/// way to change the type when it read the description wrongly.
class EntrySkillCard extends StatelessWidget {
  final EntrySkill skill;
  final VoidCallback onChange;
  const EntrySkillCard({super.key, required this.skill, required this.onChange});

  @override
  Widget build(BuildContext context) => AgentCard(
        key: const Key('entry-skill'),
        accent: Hud.violet,
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Wrap(spacing: 8, runSpacing: 6, crossAxisAlignment: WrapCrossAlignment.center, children: [
            const HudChip(label: 'Sorted by the agent', tone: AppTone.info, icon: Icons.psychology_alt_outlined),
            HudChip(label: skill.name, tone: AppTone.success),
          ]),
          const SizedBox(height: 8),
          Text(skill.summary, style: const TextStyle(fontSize: 13.5, height: 1.4)),
          for (final r in skill.reasons)
            Padding(padding: const EdgeInsets.only(top: 4), child: Text(r, style: const TextStyle(fontSize: 12.5, color: Hud.dim))),
          if (skill.cautions.isNotEmpty) ...[
            const SizedBox(height: 10),
            Container(
              key: const Key('entry-cautions'),
              padding: const EdgeInsets.all(10),
              decoration: BoxDecoration(
                color: Hud.amber.withValues(alpha: 0.08),
                border: Border.all(color: Hud.amber.withValues(alpha: 0.35)),
                borderRadius: BorderRadius.circular(10),
              ),
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                const Text('Check before approving', style: TextStyle(fontSize: 12, fontWeight: FontWeight.w700, color: Hud.amber)),
                for (final c in skill.cautions)
                  Padding(
                    padding: const EdgeInsets.only(top: 4),
                    child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
                      const Padding(padding: EdgeInsets.only(top: 2), child: Icon(Icons.check_rounded, size: 14, color: Hud.amber)),
                      const SizedBox(width: 6),
                      Expanded(child: Text(c, style: const TextStyle(fontSize: 12.5, height: 1.35))),
                    ]),
                  ),
              ]),
            ),
          ],
          const SizedBox(height: 8),
          TextButton.icon(
            key: const Key('change-entry-type'),
            onPressed: onChange,
            icon: const Icon(Icons.swap_horiz_rounded, size: 18),
            label: const Text('Not right? Change the entry type'),
          ),
        ]),
      );
}

/// What the agent needs to know before it can finish the entry: one choice, a few words or an amount for each question.
/// The answers go back with the same description.
class EntryQuestionsCard extends StatefulWidget {
  final EntryQuestions questions;
  final bool busy;
  final void Function(Map<String, String> answers) onSubmit;
  const EntryQuestionsCard({super.key, required this.questions, required this.onSubmit, this.busy = false});

  @override
  State<EntryQuestionsCard> createState() => _EntryQuestionsCardState();
}

class _EntryQuestionsCardState extends State<EntryQuestionsCard> {
  final Map<String, String> _answers = {};
  final Map<String, TextEditingController> _text = {};

  @override
  void initState() {
    super.initState();
    for (final q in widget.questions.questions) {
      if (q.kind != 'choice') {
        _text[q.id] = TextEditingController(text: q.defaultValue ?? '');
        if ((q.defaultValue ?? '').isNotEmpty) _answers[q.id] = q.defaultValue!;
      }
    }
  }

  @override
  void dispose() {
    for (final c in _text.values) {
      c.dispose();
    }
    super.dispose();
  }

  bool get _complete => widget.questions.questions.every((q) => (_answers[q.id] ?? '').trim().isNotEmpty);

  @override
  Widget build(BuildContext context) => AgentCard(
        key: const Key('entry-questions'),
        accent: Hud.amber,
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Wrap(spacing: 8, runSpacing: 6, children: [
            const HudChip(label: 'One more thing', tone: AppTone.warning, icon: Icons.help_outline_rounded),
            if (widget.questions.treatmentName != null) HudChip(label: widget.questions.treatmentName!, tone: AppTone.info),
          ]),
          const SizedBox(height: 8),
          if (widget.questions.message.isNotEmpty)
            Text(widget.questions.message, style: const TextStyle(fontSize: 13.5, height: 1.4)),
          for (final q in widget.questions.questions) ...[
            const SizedBox(height: 12),
            Text(q.text, style: const TextStyle(fontSize: 13.5, fontWeight: FontWeight.w600)),
            const SizedBox(height: 6),
            if (q.kind == 'choice')
              Wrap(spacing: 8, runSpacing: 8, children: [
                for (final o in q.options)
                  ChoiceChip(
                    key: Key('answer-${q.id}-${o.value}'),
                    label: Text(o.label),
                    selected: _answers[q.id] == o.value,
                    onSelected: (_) => setState(() => _answers[q.id] = o.value),
                  ),
              ])
            else
              TextField(
                key: Key('answer-${q.id}'),
                controller: _text[q.id],
                keyboardType: q.kind == 'amount' ? const TextInputType.numberWithOptions(decimal: true) : TextInputType.text,
                decoration: InputDecoration(hintText: q.hint, prefixText: q.kind == 'amount' ? '₹ ' : null),
                onChanged: (v) => setState(() => _answers[q.id] = v),
              ),
          ],
          const SizedBox(height: 12),
          FilledButton.icon(
            key: const Key('question-continue'),
            onPressed: widget.busy || !_complete ? null : () => widget.onSubmit(Map.of(_answers)),
            icon: const Icon(Icons.arrow_forward_rounded),
            label: const Text('Continue'),
          ),
        ]),
      );
}

/// An entry the agent does not draft here (depreciation, a write-off), and a button to where it belongs.
class EntryAdviceCard extends StatelessWidget {
  final EntryAdvice advice;
  final VoidCallback onOpen;
  const EntryAdviceCard({super.key, required this.advice, required this.onOpen});

  @override
  Widget build(BuildContext context) => AgentCard(
        key: const Key('entry-advice'),
        accent: Hud.amber,
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          HudChip(label: advice.title, tone: AppTone.warning, icon: Icons.alt_route_rounded),
          const SizedBox(height: 8),
          Text(advice.message, style: const TextStyle(fontSize: 13.5, height: 1.4)),
          const SizedBox(height: 10),
          OutlinedButton.icon(onPressed: onOpen, icon: const Icon(Icons.open_in_new_rounded, size: 18), label: Text(advice.routeLabel)),
        ]),
      );
}

/// A sheet to change the entry type: the types the agent thought of first, then every type it knows.
Future<String?> showEntryTypePicker(BuildContext context,
    {required List<EntryTypeRef> suggested, required List<EntryTreatment> all, String? current}) {
  return showModalBottomSheet<String>(
    context: context,
    isScrollControlled: true,
    builder: (ctx) => DraggableScrollableSheet(
      expand: false,
      initialChildSize: 0.7,
      builder: (ctx, scroll) => ListView(controller: scroll, padding: const EdgeInsets.fromLTRB(16, 4, 16, 24), children: [
        const Padding(padding: EdgeInsets.symmetric(vertical: 8), child: Text('What kind of entry is this?', style: TextStyle(fontSize: 16, fontWeight: FontWeight.w700))),
        if (suggested.isNotEmpty) ...[
          const Text('Closest matches', style: TextStyle(fontSize: 12, color: Hud.dim)),
          for (final s in suggested)
            ListTile(key: Key('type-${s.key}'), dense: true, title: Text(s.name), onTap: () => Navigator.pop(ctx, s.key)),
          const Divider(),
        ],
        const Text('All entry types', style: TextStyle(fontSize: 12, color: Hud.dim)),
        for (final t in all.where((t) => t.kind != 'advice'))
          ListTile(
            dense: true,
            selected: t.key == current,
            title: Text(t.name),
            subtitle: Text(t.example, maxLines: 1, overflow: TextOverflow.ellipsis, style: const TextStyle(fontSize: 12)),
            onTap: () => Navigator.pop(ctx, t.key),
          ),
      ]),
    ),
  );
}
