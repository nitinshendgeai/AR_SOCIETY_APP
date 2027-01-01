import 'package:ar_society_app/features/shifting/presentation/widgets/shifting_widgets.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:ar_society_app/core/theme/app_theme.dart';
import 'package:ar_society_app/features/resident_master/data/models/resident_master_models.dart';
import 'package:ar_society_app/features/resident_master/presentation/providers/resident_master_providers.dart';
import 'package:ar_society_app/features/resident_master/presentation/widgets/resident_master_widgets.dart';
import 'package:ar_society_app/features/society_structure/presentation/providers/structure_providers.dart';
import 'package:ar_society_app/shared/widgets/app_form.dart';
import 'package:ar_society_app/shared/widgets/app_widgets.dart';
import 'package:ar_society_app/core/layout/app_sheet.dart';

// ── Canonical occupancy move-in / move-out actions ──────────────────────────
//
// These are the ONLY UI entry points that change Flat.occupancy_status —
// they always call the /occupancy/* endpoints via OccupancyService, never a
// direct Flat PATCH (see Phase M1.3 §5 / M1.4 §5: the Flat Edit form's
// occupancy_status control has been removed for exactly this reason).

Future<void> showResidentMoveInSheet(BuildContext context, WidgetRef ref, {required ResidentModel resident}) {
  return _showMoveSheet(
    context, ref,
    flatId: resident.flatId,
    title: 'Move In — ${resident.fullName}',
    confirmLabel: 'Confirm Move In',
    confirmColor: AppTheme.success,
    onConfirm: (date) => ref.read(occupancyActionProvider.notifier)
        .residentMoveIn(resident.flatId, resident.id, date),
    onSettled: () {
      ref.invalidate(residentDetailProvider(resident.id));
      ref.invalidate(flatHistoryProvider(resident.flatId));
      ref.read(flatsBySocietyProvider.notifier).refresh();
    },
  );
}

Future<void> showResidentMoveOutSheet(BuildContext context, WidgetRef ref, {required ResidentModel resident}) {
  return _showMoveSheet(
    context, ref,
    flatId: resident.flatId,
    title: 'Move Out — ${resident.fullName}',
    confirmLabel: 'Confirm Move Out',
    confirmColor: AppTheme.error,
    warning: 'This deactivates the resident record and unassigns their vehicles from this flat.',
    onConfirm: (date) => ref.read(occupancyActionProvider.notifier)
        .residentMoveOut(resident.flatId, resident.id, date),
    onSettled: () {
      ref.invalidate(residentDetailProvider(resident.id));
      ref.invalidate(residentsByFlatProvider(resident.flatId));
      ref.invalidate(flatHistoryProvider(resident.flatId));
      ref.invalidate(vehiclesByFlatProvider(resident.flatId));
      ref.read(flatsBySocietyProvider.notifier).refresh();
    },
  );
}

Future<void> showTenantMoveInSheet(BuildContext context, WidgetRef ref, {required TenantModel tenant}) {
  return _showMoveSheet(
    context, ref,
    flatId: tenant.flatId,
    title: 'Move In — ${tenant.fullName}',
    confirmLabel: 'Confirm Move In',
    confirmColor: AppTheme.success,
    warning: tenant.agreementStartDate != null
        ? 'This will also activate the agreement on file for this tenant.'
        : null,
    onConfirm: (date) => ref.read(occupancyActionProvider.notifier)
        .tenantMoveIn(tenant.flatId, tenant.id, date),
    onSettled: () {
      ref.invalidate(tenantDetailProvider(tenant.id));
      ref.invalidate(tenantAgreementsProvider(tenant.id));
      ref.invalidate(flatHistoryProvider(tenant.flatId));
      ref.read(flatsBySocietyProvider.notifier).refresh();
    },
  );
}

