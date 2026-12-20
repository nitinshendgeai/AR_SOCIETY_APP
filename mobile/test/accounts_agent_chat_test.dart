import 'dart:async';
import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:ar_society_app/features/accounts_agent/data/chat_api.dart';
import 'package:ar_society_app/features/accounts_agent/presentation/providers/chat_providers.dart';
import 'package:ar_society_app/features/accounts_agent/presentation/screens/agent_chat_list_screen.dart';
import 'package:ar_society_app/features/accounts_agent/presentation/screens/agent_chat_screen.dart';
import 'package:ar_society_app/features/accounts_agent/presentation/widgets/chat_widgets.dart';

Dio _server(List<RequestOptions> seen, Object Function(RequestOptions) reply, {int status = 200, Map<String, List<String>>? headers}) {
  final dio = Dio();
  dio.interceptors.add(InterceptorsWrapper(onRequest: (o, h) {
    seen.add(o);
    final res = Response(requestOptions: o, statusCode: status, data: reply(o), headers: Headers.fromMap(headers ?? {}));
    status >= 400
        ? h.reject(DioException(requestOptions: o, response: res, type: DioExceptionType.badResponse))
        : h.resolve(res);
  }));
  return dio;
}

const _citation = {
  'marker': 'K1', 'citation': 'Vendor payment policy v1', 'document_title': 'Vendor payment policy', 'category': 'society_policy',
  'category_label': 'Society policy or resolution (not statutory law)', 'document_version': 2, 'section': '3. Approval limits',
  'clause_ref': '3', 'source_ref': 'Resolution 14/2026', 'scope': 'society', 'is_statute': false,
  'excerpt': 'A payment above fifty thousand needs two committee approvals.',
};
Map<String, dynamic> _msg(String id, String role, String text, {String status = 'ok', String? rid, List cites = const [], List refs = const []}) =>
    {'id': id, 'role': role, 'content': text, 'status': status, 'request_id': rid, 'created_at': '2026-12-20T10:00:00', 'withheld': false,
     'citations': cites, 'references': refs};

class FakeChat extends ChatApi {
  FakeChat() : super(dio: Dio());
  bool ai = true;
  String? reason;
  List<ChatConversation> convs = [ChatConversation('c1', 'Why was V-1 flagged?', 'active', 2, DateTime(2026, 12, 20))];
  List<ChatMessage> history = [];
  Object? openError;
  Object? sendError;
  Completer<void>? gate;
  final sent = <({String id, String text, String rid})>[];

  @override
  Future<ChatStatus> status() async => ChatStatus(ai, ai ? null : 'unavailable', reason, 2000, '');
  @override
  Future<List<ChatConversation>> conversations({bool archived = false}) async => archived ? [] : convs;
  @override
  Future<ChatConversation> create({String? title}) async => const ChatConversation('c9', 'New conversation', 'active', 0, null);
  @override
  Future<({ChatConversation conversation, List<ChatMessage> messages})> open(String id) async {
    if (openError != null) throw openError!;
    return (conversation: ChatConversation(id, 'Why was V-1 flagged?', 'active', history.length, null), messages: List.of(history));
  }

  @override
  Future<ChatSendResult> send(String conversationId, String content, String requestId) async {
    sent.add((id: conversationId, text: content, rid: requestId));
    if (gate != null) await gate!.future;
    if (sendError != null) throw sendError!;
    final u = ChatMessage.fromJson(_msg('u${sent.length}', 'user', content, rid: requestId));
    final a = ChatMessage.fromJson(_msg('a${sent.length}', 'assistant', 'It was raised by rule R-DUP-02 [K1].', rid: requestId,
        cites: [_citation], refs: [{'type': 'finding', 'id': 'f1', 'label': 'Duplicate payment suspected'}]));
    history = [...history, u, a];
    return ChatSendResult(true, null, u, a, false);
  }
}

Widget _app(FakeChat fake, Widget home) =>
    ProviderScope(overrides: [chatApiProvider.overrideWithValue(fake)], child: MaterialApp(home: home));

Future<void> _type(WidgetTester t, String text) async {
  await t.enterText(find.byKey(const ValueKey('chat-input')), text);
  await t.pump();
}

