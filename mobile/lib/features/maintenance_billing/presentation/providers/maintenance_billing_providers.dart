import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:ar_society_app/features/maintenance_billing/data/maintenance_billing_api.dart';

final maintenanceBillingApiProvider = Provider<MaintenanceBillingApi>((_) => MaintenanceBillingApi());

final chargeHeadsProvider = FutureProvider.autoDispose.family<List<ChargeHead>, String>(
  (ref, societyId) => ref.watch(maintenanceBillingApiProvider).listChargeHeads(societyId),
);

/// The society's maintenance element master. Active-only unless
/// includeInactive (the master screen shows both).
final maintenanceElementsProvider = FutureProvider.autoDispose
    .family<List<MaintenanceElement>, ({String societyId, bool includeInactive})>(
  (ref, key) => ref
      .watch(maintenanceBillingApiProvider)
      .listElements(key.societyId, includeInactive: key.includeInactive),
);

/// The society's own categories, switched-off ones included (an element may still be in one).
final maintenanceCategoriesProvider = FutureProvider.autoDispose.family<List<MaintenanceCategory>, String>(
  (ref, societyId) => ref.watch(maintenanceBillingApiProvider).listCategories(societyId),
);

final creditLedgersProvider = FutureProvider.autoDispose.family<List<CreditLedger>, String>(
  (ref, societyId) => ref.watch(maintenanceBillingApiProvider).creditLedgers(societyId),
);

final maintenanceRulesProvider = FutureProvider.autoDispose.family<MaintenanceRules, String>(
  (ref, societyId) => ref.watch(maintenanceBillingApiProvider).getRules(societyId),
);

final cyclePreviewProvider = FutureProvider.autoDispose.family<CyclePreview, String>(
  (ref, cycleId) => ref.watch(maintenanceBillingApiProvider).previewCycle(cycleId),
);

final headSyncPreviewProvider = FutureProvider.autoDispose.family<List<HeadSyncRow>, String>(
  (ref, societyId) => ref.watch(maintenanceBillingApiProvider).headSyncPreview(societyId),
);

final parkingSetupProvider = FutureProvider.autoDispose.family<ParkingSetup, String>(
  (ref, societyId) => ref.watch(maintenanceBillingApiProvider).getParkingSetup(societyId),
);

final towerParkingPreviewProvider = FutureProvider.autoDispose.family<TowerParkingPreview, String>(
  (ref, cycleId) => ref.watch(maintenanceBillingApiProvider).towerParkingPreview(cycleId),
);

final billingCyclesProvider = FutureProvider.autoDispose.family<List<BillingCycle>, String>(
  (ref, societyId) => ref.watch(maintenanceBillingApiProvider).listCycles(societyId),
);

final paymentCheckProvider = FutureProvider.autoDispose.family<PaymentCheck, String>(
  (ref, cycleId) => ref.watch(maintenanceBillingApiProvider).paymentCheck(cycleId),
);

final billingCycleProvider = FutureProvider.autoDispose.family<BillingCycle, String>(
  (ref, cycleId) => ref.watch(maintenanceBillingApiProvider).getCycle(cycleId),
);

final cycleBillsProvider = FutureProvider.autoDispose.family<List<MaintenanceBill>, String>(
  (ref, cycleId) => ref.watch(maintenanceBillingApiProvider).cycleBills(cycleId),
);

final maintenanceBillProvider = FutureProvider.autoDispose.family<MaintenanceBill, String>(
  (ref, billId) => ref.watch(maintenanceBillingApiProvider).getBill(billId),
);

/// The signed-in resident's ledger balance and latest lines, for every flat they live in.
final myLedgerProvider = FutureProvider.autoDispose<MyLedger>(
  (ref) => ref.watch(maintenanceBillingApiProvider).myLedger(),
);

final myBillsProvider = FutureProvider.autoDispose<MyBillsSummary>(
  (ref) => ref.watch(maintenanceBillingApiProvider).myBills(),
);

/// My bills for one of my flats (a resident with several flats can narrow My Bills to one).
final myBillsForFlatProvider = FutureProvider.autoDispose.family<MyBillsSummary, String>(
  (ref, flatId) => ref.watch(maintenanceBillingApiProvider).myBills(flatId: flatId),
);

/// The flat My Bills is narrowed to; null shows every flat.
final myBillsFlatFilterProvider = StateProvider<String?>((ref) => null);

/// Refreshes everything a change to one cycle's bills can affect: the
/// cycle's totals, its bill list, and the society-wide cycle list.
void invalidateCycle(WidgetRef ref, String societyId, String cycleId) {
  ref.invalidate(billingCycleProvider(cycleId));
  ref.invalidate(cycleBillsProvider(cycleId));
  ref.invalidate(billingCyclesProvider(societyId));
}

final budgetSuggestionsProvider =
    FutureProvider.autoDispose.family<BudgetSuggestions, ({String societyId, int months})>(
  (ref, key) => ref.watch(maintenanceBillingApiProvider).budgetSuggestions(key.societyId, months: key.months),
);

final flatChargesProvider = FutureProvider.autoDispose.family<List<FlatCharge>, String>(
  (ref, societyId) => ref.watch(maintenanceBillingApiProvider).listFlatCharges(societyId),
);

final interestWaiversProvider = FutureProvider.autoDispose.family<List<InterestWaiver>, String>(
  (ref, societyId) => ref.watch(maintenanceBillingApiProvider).listInterestWaivers(societyId),
);

final creditNotesProvider = FutureProvider.autoDispose.family<List<CreditNote>, String>(
  (ref, societyId) => ref.watch(maintenanceBillingApiProvider).listCreditNotes(societyId),
);

final flatChargesOfFlatProvider = FutureProvider.autoDispose.family<List<FlatCharge>, String>(
  (ref, flatId) => ref.watch(maintenanceBillingApiProvider).flatChargesOfFlat(flatId),
);
