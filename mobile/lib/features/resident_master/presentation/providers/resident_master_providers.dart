import 'package:ar_society_app/core/api/api_client.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:ar_society_app/features/resident_master/data/models/resident_master_models.dart';
import 'package:ar_society_app/features/resident_master/data/repositories/resident_master_repository.dart';

final residentMasterRepositoryProvider = Provider<ResidentMasterRepository>((ref) {
  return ResidentMasterRepository();
});

// ── Resident list state ─────────────────────────────────────────────────────

sealed class ResidentListState {}
class ResidentListInitial extends ResidentListState {}
class ResidentListLoading extends ResidentListState {}
class ResidentListLoaded extends ResidentListState {
  final List<ResidentModel> residents;
  /// A full page came back, so there may be more on the server.
  final bool hasMore;
  final bool loadingMore;
  ResidentListLoaded(this.residents, {this.hasMore = false, this.loadingMore = false});
}
class ResidentListError extends ResidentListState {
  final String message;
  final int? statusCode;
  ResidentListError(this.message, {this.statusCode});
}

/// Rows fetched per request; the list shows them all by asking for the next page.
const int kPeoplePageSize = 50;

class ResidentListNotifier extends StateNotifier<ResidentListState> {
  final ResidentMasterRepository _repo;
  ResidentListNotifier(this._repo) : super(ResidentListInitial());

  String? _lastResidentType;
  bool? _lastIsActive = true;
  String? _lastSearch;
  String? _lastFlatId;
  String? _lastWingId;
  bool? _lastMovedIn;
  bool? _lastIsPrimary;

  Future<void> load({
    String? residentType,
    bool? isActive = true,
    String? search,
    String? flatId,
    String? wingId,
    bool? movedIn,
    bool? isPrimary,
  }) async {
    _lastResidentType = residentType;
    _lastIsActive = isActive;
    _lastSearch = search;
    _lastFlatId = flatId;
    _lastWingId = wingId;
    _lastMovedIn = movedIn;
    _lastIsPrimary = isPrimary;
    state = ResidentListLoading();
    final result = await _repo.listResidents(
      flatId: flatId, wingId: wingId, movedIn: movedIn, isPrimary: isPrimary, residentType: residentType, isActive: isActive, search: search,
    );
    switch (result) {
      case RmSuccess(:final data): state = ResidentListLoaded(data, hasMore: data.length >= kPeoplePageSize);
      case RmFailure(:final message, :final statusCode): state = ResidentListError(message, statusCode: statusCode);
    }
  }

  /// Adds the next page to what is already shown, with the filters in force.
  Future<void> loadMore() async {
    final current = state;
    if (current is! ResidentListLoaded || !current.hasMore || current.loadingMore) return;
    state = ResidentListLoaded(current.residents, hasMore: true, loadingMore: true);
    final result = await _repo.listResidents(
      flatId: _lastFlatId, wingId: _lastWingId, movedIn: _lastMovedIn, isPrimary: _lastIsPrimary, residentType: _lastResidentType,
      isActive: _lastIsActive, search: _lastSearch, skip: current.residents.length, limit: kPeoplePageSize,
    );
    switch (result) {
      case RmSuccess(:final data):
        state = ResidentListLoaded([...current.residents, ...data], hasMore: data.length >= kPeoplePageSize);
      case RmFailure():
        state = ResidentListLoaded(current.residents, hasMore: true);   // keep what is shown; the button can be tried again
    }
  }

  // Re-runs load() with whatever filters were last used, instead of the
  // caller needing to know the list screen's current filter state — used
  // by the form screen after create/update so the list doesn't get stuck
  // on ResidentListInitial (ref.invalidate() alone resets state but never
  // re-fetches, since the list screen's _load() only runs from initState).
  Future<void> refresh() => load(
        residentType: _lastResidentType, isActive: _lastIsActive,
        search: _lastSearch, flatId: _lastFlatId, wingId: _lastWingId, movedIn: _lastMovedIn,
        isPrimary: _lastIsPrimary,
      );
}

final residentListProvider = StateNotifierProvider<ResidentListNotifier, ResidentListState>((ref) {
  return ResidentListNotifier(ref.read(residentMasterRepositoryProvider));
});

// ── Single resident (detail screen — always fetched fresh) ─────────────────

