import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:ar_society_app/features/accounts_agent/data/chat_api.dart';
import 'package:ar_society_app/features/accounts_agent/presentation/providers/chat_providers.dart';
import 'package:ar_society_app/features/accounts_agent/presentation/screens/agent_chat_screen.dart';
import 'package:ar_society_app/features/accounts_agent/presentation/widgets/chat_widgets.dart';

/// Token usage on the assistant screen: the month, the conversation, the latest answer, the limits and the paused state.
/// The server enforces every limit; these tests check that the screen shows where the reader stands and stops offering a
/// question box when the conversation is full.

Map<String, dynamic> _month({int spent = 12000, int budget = 300000, int? warning}) => {
      'budget': budget, 'spent': spent, 'remaining': budget - spent, 'used_pct': 100.0 * spent / budget, 'warning': warning,
    };

Map<String, dynamic> _conv({int tokens = 790, int questions = 3, String? limit}) => {
      'tokens': tokens, 'token_limit': 30000, 'remaining_tokens': 30000 - tokens, 'questions': questions, 'question_limit': 20,
      'remaining_questions': 20 - questions, 'local_answers': 1, 'ai_answers': 2, 'limit_reached': limit,
    };

Map<String, dynamic> _msg(String id, String role, String text, {String? by, int? tokens}) => {
      'id': id, 'role': role, 'content': text, 'status': 'ok', 'request_id': 'r$id', 'created_at': '2026-12-21T10:00:00',
      'withheld': false, 'citations': [], 'references': [], 'answered_by': by, 'total_tokens': tokens,
    };

class UsageChat extends ChatApi {
  UsageChat() : super(dio: Dio());
  bool ai = true;
  String? reason;
  Map<String, dynamic> month = _month();
  Map<String, dynamic> conv = _conv();
  List<ChatMessage> history = [];
  String nextBy = 'ai';
  int nextTokens = 790;
  final sent = <String>[];

  @override
  Future<ChatStatus> status() async => ChatStatus(ai, ai ? null : 'over_budget', reason, 2000, '',
      usage: ChatUsage.maybe({'monthly': month}), localAnswers: true);
  @override
  Future<List<ChatConversation>> conversations({bool archived = false}) async => [];
  @override
  Future<ChatConversation> create({String? title}) async => const ChatConversation('c9', 'New conversation', 'active', 0, null);
  @override
  Future<({ChatConversation conversation, List<ChatMessage> messages})> open(String id) async => (
        conversation: ChatConversation(id, 'Usage', 'active', history.length, null, usage: ChatConversationUsage.fromJson(conv)),
        messages: List.of(history),
      );

  @override
  Future<ChatSendResult> send(String conversationId, String content, String requestId) async {
    sent.add(content);
    final u = ChatMessage.fromJson(_msg('u${sent.length}', 'user', content));
    final a = ChatMessage.fromJson(_msg('a${sent.length}', 'assistant', 'The answer.', by: nextBy, tokens: nextBy == 'local' ? 0 : nextTokens));
    history = [...history, u, a];
    conv = _conv(tokens: (conv['tokens'] as int) + (nextBy == 'local' ? 0 : nextTokens), questions: (conv['questions'] as int) + 1);
    return ChatSendResult(true, null, u, a, false, usage: ChatUsage.fromJson({
      'monthly': month, 'conversation': conv, 'last_answer': {'source': nextBy, 'tokens': nextBy == 'local' ? 0 : nextTokens},
    }));
  }
}

Widget _app(UsageChat fake, {String id = 'c1'}) => ProviderScope(
    overrides: [chatApiProvider.overrideWithValue(fake)], child: MaterialApp(home: AgentChatScreen(conversationId: id)));

Future<void> _ask(WidgetTester t, String text) async {
  await t.enterText(find.byKey(const ValueKey('chat-input')), text);
  await t.pump();
  await t.tap(find.byKey(const ValueKey('chat-send')));
  await t.pumpAndSettle();
}

