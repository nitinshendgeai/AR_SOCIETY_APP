import 'package:dio/dio.dart';
import 'package:ar_society_app/core/api/api_client.dart';
import 'package:ar_society_app/features/resident_master/data/models/resident_master_models.dart';

/// Calls FastAPI /residents, /tenants, /occupancy, /vehicles endpoints
/// (Phase M1.2/M1.3 backend). API prefix: /api/v1.
class ResidentMasterRemoteDataSource {
  final Dio _dio;
  ResidentMasterRemoteDataSource({Dio? dio}) : _dio = dio ?? ApiClient.instance;

  // ── Residents ──────────────────────────────────────────────────────────

  /// POST /residents/
  Future<ResidentModel> createResident(Map<String, dynamic> data) async {
    final r = await _dio.post('/residents/', data: data);
    return ResidentModel.fromJson(r.data as Map<String, dynamic>);
  }

  /// GET /residents/?flat_id=&wing_id=&resident_type=&is_active=&moved_in=&search=&skip=&limit=
  Future<List<ResidentModel>> listResidents({
    String? flatId,
    String? wingId,
    String? residentType,
    bool? isActive,
    bool? movedIn,
    bool? isPrimary,
    String? search,
    int skip = 0,
    int limit = 50,
  }) async {
    final r = await _dio.get('/residents/', queryParameters: {
      if (flatId != null) 'flat_id': flatId,
      if (wingId != null) 'wing_id': wingId,
      if (movedIn != null) 'moved_in': movedIn,
      if (isPrimary != null) 'is_primary': isPrimary,
      if (residentType != null) 'resident_type': residentType,
      if (isActive != null) 'is_active': isActive,
      if (search != null && search.isNotEmpty) 'search': search,
      'skip': skip,
      'limit': limit,
    });
    return (r.data as List)
        .map((e) => ResidentModel.fromJson(e as Map<String, dynamic>))
        .toList();
  }

  /// GET /residents/count?flat_id=&wing_id=&resident_type=&is_active=&moved_in=&search= : how many residents match the
  /// same filters as the list, whatever the paging.
  Future<int> countResidents({
    String? flatId,
    String? wingId,
    String? residentType,
    bool? isActive,
    bool? movedIn,
    bool? isPrimary,
    String? search,
  }) async {
    final r = await _dio.get('/residents/count', queryParameters: {
      if (flatId != null) 'flat_id': flatId,
      if (wingId != null) 'wing_id': wingId,
      if (movedIn != null) 'moved_in': movedIn,
      if (isPrimary != null) 'is_primary': isPrimary,
      if (residentType != null) 'resident_type': residentType,
      if (isActive != null) 'is_active': isActive,
      if (search != null && search.isNotEmpty) 'search': search,
    });
    return ((r.data as Map<String, dynamic>)['count'] as num).toInt();
  }

  /// GET /residents/{id}
  Future<ResidentModel> getResident(String id) async {
    final r = await _dio.get('/residents/$id');
    return ResidentModel.fromJson(r.data as Map<String, dynamic>);
  }

  /// DELETE /residents/{id}: refused (409, with the reason) once there is bills, a move-out or other history.
  Future<void> deleteResident(String id) => _dio.delete('/residents/$id');

  /// POST /residents/{id}/login (Admin): the answer says what happened, with a temporary password shown only once.
  Future<String> createResidentLogin(String id) async {
    final r = await _dio.post('/residents/$id/login');
    return (r.data as Map<String, dynamic>)['message'] as String;
  }

  /// DELETE /tenants/{id}: refused (409, with the reason) once there are renewed agreements, a move-out or other history.
  Future<void> deleteTenant(String id) => _dio.delete('/tenants/$id');

  /// PATCH /residents/{id}
  Future<ResidentModel> updateResident(String id, Map<String, dynamic> data) async {
    final r = await _dio.patch('/residents/$id', data: data);
    return ResidentModel.fromJson(r.data as Map<String, dynamic>);
  }

  /// GET /residents/me
  Future<ResidentModel> getMyResident({String? flatId}) async {
    final r = await _dio.get('/residents/me', queryParameters: {if (flatId != null) 'flat_id': flatId});
    return ResidentModel.fromJson(r.data as Map<String, dynamic>);
  }

  /// GET /residents/mine — every flat I am a resident of.
  Future<List<ResidentModel>> listMyFlats() async {
    final r = await _dio.get('/residents/mine');
    return (r.data as List).map((e) => ResidentModel.fromJson(e as Map<String, dynamic>)).toList();
  }

  // ── Resident self-service edit requests ───────────────────────────────

  /// POST /residents/edit-requests
  Future<ResidentEditRequestModel> createEditRequest(Map<String, dynamic> data) async {
    final r = await _dio.post('/residents/edit-requests', data: data);
    return ResidentEditRequestModel.fromJson(r.data as Map<String, dynamic>);
  }