final residentDetailProvider = FutureProvider.family<ResidentModel, String>((ref, id) async {
  final repo = ref.read(residentMasterRepositoryProvider);
  final result = await repo.getResident(id);
  return switch (result) {
    RmSuccess(:final data) => data,
    RmFailure(:final message) => throw Exception(message),
  };
});

// ── Residents by flat (family/tenancy sections on Resident/Flat detail) ────

final residentsByFlatProvider = FutureProvider.family<List<ResidentModel>, String>((ref, flatId) async {
  final repo = ref.read(residentMasterRepositoryProvider);
  final result = await repo.listResidents(flatId: flatId, isActive: true);
  return switch (result) {
    RmSuccess(:final data) => data,
    RmFailure() => <ResidentModel>[],
  };
});

// ── Resident form state (create / edit) ─────────────────────────────────────

sealed class ResidentFormState {}
class ResidentFormInitial extends ResidentFormState {}
class ResidentFormLoading extends ResidentFormState {}
class ResidentFormSuccess extends ResidentFormState {
  final ResidentModel resident;
  final String message;
  ResidentFormSuccess(this.resident, this.message);
}
class ResidentFormError extends ResidentFormState {
  final String message;
  ResidentFormError(this.message);
}

class ResidentFormNotifier extends StateNotifier<ResidentFormState> {
  final ResidentMasterRepository _repo;
  ResidentFormNotifier(this._repo) : super(ResidentFormInitial());

  Future<void> create(Map<String, dynamic> data) async {
    state = ResidentFormLoading();
    final result = await _repo.createResident(data);
    state = switch (result) {
      RmSuccess(:final data) => ResidentFormSuccess(
          data,
          data.warnings.isNotEmpty
              ? 'Resident added — ${data.warnings.first}'
              : 'Resident added successfully',
        ),
      RmFailure(:final message) => ResidentFormError(message),
    };
  }

  Future<void> update(String id, Map<String, dynamic> data) async {
    state = ResidentFormLoading();
    final result = await _repo.updateResident(id, data);
    state = switch (result) {
      RmSuccess(:final data) => ResidentFormSuccess(data, 'Resident updated successfully'),
      RmFailure(:final message) => ResidentFormError(message),
    };
  }

  void reset() => state = ResidentFormInitial();
}

final residentFormProvider = StateNotifierProvider<ResidentFormNotifier, ResidentFormState>((ref) {
  return ResidentFormNotifier(ref.read(residentMasterRepositoryProvider));
});

// ── Resident self-service edit requests ─────────────────────────────────────

/// Which of my flats the dashboard is showing (null: the first). A person with several flats in a society picks one.
final selectedFlatIdProvider = StateProvider<String?>((ref) => null);

/// Every flat I am a resident of (one record each).
final myFlatsProvider = FutureProvider<List<ResidentModel>>((ref) async {
  final result = await ref.read(residentMasterRepositoryProvider).listMyFlats();
  return switch (result) {
    RmSuccess(:final data) => data,
    RmFailure() => const <ResidentModel>[],
  };
});

/// Whether the logged-in user is recorded as a tenant of a flat (a tenant has no resident record).
final isLinkedTenantProvider = FutureProvider<bool>((ref) async {
  final response = await ApiClient.instance.get('/tenants/mine');
  return ((response.data as Map)['flat_ids'] as List).isNotEmpty;
});

/// The logged-in user's own resident profile — null if this account has no
/// linked resident record (e.g. Admin/Committee/Staff accounts).
final myResidentProvider = FutureProvider<ResidentModel?>((ref) async {
  final repo = ref.read(residentMasterRepositoryProvider);
  final result = await repo.getMyResident(flatId: ref.watch(selectedFlatIdProvider));
  return switch (result) {
    RmSuccess(:final data) => data,
    RmFailure() => null,
  };
});

/// The logged-in resident's own edit-request history, newest first.
final myEditRequestsProvider = FutureProvider<List<ResidentEditRequestModel>>((ref) async {
  final repo = ref.read(residentMasterRepositoryProvider);
  final result = await repo.listMyEditRequests();
  return switch (result) {
    RmSuccess(:final data) => data,
    RmFailure() => <ResidentEditRequestModel>[],
  };
});

/// Admin/Committee: every edit request still awaiting review.
final pendingEditRequestsProvider = FutureProvider<List<ResidentEditRequestModel>>((ref) async {
  final repo = ref.read(residentMasterRepositoryProvider);
  final result = await repo.listPendingEditRequests();
  return switch (result) {
    RmSuccess(:final data) => data,
    RmFailure() => <ResidentEditRequestModel>[],
  };
});