void main() {
  test('token counts are shown with thousands separators', () {
    expect([formatTokens(0), formatTokens(999), formatTokens(1000), formatTokens(30000), formatTokens(1234567)],
        ['0', '999', '1,000', '30,000', '1,234,567']);
  });

  group('API contract', () {
    Dio server(Object body) {
      final dio = Dio();
      dio.interceptors.add(InterceptorsWrapper(onRequest: (o, h) => h.resolve(Response(requestOptions: o, statusCode: 200, data: body))));
      return dio;
    }

    test('the status carries the month and says local answers are available', () async {
      final st = await ChatApi(dio: server({'ai_available': false, 'code': 'over_budget', 'reason': 'used up', 'local_answers': true,
        'usage': {'monthly': _month(spent: 300000, warning: 100), 'conversation': null}})).status();
      expect((st.aiAvailable, st.localAnswers, st.usage!.monthly!.remaining, st.usage!.monthly!.warning), (false, true, 0, 100));
      expect(st.usage!.conversation, isNull);
    });

    test('a send carries the conversation usage, the latest answer and where each answer came from', () async {
      final r = await ChatApi(dio: server({'ai_available': true, 'repeated': false, 'user_message': _msg('u', 'user', 'q'),
        'assistant_message': _msg('a', 'assistant', 'x', by: 'ai', tokens: 790),
        'usage': {'monthly': _month(), 'conversation': _conv(), 'last_answer': {'source': 'ai', 'tokens': 790, 'estimated_input_tokens': 2100}}}))
          .send('c1', 'q', 'rid');
      expect((r.assistantMessage!.answeredBy, r.assistantMessage!.totalTokens), ('ai', 790));
      expect((r.usage!.conversation!.tokens, r.usage!.conversation!.questionLimit, r.usage!.last!.tokens), (790, 20, 790));
    });

    test('an older server that sends no usage still parses', () {
      final r = ChatSendResult.fromJson({'ai_available': true, 'user_message': _msg('u', 'user', 'q'), 'assistant_message': _msg('a', 'assistant', 'x')});
      expect((r.usage, r.assistantMessage!.answeredBy, r.assistantMessage!.totalTokens), (null, null, null));
    });
  });

  group('usage on the screen', () {
    testWidgets('shows the conversation, the month and the latest answer, and updates them after a question', (t) async {
      final f = UsageChat()
        ..history = [ChatMessage.fromJson(_msg('u0', 'user', 'earlier')), ChatMessage.fromJson(_msg('a0', 'assistant', 'old answer', by: 'ai', tokens: 500))];
      await t.pumpWidget(_app(f));
      await t.pumpAndSettle();
      expect(find.text('This conversation: 790 / 30,000 tokens · 3 / 20 questions'), findsOneWidget);
      expect(find.text('This month: 12,000 / 300,000 tokens · 288,000 left'), findsOneWidget);
      expect(find.text('Latest answer: 500 tokens'), findsOneWidget);
      expect(find.byKey(const ValueKey('answer-source-a0')), findsOneWidget);
      expect(find.text('AI-assisted · 500 tokens'), findsOneWidget);
      f.month = _month(spent: 12790);
      await _ask(t, 'Explain this');
      expect(find.text('This conversation: 1,580 / 30,000 tokens · 4 / 20 questions'), findsOneWidget);
      expect(find.text('This month: 12,790 / 300,000 tokens · 287,210 left'), findsOneWidget);
      expect(find.text('Latest answer: 790 tokens'), findsOneWidget);
    });

    testWidgets('an answer from the records is marked as using no AI tokens', (t) async {
      final f = UsageChat()..nextBy = 'local';
      await t.pumpWidget(_app(f));
      await t.pumpAndSettle();
      await _ask(t, 'What is our monitoring status?');
      expect(find.text('Answered without AI · 0 tokens'), findsOneWidget);
      expect(find.text('Latest answer: from your records · 0 tokens'), findsOneWidget);
      expect(find.text('This conversation: 790 / 30,000 tokens · 4 / 20 questions'), findsOneWidget); // no tokens added
    });

    testWidgets('at the conversation limit sending is disabled and a new conversation is offered', (t) async {
      final f = UsageChat()..conv = _conv(tokens: 30000, questions: 7, limit: 'conversation_tokens');
      await t.pumpWidget(_app(f));
      await t.pumpAndSettle();
      expect(find.byKey(const ValueKey('conversation-limit')), findsOneWidget);
      expect(find.textContaining('used its AI allowance'), findsOneWidget);
      expect(find.byKey(const ValueKey('new-conversation')), findsOneWidget);
      expect(t.widget<TextField>(find.byKey(const ValueKey('chat-input'))).enabled, isFalse);
      expect(t.widget<IconButton>(find.byKey(const ValueKey('chat-send'))).onPressed, isNull);
    });

    testWidgets('at the question limit the reason is the number of questions', (t) async {
      final f = UsageChat()..conv = _conv(tokens: 4000, questions: 20, limit: 'conversation_questions');
      await t.pumpWidget(_app(f));
      await t.pumpAndSettle();
      expect(find.textContaining('limit of questions'), findsOneWidget);
      expect(t.widget<TextField>(find.byKey(const ValueKey('chat-input'))).enabled, isFalse);
    });

    testWidgets('when the month\'s allowance is used up the reason is shown and questions about your records still work', (t) async {
      final f = UsageChat()
        ..ai = false
        ..reason = 'This period\'s AI allowance is used up.'
        ..month = _month(spent: 300000, warning: 100)
        ..nextBy = 'local';
      await t.pumpWidget(_app(f));
      await t.pumpAndSettle();
      expect(find.byKey(const ValueKey('ai-unavailable')), findsOneWidget);
      expect(find.byKey(const ValueKey('local-still-works')), findsOneWidget);
      expect(t.widget<TextField>(find.byKey(const ValueKey('chat-input'))).enabled, isTrue);
      await _ask(t, 'Show pending proposals.');
      expect(f.sent, ['Show pending proposals.']);
      expect(find.text('Answered without AI · 0 tokens'), findsOneWidget);
      expect(find.byKey(const ValueKey('ai-unavailable')), findsOneWidget);                      // AI is still paused
    });

    for (final level in [75, 90]) {
      testWidgets('shows the $level% warning', (t) async {
        final f = UsageChat()..month = _month(spent: level * 3000, warning: level);
        await t.pumpWidget(_app(f));
        await t.pumpAndSettle();
        expect(find.byKey(const ValueKey('allowance-warning')), findsOneWidget);
        expect(find.textContaining('$level% of this month'), findsOneWidget);
      });
    }

    testWidgets('no warning below 75%', (t) async {
      await t.pumpWidget(_app(UsageChat()));
      await t.pumpAndSettle();
      expect(find.byKey(const ValueKey('allowance-warning')), findsNothing);
      expect(find.byKey(const ValueKey('allowance-used-up')), findsNothing);
    });

    testWidgets('the usage line does not overflow on a phone', (t) async {
      t.view.physicalSize = const Size(360, 700);
      t.view.devicePixelRatio = 1;
      addTearDown(t.view.reset);
      await t.pumpWidget(_app(UsageChat()..month = _month(spent: 299999, budget: 300000, warning: 100)));
      await t.pumpAndSettle();
      expect(t.takeException(), isNull);
      expect(find.byKey(const ValueKey('usage-month')), findsOneWidget);
    });
  });
}
