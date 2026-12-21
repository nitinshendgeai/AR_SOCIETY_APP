import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:ar_society_app/features/accounts_agent/data/chat_api.dart';

final chatApiProvider = Provider<ChatApi>((_) => ChatApi());

/// Whether the assistant can answer now (switched on, in the plan, within allowance). Re-read each time the screen opens.
final chatStatusProvider = FutureProvider.autoDispose<ChatStatus>((ref) => ref.watch(chatApiProvider).status());

final chatConversationsProvider = FutureProvider.autoDispose.family<List<ChatConversation>, bool>(
    (ref, archived) => ref.watch(chatApiProvider).conversations(archived: archived));
