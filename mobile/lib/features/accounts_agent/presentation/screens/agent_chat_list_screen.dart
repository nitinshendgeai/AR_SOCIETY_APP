import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:ar_society_app/core/l10n/app_locale.dart';
import 'package:ar_society_app/core/theme/app_theme.dart';
import 'package:ar_society_app/core/theme/design_tokens.dart';
import 'package:ar_society_app/features/accounts_agent/data/chat_api.dart';
import 'package:ar_society_app/features/accounts_agent/presentation/providers/chat_providers.dart';
import 'package:ar_society_app/features/accounts_agent/presentation/widgets/chat_widgets.dart';
import 'package:ar_society_app/shared/widgets/app_form.dart';
import 'package:ar_society_app/shared/widgets/app_widgets.dart';

/// The user's own conversations with the Accounts Agent assistant (nobody else's: the server returns only the signed-in
/// user's, in their society). Start a new one, open, rename, archive or delete.
class AgentChatListScreen extends ConsumerStatefulWidget {
  const AgentChatListScreen({super.key});
  @override
  ConsumerState<AgentChatListScreen> createState() => _AgentChatListScreenState();
}

class _AgentChatListScreenState extends ConsumerState<AgentChatListScreen> {
  bool _archived = false;

  Future<void> _rename(ChatConversation c) async {
    final ctl = TextEditingController(text: c.title);
    final title = await showDialog<String>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: Text(ctx.tr('Rename conversation')),
        content: TextField(controller: ctl, maxLength: 120, autofocus: true),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx), child: Text(ctx.tr('Cancel'))),
          FilledButton(onPressed: () => Navigator.pop(ctx, ctl.text.trim()), child: Text(ctx.tr('Save'))),
        ],
      ),
    );
    if (title == null || title.isEmpty) return;
    await _run(() => ref.read(chatApiProvider).update(c.id, title: title));
  }

  Future<void> _delete(ChatConversation c) async {
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: Text(ctx.tr('Delete this conversation?')),
        content: Text(ctx.tr('Its messages are removed for good. Findings, proposals and your books are not affected.')),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx, false), child: Text(ctx.tr('Cancel'))),
          FilledButton(onPressed: () => Navigator.pop(ctx, true), child: Text(ctx.tr('Delete'))),
        ],
      ),
    );
    if (ok == true) await _run(() => ref.read(chatApiProvider).delete(c.id));
  }

  Future<void> _run(Future<Object?> Function() op) async {
    try {
      await op();
      ref.invalidate(chatConversationsProvider);
    } catch (e) {
      if (mounted) AppToast.error(context, context.tr(ChatFailure.from(e).message));
    }
  }

  @override
  Widget build(BuildContext context) {
    final list = ref.watch(chatConversationsProvider(_archived));
    final status = ref.watch(chatStatusProvider);
    return AppPage(
      title: 'Assistant',
      subtitle: 'Ask the Accounts Agent to explain',
      maxWidth: 900,
      floatingActionButton: FloatingActionButton.extended(
        key: const ValueKey('new-conversation'),
        onPressed: () => context.push('/accounts-agent/chat/new'),
        icon: const Icon(Icons.add_comment_outlined),
        label: Text(context.tr('New conversation')),
      ),
      body: ListView(padding: const EdgeInsets.fromLTRB(16, 12, 16, 96), children: [
        ChatNotice(text: context.tr(kChatDisclaimer), tone: AppTone.info),
        status.maybeWhen(
          data: (s) => s.aiAvailable ? const SizedBox.shrink() : ChatNotice(key: const ValueKey('ai-unavailable'),
              text: context.tr(s.reason ?? 'The assistant is unavailable right now.')),
          orElse: () => const SizedBox.shrink(),
        ),
        Padding(
          padding: const EdgeInsets.symmetric(vertical: 8),
          child: SegmentedButton<bool>(
            segments: [
              ButtonSegment(value: false, label: Text(context.tr('Active'))),
              ButtonSegment(value: true, label: Text(context.tr('Archived'))),
            ],
            selected: {_archived},
            onSelectionChanged: (s) => setState(() => _archived = s.first),
          ),
        ),
        list.when(
          loading: () => const Padding(padding: EdgeInsets.all(32), child: Center(child: CircularProgressIndicator())),
          error: (e, _) => ChatNotice(
            key: const ValueKey('list-error'),
            tone: AppTone.danger,
            icon: Icons.error_outline,
            text: context.tr(ChatFailure.from(e).message),
            action: TextButton(onPressed: () => ref.invalidate(chatConversationsProvider), child: Text(context.tr('Retry'))),
          ),
          data: (items) => items.isEmpty
              ? Padding(
                  padding: const EdgeInsets.all(32),
                  child: Center(child: Text(context.tr(_archived ? 'No archived conversations.' : 'No conversations yet. Start one with “New conversation”.'),
                      textAlign: TextAlign.center, style: TextStyle(color: AppTheme.textSecondary))))
              : Column(children: [for (final c in items) _tile(c)]),
        ),
      ]),
    );
  }

  Widget _tile(ChatConversation c) => Card(
        margin: const EdgeInsets.symmetric(vertical: 4),
        child: ListTile(
          key: ValueKey('conv-${c.id}'),
          minVerticalPadding: 8,
          leading: const Icon(Icons.forum_outlined),
          title: Text(c.title, maxLines: 2, overflow: TextOverflow.ellipsis),
          subtitle: Text('${c.messageCount} ${context.tr('messages')}'),
          onTap: () => context.push('/accounts-agent/chat/${c.id}'),
          trailing: PopupMenuButton<String>(
            tooltip: context.tr('More'),
            onSelected: (v) {
              switch (v) {
                case 'rename':
                  _rename(c);
                case 'archive':
                  _run(() => ref.read(chatApiProvider).update(c.id, status: _archived ? 'active' : 'archived'));
                case 'delete':
                  _delete(c);
              }
            },
            itemBuilder: (_) => [
              PopupMenuItem(value: 'rename', child: Text(context.tr('Rename'))),
              PopupMenuItem(value: 'archive', child: Text(context.tr(_archived ? 'Restore' : 'Archive'))),
              PopupMenuItem(value: 'delete', child: Text(context.tr('Delete'))),
            ],
          ),
        ),
      );
}
