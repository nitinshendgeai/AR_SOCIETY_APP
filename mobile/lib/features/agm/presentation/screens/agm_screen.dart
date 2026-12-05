import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:ar_society_app/core/api/api_client.dart';
import 'package:ar_society_app/core/layout/app_sheet.dart';
import 'package:ar_society_app/core/motion/loading.dart';
import 'package:ar_society_app/core/theme/app_theme.dart';
import 'package:ar_society_app/features/agm/data/agm_api.dart';
import 'package:ar_society_app/features/agm/presentation/providers/agm_providers.dart';
import 'package:ar_society_app/features/agm/presentation/screens/agm_meeting_screen.dart';
import 'package:ar_society_app/features/agm/presentation/widgets/rules_sheet.dart';
import 'package:ar_society_app/features/auth/presentation/providers/auth_provider.dart';
import 'package:ar_society_app/features/governance/data/governance_api.dart';
import 'package:ar_society_app/features/maintenance_billing/data/maintenance_billing_api.dart' show formatBillDate;
import 'package:ar_society_app/shared/widgets/app_data_table.dart' show HeaderActionButton, StatusPill;
import 'package:ar_society_app/shared/widgets/app_form.dart';
import 'package:ar_society_app/shared/widgets/app_widgets.dart';

/// AGM & Notices: the society's general meetings, each opening to its notice, who was served, proxies and quorum.
/// Meetings themselves are created in Meetings; this is where the statutory side of an AGM / SGM is run.
class AgmScreen extends ConsumerWidget {
  const AgmScreen({super.key});

  Future<void> _rules(BuildContext context, WidgetRef ref, String societyId) async {
    try {
      final r = await ref.read(agmRulesProvider(societyId).future);
      if (context.mounted) await showAppSheet(context: context, builder: (_) => RulesSheet(current: r));
    } catch (e) {
      if (context.mounted) showErrorToast(context, e);
    }
  }

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final societyId = ref.watch(currentUserProvider)?.societyId;
    if (societyId == null) return const Scaffold(body: Center(child: Text('No society context')));
    final async = ref.watch(meetingsProvider(societyId));
    final rules = ref.watch(agmRulesProvider(societyId)).valueOrNull;

    return AppPage(
      title: 'AGM & Notices',
      actions: [HeaderActionButton(icon: Icons.tune_rounded, label: 'Rules', onPressed: () => _rules(context, ref, societyId))],
      body: RefreshIndicator(
        onRefresh: () async => ref.invalidate(meetingsProvider(societyId)),
        child: async.when(
          loading: () => const SkeletonList(),
          error: (e, _) => ListView(children: [
            Padding(padding: const EdgeInsets.all(24), child: Text(friendlyErrorMessage(e), style: TextStyle(color: AppTheme.error))),
          ]),
          data: (all) {
            final general = all.where((m) => isGeneralMeeting(m.meetingType) && m.status != 'cancelled').toList()
              ..sort((a, b) => b.date.compareTo(a.date));
            return ListView(padding: const EdgeInsets.fromLTRB(16, 12, 16, 96), children: [
              if (rules != null && rules.isDefault)
                Card(
                  color: AppTheme.warning.withValues(alpha: 0.12),
                  child: ListTile(
                    leading: Icon(Icons.info_outline_rounded, color: AppTheme.warning),
                    title: const Text('Notice days and quorum are the app\'s defaults'),
                    subtitle: const Text('Set them from your bye-laws before issuing a notice.'),
                    trailing: TextButton(onPressed: () => _rules(context, ref, societyId), child: const Text('Set')),
                  ),
                ),
              if (general.isEmpty)
                const AppEmptyState(
                    icon: Icons.gavel_rounded,
                    title: 'No AGM or SGM yet',
                    subtitle: 'Create the meeting in Meetings with type AGM or SGM, then come back here for its notice, proxies and quorum.')
              else
                for (final m in general)
                  Card(
                    margin: const EdgeInsets.only(bottom: 8),
                    child: InkWell(
                      borderRadius: BorderRadius.circular(12),
                      onTap: () => Navigator.push(context, MaterialPageRoute(builder: (_) => AgmMeetingScreen(meeting: m))),
                      child: Padding(
                        padding: const EdgeInsets.all(14),
                        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                          Row(children: [
                            Expanded(
                              child: Text(m.title, style: const TextStyle(fontSize: 15, fontWeight: FontWeight.w700), overflow: TextOverflow.ellipsis),
                            ),
                            StatusPill(m.meetingType.toUpperCase(), AppTheme.primary),
                          ]),
                          const SizedBox(height: 6),
                          Text(
                              '${formatBillDate(m.date)}${(m.venue ?? '').isEmpty ? '' : ' · ${m.venue}'}${m.status == 'held' ? ' · Held' : ''}',
                              style: TextStyle(fontSize: 13, color: AppTheme.textSecondary)),
                        ]),
                      ),
                    ),
                  ),
            ]);
          },
        ),
      ),
    );
  }
}
