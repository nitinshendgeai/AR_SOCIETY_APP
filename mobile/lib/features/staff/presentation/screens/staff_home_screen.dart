import 'package:flutter/material.dart';
import 'package:ar_society_app/features/users/presentation/providers/user_providers.dart' show myFormCodesProvider;
import 'package:ar_society_app/shared/widgets/premium.dart';
import 'package:ar_society_app/core/l10n/app_locale.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:ar_society_app/core/layout/app_shell.dart' show isDesktopLayout;
import 'package:ar_society_app/core/router/app_router.dart' show AppRoutes;
import 'package:ar_society_app/core/theme/app_theme.dart';
import 'package:ar_society_app/features/auth/presentation/providers/auth_provider.dart';
import 'package:ar_society_app/features/staff/presentation/screens/checklist_form_screen.dart' show ChecklistFormsSection;
import 'package:ar_society_app/features/dashboard/gate_panel.dart';
import 'package:ar_society_app/features/staff/domain/entities/staff_entities.dart';
import 'package:ar_society_app/features/staff/presentation/providers/staff_providers.dart';
import 'package:ar_society_app/features/staff/presentation/widgets/staff_widgets.dart';
import 'package:ar_society_app/features/staff/presentation/widgets/daily_checklist_card.dart';
import 'package:ar_society_app/shared/widgets/app_form.dart';

/// Staff home screen — navigation hub for all operational staff modules.
/// Handles async staff-profile resolution: shows loading/error/retry banners
/// and keeps operation cards visually disabled until the staffId is known.
class StaffHomeScreen extends ConsumerWidget {
  const StaffHomeScreen({super.key});

  /// Fixed-height tiles, as many per row as fit: two on a phone, four or
  /// more on a desktop, instead of two tiles stretched hundreds of pixels
  /// tall by an aspect ratio.
  static const _moduleGrid = SliverGridDelegateWithMaxCrossAxisExtent(
    maxCrossAxisExtent: 280,
    mainAxisExtent: 148,
    mainAxisSpacing: 12,
    crossAxisSpacing: 12,
  );

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final user       = ref.watch(currentUserProvider);
    final staffAsync = ref.watch(currentStaffProvider); // AsyncValue<StaffEntity?>
    final staffId    = ref.watch(staffIdProvider);
    final societyId  = user?.societyId;
    final isReady    = staffId != null;
    // Once the lookup has finished without a staff record, the modules
    // aren't "loading" any more — they're unavailable to this account.
    final waiting    = staffAsync.isLoading ? 'Loading…' : 'Needs a staff profile';

    // Sync resolved staff ID into staffIdProvider (side-effect must stay out of FutureProvider)
    ref.listen<AsyncValue<StaffEntity?>>(currentStaffProvider, (_, next) {
      next.whenData((staff) {
        if (staff != null) ref.read(staffIdProvider.notifier).state = staff.id;
      });
    });

    // Role detection for supervisor/manager management section
    final grants = ref.watch(myFormCodesProvider).valueOrNull ?? const <String>[];
    final roles = user?.roles ?? [];
    final isSupervisor = roles.any((r) => r.contains('Supervisor'));
    final isManager = roles.any((r) =>
        r.contains('Manager') || r.contains('Committee'));
    final showManagement = (isSupervisor || isManager || (user?.isAdminOrCommittee ?? false)) && societyId != null;
    // A manager / committee member with no staff record of their own uses
    // this page only to manage the staff: no "My Operations" or missing-
    // profile notice for them.
    final managerOnly = showManagement && !staffAsync.isLoading && staffAsync.valueOrNull == null;