sealed class EditRequestActionState {}
class EditRequestActionInitial extends EditRequestActionState {}
class EditRequestActionLoading extends EditRequestActionState {}
class EditRequestActionSuccess extends EditRequestActionState {
  final String message;
  EditRequestActionSuccess(this.message);
}
class EditRequestActionError extends EditRequestActionState {
  final String message;
  EditRequestActionError(this.message);
}

class EditRequestActionNotifier extends StateNotifier<EditRequestActionState> {
  final ResidentMasterRepository _repo;
  EditRequestActionNotifier(this._repo) : super(EditRequestActionInitial());

  Future<void> submit(Map<String, dynamic> changes) async {
    state = EditRequestActionLoading();
    final result = await _repo.createEditRequest(changes);
    state = switch (result) {
      RmSuccess() => EditRequestActionSuccess('Change request submitted for approval'),
      RmFailure(:final message) => EditRequestActionError(message),
    };
  }

  Future<void> approve(String id) async {
    state = EditRequestActionLoading();
    final result = await _repo.approveEditRequest(id);
    state = switch (result) {
      RmSuccess() => EditRequestActionSuccess('Change approved'),
      RmFailure(:final message) => EditRequestActionError(message),
    };
  }

  Future<void> reject(String id, String reason) async {
    state = EditRequestActionLoading();
    final result = await _repo.rejectEditRequest(id, reason);
    state = switch (result) {
      RmSuccess() => EditRequestActionSuccess('Change rejected'),
      RmFailure(:final message) => EditRequestActionError(message),
    };
  }

  void reset() => state = EditRequestActionInitial();
}

final editRequestActionProvider =
    StateNotifierProvider<EditRequestActionNotifier, EditRequestActionState>((ref) {
  return EditRequestActionNotifier(ref.read(residentMasterRepositoryProvider));
});

// ── Tenant list state ────────────────────────────────────────────────────────

sealed class TenantListState {}
class TenantListInitial extends TenantListState {}
class TenantListLoading extends TenantListState {}
class TenantListLoaded extends TenantListState {
  final List<TenantModel> tenants;
  /// A full page came back, so there may be more on the server.
  final bool hasMore;
  final bool loadingMore;
  TenantListLoaded(this.tenants, {this.hasMore = false, this.loadingMore = false});
}
class TenantListError extends TenantListState {
  final String message;
  final int? statusCode;
  TenantListError(this.message, {this.statusCode});
}

class TenantListNotifier extends StateNotifier<TenantListState> {
  final ResidentMasterRepository _repo;
  TenantListNotifier(this._repo) : super(TenantListInitial());

  bool? _lastIsActive = true;
  String? _lastSearch;
  String? _lastFlatId;
  String? _lastWingId;
  bool? _lastMovedIn;
  String? _lastAgreement;
  String? _lastPolice;
  bool? _lastKyc;

  Future<void> load({
    bool? isActive = true,
    String? search,
    String? flatId,
    String? wingId,
    bool? movedIn,
    String? agreement,
    String? police,
    bool? kycVerified,
  }) async {
    _lastIsActive = isActive;
    _lastSearch = search;
    _lastFlatId = flatId;
    _lastWingId = wingId;
    _lastMovedIn = movedIn;
    _lastAgreement = agreement;
    _lastPolice = police;
    _lastKyc = kycVerified;
    state = TenantListLoading();
    final result = await _repo.listTenants(
      flatId: flatId, wingId: wingId, movedIn: movedIn, agreement: agreement, police: police,
      kycVerified: kycVerified, isActive: isActive, search: search,
    );
    switch (result) {
      case RmSuccess(:final data): state = TenantListLoaded(data, hasMore: data.length >= kPeoplePageSize);
      case RmFailure(:final message, :final statusCode): state = TenantListError(message, statusCode: statusCode);
    }
  }

