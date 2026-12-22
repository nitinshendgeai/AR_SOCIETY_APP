import 'dart:math';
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

String newRequestId() {
  final r = Random.secure();
  return 'r${DateTime.now().microsecondsSinceEpoch}${List.generate(8, (_) => r.nextInt(36).toRadixString(36)).join()}';
}

/// One conversation. [conversationId] is `new` for a conversation that does not exist yet: it is created with the first
/// question. A question that could not be answered stays in the list with a Retry; retrying re-sends the SAME request id,
/// so the server answers it once, however many times it is sent.
class AgentChatScreen extends ConsumerStatefulWidget {
  final String conversationId;
  const AgentChatScreen({super.key, required this.conversationId});
  @override
  ConsumerState<AgentChatScreen> createState() => _AgentChatScreenState();
}

class _AgentChatScreenState extends ConsumerState<AgentChatScreen> {
  final _input = TextEditingController();
  final _scroll = ScrollController();
  final List<ChatMessage> _messages = [];
  String? _id;
  String _title = 'New conversation';
  bool _loading = true;
  bool _sending = false;
  ChatFailure? _loadError;
  ChatFailure? _sendError;
  String? _unavailable; // the assistant is off: why
  String? _pendingText; // the question being (re)sent
  String? _pendingRequest;
  ChatMonthlyUsage? _month;
  ChatConversationUsage? _conv;
  ChatLastAnswer? _last;
  bool _localOk = false; // the server answers plain questions about the agent's own records even when AI is not available

  @override
  void initState() {
    super.initState();
    _id = widget.conversationId == 'new' ? null : widget.conversationId;
    _open();
  }

  @override
  void dispose() {
    _input.dispose();
    _scroll.dispose();
    super.dispose();
  }

  Future<void> _open() async {
    setState(() {
      _loading = true;
      _loadError = null;
    });
    final api = ref.read(chatApiProvider);
    try {
      final st = await api.status();
      _month = st.usage?.monthly;
      _localOk = st.localAnswers;
      if (!st.aiAvailable) _unavailable = st.reason ?? 'The assistant is unavailable right now.';
      if (_id != null) {
        final r = await api.open(_id!);
        _messages
          ..clear()
          ..addAll(r.messages);
        _title = r.conversation.title;
        _conv = r.conversation.usage;
        _last = _lastOf(_messages);
        // A question the server kept but could not answer is offered again with its own request id.
        final last = _messages.isEmpty ? null : _messages.last;
        if (last != null && last.isUser && (last.status == 'failed' || last.status == 'pending')) {
          _pendingText = last.content;
          _pendingRequest = last.requestId;
        }
      }
    } catch (e) {
      _loadError = ChatFailure.from(e);
    }
    if (mounted) {
      setState(() => _loading = false);
      _toEnd();
    }
  }

  void _toEnd() => WidgetsBinding.instance.addPostFrameCallback((_) {
        if (_scroll.hasClients) _scroll.animateTo(_scroll.position.maxScrollExtent, duration: const Duration(milliseconds: 200), curve: Curves.easeOut);
      });

