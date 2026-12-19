import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:ar_society_app/core/api/api_client.dart';
import 'package:ar_society_app/core/l10n/app_locale.dart';
import 'package:ar_society_app/core/motion/loading.dart';
import 'package:ar_society_app/core/theme/app_theme.dart';
import 'package:ar_society_app/features/accounts/data/accounts_api.dart' show formatInr;
import 'package:ar_society_app/features/accounts/presentation/providers/accounts_providers.dart' show invalidateBooks;
import 'package:ar_society_app/features/auth/presentation/providers/auth_provider.dart';
import 'package:ar_society_app/features/duplicates/data/duplicates_api.dart';
import 'package:ar_society_app/features/duplicates/presentation/duplicate_tag.dart';
import 'package:ar_society_app/shared/widgets/app_form.dart';
import 'package:ar_society_app/shared/widgets/app_widgets.dart';

/// Likely duplicate entries, group by group, for the Society Admin: payments received, vouchers, vendor bills and vendor
/// payments. Tick the entries that are repeats and reverse them (the original stays on record, marked reversed, with the
/// reason and who did it), or say they are not duplicates so they stop being flagged. Nothing is deleted.
class DuplicateCheckScreen extends ConsumerStatefulWidget {
  const DuplicateCheckScreen({super.key});

  @override
  ConsumerState<DuplicateCheckScreen> createState() => _DuplicateCheckScreenState();
}

class _DuplicateCheckScreenState extends ConsumerState<DuplicateCheckScreen> {
  final Map<String, DuplicateEntry> _picked = {};
  bool _busy = false;

  static String _k(DuplicateEntry e) => '${e.type}:${e.id}';

  Future<String?> _askReason(String title, String hint, String action, {bool danger = false}) async {
    final reason = TextEditingController();
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: Text(context.tr(title)),
        content: Column(mainAxisSize: MainAxisSize.min, children: [
          Text(context.tr(hint), style: TextStyle(fontSize: 13, color: AppTheme.textSecondary)),
          const SizedBox(height: 12),
          FormFieldBox(label: context.tr('Reason'), required: true, child: TextField(controller: reason, maxLines: 2)),
        ]),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx, false), child: Text(context.tr('Cancel'))),
          FilledButton(
            style: danger ? FilledButton.styleFrom(backgroundColor: AppTheme.error) : null,
            onPressed: () => Navigator.pop(ctx, true),
            child: Text(context.tr(action)),
          ),
        ],
      ),
    );
    if (ok != true) return null;
    if (reason.text.trim().length < 3) {
      if (mounted) showErrorToast(context, Exception(context.tr('Give a reason')));
      return null;
    }
    return reason.text.trim();
  }

  Future<void> _run(String societyId, Future<void> Function(DuplicateEntry e, String reason) act, String reason,
      String done) async {
    setState(() => _busy = true);
    var okCount = 0;
    try {
      for (final e in _picked.values.toList()) {
        try {
          await act(e, reason);
          okCount++;
          _picked.remove(_k(e));
        } catch (err) {
          if (mounted) showErrorToast(context, err); // say which one failed; carry on with the rest
        }
      }
    } finally {
      ref.invalidate(duplicateGroupsProvider(societyId));
      ref.invalidate(duplicateFlagsProvider(societyId));
      invalidateBooks(ref);
      if (mounted) setState(() => _busy = false);
    }
    if (mounted && okCount > 0) AppToast.success(context, '$okCount ${context.tr(done)}');
  }

  Future<void> _reverse(String societyId) async {
    final reason = await _askReason(
        'Reverse ${_picked.length} selected?',
        'Each is reversed and stays on record as reversed, with this reason. Balances and bills go back. Nothing is deleted.',
        'Reverse',
        danger: true);
    if (reason != null) await _run(societyId, (e, r) => duplicatesApi.reverse(societyId, e, r), reason, 'reversed');
  }

  Future<void> _notDuplicate(String societyId) async {
    final reason = await _askReason(
        'Not a duplicate?', 'They stay as they are and stop being flagged. Say why they are separate entries.', 'Confirm');
    if (reason != null) await _run(societyId, (e, r) => duplicatesApi.notDuplicate(societyId, e, r), reason, 'cleared');
  }

  @override
  Widget build(BuildContext context) {
    final user = ref.watch(currentUserProvider);
    final societyId = user?.societyId ?? '';
    final mayAct = user?.isAdmin ?? false;
    final async = ref.watch(duplicateGroupsProvider(societyId));
    return AppPage(
      title: 'Duplicate Check',
      subtitle: 'Entries that look repeated. Reverse the extra one; the original stays on record.',
      maxWidth: 960,
      body: RefreshIndicator(
        onRefresh: () async => ref.invalidate(duplicateGroupsProvider(societyId)),
        child: async.when(
          loading: () => const AppLoader(),
          error: (e, _) => AppErrorState(
              message: friendlyErrorMessage(e), onRetry: () => ref.invalidate(duplicateGroupsProvider(societyId))),
          data: (groups) => groups.isEmpty
              ? ListView(children: [
                  const SizedBox(height: 60),
                  AppEmptyState(
                      icon: Icons.verified_outlined,
                      title: context.tr('No duplicates found'),
                      subtitle: context.tr('Payments, vouchers and vendor entries are checked each time you open this.')),
                ])
              : ListView(padding: const EdgeInsets.only(bottom: 90), children: [
                  for (final g in groups) ...[
                    _GroupCard(
                      g: g,
                      picked: _picked.keys.toSet(),
                      enabled: mayAct && !_busy,
                      onToggle: (e) => setState(() => _picked.containsKey(_k(e)) ? _picked.remove(_k(e)) : _picked[_k(e)] = e),
                    ),
                    const SizedBox(height: 12),
                  ],
                ]),
        ),
      ),
      bottomNavigationBar: !mayAct || _picked.isEmpty
          ? null
          : SafeArea(
              child: Padding(
                padding: const EdgeInsets.all(12),
                child: Row(children: [
                  Expanded(
                    child: OutlinedButton(
                        onPressed: _busy ? null : () => _notDuplicate(societyId),
                        child: Text(context.tr('Not a duplicate'))),
                  ),
                  const SizedBox(width: 10),
                  Expanded(
                    child: FilledButton(
                        style: FilledButton.styleFrom(backgroundColor: AppTheme.error),
                        onPressed: _busy ? null : () => _reverse(societyId),
                        child: Text('${context.tr('Reverse')} (${_picked.length})')),
                  ),
                ]),
              ),
            ),
    );
  }
}