  /// Adds the next page to what is already shown, with the filters in force.
  Future<void> loadMore() async {
    final current = state;
    if (current is! TenantListLoaded || !current.hasMore || current.loadingMore) return;
    state = TenantListLoaded(current.tenants, hasMore: true, loadingMore: true);
    final result = await _repo.listTenants(
      flatId: _lastFlatId, wingId: _lastWingId, movedIn: _lastMovedIn, agreement: _lastAgreement, police: _lastPolice,
      kycVerified: _lastKyc, isActive: _lastIsActive, search: _lastSearch, skip: current.tenants.length, limit: kPeoplePageSize,
    );
    switch (result) {
      case RmSuccess(:final data):
        state = TenantListLoaded([...current.tenants, ...data], hasMore: data.length >= kPeoplePageSize);
      case RmFailure():
        state = TenantListLoaded(current.tenants, hasMore: true);
    }
  }

  // See ResidentListNotifier.refresh() — same fix, same reason.
  Future<void> refresh() => load(
        isActive: _lastIsActive, search: _lastSearch, flatId: _lastFlatId, wingId: _lastWingId,
        movedIn: _lastMovedIn, agreement: _lastAgreement, police: _lastPolice, kycVerified: _lastKyc,
      );
}

final tenantListProvider = StateNotifierProvider<TenantListNotifier, TenantListState>((ref) {
  return TenantListNotifier(ref.read(residentMasterRepositoryProvider));
});

// ── Single tenant (detail screen — always fetched fresh) ───────────────────

final tenantDetailProvider = FutureProvider.family<TenantModel, String>((ref, id) async {
  final repo = ref.read(residentMasterRepositoryProvider);
  final result = await repo.getTenant(id);
  return switch (result) {
    RmSuccess(:final data) => data,
    RmFailure(:final message) => throw Exception(message),
  };
});

// ── Tenants by flat ──────────────────────────────────────────────────────────

final tenantsByFlatProvider = FutureProvider.family<List<TenantModel>, String>((ref, flatId) async {
  final repo = ref.read(residentMasterRepositoryProvider);
  final result = await repo.listTenants(flatId: flatId, isActive: true);
  return switch (result) {
    RmSuccess(:final data) => data,
    RmFailure() => <TenantModel>[],
  };
});

// ── Tenant form state (create / edit / renew agreement) ────────────────────

sealed class TenantFormState {}
class TenantFormInitial extends TenantFormState {}
class TenantFormLoading extends TenantFormState {}
class TenantFormSuccess extends TenantFormState {
  final TenantModel tenant;
  final String message;
  TenantFormSuccess(this.tenant, this.message);
}
class TenantFormError extends TenantFormState {
  final String message;
  TenantFormError(this.message);
}
class AgreementRenewalSuccess extends TenantFormState {
  final AgreementModel agreement;
  AgreementRenewalSuccess(this.agreement);
}

class TenantFormNotifier extends StateNotifier<TenantFormState> {
  final ResidentMasterRepository _repo;
  TenantFormNotifier(this._repo) : super(TenantFormInitial());

  Future<void> create(Map<String, dynamic> data) async {
    state = TenantFormLoading();
    final result = await _repo.createTenant(data);
    state = switch (result) {
      RmSuccess(:final data) => TenantFormSuccess(
          data,
          data.warnings.isNotEmpty
              ? 'Tenant added — ${data.warnings.first}'
              : 'Tenant added successfully',
        ),
      RmFailure(:final message) => TenantFormError(message),
    };
  }

  Future<void> update(String id, Map<String, dynamic> data) async {
    state = TenantFormLoading();
    final result = await _repo.updateTenant(id, data);
    state = switch (result) {
      RmSuccess(:final data) => TenantFormSuccess(data, 'Tenant updated successfully'),
      RmFailure(:final message) => TenantFormError(message),
    };
  }

  Future<void> renewAgreement(String tenantId, Map<String, dynamic> data) async {
    state = TenantFormLoading();
    final result = await _repo.renewAgreement(tenantId, data);
    state = switch (result) {
      RmSuccess(:final data) => AgreementRenewalSuccess(data),
      RmFailure(:final message) => TenantFormError(message),
    };
  }

  void reset() => state = TenantFormInitial();
}

final tenantFormProvider = StateNotifierProvider<TenantFormNotifier, TenantFormState>((ref) {
  return TenantFormNotifier(ref.read(residentMasterRepositoryProvider));
});

// ── Agreement history (Phase M1.4-R) ─────────────────────────────────────