  Future<void> _send({bool retry = false}) async {
    if (_sending) return; // a double tap never sends twice
    final text = retry ? (_pendingText ?? '') : _input.text.trim();
    if (text.isEmpty) return;
    final rid = retry && _pendingRequest != null ? _pendingRequest! : newRequestId();
    setState(() {
      _sending = true;
      _sendError = null;
      _pendingText = text;
      _pendingRequest = rid;
      if (!retry) {
        _messages.add(ChatMessage('local-$rid', 'user', text, 'pending', rid, DateTime.now(), false, const [], const []));
        _input.clear();
      }
    });
    _toEnd();
    final api = ref.read(chatApiProvider);
    try {
      _id ??= (await api.create()).id;
      final r = await api.send(_id!, text, rid);
      if (!r.aiAvailable) {
        // Nothing was stored: the assistant is off for this society or deployment.
        _messages.removeWhere((m) => m.id == 'local-$rid');
        _input.text = text;
        _unavailable = r.reason ?? 'The assistant is unavailable right now.';
        _month = r.usage?.monthly ?? _month;
      } else {
        final o = await api.open(_id!);
        _messages
          ..clear()
          ..addAll(o.messages);
        _title = o.conversation.title;
        _month = r.usage?.monthly ?? _month;
        _conv = r.usage?.conversation ?? o.conversation.usage;
        _last = r.usage?.last ?? _lastOf(_messages);
        _pendingText = _pendingRequest = null;
        ref.invalidate(chatConversationsProvider);
      }
    } catch (e) {
      final f = ChatFailure.from(e);
      _sendError = f;
      final i = _messages.indexWhere((m) => m.id == 'local-$rid');
      if (i >= 0) {
        final m = _messages[i];
        _messages[i] = ChatMessage(m.id, m.role, m.content, 'failed', m.requestId, m.createdAt, false, const [], const []);
      }
      if (f.kind == ChatFailureKind.sessionExpired && mounted) {
        // The shared client has already tried to refresh the session; there is nothing more to retry here.
        _pendingText = _pendingRequest = null;
      }
    }
    if (mounted) {
      setState(() => _sending = false);
      _toEnd();
    }
  }

  /// The latest assistant message's source and tokens, for the "latest answer" line.
  ChatLastAnswer? _lastOf(List<ChatMessage> messages) {
    for (final m in messages.reversed) {
      if (!m.isUser && m.answeredBy != null && m.status != 'failed') return ChatLastAnswer(m.answeredBy, m.totalTokens ?? 0);
    }
    return null;
  }

  @override
  Widget build(BuildContext context) {
    final limitReached = _conv?.limitReached != null;
    final canType = (_unavailable == null || _localOk) && _loadError == null && !limitReached &&
        _sendError?.kind != ChatFailureKind.sessionExpired && _sendError?.kind != ChatFailureKind.forbidden;
    return AppPage(
      title: _title,
      maxWidth: 900,
      actions: [
        IconButton(tooltip: context.tr('All conversations'), icon: const Icon(Icons.forum_outlined), onPressed: () => context.go('/accounts-agent/chat')),
      ],
      body: Column(children: [
        Expanded(child: _body(context)),
        if (!_loading && _loadError == null) ChatUsageStrip(month: _month, conversation: _conv, last: _last),
        _composer(context, canType),
      ]),
    );
  }