    return AppPage(
      title: context.tr(managerOnly ? 'Staff Management' : 'Staff Portal'),
      actions: [
          // On desktop the account menu in the top bar handles sign-out.
          if (!isDesktopLayout(context))
            IconButton(
              icon: const Icon(Icons.logout_rounded),
              tooltip: 'Sign out',
              onPressed: () => _logout(context, ref),
            ),
        ],
      body: SafeArea(
        child: RefreshIndicator(
          onRefresh: () async => ref.invalidate(currentStaffProvider),
          child: ListView(
            padding: const EdgeInsets.all(20),
            children: [
              // ── Greeting card ─────────────────────────────────────────────
              HeroBanner(
                child: Row(
                  children: [
                    Container(
                      width: 48,
                      height: 48,
                      decoration: BoxDecoration(
                        shape: BoxShape.circle,
                        color: Colors.white.withOpacity(0.18),
                        border: Border.all(color: Colors.white.withOpacity(0.55), width: 1.5),
                      ),
                      child: const Icon(Icons.person_rounded,
                          color: Colors.white, size: 26),
                    ),
                    const SizedBox(width: 14),
                    Expanded(
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Text(
                            context.trf('Hello, {name}', {'name': user?.fullName.split(' ').first ?? context.tr('Staff')}),
                            style: const TextStyle(
                                color: Colors.white,
                                fontSize: 20,
                                letterSpacing: -0.3,
                                fontWeight: FontWeight.w800),
                          ),
                          Text(
                            managerOnly
                                ? (user?.roles.firstOrNull ?? 'Manager')
                                : context.tr(user?.roleLabel ?? 'Staff Member'),
                            style: const TextStyle(
                                color: Colors.white70, fontSize: 13),
                          ),
                        ],
                      ),
                    ),
                  ],
                ),
              ),

              const SizedBox(height: 20),

              // The gate comes first for the guard: who is inside and the four things done all shift.
              if (user != null && user.isSecurity && societyId != null && !managerOnly) ...[
                GatePanel(user: user, societyId: societyId),
                const SizedBox(height: 20),
              ],

              const DailyChecklistCard(),
              if (ref.watch(currentUserProvider)?.societyId case final sid? when sid.isNotEmpty)
                ChecklistFormsSection(societyId: sid),

              if (!managerOnly) ...[
              // ── Profile resolution status ─────────────────────────────────
              _StaffProfileStatus(staffAsync: staffAsync, staffId: staffId),

              // ── My Operations ─────────────────────────────────────────────
              const SectionHeader(title: 'My Operations'),
              const SizedBox(height: 14),
              GridView(
                gridDelegate: _moduleGrid,
                shrinkWrap: true,
                physics: const NeverScrollableScrollPhysics(),
                children: [
                  _ModuleCard(
                    icon: Icons.fingerprint_rounded,
                    label: 'Attendance',
                    subtitle: isReady ? 'Check in / out' : waiting,
                    color: AppTheme.success,
                    disabled: !isReady,
                    onTap: isReady
                        ? () => context.push('/staff/attendance/$staffId')
                        : null,
                  ),
                  _ModuleCard(
                    icon: Icons.assignment_rounded,
                    label: 'My Duties',
                    subtitle: isReady ? 'View & complete' : waiting,
                    color: AppTheme.primary,
                    disabled: !isReady,
                    onTap: isReady
                        ? () => context.push('/staff/duties/$staffId')
                        : null,
                  ),
                  _ModuleCard(
                    icon: Icons.swap_horiz_rounded,
                    label: 'Handover',
                    subtitle: isReady ? 'Create & accept' : waiting,
                    color: AppTheme.warning,
                    disabled: !isReady,
                    onTap: isReady
                        ? () => context.push(
                            '/staff/handover/$staffId',
                            extra: societyId ?? '',
                          )
                        : null,
                  ),
                  // The Gym Trainer keeps the gym's attendance book: it does not depend on a staff profile.
                  if (grants.contains('gym_desk'))
                    _ModuleCard(
                      icon: Icons.fitness_center_rounded,
                      label: 'Gym attendance',
                      subtitle: 'Members in / out',
                      color: AppTheme.success,
                      onTap: () => context.push(AppRoutes.gym),
                    ),
                  // Security staff work the gate: the visitor log and vehicle check are a tap away here, since
                  // this portal is their home.
                  if (user != null && user.isSecurity && societyId != null) ...[
                    if (user.hasService('visitors'))
                      _ModuleCard(
                        icon: Icons.meeting_room_rounded,
                        label: 'Visitor Log',
                        subtitle: 'Check in / out',
                        color: AppTheme.primary,
                        onTap: () => context.push(AppRoutes.visitorsSociety.replaceFirst(':societyId', societyId)),
                      ),
                    if (user.hasService('parking'))
                      _ModuleCard(
                        icon: Icons.local_parking_rounded,
                        label: 'Vehicle Gate',
                        subtitle: 'Check a vehicle',
                        color: AppTheme.secondary,
                        onTap: () => context.push(AppRoutes.parkingGateCheck),
                      ),
                  ],
                ],
              ),

              ],

              // ── Management (supervisors / managers only) ───────────────────
              if (showManagement) ...[
                if (!managerOnly) const SizedBox(height: 24),
                const SectionHeader(title: 'Management'),
                const SizedBox(height: 14),
                GridView(
                  gridDelegate: _moduleGrid,
                  shrinkWrap: true,
                  physics: const NeverScrollableScrollPhysics(),
                  children: [
                    _ModuleCard(
                      icon: Icons.approval_rounded,
                      label: 'Approvals',
                      subtitle: 'Punch-in & out',
                      color: AppTheme.error,
                      onTap: () =>
                          context.push('/staff/approvals', extra: societyId),
                    ),
                    _ModuleCard(
                      icon: Icons.badge_rounded,
                      label: 'My Staff',
                      subtitle: 'View team',
                      color: AppTheme.secondary,
                      onTap: () => context.push('/staff/list'),
                    ),
                    _ModuleCard(
                      icon: Icons.assignment_turned_in_rounded,
                      label: 'Assign Duty',
                      subtitle: 'To staff member',
                      color: AppTheme.primary,
                      onTap: () => context.push(
                        '/staff/assign-duty',
                        extra: {'societyId': societyId},
                      ),
                    ),
                    if (isManager)
                      _ModuleCard(
                        icon: Icons.report_problem_rounded,
                        label: 'Complaints',
                        subtitle: 'Assign to dept',
                        color: AppTheme.warning,
                        onTap: () => context.push('/complaints'),
                      ),
                    if (isManager)
                      _ModuleCard(
                        icon: Icons.edit_note_rounded,
                        label: 'Corrections',
                        subtitle: 'Attendance fixes',
                        color: AppTheme.secondary,
                        onTap: () => context.push(
                          '/staff/attendance-corrections',
                          extra: societyId,
                        ),
                      ),
                  ],
                ),
              ],

              const SizedBox(height: 20),
            ],
          ),
        ),
      ),
    );
  }

  void _logout(BuildContext context, WidgetRef ref) {
    showDialog(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('Sign out?'),
        content: const Text('You will be returned to the login screen.'),
        actions: [
          TextButton(
              onPressed: () => Navigator.pop(ctx),
              child: const Text('Cancel')),
          ElevatedButton(
            style: ElevatedButton.styleFrom(backgroundColor: AppTheme.error),
            onPressed: () {
              Navigator.pop(ctx);
              ref.read(authProvider.notifier).logout();
            },
            child: const Text('Sign out'),
          ),
        ],
      ),
    );
  }
}