/// Full agreement history for a tenant — current + historical, newest first
/// (see backend TenantService.list_agreements). Throws on failure so the UI
/// can distinguish a genuine ERROR state from an empty (but successful) list.
final tenantAgreementsProvider = FutureProvider.family<List<AgreementModel>, String>((ref, tenantId) async {
  final repo = ref.read(residentMasterRepositoryProvider);
  final result = await repo.listTenantAgreements(tenantId);
  return switch (result) {
    RmSuccess(:final data) => data,
    RmFailure(:final message) => throw Exception(message),
  };
});

// ── Occupancy actions (move-in / move-out) ──────────────────────────────────

sealed class OccupancyActionState {}
class OccupancyActionInitial extends OccupancyActionState {}
class OccupancyActionLoading extends OccupancyActionState {}
class OccupancyActionSuccess extends OccupancyActionState {
  final String message;
  OccupancyActionSuccess(this.message);
}
class OccupancyActionError extends OccupancyActionState {
  final String message;
  OccupancyActionError(this.message);
}

class OccupancyActionNotifier extends StateNotifier<OccupancyActionState> {
  final ResidentMasterRepository _repo;
  OccupancyActionNotifier(this._repo) : super(OccupancyActionInitial());

  Future<void> residentMoveIn(String flatId, String residentId, String moveInDate) async {
    state = OccupancyActionLoading();
    final result = await _repo.residentMoveIn(flatId: flatId, residentId: residentId, moveInDate: moveInDate);
    state = switch (result) {
      RmSuccess() => OccupancyActionSuccess('Resident moved in successfully'),
      RmFailure(:final message) => OccupancyActionError(message),
    };
  }

  Future<void> residentMoveOut(String flatId, String residentId, String moveOutDate) async {
    state = OccupancyActionLoading();
    final result = await _repo.residentMoveOut(flatId: flatId, residentId: residentId, moveOutDate: moveOutDate);
    state = switch (result) {
      RmSuccess() => OccupancyActionSuccess('Resident moved out successfully'),
      RmFailure(:final message) => OccupancyActionError(message),
    };
  }

  Future<void> ownershipTransfer({required String flatId, required String fromResidentId, required String newOwnerId,
      required String transferDate, String? shareCertificateNo, String? deedReference, String? notes}) async {
    state = OccupancyActionLoading();
    final result = await _repo.ownershipTransfer(flatId: flatId, newOwnerId: newOwnerId, transferDate: transferDate,
        previousOwnerIds: [fromResidentId], shareCertificateNo: shareCertificateNo, deedReference: deedReference, notes: notes);
    state = switch (result) {
      RmSuccess() => OccupancyActionSuccess('Ownership transfer recorded'),
      RmFailure(:final message) => OccupancyActionError(message),
    };
  }

  Future<void> tenantMoveIn(String flatId, String tenantId, String moveInDate) async {
    state = OccupancyActionLoading();
    final result = await _repo.tenantMoveIn(flatId: flatId, tenantId: tenantId, moveInDate: moveInDate);
    state = switch (result) {
      RmSuccess() => OccupancyActionSuccess('Tenant moved in successfully'),
      RmFailure(:final message) => OccupancyActionError(message),
    };
  }

  Future<void> tenantMoveOut(String flatId, String tenantId, String moveOutDate) async {
    state = OccupancyActionLoading();
    final result = await _repo.tenantMoveOut(flatId: flatId, tenantId: tenantId, moveOutDate: moveOutDate);
    state = switch (result) {
      RmSuccess() => OccupancyActionSuccess('Tenant moved out successfully'),
      RmFailure(:final message) => OccupancyActionError(message),
    };
  }

  void reset() => state = OccupancyActionInitial();
}

final occupancyActionProvider = StateNotifierProvider<OccupancyActionNotifier, OccupancyActionState>((ref) {
  return OccupancyActionNotifier(ref.read(residentMasterRepositoryProvider));
});

// ── Flat occupancy history ──────────────────────────────────────────────────

final flatHistoryProvider = FutureProvider.family<List<OccupancyLogModel>, String>((ref, flatId) async {
  final repo = ref.read(residentMasterRepositoryProvider);
  final result = await repo.getFlatHistory(flatId);
  return switch (result) {
    RmSuccess(:final data) => data,
    RmFailure() => <OccupancyLogModel>[],
  };
});

// ── Tenant family ─────────────────────────────────────────────────────────

final tenantFamilyProvider = FutureProvider.family<List<TenantFamilyModel>, String>((ref, tenantId) async {
  final result = await ref.read(residentMasterRepositoryProvider).tenantFamily(tenantId);
  return switch (result) {
    RmSuccess(:final data) => data,
    RmFailure(:final message) => throw Exception(message),
  };
});

