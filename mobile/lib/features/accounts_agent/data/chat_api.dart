import 'package:dio/dio.dart';
import 'package:ar_society_app/core/api/api_client.dart';

/// The Accounts Agent's conversational assistant. Read-only on the server: it explains findings, proposals, statuses and
/// approved references, and never changes a record. The society and the user come from the signed-in session; no key or
/// model setting exists in the app. Every answer's sources are produced by the server, never by the model's own text.
List<Map<String, dynamic>> _maps(Object? v) => [for (final x in (v as List? ?? const [])) (x as Map).cast<String, dynamic>()];

/// An approved passage an answer relies on.
class ChatCitation {
  final String marker; // "K1", as the answer text cites it
  final String citation;
  final String documentTitle;
  final String category; // legal_reference | society_policy | accounting_guidance | compliance_reference | agent_operational
  final String categoryLabel;
  final int version;
  final String? section;
  final String? clauseRef;
  final String? sourceRef;
  final String scope; // "global" | "society"
  final bool isStatute;
  final String excerpt;
  const ChatCitation(this.marker, this.citation, this.documentTitle, this.category, this.categoryLabel, this.version,
      this.section, this.clauseRef, this.sourceRef, this.scope, this.isStatute, this.excerpt);
  factory ChatCitation.fromJson(Map<String, dynamic> j) => ChatCitation(
        j['marker'] as String? ?? '',
        j['citation'] as String? ?? '',
        j['document_title'] as String? ?? '',
        j['category'] as String? ?? '',
        j['category_label'] as String? ?? '',
        (j['document_version'] as num?)?.toInt() ?? 1,
        j['section'] as String?,
        j['clause_ref'] as String?,
        j['source_ref'] as String?,
        j['scope'] as String? ?? '',
        j['is_statute'] as bool? ?? false,
        j['excerpt'] as String? ?? '',
      );

  /// A society's own policy or resolution is shown as such, never as statutory law.
  bool get isSocietyRule => category == 'society_policy';
}

/// A finding or proposal the answer looked at (found by the server): opens the existing detail screen.
class ChatReference {
  final String type; // "finding" | "proposal"
  final String id;
  final String label;
  const ChatReference(this.type, this.id, this.label);
  factory ChatReference.fromJson(Map<String, dynamic> j) =>
      ChatReference(j['type'] as String? ?? '', j['id'] as String? ?? '', j['label'] as String? ?? '');
  String? get route => switch (type) {
        'finding' => '/accounts-agent/findings/$id',
        'proposal' => '/accounts-agent/proposals/$id',
        _ => null,
      };
}

int _int(Object? v) => (v as num?)?.toInt() ?? 0;

/// This month's AI allowance (the lower of the plan's and the committee's budget).
class ChatMonthlyUsage {
  final int budget;
  final int spent;
  final int remaining;
  final double usedPct;
  final int? warning; // 75 | 90 | 100: the highest level reached
  const ChatMonthlyUsage(this.budget, this.spent, this.remaining, this.usedPct, this.warning);
  factory ChatMonthlyUsage.fromJson(Map<String, dynamic> j) => ChatMonthlyUsage(
      _int(j['budget']), _int(j['spent']), _int(j['remaining']), (j['used_pct'] as num?)?.toDouble() ?? 0, (j['warning'] as num?)?.toInt());
}

/// What one conversation has used, against its limits (enforced by the server; the app only shows them).
class ChatConversationUsage {
  final int tokens;
  final int tokenLimit;
  final int remainingTokens;
  final int questions;
  final int questionLimit;
  final int remainingQuestions;
  final int localAnswers;
  final int aiAnswers;
  final String? limitReached; // conversation_questions | conversation_tokens
  const ChatConversationUsage(this.tokens, this.tokenLimit, this.remainingTokens, this.questions, this.questionLimit,
      this.remainingQuestions, this.localAnswers, this.aiAnswers, this.limitReached);
  factory ChatConversationUsage.fromJson(Map<String, dynamic> j) => ChatConversationUsage(
      _int(j['tokens']), _int(j['token_limit']), _int(j['remaining_tokens']), _int(j['questions']), _int(j['question_limit']),
      _int(j['remaining_questions']), _int(j['local_answers']), _int(j['ai_answers']), j['limit_reached'] as String?);
}

/// The latest answer: [source] is `local` (the app's own records, no tokens) or `ai`.
class ChatLastAnswer {
  final String? source;
  final int tokens;
  const ChatLastAnswer(this.source, this.tokens);
  factory ChatLastAnswer.fromJson(Map<String, dynamic> j) => ChatLastAnswer(j['source'] as String?, _int(j['tokens']));
}

