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

/// Open the parking billing form: everything parking adds to the monthly maintenance bill, in one place.
Future<void> showParkingBillingSheet(BuildContext context, String societyId) =>
    showAppSheet(context: context, builder: (_) => ParkingBillingSheet(societyId: societyId));

const _modes = [
  ('actual', 'Actual expenses of each cycle'),
  ('monthly', 'Fixed monthly total (shared over the slots)'),
  ('per_slot', 'Fixed amount per slot per month'),
];

class _ItemState {
  final ParkingCostItem item;
  bool enabled;
  String mode;
  final TextEditingController amount;
  _ItemState(this.item)
      : enabled = item.enabled,
        mode = item.mode,
        amount = TextEditingController(text: item.amount ?? '');
}

class ParkingBillingSheet extends ConsumerStatefulWidget {
  final String societyId;
  const ParkingBillingSheet({super.key, required this.societyId});

  @override
  ConsumerState<ParkingBillingSheet> createState() => _ParkingBillingSheetState();
}

class _ParkingBillingSheetState extends ConsumerState<ParkingBillingSheet> {
  bool _seeded = false;
  bool _saving = false;
  String? _zoneId;
  final _carCtrl = TextEditingController();
  final _bikeCtrl = TextEditingController();
  final List<_ItemState> _items = [];

  @override
  void dispose() {
    _carCtrl.dispose();
    _bikeCtrl.dispose();
    for (final i in _items) {
      i.amount.dispose();
    }
    super.dispose();
  }

  void _seed(ParkingSetup s) {
    _seeded = true;
    _zoneId = s.zoneId ?? (s.zones.length == 1 ? s.zones.first.id : null);
    _carCtrl.text = s.carRate ?? '';
    _bikeCtrl.text = s.bikeRate ?? '';
    _items.addAll(s.items.map(_ItemState.new));
  }

  Future<void> _save() async {
    if (_zoneId == null) {
      AppToast.error(context, 'Choose the parking zone first');
      return;
    }
    for (final i in _items) {
      final amount = double.tryParse(i.amount.text.trim()) ?? 0;
      if (i.enabled && i.mode != 'actual' && amount <= 0) {
        AppToast.error(context, 'Enter the amount for ${i.item.label}');
        return;
      }
    }
    String? text(TextEditingController c) => c.text.trim().isEmpty ? null : c.text.trim();
    setState(() => _saving = true);
    try {
      await ref.read(maintenanceBillingApiProvider).saveParkingSetup(widget.societyId, {
        'zone_id': _zoneId,
        'car_rate': text(_carCtrl),
        'bike_rate': text(_bikeCtrl),
        'items': [
          for (final i in _items)
            {
              'code': i.item.code,
              'enabled': i.enabled,
              'mode': i.mode,
              'amount': i.mode == 'actual' ? null : text(i.amount),
            }
        ],
      });
      ref.invalidate(chargeHeadsProvider(widget.societyId));
      ref.invalidate(parkingSetupProvider(widget.societyId));
      if (mounted) {
        AppToast.success(context, 'Parking billing saved: the next cycle adds it to maintenance');
        Navigator.pop(context);
      }
    } catch (e) {
      if (mounted) showErrorToast(context, e);
    } finally {
      if (mounted) setState(() => _saving = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final async = ref.watch(parkingSetupProvider(widget.societyId));
    return AppSheetFrame(
      title: 'Parking billing',
      subtitle: 'Billed to flats that own a four-wheeler slot in the zone, per slot. Saved once, '
          'then every monthly cycle adds it to the maintenance bill.',
      child: async.when(
        loading: () => const Padding(padding: EdgeInsets.all(24), child: AppLoader()),
        error: (e, _) => Text(friendlyErrorMessage(e), style: TextStyle(color: AppTheme.error)),
        data: (s) {
          if (!_seeded) _seed(s);
          if (s.zones.isEmpty) {
            return Text('Add a parking zone (for example Tower) under Parking first.',
                style: TextStyle(color: AppTheme.textSecondary));
          }
          return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
            FormFieldBox(
              label: 'Parking zone (four-wheeler slots)',
              required: true,
              child: DropdownButtonFormField<String>(
                key: ValueKey('zone-$_zoneId'),
                initialValue: s.zones.any((z) => z.id == _zoneId) ? _zoneId : null,
                isExpanded: true,
                items: [for (final z in s.zones) DropdownMenuItem(value: z.id, child: Text(z.name))],
                onChanged: (v) => setState(() => _zoneId = v),
              ),
            ),
            const SizedBox(height: 14),
            FormFieldBox(
              label: 'Fixed car parking charge per slot per month (₹)',
              child: TextField(
                controller: _carCtrl,
                keyboardType: const TextInputType.numberWithOptions(decimal: true),
                decoration: const InputDecoration(prefixText: '₹ '),
              ),
            ),
            const SizedBox(height: 14),
            FormFieldBox(
              label: 'Bike charge per flat per month (₹)',
              child: TextField(
                controller: _bikeCtrl,
                keyboardType: const TextInputType.numberWithOptions(decimal: true),
                decoration: const InputDecoration(
                  prefixText: '₹ ',
                  helperText: 'Only the primary bike is allowed in, so this is charged once per flat with a bike',
                ),
              ),
            ),
            const SizedBox(height: 18),
            const Text('Shared parking costs', style: TextStyle(fontWeight: FontWeight.w700)),
            const SizedBox(height: 4),
            Text('Each cost is shared equally per slot among the owners; a flat with two slots pays two shares.',
                style: TextStyle(fontSize: 12, color: AppTheme.textSecondary)),
            for (final i in _items) _itemCard(i),
            const SizedBox(height: 16),
            ElevatedButton(
              onPressed: _saving ? null : _save,
              child: _saving
                  ? const SizedBox(width: 20, height: 20, child: CircularProgressIndicator(strokeWidth: 2))
                  : const Text('Save parking billing'),
            ),
          ]);
        },
      ),
    );
  }

