import 'package:flutter/material.dart';
import 'package:ar_society_app/core/motion/loading.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:ar_society_app/core/theme/app_theme.dart';
import 'package:ar_society_app/core/layout/app_shell.dart' show isDesktopLayout;
import 'package:ar_society_app/shared/widgets/app_data_table.dart' show HeaderActionButton;
import 'package:ar_society_app/features/auth/presentation/providers/auth_provider.dart';
import 'package:ar_society_app/features/parking/domain/entities/parking_entities.dart';
import 'package:ar_society_app/features/parking/presentation/providers/parking_providers.dart';
import 'package:ar_society_app/features/parking/presentation/screens/parking_rent_tab.dart';
import 'package:ar_society_app/features/parking/presentation/screens/parking_violations_tab.dart';
import 'package:ar_society_app/features/parking/presentation/screens/vehicle_report_tab.dart';
import 'package:ar_society_app/features/parking/presentation/widgets/edit_allocation_sheet.dart';
import 'package:ar_society_app/core/l10n/app_locale.dart';
import 'package:ar_society_app/features/resident_master/data/models/resident_master_models.dart';
import 'package:ar_society_app/features/resident_master/presentation/providers/resident_master_providers.dart';
import 'package:ar_society_app/features/society_structure/data/models/structure_models.dart';
import 'package:ar_society_app/features/society_structure/presentation/providers/structure_providers.dart';
import 'package:ar_society_app/features/staff/presentation/widgets/staff_widgets.dart';
import 'package:ar_society_app/shared/widgets/app_widgets.dart';
import 'package:ar_society_app/core/layout/app_sheet.dart';
import 'package:ar_society_app/shared/widgets/app_form.dart';
import 'package:ar_society_app/shared/widgets/confirm_remove.dart';

/// Admin/Committee screen for the parking setup that gate validation
/// depends on: define zones and slots, then allocate a slot to a specific
/// resident/tenant vehicle (permanent "alloted" parking, or "rented" when a
/// monthly charge is set). Only a vehicle with an active allocation here
/// (or a formal one is not required if Vehicle.parking_slot is set
/// directly — see ParkingService._resolve_parking_slot) passes the gate
/// check in gate_check_screen.dart.
class ParkingManagementScreen extends ConsumerStatefulWidget {
  const ParkingManagementScreen({super.key});

  @override
  ConsumerState<ParkingManagementScreen> createState() => _ParkingManagementScreenState();
}