  /// GET /residents/edit-requests/mine
  Future<List<ResidentEditRequestModel>> listMyEditRequests() async {
    final r = await _dio.get('/residents/edit-requests/mine');
    return (r.data as List)
        .map((e) => ResidentEditRequestModel.fromJson(e as Map<String, dynamic>))
        .toList();
  }

  /// GET /residents/edit-requests/pending
  Future<List<ResidentEditRequestModel>> listPendingEditRequests() async {
    final r = await _dio.get('/residents/edit-requests/pending');
    return (r.data as List)
        .map((e) => ResidentEditRequestModel.fromJson(e as Map<String, dynamic>))
        .toList();
  }

  /// POST /residents/edit-requests/{id}/approve
  Future<ResidentEditRequestModel> approveEditRequest(String id) async {
    final r = await _dio.post('/residents/edit-requests/$id/approve');
    return ResidentEditRequestModel.fromJson(r.data as Map<String, dynamic>);
  }

  /// POST /residents/edit-requests/{id}/reject
  Future<ResidentEditRequestModel> rejectEditRequest(String id, String reason) async {
    final r = await _dio.post('/residents/edit-requests/$id/reject', data: {'reason': reason});
    return ResidentEditRequestModel.fromJson(r.data as Map<String, dynamic>);
  }

  // ── Tenants ────────────────────────────────────────────────────────────

  /// POST /tenants/
  Future<TenantModel> createTenant(Map<String, dynamic> data) async {
    final r = await _dio.post('/tenants/', data: data);
    return TenantModel.fromJson(r.data as Map<String, dynamic>);
  }

  /// GET /tenants/?flat_id=&wing_id=&is_active=&moved_in=&agreement=&police=&kyc_verified=&search=&skip=&limit=
  Future<List<TenantModel>> listTenants({
    String? flatId,
    String? wingId,
    bool? isActive,
    bool? movedIn,
    String? agreement,
    String? police,
    bool? kycVerified,
    String? search,
    int skip = 0,
    int limit = 50,
  }) async {
    final r = await _dio.get('/tenants/', queryParameters: {
      if (flatId != null) 'flat_id': flatId,
      if (wingId != null) 'wing_id': wingId,
      if (movedIn != null) 'moved_in': movedIn,
      if (agreement != null) 'agreement': agreement,
      if (police != null) 'police': police,
      if (kycVerified != null) 'kyc_verified': kycVerified,
      if (isActive != null) 'is_active': isActive,
      if (search != null && search.isNotEmpty) 'search': search,
      'skip': skip,
      'limit': limit,
    });
    return (r.data as List)
        .map((e) => TenantModel.fromJson(e as Map<String, dynamic>))
        .toList();
  }

  /// GET /tenants/count?flat_id=&wing_id=&is_active=&moved_in=&agreement=&police=&kyc_verified=&search= : how many
  /// tenants match the same filters as the list, whatever the paging.
  Future<int> countTenants({
    String? flatId,
    String? wingId,
    bool? isActive,
    bool? movedIn,
    String? agreement,
    String? police,
    bool? kycVerified,
    String? search,
  }) async {
    final r = await _dio.get('/tenants/count', queryParameters: {
      if (flatId != null) 'flat_id': flatId,
      if (wingId != null) 'wing_id': wingId,
      if (movedIn != null) 'moved_in': movedIn,
      if (agreement != null) 'agreement': agreement,
      if (police != null) 'police': police,
      if (kycVerified != null) 'kyc_verified': kycVerified,
      if (isActive != null) 'is_active': isActive,
      if (search != null && search.isNotEmpty) 'search': search,
    });
    return ((r.data as Map<String, dynamic>)['count'] as num).toInt();
  }

  /// GET /tenants/{id}
  Future<TenantModel> getTenant(String id) async {
    final r = await _dio.get('/tenants/$id');
    return TenantModel.fromJson(r.data as Map<String, dynamic>);
  }

  /// PATCH /tenants/{id}
  Future<TenantModel> updateTenant(String id, Map<String, dynamic> data) async {
    final r = await _dio.patch('/tenants/$id', data: data);
    return TenantModel.fromJson(r.data as Map<String, dynamic>);
  }

  /// POST /tenants/{id}/renew-agreement
  Future<AgreementModel> renewAgreement(String tenantId, Map<String, dynamic> data) async {
    final r = await _dio.post('/tenants/$tenantId/renew-agreement', data: data);
    return AgreementModel.fromJson(r.data as Map<String, dynamic>);
  }

  /// GET /tenants/{id}/agreements — full history, newest first (Phase M1.4-R)
  Future<List<AgreementModel>> listTenantAgreements(String tenantId) async {
    final r = await _dio.get('/tenants/$tenantId/agreements');
    return (r.data as List)
        .map((e) => AgreementModel.fromJson(e as Map<String, dynamic>))
        .toList();
  }

  // ── Occupancy ──────────────────────────────────────────────────────────