void main() {
  group('API contract', () {
    test('the client never sends a society or user id: the server derives both', () async {
      final seen = <RequestOptions>[];
      final api = ChatApi(dio: _server(seen, (o) => o.path.endsWith('/conversations')
          ? (o.method == 'GET' ? {'items': [{'id': 'c1', 'title': 'T', 'status': 'active', 'message_count': 2}]} : {'id': 'c2', 'title': 'N', 'status': 'active', 'message_count': 0})
          : {'conversation': {'id': 'c1', 'title': 'T', 'status': 'active', 'message_count': 2},
             'messages': [_msg('m1', 'user', 'hi'), _msg('m2', 'assistant', 'hello', cites: [_citation])]}));
      expect((await api.conversations()).single.title, 'T');
      expect((await api.create()).id, 'c2');
      final o = await api.open('c1');
      expect(o.messages.last.citations.single.documentTitle, 'Vendor payment policy');
      expect(o.messages.last.citations.single.isSocietyRule, isTrue);
      for (final r in seen) {
        expect(r.queryParameters.keys, isNot(contains('society_id')));
        expect('${r.data}', isNot(contains('society')));
        expect(r.path, startsWith('/accounts-agent/chat'));
      }
    });

    test('a send carries the question and its request id only', () async {
      final seen = <RequestOptions>[];
      final api = ChatApi(dio: _server(seen, (_) => {'ai_available': true, 'repeated': false,
          'user_message': _msg('u', 'user', 'q'), 'assistant_message': _msg('a', 'assistant', 'answer')}));
      final r = await api.send('c1', 'Why?', 'req-12345678');
      expect(seen.single.path, '/accounts-agent/chat/conversations/c1/messages');
      expect(seen.single.data, {'content': 'Why?', 'request_id': 'req-12345678'});
      expect(r.assistantMessage!.content, 'answer');
    });

    test('an unavailable assistant is reported, not thrown', () async {
      final api = ChatApi(dio: _server([], (_) => {'ai_available': false, 'reason': 'Not switched on', 'user_message': null, 'assistant_message': null}));
      final r = await api.send('c1', 'Why?', 'req-12345678');
      expect(r.aiAvailable, isFalse);
      expect(r.reason, 'Not switched on');
    });

    Future<ChatFailure> failing(int status, {Map<String, List<String>>? headers, Object body = const {'detail': 'server words'}}) async {
      try {
        await ChatApi(dio: _server([], (_) => body, status: status, headers: headers)).send('c1', 'q', 'req-12345678');
      } on ChatFailure catch (f) {
        return f;
      }
      throw StateError('no failure');
    }

    test('failures map to safe kinds', () async {
      expect((await failing(401)).kind, ChatFailureKind.sessionExpired);
      expect((await failing(403)).kind, ChatFailureKind.forbidden);
      expect((await failing(404)).kind, ChatFailureKind.notFound);
      expect((await failing(409)).kind, ChatFailureKind.busy);
      expect((await failing(422)).kind, ChatFailureKind.tooLong);
      final rate = await failing(429, headers: {'retry-after': ['30']});
      expect((rate.kind, rate.retryAfterSeconds, rate.retryable), (ChatFailureKind.rateLimited, 30, true));
      expect((await failing(503)).kind, ChatFailureKind.unavailable);
      expect((await failing(504)).kind, ChatFailureKind.timeout);
      expect((await failing(401)).retryable, isFalse);
    });

    test('a lost connection is offline and retryable', () async {
      final dio = Dio();
      dio.interceptors.add(InterceptorsWrapper(onRequest: (o, h) => h.reject(DioException(requestOptions: o, type: DioExceptionType.connectionError))));
      try {
        await ChatApi(dio: dio).status();
        fail('expected a failure');
      } on ChatFailure catch (f) {
        expect((f.kind, f.retryable), (ChatFailureKind.offline, true));
      }
    });
  });

  group('conversation list', () {
    testWidgets('lists the signed-in user\'s conversations and offers a new one', (t) async {
      await t.pumpWidget(_app(FakeChat(), const AgentChatListScreen()));
      await t.pumpAndSettle();
      expect(find.text('Why was V-1 flagged?'), findsOneWidget);
      expect(find.byKey(const ValueKey('new-conversation')), findsOneWidget);
      expect(find.byKey(const ValueKey('ai-unavailable')), findsNothing);
    });

    testWidgets('says plainly when the assistant is unavailable', (t) async {
      final f = FakeChat()..ai = false..reason = 'The AI assistant is not switched on for this deployment.';
      await t.pumpWidget(_app(f, const AgentChatListScreen()));
      await t.pumpAndSettle();
      expect(find.byKey(const ValueKey('ai-unavailable')), findsOneWidget);
      expect(find.textContaining('not switched on'), findsOneWidget);
    });
  });

  group('conversation', () {
    testWidgets('sending shows a loading state, then the answer with its sources and links', (t) async {
      final f = FakeChat()..gate = Completer<void>();
      await t.pumpWidget(_app(f, const AgentChatScreen(conversationId: 'new')));
      await t.pumpAndSettle();
      await _type(t, 'Why was V-1 flagged?');
      await t.tap(find.byKey(const ValueKey('chat-send')));
      await t.pump();
      expect(find.byKey(const ValueKey('thinking')), findsOneWidget);
      expect(find.text('Why was V-1 flagged?'), findsOneWidget);
      f.gate!.complete();
      await t.pumpAndSettle();
      expect(find.byKey(const ValueKey('thinking')), findsNothing);
      expect(find.textContaining('R-DUP-02'), findsOneWidget);
      expect(find.byKey(const ValueKey('ref-finding-f1')), findsOneWidget);
      await t.tap(find.byKey(const ValueKey('citations')));
      await t.pumpAndSettle();
      expect(find.textContaining('Vendor payment policy'), findsWidgets);
      expect(find.text('Society policy or resolution (not statutory law)'), findsOneWidget);
      expect(find.textContaining('Version 2'), findsOneWidget);
      expect(find.textContaining('3. Approval limits'), findsOneWidget);
      expect(find.textContaining('Resolution 14/2026'), findsOneWidget);
    });

    testWidgets('a double tap sends one question', (t) async {
      final f = FakeChat()..gate = Completer<void>();
      await t.pumpWidget(_app(f, const AgentChatScreen(conversationId: 'new')));
      await t.pumpAndSettle();
      await _type(t, 'First question');
      await t.tap(find.byKey(const ValueKey('chat-send')));
      await t.pump();
      await t.tap(find.byKey(const ValueKey('chat-send')), warnIfMissed: false);
      await t.pump();
      expect(f.sent, hasLength(1));
      f.gate!.complete();
      await t.pumpAndSettle();
    });

    testWidgets('a failed send keeps the question and a retry re-sends the same request id', (t) async {
      final f = FakeChat()..sendError = const ChatFailure(ChatFailureKind.unavailable, 'The assistant is unavailable right now.');
      await t.pumpWidget(_app(f, const AgentChatScreen(conversationId: 'new')));
      await t.pumpAndSettle();
      await _type(t, 'Explain this finding');
      await t.tap(find.byKey(const ValueKey('chat-send')));
      await t.pumpAndSettle();
      expect(find.byKey(const ValueKey('send-error')), findsOneWidget);
      expect(find.text('Explain this finding'), findsOneWidget);
      f.sendError = null;
      await t.tap(find.text('Retry'));
      await t.pumpAndSettle();
      expect(f.sent, hasLength(2));
      expect(f.sent[1].rid, f.sent[0].rid);
      expect(f.sent[1].id, f.sent[0].id);
      expect(find.textContaining('R-DUP-02'), findsOneWidget);
      expect(find.byKey(const ValueKey('send-error')), findsNothing);
    });

    testWidgets('rate limit and expired session are explained; an expired session stops further typing', (t) async {
      final f = FakeChat()..sendError = const ChatFailure(ChatFailureKind.rateLimited, 'You are asking too quickly.', 20);
      await t.pumpWidget(_app(f, const AgentChatScreen(conversationId: 'new')));
      await t.pumpAndSettle();
      await _type(t, 'one');
      await t.tap(find.byKey(const ValueKey('chat-send')));
      await t.pumpAndSettle();
      expect(find.textContaining('too quickly'), findsOneWidget);
      expect(find.textContaining('20s'), findsOneWidget);
      f.sendError = const ChatFailure(ChatFailureKind.sessionExpired, 'Your session has expired. Please sign in again.');
      await t.tap(find.text('Retry'));
      await t.pumpAndSettle();
      expect(find.textContaining('session has expired'), findsOneWidget);
      expect(t.widget<TextField>(find.byKey(const ValueKey('chat-input'))).enabled, isFalse);
    });

    testWidgets('a permission error is shown and typing is disabled', (t) async {
      final f = FakeChat()..openError = const ChatFailure(ChatFailureKind.forbidden, 'You do not have permission to use the Accounts Agent assistant.');
      await t.pumpWidget(_app(f, const AgentChatScreen(conversationId: 'c1')));
      await t.pumpAndSettle();
      expect(find.byKey(const ValueKey('load-error')), findsOneWidget);
      expect(find.textContaining('do not have permission'), findsOneWidget);
      expect(t.widget<TextField>(find.byKey(const ValueKey('chat-input'))).enabled, isFalse);
    });

    testWidgets('another user\'s conversation id shows "not found" and none of its content', (t) async {
      final f = FakeChat()..openError = const ChatFailure(ChatFailureKind.notFound, 'This conversation was not found. It may have been deleted.');
      await t.pumpWidget(_app(f, const AgentChatScreen(conversationId: 'someone-elses')));
      await t.pumpAndSettle();
      expect(find.textContaining('was not found'), findsOneWidget);
      expect(find.byType(ChatBubble), findsNothing);
    });

    testWidgets('when the assistant is off the input is disabled and the reason is shown', (t) async {
      final f = FakeChat()..ai = false..reason = 'This period\'s AI allowance is used up.';
      await t.pumpWidget(_app(f, const AgentChatScreen(conversationId: 'new')));
      await t.pumpAndSettle();
      expect(find.byKey(const ValueKey('ai-unavailable')), findsOneWidget);
      expect(t.widget<TextField>(find.byKey(const ValueKey('chat-input'))).enabled, isFalse);
    });

    testWidgets('a long answer scrolls and the phone layout does not overflow', (t) async {
      t.view.physicalSize = const Size(390, 800);
      t.view.devicePixelRatio = 1;
      addTearDown(t.view.reset);
      final f = FakeChat()..history = [
        ChatMessage.fromJson(_msg('u', 'user', 'Explain everything')),
        ChatMessage.fromJson(_msg('a', 'assistant', List.filled(60, 'A long explanation sentence.').join(' '), cites: [_citation])),
      ];
      await t.pumpWidget(_app(f, const AgentChatScreen(conversationId: 'c1')));
      await t.pumpAndSettle();
      expect(t.takeException(), isNull);
      expect(find.textContaining('long explanation'), findsOneWidget);
    });
  });
}