Future<void> showTenantMoveOutSheet(BuildContext context, WidgetRef ref, {required TenantModel tenant}) {
  return _showMoveSheet(
    context, ref,
    flatId: tenant.flatId,
    title: 'Move Out — ${tenant.fullName}',
    confirmLabel: 'Confirm Move Out',
    confirmColor: AppTheme.error,
    warning: 'This deactivates the tenant, terminates their active agreement, and unassigns their vehicles.',
    onConfirm: (date) => ref.read(occupancyActionProvider.notifier)
        .tenantMoveOut(tenant.flatId, tenant.id, date),
    onSettled: () {
      ref.invalidate(tenantDetailProvider(tenant.id));
      ref.invalidate(tenantAgreementsProvider(tenant.id));
      ref.invalidate(flatHistoryProvider(tenant.flatId));
      ref.invalidate(vehiclesByFlatProvider(tenant.flatId));
      ref.read(flatsBySocietyProvider.notifier).refresh();
    },
  );
}

Future<void> _showMoveSheet(
  BuildContext context,
  WidgetRef ref, {
  required String flatId,
  required String title,
  required String confirmLabel,
  required Color confirmColor,
  required Future<void> Function(String date) onConfirm,
  required VoidCallback onSettled,
  String? warning,
}) {
  return showAppSheet(
    context: context,
    constraints: const BoxConstraints(maxWidth: 480),
    builder: (ctx) => _MoveSheetBody(
      flatId: flatId,
      title: title,
      confirmLabel: confirmLabel,
      confirmColor: confirmColor,
      warning: warning,
      onConfirm: onConfirm,
      onSettled: onSettled,
    ),
  );
}

class _MoveSheetBody extends ConsumerStatefulWidget {
  final String flatId;
  final String title;
  final String confirmLabel;
  final Color confirmColor;
  final String? warning;
  final Future<void> Function(String date) onConfirm;
  final VoidCallback onSettled;

  const _MoveSheetBody({
    required this.flatId,
    required this.title,
    required this.confirmLabel,
    required this.confirmColor,
    this.warning,
    required this.onConfirm,
    required this.onSettled,
  });

  @override
  ConsumerState<_MoveSheetBody> createState() => _MoveSheetBodyState();
}

class _MoveSheetBodyState extends ConsumerState<_MoveSheetBody> {
  DateTime _date = DateTime.now();
  bool _submitting = false;
  String? _error;

  String get _dateStr =>
      '${_date.year}-${_date.month.toString().padLeft(2, '0')}-${_date.day.toString().padLeft(2, '0')}';

  Future<void> _pickDate() async {
    final picked = await showDatePicker(
      context: context,
      initialDate: _date,
      firstDate: DateTime(2000),
      lastDate: DateTime.now(),
    );
    if (picked != null) setState(() => _date = picked);
  }

  Future<void> _submit() async {
    setState(() { _submitting = true; _error = null; });
    await widget.onConfirm(_dateStr);
    if (!mounted) return;
    final state = ref.read(occupancyActionProvider);
    if (state is OccupancyActionSuccess) {
      widget.onSettled();
      ref.read(occupancyActionProvider.notifier).reset();
      Navigator.of(context).pop();
      ScaffoldMessenger.of(context).showSnackBar(SnackBar(
        content: Text(state.message), backgroundColor: AppTheme.success,
        behavior: SnackBarBehavior.floating,
      ));
    } else if (state is OccupancyActionError) {
      setState(() { _submitting = false; _error = rmFriendlyError(state.message); });
    } else {
      setState(() => _submitting = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    return AppSheetFrame(
      title: widget.title,
      child: Column(
        mainAxisSize: MainAxisSize.min,
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          if (widget.warning != null) ...[
            AppErrorBanner(message: widget.warning!),
            const SizedBox(height: 12),
          ],
          // A warning only: a move is never held back for an unpaid charge.
          ShiftingUnpaidNotice(flatId: widget.flatId),
          FormFieldBox(
            label: 'Effective date',
            child: FormDateField(
              value: _date,
              hint: 'Select date',
              format: (d) => '${d.day}/${d.month}/${d.year}',
              onTap: _pickDate,
            ),
          ),
          if (_error != null) ...[
            const SizedBox(height: 12),
            AppErrorBanner(message: _error!),
          ],
          const SizedBox(height: 22),
          AppPrimaryButton(
            label: widget.confirmLabel,
            isLoading: _submitting,
            onPressed: _submit,
          ),
        ],
      ),
    );
  }
}