class _ParkingManagementScreenState extends ConsumerState<ParkingManagementScreen>
    with SingleTickerProviderStateMixin {
  late TabController _tab;

  String get _societyId => ref.read(currentUserProvider)?.societyId ?? '';

  @override
  void initState() {
    super.initState();
    _tab = TabController(length: 6, vsync: this);
  }

  @override
  void dispose() {
    _tab.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final societyId = _societyId;

    ref.listen(parkingManagementProvider, (_, next) {
      if (next is ParkingActionSuccess) {
        ScaffoldMessenger.of(context).showSnackBar(SnackBar(
          content: Text(next.message),
          backgroundColor: AppTheme.success,
          behavior: SnackBarBehavior.floating,
        ));
        ref.read(parkingManagementProvider.notifier).reset();
      } else if (next is ParkingActionError) {
        ScaffoldMessenger.of(context).showSnackBar(SnackBar(
          content: Text(next.message),
          backgroundColor: AppTheme.error,
          behavior: SnackBarBehavior.floating,
        ));
        ref.read(parkingManagementProvider.notifier).reset();
      }
    });

    return AppPage(
      title: 'Parking Management',
      actions: [
          if (isDesktopLayout(context))
            AnimatedBuilder(
              animation: _tab,
              builder: (_, __) => _tab.index == 4 ? const SizedBox.shrink() : HeaderActionButton(
                icon: _actionIcon,
                label: _actionLabel,
                onPressed: societyId.isEmpty ? null : () => _primaryAction(context, societyId),
              ),
            ),
        ],
      bottom: TabBar(
          controller: _tab,
          tabs: const [Tab(text: 'Slots'), Tab(text: 'Allocations'), Tab(text: 'Vehicles'), Tab(text: 'Violations'), Tab(text: 'Report'), Tab(text: 'Rented')],
        ),
      floatingActionButton: isDesktopLayout(context) ? null : AnimatedBuilder(
        animation: _tab,
        builder: (_, __) => _tab.index == 4 ? const SizedBox.shrink() : FloatingActionButton.extended(
          onPressed: societyId.isEmpty ? null : () => _primaryAction(context, societyId),
          backgroundColor: AppTheme.primary,
          foregroundColor: AppTheme.onPrimary,
          icon: Icon(_actionIcon),
          label: Text(_actionLabel),
        ),
      ),
      body: societyId.isEmpty
          ? const Center(child: Text('Society not loaded. Please reload the app.'))
          : TabBarView(
              controller: _tab,
              children: [
                _SlotsTab(societyId: societyId, onAddZone: () => _showAddZoneDialog(context, societyId)),
                _AllocationsTab(societyId: societyId),
                _VehiclesTab(societyId: societyId),
                ViolationsTab(societyId: societyId),
                VehicleReportTab(societyId: societyId),
                ParkingRentTab(societyId: societyId),
              ],
            ),
    );
  }

  IconData get _actionIcon => switch (_tab.index) {
        0 => Icons.add_road_rounded,
        3 => Icons.report_gmailerrorred_rounded,
        5 => Icons.add_rounded,
        _ => Icons.assignment_add,
      };

  String get _actionLabel => switch (_tab.index) {
        0 => 'Add Slot',
        3 => 'Report Violation',
        5 => 'Add rented parking',
        _ => 'Allocate Parking',
      };

  Future<void> _primaryAction(BuildContext context, String societyId) => switch (_tab.index) {
        0 => _showAddSlotFlow(context, societyId),
        3 => showReportViolation(context, ref, societyId),
        5 => showParkingRentForm(context, societyId),
        _ => _showAllocateFlow(context, societyId),
      };

  Future<void> _showAddSlotFlow(BuildContext context, String societyId) async {
    final zonesAsync = ref.read(parkingZonesProvider(societyId));
    final zones = zonesAsync.valueOrNull ?? const <ParkingZoneEntity>[];
    if (zones.isEmpty) {
      final addZone = await showDialog<bool>(
        context: context,
        // Close with the dialog's own context: the page's context belongs to the shell's
        // navigator, so popping with it would remove this whole screen instead of the dialog.
        builder: (dialogContext) => AlertDialog(
          title: const Text('No zones yet'),
          content: const Text('Create a parking zone (e.g. "Basement", "Open Yard") before adding slots.'),
          actions: [
            TextButton(onPressed: () => Navigator.pop(dialogContext, false), child: const Text('Cancel')),
            ElevatedButton(onPressed: () => Navigator.pop(dialogContext, true), child: const Text('Add Zone')),
          ],
        ),
      );
      if (addZone == true && context.mounted) await _showAddZoneDialog(context, societyId);
      return;
    }
    if (context.mounted) await _showAddSlotDialog(context, societyId, zones);
  }

  Future<void> _showAddZoneDialog(BuildContext context, String societyId) async {
    final nameCtrl = TextEditingController();
    final codeCtrl = TextEditingController();
    final rateCtrl = TextEditingController();
    final ok = await showDialog<bool>(
      context: context,
      builder: (dialogContext) => AlertDialog(
        title: const Text('Add Parking Zone'),
        content: Column(mainAxisSize: MainAxisSize.min, children: [
          FormFieldBox(label: 'Zone name (e.g. Tower Parking, Stack Parking)', child: TextField(controller: nameCtrl, autofocus: true,
              decoration: const InputDecoration())),
          const SizedBox(height: 10),
          FormFieldBox(label: 'Short code', child: TextField(controller: codeCtrl, decoration: const InputDecoration(hintText: 'Leave blank — made from the name'))),
          const SizedBox(height: 10),
          FormFieldBox(label: 'Monthly rate per car slot (₹)', child: TextField(controller: rateCtrl,
              keyboardType: const TextInputType.numberWithOptions(decimal: true),
              decoration: const InputDecoration(hintText: 'Optional — blank uses the parking charge rate'))),
        ]),
        actions: [
          TextButton(onPressed: () => Navigator.pop(dialogContext, false), child: const Text('Cancel')),
          ElevatedButton(onPressed: () => Navigator.pop(dialogContext, true), child: const Text('Create')),
        ],
      ),
    );
    if (ok == true && nameCtrl.text.trim().isEmpty) {
      if (context.mounted) AppToast.error(context, 'Enter a zone name');
      return;
    }
    final rate = rateCtrl.text.trim().isEmpty ? null : double.tryParse(rateCtrl.text.trim());
    if (ok == true && rateCtrl.text.trim().isNotEmpty && (rate == null || rate < 0)) {
      if (context.mounted) AppToast.error(context, 'Enter a valid rate');
      return;
    }
    if (ok == true) {
      ref.read(parkingManagementProvider.notifier).createZone(
            societyId: societyId, name: nameCtrl.text.trim(),
            code: codeCtrl.text.trim().isEmpty ? null : codeCtrl.text.trim(),
            monthlyRate: rate,
          );
    }
  }

  Future<void> _showAddSlotDialog(
      BuildContext context, String societyId, List<ParkingZoneEntity> zones) async {
    final slotCtrl = TextEditingController();
    String zoneId = zones.first.id;
    String slotType = 'resident';
    final ok = await showDialog<bool>(
      context: context,
      builder: (_) => StatefulBuilder(builder: (dialogContext, setState) {
        return AlertDialog(
          title: const Text('Add Parking Slot'),
          content: Column(mainAxisSize: MainAxisSize.min, children: [
            FormFieldBox(label: 'Zone', child: DropdownButtonFormField<String>(
              value: zoneId,
              decoration: const InputDecoration(),
              items: zones.map((z) => DropdownMenuItem(value: z.id, child: Text(z.name))).toList(),
              onChanged: (v) => setState(() => zoneId = v!),
            )),
            const SizedBox(height: 10),
            FormFieldBox(label: 'Slot number (e.g. B1-24)', child: TextField(controller: slotCtrl, decoration: const InputDecoration())),
            const SizedBox(height: 10),
            FormFieldBox(label: 'Reserved for', child: DropdownButtonFormField<String>(
              value: slotType,
              decoration: const InputDecoration(),
              items: const [
                DropdownMenuItem(value: 'resident', child: Text('Resident')),
                DropdownMenuItem(value: 'tenant', child: Text('Tenant')),
                DropdownMenuItem(value: 'visitor', child: Text('Visitor')),
                DropdownMenuItem(value: 'staff', child: Text('Staff')),
                DropdownMenuItem(value: 'reserved', child: Text('Reserved')),
              ],
              onChanged: (v) => setState(() => slotType = v!),
            )),
          ]),
          actions: [
            TextButton(onPressed: () => Navigator.pop(dialogContext, false), child: const Text('Cancel')),
            ElevatedButton(onPressed: () => Navigator.pop(dialogContext, true), child: const Text('Create')),
          ],
        );
      }),
    );
    if (ok == true && slotCtrl.text.trim().isEmpty) {
      if (context.mounted) AppToast.error(context, 'Enter a slot number');
      return;
    }
    if (ok == true) {
      ref.read(parkingManagementProvider.notifier).createSlot(
            societyId: societyId, zoneId: zoneId,
            slotNumber: slotCtrl.text.trim(), slotType: slotType,
          );
    }
  }

  Future<void> _showAllocateFlow(BuildContext context, String societyId) async {
    await showAppSheet<void>(
      context: context,
      builder: (_) => _AllocateParkingSheet(societyId: societyId),
    );
  }
}

