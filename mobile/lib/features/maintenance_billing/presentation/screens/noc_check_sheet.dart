import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:ar_society_app/core/api/api_client.dart';
import 'package:ar_society_app/core/l10n/app_locale.dart';
import 'package:ar_society_app/core/layout/app_sheet.dart';
import 'package:ar_society_app/core/motion/loading.dart';
import 'package:ar_society_app/core/theme/app_theme.dart';
import 'package:ar_society_app/features/maintenance_billing/presentation/providers/maintenance_billing_providers.dart';
import 'package:ar_society_app/features/maintenance_billing/presentation/screens/maintenance_bill_detail_screen.dart';
import 'package:ar_society_app/features/maintenance_billing/presentation/widgets/billing_sheet_frame.dart';

final nocCheckProvider = FutureProvider.autoDispose.family<Map<String, dynamic>, String>(
  (ref, societyId) => ref.watch(maintenanceBillingApiProvider).nonOccupancyCheck(societyId),
);

void showNocCheckSheet(BuildContext context, String societyId) => showAppSheet(
      context: context,
      panelWidth: 640,
      builder: (_) => _NocCheckSheet(societyId: societyId),
    );

/// Read only: each let-out flat with the reason its latest bill has, or has no, non-occupancy charge.
class _NocCheckSheet extends ConsumerStatefulWidget {
  final String societyId;
  const _NocCheckSheet({required this.societyId});

  @override
  ConsumerState<_NocCheckSheet> createState() => _NocCheckSheetState();
}

class _NocCheckSheetState extends ConsumerState<_NocCheckSheet> {
  String _search = '';

  Future<void> _openBill(String billId) async {
    await Navigator.push(context, MaterialPageRoute(
      builder: (_) => MaintenanceBillDetailScreen(billId: billId, societyId: widget.societyId, canManage: true),
    ));
    if (mounted) ref.invalidate(nocCheckProvider(widget.societyId));
  }

  @override
  Widget build(BuildContext context) {
    final async = ref.watch(nocCheckProvider(widget.societyId));
    return BillingSheetFrame(
      title: context.tr('NOC check'),
      child: async.when(
        loading: () => const AppLoader(),
        error: (e, _) => Text(friendlyErrorMessage(e), style: TextStyle(color: AppTheme.error)),
        data: (data) {
          final all = [for (final r in data['rows'] as List) Map<String, dynamic>.from(r as Map)];
          final needle = _search.toLowerCase().replaceAll(RegExp(r'[^a-z0-9]'), '');
          final rows = all
              .where((r) => '${r['flat']}${r['tenant'] ?? ''}'.toLowerCase().replaceAll(RegExp(r'[^a-z0-9]'), '').contains(needle))
              .toList();
          final missing = all.where((r) => r['ok'] != true).length;
          return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
            Text(context.trf('Rate in Rules: {pct}% · Rented flats: {total} · Without the charge: {missing}',
                {'pct': '${data['percentage']}', 'total': '${all.length}', 'missing': '$missing'})),
            const SizedBox(height: 4),
            Text(context.tr('A rented flat that is not listed has no tenant record.'),
                style: TextStyle(fontSize: 12, color: AppTheme.textSecondary)),
            const SizedBox(height: 12),
            TextField(
              key: const ValueKey('noc-search'),
              onChanged: (v) => setState(() => _search = v.trim()),
              decoration: InputDecoration(prefixIcon: const Icon(Icons.search_rounded), hintText: context.tr('Search')),
            ),
            const SizedBox(height: 12),
            for (final r in rows)
              Card(
                margin: const EdgeInsets.only(bottom: 8),
                clipBehavior: Clip.antiAlias,
                child: ListTile(
                  onTap: r['bill_id'] == null ? null : () => _openBill(r['bill_id'] as String),
                  leading: Icon(r['ok'] == true ? Icons.check_circle_rounded : Icons.error_outline_rounded,
                      color: r['ok'] == true ? AppTheme.success : AppTheme.error),
                  title: Text('${r['flat']}${r['tenant'] == null ? '' : ' · ${r['tenant']}'}',
                      style: const TextStyle(fontWeight: FontWeight.w600)),
                  subtitle: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                    Text(context.tr(r['reason'] as String)),
                    if (r['invoice_number'] != null)
                      Text(
                        context.trf('Bill {invoice} ({status}) made {made} · Service charges ₹{service} · NOC ₹{noc}', {
                          'invoice': '${r['invoice_number']}',
                          'status': '${r['bill_status']}',
                          'made': '${r['bill_made']}',
                          'service': '${r['service_charges']}',
                          'noc': '${r['noc_amount']}',
                        }),
                        style: TextStyle(fontSize: 12, color: AppTheme.textSecondary),
                      ),
                    if (r['tenant_added'] != null)
                      Text(
                        context.trf('Tenant added {added} · Moved in {moved}',
                            {'added': '${r['tenant_added']}', 'moved': '${r['move_in_date'] ?? '—'}'}),
                        style: TextStyle(fontSize: 12, color: AppTheme.textSecondary),
                      ),
                  ]),
                ),
              ),
          ]);
        },
      ),
    );
  }
}