// ── Vehicles by flat ──────────────────────────────────────────────────────

final vehiclesByFlatProvider =
    AsyncNotifierProviderFamily<VehiclesByFlatNotifier, List<VehicleModel>, String>(
        VehiclesByFlatNotifier.new);

class VehiclesByFlatNotifier extends FamilyAsyncNotifier<List<VehicleModel>, String> {
  @override
  Future<List<VehicleModel>> build(String flatId) async {
    final repo = ref.read(residentMasterRepositoryProvider);
    final result = await repo.vehiclesByFlat(flatId);
    return switch (result) {
      RmSuccess(:final data) => data,
      RmFailure(:final message) => throw Exception(message),
    };
  }

  Future<void> refresh() async {
    state = const AsyncLoading();
    state = await AsyncValue.guard(() => build(arg));
  }

  /// Fetch again without blanking what is shown; on failure the list stays as it is.
  Future<void> _reload() async {
    final result = await ref.read(residentMasterRepositoryProvider).vehiclesByFlat(arg);
    if (result case RmSuccess(:final data)) state = AsyncData(data);
  }

  Future<void> setPrimary(String id) async {
    final result = await ref.read(residentMasterRepositoryProvider).setPrimaryVehicle(id);
    if (result case RmFailure(:final message)) throw Exception(message);
    await _reload();
  }

  Future<VehicleModel> add(Map<String, dynamic> data) async {
    final repo = ref.read(residentMasterRepositoryProvider);
    final result = await repo.createVehicle(data);
    switch (result) {
      case RmSuccess(:final data):
        state = AsyncData([...(state.valueOrNull ?? []), data]);
        return data;
      case RmFailure(:final message):
        throw Exception(message);
    }
  }

  Future<VehicleModel> edit(String id, Map<String, dynamic> data) async {
    final repo = ref.read(residentMasterRepositoryProvider);
    final result = await repo.updateVehicle(id, data);
    switch (result) {
      case RmSuccess(:final data):
        state = AsyncData(state.valueOrNull?.map((v) => v.id == id ? data : v).toList() ?? [data]);
        await _reload();          // a change of type can move which one is primary
        return data;
      case RmFailure(:final message):
        throw Exception(message);
    }
  }

  Future<void> remove(String id) async {
    final repo = ref.read(residentMasterRepositoryProvider);
    final result = await repo.deregisterVehicle(id);
    switch (result) {
      case RmSuccess():
        state = AsyncData(state.valueOrNull?.where((v) => v.id != id).toList() ?? []);
        await _reload();          // removing the primary passes it to another
      case RmFailure(:final message):
        throw Exception(message);
    }
  }
}


// ── Counts under the current filters ─────────────────────────────────────────

/// What a count asks for: the filters the Residents and Tenants lists share, and those only one of them has. A record,
/// so two equal queries are one provider and the number is fetched once.
typedef PeopleCountQuery = ({
  String? wingId,
  String? flatId,
  bool? isActive,
  bool? movedIn,
  bool? isPrimary,
  String? search,
  String? residentType,
  String? agreement,
  String? police,
  bool? kycVerified,
});

/// How many residents match [PeopleCountQuery]; null when it could not be counted (the screen then shows a dash).
final residentCountProvider = FutureProvider.autoDispose.family<int?, PeopleCountQuery>((ref, q) async {
  final result = await ref.read(residentMasterRepositoryProvider).countResidents(
        flatId: q.flatId, wingId: q.wingId, residentType: q.residentType, isActive: q.isActive,
        movedIn: q.movedIn, isPrimary: q.isPrimary, search: q.search,
      );
  return switch (result) { RmSuccess(:final data) => data, _ => null };
});

/// How many tenants match [PeopleCountQuery]; null when it could not be counted.
final tenantCountProvider = FutureProvider.autoDispose.family<int?, PeopleCountQuery>((ref, q) async {
  final result = await ref.read(residentMasterRepositoryProvider).countTenants(
        flatId: q.flatId, wingId: q.wingId, isActive: q.isActive, movedIn: q.movedIn, agreement: q.agreement,
        police: q.police, kycVerified: q.kycVerified, search: q.search,
      );
  return switch (result) { RmSuccess(:final data) => data, _ => null };
});