// ── Staff profile resolution banner ──────────────────────────────────────────

/// Shows a contextual banner while the staff profile is loading, errored, or
/// not found. Disappears once the staffId is successfully resolved.
class _StaffProfileStatus extends ConsumerWidget {
  final AsyncValue<StaffEntity?> staffAsync;
  final String? staffId;

  const _StaffProfileStatus({
    required this.staffAsync,
    required this.staffId,
  });

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    if (staffId != null) return const SizedBox.shrink();

    final Color color;
    final IconData icon;
    final String title;
    final String subtitle;
    final Widget? trailing;

    if (staffAsync.isLoading) {
      color    = AppTheme.primary;
      icon     = Icons.sync_rounded;
      title    = 'Loading your staff profile…';
      subtitle = 'Operational modules will be ready in a moment.';
      trailing = SizedBox(
        width: 18,
        height: 18,
        child: CircularProgressIndicator(strokeWidth: 2, color: AppTheme.primary),
      );
    } else if (staffAsync.hasError) {
      color    = AppTheme.error;
      icon     = Icons.error_outline_rounded;
      title    = 'Could not load staff profile';
      subtitle = 'Check your connection, then pull down to retry.';
      trailing = TextButton(
        onPressed: () => ref.invalidate(currentStaffProvider),
        style: TextButton.styleFrom(
          foregroundColor: AppTheme.primary,
          padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 6),
        ),
        child: Text(context.tr('Retry'), style: const TextStyle(fontSize: 12)),
      );
    } else {
      // Resolved but staff returned null — no staff record linked to this user
      color    = AppTheme.warning;
      icon     = Icons.person_off_rounded;
      title    = 'No staff profile linked';
      subtitle = 'Ask your administrator to link your account to a staff record.';
      trailing = null;
    }

    return Padding(
      padding: const EdgeInsets.only(bottom: 20),
      child: Container(
        padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 12),
        decoration: BoxDecoration(
          color: color.withOpacity(0.08),
          borderRadius: BorderRadius.circular(AppTheme.radiusM),
          border: Border.all(color: color.withOpacity(0.3)),
        ),
        child: Row(
          children: [
            Icon(icon, color: color, size: 18),
            const SizedBox(width: 10),
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(context.tr(title),
                      style: TextStyle(
                          fontWeight: FontWeight.w600,
                          fontSize: 13,
                          color: color)),
                  const SizedBox(height: 2),
                  Text(context.tr(subtitle),
                      style: TextStyle(
                          fontSize: 11, color: AppTheme.textSecondary)),
                ],
              ),
            ),
            if (trailing != null) ...[const SizedBox(width: 8), trailing],
          ],
        ),
      ),
    );
  }
}

// ── Module card ───────────────────────────────────────────────────────────────

class _ModuleCard extends StatelessWidget {
  final IconData icon;
  final String label;
  final String subtitle;
  final Color color;
  final VoidCallback? onTap;
  final bool disabled;

  const _ModuleCard({
    required this.icon,
    required this.label,
    required this.subtitle,
    required this.color,
    this.onTap,
    this.disabled = false,
  });

  @override
  Widget build(BuildContext context) {
    return GestureDetector(
      onTap: disabled ? null : onTap,
      child: AnimatedOpacity(
        duration: const Duration(milliseconds: 250),
        opacity: disabled ? 0.45 : 1.0,
        child: Container(
          padding: const EdgeInsets.all(16),
          decoration: BoxDecoration(
            color: AppTheme.cardBg,
            borderRadius: BorderRadius.circular(AppTheme.radiusL),
            boxShadow: AppTheme.cardShadow,
          ),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              AccentBadge(icon: icon, accent: accentFor(label), size: 44),
              const Spacer(),
              Text(context.tr(label),
                  style: TextStyle(
                      fontWeight: FontWeight.w700,
                      fontSize: 14,
                      color: AppTheme.textPrimary)),
              const SizedBox(height: 2),
              Text(context.tr(subtitle),
                  style: TextStyle(
                      fontSize: 11, color: AppTheme.textSecondary)),
            ],
          ),
        ),
      ),
    );
  }
}
