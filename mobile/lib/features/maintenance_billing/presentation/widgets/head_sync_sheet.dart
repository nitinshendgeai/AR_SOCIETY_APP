import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:ar_society_app/core/api/api_client.dart';
import 'package:ar_society_app/core/layout/app_sheet.dart';
import 'package:ar_society_app/core/motion/loading.dart';
import 'package:ar_society_app/core/theme/app_theme.dart';
import 'package:ar_society_app/features/maintenance_billing/data/maintenance_billing_api.dart';
import 'package:ar_society_app/features/maintenance_billing/presentation/providers/maintenance_billing_providers.dart';
import 'package:ar_society_app/shared/widgets/app_form.dart';
import 'package:ar_society_app/shared/widgets/app_widgets.dart';

/// Open "Update charge heads": the charge heads that bill something other than their element's default, each with what
/// it bills now and what it would bill after; tick the ones to bring back to the default.
Future<void> showHeadSyncSheet(BuildContext context, String societyId) =>
    showAppSheet(context: context, builder: (_) => HeadSyncSheet(societyId: societyId));

class HeadSyncSheet extends ConsumerStatefulWidget {
  final String societyId;
  const HeadSyncSheet({super.key, required this.societyId});

  @override
  ConsumerState<HeadSyncSheet> createState() => _HeadSyncSheetState();
}

class _HeadSyncSheetState extends ConsumerState<HeadSyncSheet> {
  final Set<String> _picked = {};
  bool _seeded = false;
  bool _saving = false;

  Future<void> _apply() async {
    setState(() => _saving = true);
    try {
      final r = await ref.read(maintenanceBillingApiProvider).applyHeadSync(widget.societyId, _picked.toList());
      ref.invalidate(chargeHeadsProvider(widget.societyId));
      ref.invalidate(maintenanceElementsProvider((societyId: widget.societyId, includeInactive: true)));
      ref.invalidate(maintenanceElementsProvider((societyId: widget.societyId, includeInactive: false)));
      if (!mounted) return;
      final skipped = r.skipped.isEmpty ? '' : ' · ${r.skipped.length} left alone: ${r.skipped.first}';
      AppToast.success(context, '${r.changed} charge head(s) now bill the element default$skipped');
      Navigator.pop(context);
    } catch (e) {
      if (mounted) showErrorToast(context, e);
    } finally {
      if (mounted) setState(() => _saving = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final async = ref.watch(headSyncPreviewProvider(widget.societyId));
    return AppSheetFrame(
      title: 'Update charge heads',
      subtitle: 'Brings charge heads back to the calculation their element is set to. '
          'Only future bills change; bills already generated keep their lines.',
      child: async.when(
        loading: () => const Padding(padding: EdgeInsets.all(24), child: AppLoader()),
        error: (e, _) => Text(friendlyErrorMessage(e), style: TextStyle(color: AppTheme.error)),
        data: (rows) {
          if (!_seeded) {
            _seeded = true;
            _picked.addAll(rows.map((r) => r.headId));
          }
          if (rows.isEmpty) {
            return Text('Every charge head already bills its element\'s default.',
                style: TextStyle(color: AppTheme.textSecondary));
          }
          return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
            for (final r in rows)
              CheckboxListTile(
                key: ValueKey('sync-${r.headId}'),
                contentPadding: EdgeInsets.zero,
                controlAffinity: ListTileControlAffinity.leading,
                value: _picked.contains(r.headId),
                onChanged: (v) => setState(() => v == true ? _picked.add(r.headId) : _picked.remove(r.headId)),
                title: Text(r.headName, style: const TextStyle(fontWeight: FontWeight.w600)),
                subtitle: Text('Bills ${r.fromLabel}\nElement default: ${r.toLabel}'),
                isThreeLine: true,
              ),
            const SizedBox(height: 4),
            Text(
              'Heads billed from actual expenses, heads tied to a parking zone and elements with no default amount '
              'are never changed here.',
              style: TextStyle(fontSize: 12, color: AppTheme.textSecondary),
            ),
            const SizedBox(height: 16),
            ElevatedButton(
              onPressed: _saving || _picked.isEmpty ? null : _apply,
              child: _saving
                  ? const SizedBox(width: 20, height: 20, child: CircularProgressIndicator(strokeWidth: 2))
                  : Text(_picked.isEmpty ? 'Nothing selected' : 'Update ${_picked.length} charge head(s)'),
            ),
          ]);
        },
      ),
    );
  }
}