// ── Slots tab ────────────────────────────────────────────────────────────────

class _SlotsTab extends ConsumerWidget {
  final String societyId;
  final VoidCallback onAddZone;
  const _SlotsTab({required this.societyId, required this.onAddZone});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final zonesAsync = ref.watch(parkingZonesProvider(societyId));
    final slotsAsync = ref.watch(parkingSlotsProvider(societyId));
    // The flat each allotted slot is attached to, e.g. "B-2305".
    final flatOfSlot = <String, String>{
      for (final a in ref.watch(parkingAllocationsProvider(societyId)).valueOrNull ?? const <ParkingAllocationEntity>[])
        if (a.isActive && a.flatNumber != null)
          a.slotId: [
            if (a.wingName != null) a.wingName!.replaceAll(RegExp(r'\s*wing\s*', caseSensitive: false), ''),
            a.flatNumber!,
          ].where((part) => part.isNotEmpty).join('-'),
    };

    return RefreshIndicator(
      onRefresh: () async {
        ref.invalidate(parkingZonesProvider(societyId));
        ref.invalidate(parkingSlotsProvider(societyId));
        ref.invalidate(parkingAllocationsProvider(societyId));
      },
      child: zonesAsync.when(
        loading: () => const AppLoader(),
        error: (e, _) => ListView(children: [
          const SizedBox(height: 60),
          AppErrorBanner(message: 'Could not load zones: $e'),
        ]),
        data: (zones) {
          if (zones.isEmpty) {
            return ListView(children: const [
              SizedBox(height: 60),
              EmptyState(
                icon: Icons.local_parking_rounded,
                title: 'No parking zones yet',
                subtitle: 'Tap "Add Slot" to create your first zone and slot',
              ),
            ]);
          }
          final slots = slotsAsync.valueOrNull ?? const <ParkingSlotEntity>[];
          return ListView.separated(
            padding: const EdgeInsets.fromLTRB(16, 16, 16, 90),
            itemCount: zones.length + 1,
            separatorBuilder: (_, __) => const SizedBox(height: 12),
            itemBuilder: (_, i) {
              // First row: add another zone (e.g. "Tower Parking", "Stack Parking") at any time.
              if (i == 0) {
                return Align(
                  alignment: Alignment.centerLeft,
                  child: OutlinedButton.icon(
                    key: const ValueKey('add-zone'),
                    onPressed: onAddZone,
                    icon: const Icon(Icons.add_location_alt_rounded, size: 18),
                    label: const Text('Add Zone'),
                  ),
                );
              }
              final zone = zones[i - 1];
              final zoneSlots = slots.where((s) => s.zoneId == zone.id).toList();
              return _ZoneCard(
                zone: zone,
                slots: zoneSlots,
                flatOfSlot: flatOfSlot,
                onEditRate: () => _editZoneRate(context, ref, societyId, zone),
                onRemoveZone: () async {
                  final ok = await confirmRemove(context,
                      title: 'Remove ${zone.name}?',
                      message: 'Use this for a zone entered by mistake. Remove its slots first: a zone with slots can\'t be removed.');
                  if (ok) ref.read(parkingManagementProvider.notifier).removeZone(societyId: societyId, zoneId: zone.id);
                },
                onRemoveSlot: (slot) async {
                  final ok = await confirmRemove(context,
                      title: 'Remove slot ${slot.slotNumber}?',
                      message: 'Use this for a slot entered by mistake. A slot that is allotted can\'t be removed: release it first.');
                  if (ok) ref.read(parkingManagementProvider.notifier).removeSlot(societyId: societyId, slotId: slot.id);
                },
              );
            },
          );
        },
      ),
    );
  }
}