class ChatUsage {
  final ChatMonthlyUsage? monthly;
  final ChatConversationUsage? conversation;
  final ChatLastAnswer? last;
  const ChatUsage({this.monthly, this.conversation, this.last});
  factory ChatUsage.fromJson(Map<String, dynamic> j) => ChatUsage(
        monthly: j['monthly'] is Map ? ChatMonthlyUsage.fromJson((j['monthly'] as Map).cast<String, dynamic>()) : null,
        conversation: j['conversation'] is Map ? ChatConversationUsage.fromJson((j['conversation'] as Map).cast<String, dynamic>()) : null,
        last: j['last_answer'] is Map ? ChatLastAnswer.fromJson((j['last_answer'] as Map).cast<String, dynamic>()) : null,
      );
  static ChatUsage? maybe(Object? v) => v is Map ? ChatUsage.fromJson(v.cast<String, dynamic>()) : null;
}

class ChatMessage {
  final String id;
  final String role; // "user" | "assistant"
  final String content;
  final String status; // pending | ok | failed | refused
  final String? requestId;
  final DateTime? createdAt;
  final bool withheld;
  final List<ChatCitation> citations;
  final List<ChatReference> references;
  final String? answeredBy; // assistant messages: `local` (no AI tokens) | `ai`
  final int? totalTokens; // assistant messages: the AI tokens this answer used
  const ChatMessage(this.id, this.role, this.content, this.status, this.requestId, this.createdAt, this.withheld,
      this.citations, this.references, {this.answeredBy, this.totalTokens});
  factory ChatMessage.fromJson(Map<String, dynamic> j) => ChatMessage(
        j['id'] as String? ?? '',
        j['role'] as String? ?? 'assistant',
        j['content'] as String? ?? '',
        j['status'] as String? ?? 'ok',
        j['request_id'] as String?,
        DateTime.tryParse(j['created_at'] as String? ?? ''),
        j['withheld'] as bool? ?? false,
        [for (final c in _maps(j['citations'])) ChatCitation.fromJson(c)],
        [for (final r in _maps(j['references'])) ChatReference.fromJson(r)],
        answeredBy: j['answered_by'] as String?,
        totalTokens: (j['total_tokens'] as num?)?.toInt(),
      );
  bool get isUser => role == 'user';
}

class ChatConversation {
  final String id;
  final String title;
  final String status;
  final int messageCount;
  final DateTime? lastMessageAt;
  final ChatConversationUsage? usage;
  const ChatConversation(this.id, this.title, this.status, this.messageCount, this.lastMessageAt, {this.usage});
  factory ChatConversation.fromJson(Map<String, dynamic> j) => ChatConversation(
        j['id'] as String? ?? '',
        j['title'] as String? ?? '',
        j['status'] as String? ?? 'active',
        (j['message_count'] as num?)?.toInt() ?? 0,
        DateTime.tryParse((j['last_message_at'] ?? j['updated_at'] ?? '') as String),
        usage: j['usage'] is Map ? ChatConversationUsage.fromJson((j['usage'] as Map).cast<String, dynamic>()) : null,
      );
}

class ChatStatus {
  final bool aiAvailable;
  final String? code;
  final String? reason;
  final int maxMessageChars;
  final String disclaimer;
  final ChatUsage? usage;
  final bool localAnswers; // plain questions about the agent's own records are answered even when AI is not available
  const ChatStatus(this.aiAvailable, this.code, this.reason, this.maxMessageChars, this.disclaimer,
      {this.usage, this.localAnswers = false});
  factory ChatStatus.fromJson(Map<String, dynamic> j) => ChatStatus(
        j['ai_available'] as bool? ?? false,
        j['code'] as String?,
        j['reason'] as String?,
        (j['max_message_chars'] as num?)?.toInt() ?? 2000,
        j['disclaimer'] as String? ?? '',
        usage: ChatUsage.maybe(j['usage']),
        localAnswers: j['local_answers'] as bool? ?? false,
      );
}

class ChatSendResult {
  final bool aiAvailable;
  final String? reason;
  final ChatMessage? userMessage;
  final ChatMessage? assistantMessage;
  final bool repeated;
  final ChatUsage? usage;
  const ChatSendResult(this.aiAvailable, this.reason, this.userMessage, this.assistantMessage, this.repeated, {this.usage});
  factory ChatSendResult.fromJson(Map<String, dynamic> j) => ChatSendResult(
        j['ai_available'] as bool? ?? false,
        j['reason'] as String?,
        j['user_message'] == null ? null : ChatMessage.fromJson((j['user_message'] as Map).cast<String, dynamic>()),
        j['assistant_message'] == null ? null : ChatMessage.fromJson((j['assistant_message'] as Map).cast<String, dynamic>()),
        j['repeated'] as bool? ?? false,
        usage: ChatUsage.maybe(j['usage']),
      );
}