class _GroupCard extends StatelessWidget {
  final DuplicateGroup g;
  final Set<String> picked;
  final bool enabled;
  final void Function(DuplicateEntry) onToggle;
  const _GroupCard({required this.g, required this.picked, required this.enabled, required this.onToggle});

  @override
  // A Material, not a coloured box: the tick rows paint their ripple on the nearest Material.
  Widget build(BuildContext context) => Material(
        color: AppTheme.cardBg,
        borderRadius: BorderRadius.circular(AppTheme.radiusM),
        child: Padding(
        padding: const EdgeInsets.fromLTRB(14, 12, 14, 8),
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Wrap(spacing: 8, runSpacing: 4, crossAxisAlignment: WrapCrossAlignment.center, children: [
            DuplicateTag(g.level),
            Text(g.why, style: TextStyle(fontSize: 12.5, color: AppTheme.textSecondary)),
          ]),
          const SizedBox(height: 6),
          for (final e in g.entries)
            CheckboxListTile(
              contentPadding: EdgeInsets.zero,
              dense: true,
              controlAffinity: ListTileControlAffinity.leading,
              value: picked.contains('${e.type}:${e.id}'),
              onChanged: enabled ? (_) => onToggle(e) : null,
              title: Text(e.label, style: const TextStyle(fontSize: 14, fontWeight: FontWeight.w600)),
              subtitle: Text(
                  [e.date, if ((e.reference ?? '').isNotEmpty) e.reference!, if (e.detail.isNotEmpty) e.detail].join(' · '),
                  style: TextStyle(fontSize: 12, color: AppTheme.textSecondary)),
              secondary: Text(formatInr(double.tryParse(e.amount) ?? 0),
                  style: const TextStyle(fontSize: 13.5, fontWeight: FontWeight.w700)),
            ),
        ]),
        ),
      );
}
