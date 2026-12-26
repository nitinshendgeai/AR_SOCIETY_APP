import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:ar_society_app/core/l10n/app_locale.dart';
import 'package:ar_society_app/core/motion/loading.dart';
import 'package:ar_society_app/features/parking/domain/entities/parking_entities.dart';
import 'package:ar_society_app/features/parking/presentation/providers/parking_providers.dart';
import 'package:ar_society_app/features/resident_master/presentation/providers/resident_master_providers.dart';
import 'package:ar_society_app/features/society_structure/presentation/providers/structure_providers.dart';
import 'package:ar_society_app/shared/widgets/app_form.dart';
import 'package:ar_society_app/shared/widgets/app_widgets.dart';

/// Correct an active allocation: its flat, vehicle, slot or monthly charge. Starts filled with what it has now.
class EditAllocationSheet extends ConsumerStatefulWidget {
  final ParkingAllocationEntity allocation;
  final String societyId;
  const EditAllocationSheet({super.key, required this.allocation, required this.societyId});

  @override
  ConsumerState<EditAllocationSheet> createState() => _EditAllocationSheetState();
}

class _EditAllocationSheetState extends ConsumerState<EditAllocationSheet> {
  late String? _flatId = widget.allocation.flatId;
  late String? _vehicleId = widget.allocation.vehicleId;
  late String _slotId = widget.allocation.slotId;
  late final _chargeCtrl = TextEditingController(text: widget.allocation.monthlyCharge?.toString() ?? '');

  @override
  void dispose() {
    _chargeCtrl.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final a = widget.allocation;
    final flats = ref.watch(flatsBySocietyProvider).valueOrNull;
    final free = ref.watch(parkingAvailableSlotsProvider(widget.societyId)).valueOrNull;
    final vehicles = _flatId == null ? null : ref.watch(vehiclesByFlatProvider(_flatId!)).valueOrNull;
    if (flats == null || free == null || (_flatId != null && vehicles == null)) {
      return AppSheetFrame(title: context.tr('Edit allocation'), child: const AppLoader());
    }

    // The slot and vehicle held now are choices too, though the slot is not "available".
    final slots = <String, String>{
      a.slotId: a.slotNumber ?? '—',
      for (final s in free) s.id: s.slotNumber,
    };
    final cars = <String, String>{
      if (_flatId == a.flatId && a.vehicleId != null) a.vehicleId!: a.vehicleNumber ?? '—',
      for (final v in vehicles ?? const []) v.id: v.vehicleNumber,
    };

    return AppSheetFrame(
      title: context.tr('Edit allocation'),
      child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        FormFieldBox(
          label: 'Flat',
          child: DropdownButtonFormField<String>(
            key: const Key('edit-flat'),
            value: flats.any((f) => f.id == _flatId) ? _flatId : null,
            decoration: const InputDecoration(),
            items: [
              for (final f in flats) DropdownMenuItem(value: f.id, child: Text('${f.wingName ?? ''} — ${f.flatNumber}')),
            ],
            onChanged: (v) => setState(() {
              _flatId = v;
              _vehicleId = v == a.flatId ? a.vehicleId : null; // a vehicle belongs to its flat
            }),
          ),
        ),
        const SizedBox(height: 12),
        FormFieldBox(
          label: 'Vehicle (optional)',
          child: DropdownButtonFormField<String?>(
            key: ValueKey('edit-vehicle-$_flatId'),
            value: cars.containsKey(_vehicleId) ? _vehicleId : null,
            decoration: const InputDecoration(),
            items: [
              DropdownMenuItem<String?>(value: null, child: Text(context.tr('No vehicle'))),
              for (final e in cars.entries) DropdownMenuItem<String?>(value: e.key, child: Text(e.value)),
            ],
            onChanged: (v) => setState(() => _vehicleId = v),
          ),
        ),
        const SizedBox(height: 12),
        FormFieldBox(
          label: 'Slot',
          child: DropdownButtonFormField<String>(
            key: const Key('edit-slot'),
            value: _slotId,
            decoration: const InputDecoration(),
            items: [for (final e in slots.entries) DropdownMenuItem(value: e.key, child: Text(e.value))],
            onChanged: (v) => setState(() => _slotId = v ?? _slotId),
          ),
        ),
        const SizedBox(height: 12),
        FormFieldBox(
          label: 'Monthly charge (optional)',
          child: TextField(
            key: const Key('edit-charge'),
            controller: _chargeCtrl,
            keyboardType: TextInputType.number,
            decoration: const InputDecoration(),
          ),
        ),
        const SizedBox(height: 20),
        AppPrimaryButton(
          label: context.tr('Save'),
          onPressed: () {
            ref.read(parkingManagementProvider.notifier).updateAllocation(a.id, widget.societyId,
                slotId: _slotId,
                flatId: _flatId,
                vehicleId: _vehicleId,
                monthlyCharge: int.tryParse(_chargeCtrl.text.trim()));
            Navigator.pop(context);
          },
        ),
      ]),
    );
  }
}
