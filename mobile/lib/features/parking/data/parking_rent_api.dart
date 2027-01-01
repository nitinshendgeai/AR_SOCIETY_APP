import 'dart:typed_data';

import 'package:dio/dio.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'package:ar_society_app/core/api/api_client.dart';

/// One line of the rented parking register. A record only: it changes no bill and no account.
class ParkingRent {
  final String id, ownerFlatId, ownerWing, ownerFlat, renterFlatId, renterWing, renterFlat, status;
  final String? ownerName, renterName, parkingNumber, notes;
  final double monthlyRent;
  final String startDate;
  final String? endDate;
  ParkingRent.fromJson(Map<String, dynamic> j)
      : id = j['id'] as String,
        ownerFlatId = j['owner_flat_id'] as String,
        ownerWing = j['owner_wing'] as String,
        ownerFlat = j['owner_flat'] as String,
        ownerName = j['owner_name'] as String?,
        renterFlatId = j['renter_flat_id'] as String,
        renterWing = j['renter_wing'] as String,
        renterFlat = j['renter_flat'] as String,
        renterName = j['renter_name'] as String?,
        parkingNumber = j['parking_number'] as String?,
        monthlyRent = (j['monthly_rent'] as num).toDouble(),
        startDate = j['start_date'] as String,
        endDate = j['end_date'] as String?,
        status = j['status'] as String,
        notes = j['notes'] as String?;
}

class ParkingRentApi {
  ParkingRentApi([Dio? dio]) : _dio = dio ?? ApiClient.instance;
  final Dio _dio;

  Future<List<ParkingRent>> register(String societyId) async =>
      [for (final r in (await _dio.get('/parking/rents/society/$societyId')).data as List) ParkingRent.fromJson((r as Map).cast())];

  Future<void> save(String societyId, Map<String, dynamic> body, {String? id}) => id == null
      ? _dio.post('/parking/rents', data: {...body, 'society_id': societyId})
      : _dio.put('/parking/rents/$id', data: body);

  Future<void> remove(String id) => _dio.delete('/parking/rents/$id');

  Future<Uint8List> file(String societyId, String format, {String? status}) async {
    final r = await _dio.get<List<int>>('/parking/rents/society/$societyId/file',
        queryParameters: {'format': format, if (status != null) 'status': status},
        options: Options(responseType: ResponseType.bytes));
    return Uint8List.fromList(r.data!);
  }
}

final parkingRentApiProvider = Provider<ParkingRentApi>((_) => ParkingRentApi());

final parkingRentsProvider = FutureProvider.autoDispose.family<List<ParkingRent>, String>(
    (ref, societyId) => ref.watch(parkingRentApiProvider).register(societyId));
