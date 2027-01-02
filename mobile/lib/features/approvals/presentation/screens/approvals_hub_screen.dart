import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import 'package:ar_society_app/core/config/edition.dart';
import 'package:ar_society_app/core/l10n/app_locale.dart';
import 'package:ar_society_app/shared/widgets/app_form.dart' show AppPage;
import 'package:ar_society_app/core/router/app_router.dart';
import 'package:ar_society_app/core/theme/app_theme.dart';
import 'package:ar_society_app/features/approvals/data/approvals_api.dart';
import 'package:ar_society_app/features/auth/presentation/providers/auth_provider.dart';
import 'package:ar_society_app/features/users/presentation/providers/user_providers.dart' show myFormCodesProvider;
import 'package:ar_society_app/shared/widgets/premium.dart';

class _Row {
  final ApprovalKind kind;
  final String title, hint, form, route;
  final IconData icon;
  const _Row(this.kind, this.title, this.hint, this.form, this.route, this.icon);
}

/// Everything waiting for this person's decision, one row per kind. Each row opens the screen where that kind is
/// decided, so the rules of that screen apply.
class ApprovalsHubScreen extends ConsumerWidget {
  const ApprovalsHubScreen({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final user = ref.watch(currentUserProvider);
    final sid = user?.societyId;
    if (user == null || sid == null) return Scaffold(body: Center(child: Text(context.tr('No society context'))));
    final granted = ref.watch(myFormCodesProvider).valueOrNull;

    // Only what the server lets this person decide: some kinds are for the admin and committee alone.
    final office = user.isAdminOrCommittee;
    final rows = [
      if (office)
        _Row(ApprovalKind.residentChanges, 'Resident changes', 'Details and family members',
            'pending_resident_changes', AppRoutes.pendingResidentChanges, Icons.manage_accounts_rounded),
      if (office)
        const _Row(ApprovalKind.certificates, 'Certificates & NOC', 'NOC and other requests', 'certificates',
            AppRoutes.certificates, Icons.verified_outlined),
      const _Row(ApprovalKind.amenities, 'Amenity bookings', 'Hall and other bookings', 'amenities',
          '${AppRoutes.amenities}?tab=requests', Icons.event_available_rounded),
      if (office)
        const _Row(ApprovalKind.domesticHelp, 'Domestic help', 'New passes', 'domestic_help', AppRoutes.domesticHelp,
            Icons.cleaning_services_rounded),
      // not in the field APK, which has no billing or shifting screens
      if (office && !AppEdition.isField)
        const _Row(ApprovalKind.creditNotes, 'Credit notes', 'Credits to a flat\'s bill', 'maintenance_billing',
            AppRoutes.creditNotes, Icons.receipt_long_rounded),
      if (office && !AppEdition.isField)
        const _Row(ApprovalKind.shifting, 'Shifting requests', 'Move-in and move-out', 'shifting',
            '${AppRoutes.shifting}?tab=waiting', Icons.fire_truck_rounded),
      const _Row(ApprovalKind.attendance, 'Staff attendance', 'Punch in and punch out', 'staff',
          AppRoutes.staffApprovals, Icons.schedule_rounded),
      const _Row(ApprovalKind.leave, 'Staff leave', 'Leave requests', 'staff', AppRoutes.leaveApprovals,
          Icons.beach_access_rounded),
    ].where((r) => granted == null || granted.contains(r.form)).toList();

    final counts = {for (final r in rows) r.kind: ref.watch(approvalCountProvider((r.kind, sid)))};
    final total = counts.values.fold<int>(0, (sum, c) => sum + (c.valueOrNull ?? 0));
    final allKnown = counts.values.every((c) => c.hasValue && !c.hasError);
    final failed = counts.values.any((c) => c.hasError);

    void reload() {
      for (final r in rows) {
        ref.invalidate(approvalCountProvider((r.kind, sid)));
      }
    }

    return AppPage(
      title: 'Approvals',
      body: RefreshIndicator(
        onRefresh: () async => reload(),
        child: ListView(
          physics: const AlwaysScrollableScrollPhysics(),
          padding: const EdgeInsets.all(16),
          children: [
            Text(
              failed
                  ? context.tr('Could not load. Pull down to try again.')
                  : !allKnown
                      ? context.tr('Approvals waiting for you')
                      : total == 0
                          ? context.tr('Nothing waiting for you')
                          : context.trf('{n} waiting for you', {'n': '$total'}),
              style: TextStyle(color: failed ? AppTheme.error : AppTheme.textSecondary),
            ),
            const SizedBox(height: 12),
            for (final (i, r) in rows.indexed)
              Card(
                margin: const EdgeInsets.only(bottom: 10),
                child: ListTile(
                  key: Key('approvals-${r.kind.name}'),
                  minVerticalPadding: 12,
                  leading: AccentBadge(icon: r.icon, accent: kAccents[i % kAccents.length], size: 38),
                  title: Text(context.tr(r.title), style: const TextStyle(fontWeight: FontWeight.w700)),
                  subtitle: Text(context.tr(r.hint)),
                  trailing: Row(mainAxisSize: MainAxisSize.min, children: [
                    _Count(counts[r.kind]!),
                    const Icon(Icons.chevron_right_rounded),
                  ]),
                  onTap: () async {
                    await context.push(r.route, extra: r.route == AppRoutes.staffApprovals ? sid : null);
                    if (context.mounted) reload();
                  },
                ),
              ),
          ],
        ),
      ),
    );
  }
}

class _Count extends StatelessWidget {
  final AsyncValue<int> count;
  const _Count(this.count);

  @override
  Widget build(BuildContext context) {
    if (count.hasError) return Icon(Icons.error_outline_rounded, color: AppTheme.error, size: 20);
    final n = count.valueOrNull;
    if (n == null) {
      return const SizedBox(width: 16, height: 16, child: CircularProgressIndicator(strokeWidth: 2));
    }
    if (n == 0) return Text('0', style: TextStyle(color: AppTheme.textSecondary));
    return Badge(label: Text('$n'), backgroundColor: AppTheme.primary);
  }
}