  Widget _body(BuildContext context) {
    if (_loading) return const Center(child: CircularProgressIndicator());
    if (_loadError != null) {
      return Padding(
        padding: const EdgeInsets.all(16),
        child: ChatNotice(
          key: const ValueKey('load-error'),
          tone: AppTone.danger,
          icon: Icons.error_outline,
          text: context.tr(_loadError!.message),
          action: _loadError!.kind == ChatFailureKind.sessionExpired || _loadError!.kind == ChatFailureKind.notFound
              ? null
              : TextButton(onPressed: _open, child: Text(context.tr('Retry'))),
        ),
      );
    }
    return ListView(controller: _scroll, padding: const EdgeInsets.fromLTRB(16, 8, 16, 8), children: [
      ChatNotice(text: context.tr(kChatDisclaimer), tone: AppTone.info),
      if (_unavailable != null)
        ChatNotice(key: const ValueKey('ai-unavailable'), text: context.tr(_unavailable!), icon: Icons.cloud_off_outlined),
      if (_unavailable != null && _localOk)
        ChatNotice(
            key: const ValueKey('local-still-works'),
            tone: AppTone.info,
            text: context.tr('AI assistance is paused, but you can still ask about your findings, proposals, monitoring and '
                'notifications: those answers come from your own records. Findings, monitoring and approvals are not affected.')),
      if (_unavailable == null && (_month?.warning == 75 || _month?.warning == 90))
        ChatNotice(
            key: const ValueKey('allowance-warning'),
            tone: _month!.warning == 90 ? AppTone.danger : AppTone.warning,
            icon: Icons.data_usage_outlined,
            text: context.trf("{pct}% of this month's AI allowance is used.", {'pct': _month!.warning!})),
      if (_unavailable == null && _month?.warning == 100)
        ChatNotice(
            key: const ValueKey('allowance-used-up'),
            tone: AppTone.danger,
            icon: Icons.data_usage_outlined,
            text: context.tr("This month's AI allowance is used up. AI answers are paused until it renews or the committee "
                'adjusts it; findings, monitoring and answers from your records keep working.')),
      if (_conv?.limitReached != null)
        ChatNotice(
          key: const ValueKey('conversation-limit'),
          tone: AppTone.warning,
          icon: Icons.chat_bubble_outline,
          text: context.tr(_conv!.limitReached == 'conversation_questions'
              ? 'This conversation has reached its limit of questions. Please start a new conversation.'
              : 'This conversation has used its AI allowance. Please start a new conversation.'),
          action: TextButton(
              key: const ValueKey('new-conversation'),
              onPressed: () => context.pushReplacement('/accounts-agent/chat/new'),
              child: Text(context.tr('Start a new conversation'))),
        ),
      if (_messages.isEmpty && _unavailable == null)
        Padding(
          padding: const EdgeInsets.symmetric(vertical: 24),
          child: Text(context.tr('Ask about a finding, a proposal, monitoring or what the approved bye-laws and policies say.'),
              textAlign: TextAlign.center, style: TextStyle(color: AppTheme.textSecondary)),
        ),
      for (final m in _messages)
        ChatBubble(key: ValueKey('msg-${m.id}'), message: m, onRetry: m.status == 'failed' && !_sending ? () => _send(retry: true) : null),
      if (_sending)
        Padding(
          key: const ValueKey('thinking'),
          padding: const EdgeInsets.symmetric(vertical: 8),
          child: Row(children: [
            const SizedBox(width: 18, height: 18, child: CircularProgressIndicator(strokeWidth: 2)),
            const SizedBox(width: 10),
            Text(context.tr('Thinking…'), style: TextStyle(color: AppTheme.textSecondary)),
          ]),
        ),
      if (_sendError != null)
        ChatNotice(
          key: const ValueKey('send-error'),
          tone: AppTone.danger,
          icon: Icons.error_outline,
          text: context.tr(_sendError!.message) +
              (_sendError!.retryAfterSeconds != null ? ' (${_sendError!.retryAfterSeconds}s)' : ''),
        ),
    ]);
  }

  Widget _composer(BuildContext context, bool canType) {
    return SafeArea(
      top: false,
      child: Container(
        padding: const EdgeInsets.fromLTRB(16, 8, 16, 12),
        decoration: BoxDecoration(color: AppTheme.cardBg, border: Border(top: BorderSide(color: AppTheme.border))),
        child: Row(crossAxisAlignment: CrossAxisAlignment.end, children: [
          Expanded(
            child: TextField(
              key: const ValueKey('chat-input'),
              controller: _input,
              enabled: canType && !_loading,
              minLines: 1,
              maxLines: 5,
              maxLength: 2000,
              textInputAction: TextInputAction.newline,
              decoration: InputDecoration(hintText: context.tr('Ask a question'), counterText: ''),
              onSubmitted: (_) => _send(),
            ),
          ),
          const SizedBox(width: 8),
          SizedBox(
            width: 48,
            height: 48,
            child: IconButton.filled(
              key: const ValueKey('chat-send'),
              tooltip: context.tr('Send'),
              onPressed: canType && !_loading && !_sending ? _send : null,
              icon: const Icon(Icons.send_rounded),
            ),
          ),
        ]),
      ),
    );
  }
}