  Widget _itemCard(_ItemState i) {
    return Card(
      key: ValueKey('parking-cost-${i.item.code}'),
      margin: const EdgeInsets.only(top: 10),
      child: Padding(
        padding: const EdgeInsets.fromLTRB(12, 4, 12, 12),
        child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          SwitchListTile(
            contentPadding: EdgeInsets.zero,
            title: Text(i.item.label, style: const TextStyle(fontWeight: FontWeight.w600)),
            value: i.enabled,
            onChanged: (v) => setState(() => i.enabled = v),
          ),
          if (i.enabled) ...[
            DropdownButtonFormField<String>(
              key: ValueKey('mode-${i.item.code}-${i.mode}'),
              initialValue: i.mode,
              isExpanded: true,
              items: [for (final m in _modes) DropdownMenuItem(value: m.$1, child: Text(m.$2))],
              onChanged: (v) => setState(() => i.mode = v ?? i.mode),
            ),
            if (i.mode == 'actual') ...[
              const SizedBox(height: 6),
              Text(
                i.item.ledgersLinked == 0
                    ? 'No expense ledger is linked to this cost yet: link one in Accounts, or nothing is billed.'
                    : 'Bills the approved expenses dated inside each cycle (${i.item.ledgersLinked} linked ledger'
                        '${i.item.ledgersLinked == 1 ? '' : 's'}).',
                style: TextStyle(
                    fontSize: 12, color: i.item.ledgersLinked == 0 ? AppTheme.warning : AppTheme.textSecondary),
              ),
            ] else ...[
              const SizedBox(height: 10),
              TextField(
                controller: i.amount,
                keyboardType: const TextInputType.numberWithOptions(decimal: true),
                decoration: InputDecoration(
                  prefixText: '₹ ',
                  labelText: i.mode == 'monthly' ? 'Total per month' : 'Per slot per month',
                ),
              ),
            ],
          ],
        ]),
      ),
    );
  }
}
