import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:ar_society_app/core/theme/app_theme.dart';
import 'package:ar_society_app/features/resident_master/data/models/resident_master_models.dart';
import 'package:ar_society_app/features/resident_master/presentation/providers/resident_master_providers.dart';
import 'package:ar_society_app/features/resident_master/presentation/widgets/resident_master_widgets.dart';
import 'package:ar_society_app/shared/widgets/app_widgets.dart';

/// Beside a vehicle: "Primary" on the flat's primary two-wheeler and car, "Set primary" on the others of those kinds.
class VehiclePrimaryControl extends ConsumerWidget {
  final VehicleModel vehicle;
  const VehiclePrimaryControl(this.vehicle, {super.key});

  static const _kinds = {VehicleType.motorcycle, VehicleType.scooter, VehicleType.car, VehicleType.van};

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final flatId = vehicle.flatId;
    if (flatId == null || !_kinds.contains(vehicle.vehicleType)) return const SizedBox.shrink();
    if (vehicle.isPrimary) {
      return Text('Primary',
          key: Key('vehicle-primary-${vehicle.id}'),
          style: TextStyle(fontSize: 12, fontWeight: FontWeight.w700, color: AppTheme.success));
    }
    return TextButton(
      key: Key('vehicle-set-primary-${vehicle.id}'),
      onPressed: () async {
        try {
          await ref.read(vehiclesByFlatProvider(flatId).notifier).setPrimary(vehicle.id);
        } catch (e) {
          if (context.mounted) AppToast.error(context, rmFriendlyError(e));
        }
      },
      child: const Text('Set primary'),
    );
  }
}