/// Set or clear a zone's monthly rate for one car slot (what billing charges for its allotted slots).
Future<void> _editZoneRate(BuildContext context, WidgetRef ref, String societyId, ParkingZoneEntity zone) async {
  final ctrl = TextEditingController(text: zone.monthlyRate == null ? '' : zone.monthlyRate!.toStringAsFixed(2));
  final ok = await showDialog<bool>(
    context: context,
    builder: (dialogContext) => AlertDialog(
      title: Text('${zone.name} rate'),
      content: FormFieldBox(
        label: 'Monthly rate per car slot (₹)',
        child: TextField(
          key: const ValueKey('zone-rate-field'),
          controller: ctrl, autofocus: true,
          keyboardType: const TextInputType.numberWithOptions(decimal: true),
          decoration: const InputDecoration(hintText: 'Blank = use the parking charge rate'),
        ),
      ),
      actions: [
        TextButton(onPressed: () => Navigator.pop(dialogContext, false), child: const Text('Cancel')),
        ElevatedButton(onPressed: () => Navigator.pop(dialogContext, true), child: const Text('Save')),
      ],
    ),
  );
  if (ok != true) return;
  final text = ctrl.text.trim();
  final rate = text.isEmpty ? null : double.tryParse(text);
  if (text.isNotEmpty && (rate == null || rate < 0)) {
    if (context.mounted) AppToast.error(context, 'Enter a valid rate');
    return;
  }
  ref.read(parkingManagementProvider.notifier).setZoneRate(societyId: societyId, zoneId: zone.id, monthlyRate: rate);
}

class _ZoneCard extends StatelessWidget {
  final ParkingZoneEntity zone;
  final List<ParkingSlotEntity> slots;
  final Map<String, String> flatOfSlot;
  final VoidCallback onEditRate;
  final VoidCallback onRemoveZone;
  final void Function(ParkingSlotEntity) onRemoveSlot;
  const _ZoneCard({required this.zone, required this.slots, required this.flatOfSlot, required this.onEditRate, required this.onRemoveZone, required this.onRemoveSlot});

  @override
  Widget build(BuildContext context) {
    return AppCard(
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(children: [
            Expanded(
              child: Text(zone.name,
                  style: TextStyle(fontSize: 15, fontWeight: FontWeight.w700, color: AppTheme.textPrimary)),
            ),
            Text('${slots.length} slot${slots.length == 1 ? '' : 's'}',
                style: TextStyle(fontSize: 12, color: AppTheme.textSecondary)),
            IconButton(
              key: ValueKey('zone-remove-${zone.id}'),
              tooltip: 'Remove zone',
              visualDensity: VisualDensity.compact,
              icon: Icon(Icons.delete_outline_rounded, size: 18, color: AppTheme.error),
              onPressed: onRemoveZone,
            ),
          ]),
          const SizedBox(height: 4),
          InkWell(
            key: ValueKey('zone-rate-${zone.id}'),
            onTap: onEditRate,
            child: Padding(
              padding: const EdgeInsets.symmetric(vertical: 4),
              child: Row(mainAxisSize: MainAxisSize.min, children: [
                Text(
                  zone.monthlyRate == null
                      ? 'Rate: parking charge rate'
                      : 'Rate: ₹${zone.monthlyRate!.toStringAsFixed(zone.monthlyRate! % 1 == 0 ? 0 : 2)} / car slot / month',
                  style: TextStyle(fontSize: 12, color: AppTheme.primary, fontWeight: FontWeight.w600),
                ),
                const SizedBox(width: 4),
                Icon(Icons.edit_rounded, size: 14, color: AppTheme.primary),
              ]),
            ),
          ),
          if (slots.isNotEmpty) ...[
            const SizedBox(height: 10),
            Wrap(
              spacing: 8,
              runSpacing: 8,
              children: slots
                  .map((s) => _SlotChip(slot: s, flat: flatOfSlot[s.id], onRemove: () => onRemoveSlot(s)))
                  .toList(),
            ),
          ],
        ],
      ),
    );
  }
}

class _SlotChip extends StatelessWidget {
  final ParkingSlotEntity slot;
  final String? flat;
  final VoidCallback onRemove;
  const _SlotChip({required this.slot, this.flat, required this.onRemove});

  Color get _color {
    switch (slot.status) {
      case ParkingSlotStatus.available: return AppTheme.success;
      case ParkingSlotStatus.occupied:  return AppTheme.secondary;
      case ParkingSlotStatus.reserved:  return AppTheme.warning;
      default:                          return AppTheme.error;
    }
  }