  /// POST /occupancy/resident/move-in
  Future<void> residentMoveIn({
    required String flatId,
    required String residentId,
    required String moveInDate,
  }) async {
    await _dio.post('/occupancy/resident/move-in', data: {
      'flat_id': flatId,
      'resident_id': residentId,
      'move_in_date': moveInDate,
    });
  }

  /// POST /occupancy/resident/move-out
  Future<void> residentMoveOut({
    required String flatId,
    required String residentId,
    required String moveOutDate,
  }) async {
    await _dio.post('/occupancy/resident/move-out', data: {
      'flat_id': flatId,
      'resident_id': residentId,
      'move_out_date': moveOutDate,
    });
  }

  /// POST /occupancy/ownership-transfer — previous owner(s) out, new owner in, one ownership-transfer entry.
  Future<void> ownershipTransfer({
    required String flatId,
    required String newOwnerId,
    required String transferDate,
    List<String>? previousOwnerIds,
    String? shareCertificateNo,
    String? deedReference,
    String? notes,
  }) async {
    await _dio.post('/occupancy/ownership-transfer', data: {
      'flat_id': flatId,
      'new_owner_id': newOwnerId,
      'transfer_date': transferDate,
      if (previousOwnerIds != null) 'previous_owner_ids': previousOwnerIds,
      if (shareCertificateNo != null && shareCertificateNo.isNotEmpty) 'share_certificate_no': shareCertificateNo,
      if (deedReference != null && deedReference.isNotEmpty) 'deed_reference': deedReference,
      if (notes != null && notes.isNotEmpty) 'notes': notes,
    });
  }

  /// POST /occupancy/tenant/move-in
  Future<void> tenantMoveIn({
    required String flatId,
    required String tenantId,
    required String moveInDate,
    bool createAgreement = true,
  }) async {
    await _dio.post('/occupancy/tenant/move-in', data: {
      'flat_id': flatId,
      'tenant_id': tenantId,
      'move_in_date': moveInDate,
      'create_agreement': createAgreement,
    });
  }

  /// POST /occupancy/tenant/move-out
  Future<void> tenantMoveOut({
    required String flatId,
    required String tenantId,
    required String moveOutDate,
  }) async {
    await _dio.post('/occupancy/tenant/move-out', data: {
      'flat_id': flatId,
      'tenant_id': tenantId,
      'move_out_date': moveOutDate,
    });
  }

  /// GET /occupancy/flat/{flat_id}/history
  Future<List<OccupancyLogModel>> getFlatHistory(String flatId) async {
    final r = await _dio.get('/occupancy/flat/$flatId/history');
    return (r.data as List)
        .map((e) => OccupancyLogModel.fromJson(e as Map<String, dynamic>))
        .toList();
  }

  // ── Tenant family ──────────────────────────────────────────────────────

  /// GET /tenants/{id}/family
  Future<List<TenantFamilyModel>> tenantFamily(String tenantId) async {
    final r = await _dio.get('/tenants/$tenantId/family');
    return (r.data as List).map((e) => TenantFamilyModel.fromJson(e as Map<String, dynamic>)).toList();
  }

  /// POST /tenants/{id}/family
  Future<TenantFamilyModel> addTenantFamily(String tenantId, Map<String, dynamic> data) async {
    final r = await _dio.post('/tenants/$tenantId/family', data: data);
    return TenantFamilyModel.fromJson(r.data as Map<String, dynamic>);
  }

  /// DELETE /tenants/{id}/family/{member_id}
  Future<void> removeTenantFamily(String tenantId, String memberId) =>
      _dio.delete('/tenants/$tenantId/family/$memberId');

  // ── Vehicles ───────────────────────────────────────────────────────────

  /// POST /vehicles/
  Future<VehicleModel> createVehicle(Map<String, dynamic> data) async {
    final r = await _dio.post('/vehicles/', data: data);
    return VehicleModel.fromJson(r.data as Map<String, dynamic>);
  }

  /// PATCH /vehicles/{id}
  Future<VehicleModel> updateVehicle(String id, Map<String, dynamic> data) async {
    final r = await _dio.patch('/vehicles/$id', data: data);
    return VehicleModel.fromJson(r.data as Map<String, dynamic>);
  }

  /// POST /vehicles/{id}/primary
  Future<void> setPrimaryVehicle(String id) => _dio.post('/vehicles/$id/primary');

  /// GET /vehicles/flat/{flat_id}
  Future<List<VehicleModel>> vehiclesByFlat(String flatId) async {
    final r = await _dio.get('/vehicles/flat/$flatId');
    return (r.data as List)
        .map((e) => VehicleModel.fromJson(e as Map<String, dynamic>))
        .toList();
  }

  /// DELETE /vehicles/{id} (deregister — soft delete)
  Future<void> deregisterVehicle(String id) async {
    await _dio.delete('/vehicles/$id');
  }
}
