import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:intl/intl.dart' show toBeginningOfSentenceCase;

import 'package:ar_society_app/core/api/api_client.dart' show parseApiError;
import 'package:ar_society_app/core/l10n/app_locale.dart';
import 'package:ar_society_app/core/layout/app_sheet.dart';
import 'package:ar_society_app/shared/widgets/app_form.dart' show AppPage;
import 'package:ar_society_app/core/theme/app_theme.dart';
import 'package:ar_society_app/features/amenities/presentation/screens/amenity_sheets.dart' show ReasonSheet;
import 'package:ar_society_app/features/approvals/data/approvals_api.dart';
import 'package:ar_society_app/features/auth/presentation/providers/auth_provider.dart';
import 'package:ar_society_app/shared/widgets/app_widgets.dart' show AppToast;

final _pendingLeavesProvider = FutureProvider.autoDispose.family<(List<LeaveRequestItem>, Map<String, String>), String>(
    (ref, sid) async {
  final api = ref.watch(approvalsApiProvider);
  return (await api.pendingLeaves(sid), await api.staffNames(sid));
});

String _message(Object e) => e is DioException ? parseApiError(e) : e.toString();

/// Staff leave waiting for a decision.
class LeaveApprovalsScreen extends ConsumerStatefulWidget {
  const LeaveApprovalsScreen({super.key});

  @override
  ConsumerState<LeaveApprovalsScreen> createState() => _LeaveApprovalsScreenState();
}

class _LeaveApprovalsScreenState extends ConsumerState<LeaveApprovalsScreen> {
  String? _busy;

  Future<void> _run(String sid, String id, Future<void> Function() action, String done) async {
    setState(() => _busy = id);
    try {
      await action();
      if (mounted) AppToast.success(context, context.tr(done));
    } catch (e) {
      if (mounted) AppToast.error(context, _message(e));
    } finally {
      // Decided or refused (someone else got there first): show what is still waiting.
      if (mounted) {
        setState(() => _busy = null);
        ref.invalidate(_pendingLeavesProvider(sid));
      }
    }
  }

  Future<void> _approve(String sid, LeaveRequestItem leave, String name) async {
    final yes = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: Text(ctx.tr('Approve this leave?')),
        content: Text('$name\n${leave.from} – ${leave.to}'),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx, false), child: Text(ctx.tr('Cancel'))),
          FilledButton(onPressed: () => Navigator.pop(ctx, true), child: Text(ctx.tr('Approve'))),
        ],
      ),
    );
    if (yes == true) await _run(sid, leave.id, () => ref.read(approvalsApiProvider).approveLeave(leave.id), 'Leave approved');
  }

  Future<void> _reject(String sid, LeaveRequestItem leave) async {
    final reason = await showAppSheet<String>(
        context: context, builder: (_) => const ReasonSheet(title: 'Reject this leave', label: 'Why', action: 'Reject'));
    if (reason != null) {
      await _run(sid, leave.id, () => ref.read(approvalsApiProvider).rejectLeave(leave.id, reason), 'Leave rejected');
    }
  }

  @override
  Widget build(BuildContext context) {
    final sid = ref.watch(currentUserProvider)?.societyId;
    if (sid == null) return Scaffold(body: Center(child: Text(context.tr('No society context'))));
    final async = ref.watch(_pendingLeavesProvider(sid));

    return AppPage(
      title: 'Staff leave',
      body: RefreshIndicator(
        onRefresh: () async => ref.invalidate(_pendingLeavesProvider(sid)),
        child: async.when(
          loading: () => const Center(child: CircularProgressIndicator()),
          error: (e, _) => ListView(padding: const EdgeInsets.all(24), children: [
            Text(_message(e), textAlign: TextAlign.center),
            const SizedBox(height: 12),
            Center(
              child: OutlinedButton(
                  onPressed: () => ref.invalidate(_pendingLeavesProvider(sid)), child: Text(context.tr('Try again'))),
            ),
          ]),
          data: (data) {
            final (leaves, names) = data;
            if (leaves.isEmpty) {
              return ListView(padding: const EdgeInsets.all(24), children: [
                Text(context.tr('No leave requests waiting'), textAlign: TextAlign.center),
              ]);
            }
            return ListView(padding: const EdgeInsets.all(16), children: [
              for (final leave in leaves) _card(sid, leave, names[leave.staffId] ?? context.tr('Staff member')),
            ]);
          },
        ),
      ),
    );
  }

  Widget _card(String sid, LeaveRequestItem leave, String name) => Card(
        margin: const EdgeInsets.only(bottom: 12),
        child: Padding(
          padding: const EdgeInsets.all(14),
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Text(name, style: const TextStyle(fontWeight: FontWeight.w700, fontSize: 15)),
            const SizedBox(height: 2),
            Text('${toBeginningOfSentenceCase(leave.type)} · ${leave.from} – ${leave.to} · ${leave.days} ${context.tr('days')}',
                style: TextStyle(color: AppTheme.textSecondary, fontSize: 13)),
            if ((leave.reason ?? '').isNotEmpty) ...[const SizedBox(height: 8), Text(leave.reason!)],
            const SizedBox(height: 12),
            Row(children: [
              Expanded(
                child: OutlinedButton(
                  style: OutlinedButton.styleFrom(foregroundColor: AppTheme.error, minimumSize: const Size(0, 48)),
                  onPressed: _busy != null ? null : () => _reject(sid, leave),
                  child: Text(context.tr('Reject')),
                ),
              ),
              const SizedBox(width: 10),
              Expanded(
                child: FilledButton(
                  style: FilledButton.styleFrom(minimumSize: const Size(0, 48)),
                  onPressed: _busy != null ? null : () => _approve(sid, leave, name),
                  child: Text(context.tr('Approve')),
                ),
              ),
            ]),
          ]),
        ),
      );
}