  @override
  Widget build(BuildContext context) {
    return GestureDetector(
      key: ValueKey('slot-chip-${slot.id}'),
      onLongPress: onRemove,
      child: Container(
      padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 6),
      decoration: BoxDecoration(
        color: _color.withOpacity(0.1),
        borderRadius: BorderRadius.circular(8),
        border: Border.all(color: _color.withOpacity(0.3)),
      ),
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, mainAxisSize: MainAxisSize.min, children: [
        Text(slot.slotNumber,
            style: TextStyle(fontSize: 12, fontWeight: FontWeight.w700, color: _color)),
        Text(flat ?? slot.status.label,
            style: TextStyle(fontSize: 10, color: _color, fontWeight: flat == null ? null : FontWeight.w700)),
      ]),
    ));
  }
}

// ── Vehicles tab: every registered vehicle and whether it has parking ──────

enum _VehicleFilter { all, noParking, allotted }

class _VehiclesTab extends ConsumerStatefulWidget {
  final String societyId;
  const _VehiclesTab({required this.societyId});

  @override
  ConsumerState<_VehiclesTab> createState() => _VehiclesTabState();
}

class _VehiclesTabState extends ConsumerState<_VehiclesTab> {
  _VehicleFilter _filter = _VehicleFilter.noParking;
  WheelerClass _wheels = WheelerClass.all;
  final _search = TextEditingController();

  @override
  void dispose() {
    _search.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final vehiclesAsync = ref.watch(parkingVehiclesProvider(widget.societyId));

    return RefreshIndicator(
      onRefresh: () async => ref.invalidate(parkingVehiclesProvider(widget.societyId)),
      child: vehiclesAsync.when(
        loading: () => const AppLoader(),
        error: (e, _) => ListView(children: [
          const SizedBox(height: 60),
          AppErrorBanner(message: 'Could not load vehicles: $e'),
        ]),
        data: (all) {
          final without = all.where((v) => !v.hasParking).length;
          final query = _search.text.trim().toUpperCase().replaceAll(RegExp(r'[\s-]'), '');
          final shown = all.where((v) {
            if (!matchesWheeler(_wheels, v.vehicleType)) return false;
            if (_filter == _VehicleFilter.noParking && v.hasParking) return false;
            if (_filter == _VehicleFilter.allotted && !v.hasParking) return false;
            if (query.isEmpty) return true;
            return v.vehicleNumber.toUpperCase().contains(query) ||
                (v.ownerName ?? '').toUpperCase().contains(query) ||
                (v.flatNumber ?? '').toUpperCase().contains(query);
          }).toList();

          return ListView(
            padding: const EdgeInsets.fromLTRB(16, 16, 16, 90),
            children: [
              Text(
                all.isEmpty
                    ? 'Vehicles that residents and tenants register appear here.'
                    : '${all.length} vehicle(s) registered · $without without parking',
                style: TextStyle(fontSize: 13, color: AppTheme.textSecondary),
              ),
              const SizedBox(height: 10),
              TextField(
                controller: _search,
                textCapitalization: TextCapitalization.characters,
                decoration: const InputDecoration(
                  hintText: 'Search vehicle number, owner or flat',
                  prefixIcon: Icon(Icons.search_rounded),
                ),
                onChanged: (_) => setState(() {}),
              ),
              const SizedBox(height: 10),
              WheelerFilter(
                value: _wheels,
                types: [for (final v in all) v.vehicleType],
                onChanged: (w) => setState(() => _wheels = w),
              ),
              const SizedBox(height: 8),
              Wrap(spacing: 8, children: [
                for (final f in _VehicleFilter.values)
                  ChoiceChip(
                    label: Text(switch (f) {
                      _VehicleFilter.all => 'All',
                      _VehicleFilter.noParking => 'No parking ($without)',
                      _VehicleFilter.allotted => 'Has parking',
                    }),
                    selected: _filter == f,
                    onSelected: (_) => setState(() => _filter = f),
                  ),
              ]),
              const SizedBox(height: 12),
              if (shown.isEmpty)
                EmptyState(
                  icon: Icons.directions_car_outlined,
                  title: _filter == _VehicleFilter.noParking && all.isNotEmpty && query.isEmpty
                      ? 'Every registered vehicle has parking'
                      : 'No vehicles to show',
                  subtitle: all.isEmpty ? 'Residents add their vehicles from My Vehicles' : '',
                )
              else
                for (final v in shown) ...[
                  _VehicleTile(vehicle: v, societyId: widget.societyId),
                  const SizedBox(height: 10),
                ],
            ],
          );
        },
      ),
    );
  }
}