enum ChatFailureKind { sessionExpired, forbidden, rateLimited, busy, unavailable, timeout, offline, notFound, tooLong, other }

/// Why a request failed, in words that are safe to show. [retryable]: sending the same question again may succeed.
class ChatFailure implements Exception {
  final ChatFailureKind kind;
  final String message;
  final int? retryAfterSeconds;
  const ChatFailure(this.kind, this.message, [this.retryAfterSeconds]);
  bool get retryable => const {ChatFailureKind.unavailable, ChatFailureKind.timeout, ChatFailureKind.offline,
        ChatFailureKind.rateLimited, ChatFailureKind.other}.contains(kind);
  @override
  String toString() => message;

  static ChatFailure from(Object e) {
    if (e is ChatFailure) return e;
    if (e is! DioException) return const ChatFailure(ChatFailureKind.other, 'Something went wrong. Please try again.');
    final code = e.response?.statusCode;
    final server = friendlyErrorMessage(e);
    switch (code) {
      case 401:
        return const ChatFailure(ChatFailureKind.sessionExpired, 'Your session has expired. Please sign in again.');
      case 403:
        return const ChatFailure(ChatFailureKind.forbidden, 'You do not have permission to use the Accounts Agent assistant.');
      case 404:
        return const ChatFailure(ChatFailureKind.notFound, 'This conversation was not found. It may have been deleted.');
      case 409:
        return ChatFailure(ChatFailureKind.busy, server);
      case 422:
        return ChatFailure(ChatFailureKind.tooLong, server);
      case 429:
        final after = int.tryParse(e.response?.headers.value('retry-after') ?? '');
        return ChatFailure(ChatFailureKind.rateLimited, server, after);
      case 504:
        return ChatFailure(ChatFailureKind.timeout, server);
      case 500:
      case 502:
      case 503:
        return ChatFailure(ChatFailureKind.unavailable, server);
    }
    if (e.type == DioExceptionType.connectionError) {
      return const ChatFailure(ChatFailureKind.offline, 'Could not reach the server. Check your connection and try again.');
    }
    if (e.type == DioExceptionType.connectionTimeout || e.type == DioExceptionType.receiveTimeout ||
        e.type == DioExceptionType.sendTimeout) {
      return const ChatFailure(ChatFailureKind.timeout, 'The assistant took too long to answer. Please try again.');
    }
    return ChatFailure(ChatFailureKind.other, server);
  }
}

class ChatApi {
  final Dio _dio;
  ChatApi({Dio? dio}) : _dio = dio ?? ApiClient.instance;
  static const _base = '/accounts-agent/chat';

  Future<T> _guard<T>(Future<T> Function() run) async {
    try {
      return await run();
    } catch (e) {
      throw ChatFailure.from(e);
    }
  }

  Future<ChatStatus> status() => _guard(() async =>
      ChatStatus.fromJson((await _dio.get('$_base/status')).data as Map<String, dynamic>));

  Future<List<ChatConversation>> conversations({bool archived = false}) => _guard(() async {
        final r = await _dio.get('$_base/conversations', queryParameters: {'status': archived ? 'archived' : 'active'});
        return [for (final c in _maps((r.data as Map)['items'])) ChatConversation.fromJson(c)];
      });

  Future<ChatConversation> create({String? title}) => _guard(() async => ChatConversation.fromJson(
      (await _dio.post('$_base/conversations', data: {if (title != null) 'title': title})).data as Map<String, dynamic>));

  Future<({ChatConversation conversation, List<ChatMessage> messages})> open(String id) => _guard(() async {
        final d = (await _dio.get('$_base/conversations/$id')).data as Map<String, dynamic>;
        return (
          conversation: ChatConversation.fromJson((d['conversation'] as Map).cast<String, dynamic>()),
          messages: [for (final m in _maps(d['messages'])) ChatMessage.fromJson(m)],
        );
      });

  Future<ChatConversation> update(String id, {String? title, String? status}) => _guard(() async =>
      ChatConversation.fromJson((await _dio.patch('$_base/conversations/$id',
          data: {if (title != null) 'title': title, if (status != null) 'status': status})).data as Map<String, dynamic>));

  Future<void> delete(String id) => _guard(() async {
        await _dio.delete('$_base/conversations/$id');
      });

  /// Ask a question. [requestId] identifies THIS attempt: sending the same question again with the same id (a retry,
  /// a double tap) returns the stored answer instead of asking twice.
  Future<ChatSendResult> send(String conversationId, String content, String requestId) => _guard(() async =>
      ChatSendResult.fromJson((await _dio.post('$_base/conversations/$conversationId/messages',
          data: {'content': content, 'request_id': requestId})).data as Map<String, dynamic>));
}