class _VehicleTile extends ConsumerWidget {
  final VehicleParkingEntity vehicle;
  final String societyId;
  const _VehicleTile({required this.vehicle, required this.societyId});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final v = vehicle;
    final color = v.hasParking ? AppTheme.success : AppTheme.warning;
    final details = [
      if (v.flatLabel.isNotEmpty) v.flatLabel,
      if (v.ownerName != null) v.ownerName!,
      v.isTenant ? 'Tenant' : 'Resident',
    ].join(' · ');
    return AppCard(
      child: Row(children: [
        Expanded(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Row(children: [
                Text(v.vehicleNumber,
                    style: TextStyle(fontSize: 15, fontWeight: FontWeight.w700, color: AppTheme.textPrimary)),
                const SizedBox(width: 8),
                Container(
                  padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 2),
                  decoration: BoxDecoration(
                    color: color.withOpacity(0.12), borderRadius: BorderRadius.circular(6)),
                  child: Text(v.hasParking ? 'Slot ${v.parkingSlot}' : 'No parking',
                      style: TextStyle(fontSize: 10, fontWeight: FontWeight.w600, color: color)),
                ),
              ]),
              const SizedBox(height: 4),
              Text(details, style: TextStyle(fontSize: 12, color: AppTheme.textSecondary)),
            ],
          ),
        ),
        if (!v.hasParking)
          TextButton(
            onPressed: () => showAppSheet<void>(
              context: context,
              builder: (_) => _AllotVehicleSheet(vehicle: v, societyId: societyId),
            ),
            child: const Text('Allot parking'),
          )
        else if (v.allocationId != null)
          TextButton(
            onPressed: () => _confirmRelease(context, ref, societyId, v.allocationId!, v.parkingSlot),
            child: const Text('Release'),
          ),
      ]),
    );
  }
}

/// Give one registered vehicle a slot: pick a free slot, optionally a monthly charge.
class _AllotVehicleSheet extends ConsumerStatefulWidget {
  final VehicleParkingEntity vehicle;
  final String societyId;
  const _AllotVehicleSheet({required this.vehicle, required this.societyId});

  @override
  ConsumerState<_AllotVehicleSheet> createState() => _AllotVehicleSheetState();
}

class _AllotVehicleSheetState extends ConsumerState<_AllotVehicleSheet> {
  ParkingSlotEntity? _slot;
  final _chargeCtrl = TextEditingController();

  @override
  void dispose() {
    _chargeCtrl.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final slotsAsync = ref.watch(parkingAvailableSlotsProvider(widget.societyId));
    final busy = ref.watch(parkingManagementProvider) is ParkingActionLoading;
    final v = widget.vehicle;

    return AppSheetFrame(
      title: 'Allot parking to ${v.vehicleNumber}',
      subtitle: [if (v.flatLabel.isNotEmpty) v.flatLabel, if (v.ownerName != null) v.ownerName!].join(' · '),
      child: Column(
        mainAxisSize: MainAxisSize.min,
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
              slotsAsync.when(
                loading: () => const LinearProgressIndicator(),
                error: (e, _) => Text('Could not load slots: $e'),
                data: (slots) {
                  if (slots.isEmpty) {
                    return Text('No free slots — add one in the Slots tab first.',
                        style: TextStyle(fontSize: 13, color: AppTheme.textSecondary));
                  }
                  return FormFieldBox(label: 'Free slot', child: DropdownButtonFormField<ParkingSlotEntity>(
                    value: _slot,
                    decoration: const InputDecoration(),
                    items: slots.map((s) => DropdownMenuItem(value: s, child: Text(s.slotNumber))).toList(),
                    onChanged: (s) => setState(() => _slot = s),
                  ));
                },
              ),
              const SizedBox(height: 12),
              FormFieldBox(label: 'Monthly charge (optional)', child: TextField(
                controller: _chargeCtrl,
                keyboardType: TextInputType.number,
                decoration: const InputDecoration(
                  helperText: 'Leave blank for free/alloted parking; set an amount for rented parking',
                  helperMaxLines: 2,
                ),
              )),
              const SizedBox(height: 20),
              AppPrimaryButton(
                label: 'Allot',
                isLoading: busy,
                onPressed: _slot == null
                    ? null
                    : () {
                        final now = DateTime.now();
                        final start =
                            '${now.year}-${now.month.toString().padLeft(2, '0')}-${now.day.toString().padLeft(2, '0')}';
                        ref.read(parkingManagementProvider.notifier).createAllocation(
                              societyId: widget.societyId,
                              slotId: _slot!.id,
                              flatId: v.flatId,
                              vehicleId: v.id,
                              allocationType: v.isTenant ? 'tenant' : 'resident',
                              startDate: start,
                              monthlyCharge: int.tryParse(_chargeCtrl.text.trim()),
                            );
                        Navigator.pop(context);
                      },
              ),
        ],
      ),
    );
  }
}

// ── Allocations tab ────────────────────────────────────────────────────────

class _AllocationsTab extends ConsumerStatefulWidget {
  final String societyId;
  const _AllocationsTab({required this.societyId});

  @override
  ConsumerState<_AllocationsTab> createState() => _AllocationsTabState();
}

class _AllocationsTabState extends ConsumerState<_AllocationsTab> {
  WheelerClass _wheels = WheelerClass.all;

  @override
  Widget build(BuildContext context) {
    final societyId = widget.societyId;
    final allocationsAsync = ref.watch(parkingAllocationsProvider(societyId));

    return RefreshIndicator(
      onRefresh: () async => ref.invalidate(parkingAllocationsProvider(societyId)),
      child: allocationsAsync.when(
        loading: () => const AppLoader(),
        error: (e, _) => ListView(children: [
          const SizedBox(height: 60),
          AppErrorBanner(message: 'Could not load allocations: $e'),
        ]),
        data: (allocations) {
          final active = allocations.where((a) => a.isActive).toList();
          if (active.isEmpty) {
            return ListView(children: const [
              SizedBox(height: 60),
              EmptyState(
                icon: Icons.assignment_late_outlined,
                title: 'No parking allocated yet',
                subtitle: 'Tap "Allocate Parking" to give a vehicle an allotted or rented slot',
              ),
            ]);
          }
          final shown = active.where((a) => matchesWheeler(_wheels, a.vehicleType)).toList();
          return ListView(
            padding: const EdgeInsets.fromLTRB(16, 16, 16, 90),
            children: [
              WheelerFilter(
                value: _wheels,
                types: [for (final a in active) a.vehicleType],
                onChanged: (w) => setState(() => _wheels = w),
              ),
              const SizedBox(height: 12),
              if (shown.isEmpty)
                const EmptyState(icon: Icons.local_parking_rounded, title: 'No allocations for this vehicle type', subtitle: '')
              else
                for (final a in shown) ...[
                  _AllocationTile(allocation: a, societyId: societyId),
                  const SizedBox(height: 10),
                ],
            ],
          );
        },
      ),
    );
  }
}

/// All / Four wheeler / Two wheeler, with how many vehicles each choice shows.
class WheelerFilter extends StatelessWidget {
  final WheelerClass value;
  final List<String?> types;
  final ValueChanged<WheelerClass> onChanged;
  const WheelerFilter({super.key, required this.value, required this.types, required this.onChanged});

  @override
  Widget build(BuildContext context) {
    int count(WheelerClass w) => types.where((t) => matchesWheeler(w, t)).length;
    return Wrap(spacing: 8, children: [
      for (final w in WheelerClass.values)
        ChoiceChip(
          avatar: Icon(
            switch (w) {
              WheelerClass.all => Icons.local_parking_rounded,
              WheelerClass.four => Icons.directions_car_rounded,
              WheelerClass.two => Icons.two_wheeler_rounded,
            },
            size: 16,
          ),
          label: Text('${switch (w) {
            WheelerClass.all => 'All',
            WheelerClass.four => 'Four wheeler',
            WheelerClass.two => 'Two wheeler',
          }} (${count(w)})'),
          selected: value == w,
          onSelected: (_) => onChanged(w),
        ),
    ]);
  }
}

class _AllocationTile extends ConsumerWidget {
  final ParkingAllocationEntity allocation;
  final String societyId;
  const _AllocationTile({required this.allocation, required this.societyId});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final flat = [
      if (allocation.wingName != null) allocation.wingName,
      if (allocation.flatNumber != null) allocation.flatNumber,
    ].where((s) => s != null).join(' — ');

    return AppCard(
      child: Row(children: [
        Expanded(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Row(children: [
                Text(allocation.slotNumber ?? '—',
                    style: TextStyle(fontSize: 15, fontWeight: FontWeight.w700, color: AppTheme.primary)),
                const SizedBox(width: 8),
                Container(
                  padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 2),
                  decoration: BoxDecoration(
                    color: (allocation.isRented ? AppTheme.warning : AppTheme.success).withOpacity(0.12),
                    borderRadius: BorderRadius.circular(6),
                  ),
                  child: Text(allocation.isRented ? 'Rented' : 'Alloted',
                      style: TextStyle(
                          fontSize: 10, fontWeight: FontWeight.w600,
                          color: allocation.isRented ? AppTheme.warning : AppTheme.success)),
                ),
              ]),
              const SizedBox(height: 4),
              Text(allocation.vehicleNumber ?? 'No vehicle linked',
                  style: TextStyle(fontSize: 13, fontWeight: FontWeight.w600, color: AppTheme.textPrimary)),
              if (flat.isNotEmpty)
                Text(flat, style: TextStyle(fontSize: 12, color: AppTheme.textSecondary)),
            ],
          ),
        ),
        // Stacked: side by side they squeeze the slot and flat off a phone.
        Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.end, children: [
          TextButton(
            key: Key('edit-allocation-${allocation.id}'),
            onPressed: () => showAppSheet<void>(
              context: context,
              builder: (_) => EditAllocationSheet(allocation: allocation, societyId: societyId),
            ),
            child: Text(context.tr('Edit')),
          ),
          TextButton(
            key: Key('release-allocation-${allocation.id}'),
            onPressed: () => _confirmRelease(context, ref, societyId, allocation.id, allocation.slotNumber),
            child: const Text('Release'),
          ),
        ]),
      ]),
    );
  }
}

/// Ask before releasing: one tap used to free the slot at once.
Future<void> _confirmRelease(
    BuildContext context, WidgetRef ref, String societyId, String allocationId, String? slot) async {
  final notifier = ref.read(parkingManagementProvider.notifier);
  final ok = await confirmRemove(context,
      title: context.trf('Release slot {slot}?', {'slot': slot ?? ''}),
      message: context.tr('The slot becomes free and the flat is no longer billed for it. The record stays in history.'),
      action: context.tr('Release'));
  if (ok) await notifier.releaseAllocation(allocationId, societyId);
}

// ── Allocate Parking flow (bottom sheet) ─────────────────────────────────────

class _AllocateParkingSheet extends ConsumerStatefulWidget {
  final String societyId;
  const _AllocateParkingSheet({required this.societyId});

  @override
  ConsumerState<_AllocateParkingSheet> createState() => _AllocateParkingSheetState();
}

class _AllocateParkingSheetState extends ConsumerState<_AllocateParkingSheet> {
  FlatModel? _flat;
  VehicleModel? _vehicle;
  ParkingSlotEntity? _slot;
  final _chargeCtrl = TextEditingController();

  @override
  void dispose() {
    _chargeCtrl.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final flatsAsync = ref.watch(flatsBySocietyProvider);
    final availableSlotsAsync = ref.watch(parkingAvailableSlotsProvider(widget.societyId));
    final actionState = ref.watch(parkingManagementProvider);

    return AppSheetFrame(
      title: 'Allocate Parking',
      child: Column(
        mainAxisSize: MainAxisSize.min,
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
              flatsAsync.when(
                loading: () => const LinearProgressIndicator(),
                error: (e, _) => Text('Could not load flats: $e'),
                data: (flats) => FormFieldBox(label: 'Flat', child: DropdownButtonFormField<FlatModel>(
                  value: _flat,
                  decoration: const InputDecoration(),
                  items: flats
                      .map((f) => DropdownMenuItem(
                          value: f, child: Text('${f.wingName ?? ''} — ${f.flatNumber}')))
                      .toList(),
                  onChanged: (v) => setState(() { _flat = v; _vehicle = null; }),
                )),
              ),
              const SizedBox(height: 12),
              if (_flat != null)
                Consumer(builder: (context, ref, __) {
                  final vehiclesAsync = ref.watch(vehiclesByFlatProvider(_flat!.id));
                  return vehiclesAsync.when(
                    loading: () => const LinearProgressIndicator(),
                    error: (e, _) => Text('Could not load vehicles: $e'),
                    data: (vehicles) {
                      // A vehicle is optional: an owner without one is still allotted the slot and pays the
                      // four-wheeler parking charge.
                      return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
                        FormFieldBox(label: 'Vehicle (optional)', child: DropdownButtonFormField<VehicleModel?>(
                          value: _vehicle,
                          decoration: const InputDecoration(),
                          items: [
                            const DropdownMenuItem<VehicleModel?>(value: null, child: Text('No vehicle')),
                            ...vehicles.map((v) => DropdownMenuItem<VehicleModel?>(value: v, child: Text(v.vehicleNumber))),
                          ],
                          onChanged: (v) => setState(() => _vehicle = v),
                        )),
                        if (_vehicle == null) ...[
                          const SizedBox(height: 6),
                          Text(
                            vehicles.isEmpty
                                ? 'No vehicles registered on this flat. The slot can still be allotted: it is billed as a four-wheeler parking.'
                                : 'With no vehicle chosen, the slot is billed to the flat as a four-wheeler parking.',
                            style: TextStyle(fontSize: 12, color: AppTheme.textSecondary),
                          ),
                        ],
                      ]);
                    },
                  );
                }),
              const SizedBox(height: 12),
              availableSlotsAsync.when(
                loading: () => const LinearProgressIndicator(),
                error: (e, _) => Text('Could not load slots: $e'),
                data: (slots) {
                  if (slots.isEmpty) {
                    return Text('No available slots — add one in the Slots tab first.',
                        style: TextStyle(fontSize: 13, color: AppTheme.textSecondary));
                  }
                  return FormFieldBox(label: 'Available Slot', child: DropdownButtonFormField<ParkingSlotEntity>(
                    value: _slot,
                    decoration: const InputDecoration(),
                    items: slots
                        .map((s) => DropdownMenuItem(value: s, child: Text(s.slotNumber)))
                        .toList(),
                    onChanged: (v) => setState(() => _slot = v),
                  ));
                },
              ),
              const SizedBox(height: 12),
              FormFieldBox(label: 'Monthly charge (optional)', child: TextField(
                controller: _chargeCtrl,
                keyboardType: TextInputType.number,
                decoration: const InputDecoration(
                  helperText: 'Leave blank for free/alloted parking; set an amount for rented parking',
                  helperMaxLines: 2,
                ),
              )),
              const SizedBox(height: 20),
              AppPrimaryButton(
                label: 'Allocate',
                isLoading: actionState is ParkingActionLoading,
                onPressed: (_flat == null || _slot == null)
                    ? null
                    : () {
                        final now = DateTime.now();
                        final startDate =
                            '${now.year}-${now.month.toString().padLeft(2, '0')}-${now.day.toString().padLeft(2, '0')}';
                        final allocationType = _vehicle?.tenantId != null ? 'tenant' : 'resident';
                        final charge = int.tryParse(_chargeCtrl.text.trim());
                        ref.read(parkingManagementProvider.notifier).createAllocation(
                              societyId: widget.societyId,
                              slotId: _slot!.id,
                              flatId: _flat!.id,
                              vehicleId: _vehicle?.id,
                              allocationType: allocationType,
                              startDate: startDate,
                              monthlyCharge: charge,
                            );
                        Navigator.pop(context);
                      },
              ),
        ],
      ),
    );
  }
}
