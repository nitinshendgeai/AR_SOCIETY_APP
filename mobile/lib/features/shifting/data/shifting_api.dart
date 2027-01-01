import 'dart:typed_data';

import 'package:dio/dio.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'package:ar_society_app/core/api/api_client.dart';

typedef Json = Map<String, dynamic>;

/// The shifting charges endpoints. The server decides what each person may do; the `can_…` flags it sends are only
/// used to choose which buttons to show.
class ShiftingApi {
  ShiftingApi([Dio? dio]) : _dio = dio ?? ApiClient.instance;
  final Dio _dio;

  Json _map(Response<dynamic> r) => Map<String, dynamic>.from(r.data as Map);
  List<Json> _list(Response<dynamic> r) => [for (final x in r.data as List) Map<String, dynamic>.from(x as Map)];

  Future<Json> me() async => _map(await _dio.get('/shifting/me'));
  Future<Json> people(String flatId) async => _map(await _dio.get('/shifting/flats/$flatId/people'));
  Future<Json> unpaid(String flatId) async => _map(await _dio.get('/shifting/flats/$flatId/unpaid'));

  Future<List<Json>> requests(String societyId) async =>
      _list(await _dio.get('/shifting/requests/society/$societyId', queryParameters: {'limit': 500}));
  Future<Json> request(String id) async => _map(await _dio.get('/shifting/requests/$id'));
  Future<Json> create(Json body) async => _map(await _dio.post('/shifting/requests', data: body));

  /// approve / reject / withdraw.
  Future<void> act(String id, String action, {String? note, String? reason}) => _dio.post(
      '/shifting/requests/$id/$action',
      data: {if (note != null) 'note': note, if (reason != null) 'reason': reason});

  Future<void> addDocument(String id, Uint8List bytes, String fileName, String mimeType) => _dio.post(
      '/shifting/requests/$id/documents',
      data: FormData.fromMap(
          {'file': MultipartFile.fromBytes(bytes, filename: fileName, contentType: DioMediaType.parse(mimeType))}));

  Future<Uint8List> _bytes(String path, [Json? query]) async {
    final r = await _dio.get<List<int>>(path, queryParameters: query, options: Options(responseType: ResponseType.bytes));
    return Uint8List.fromList(r.data!);
  }

  Future<Uint8List> documentBytes(String documentId) => _bytes('/shifting/documents/$documentId');
  Future<Uint8List> receiptPdf(String paymentId) => _bytes('/shifting/payments/$paymentId/receipt.pdf');

  Future<Json> collect(String requestId, Json body) async =>
      _map(await _dio.post('/shifting/requests/$requestId/payment', data: body));
  Future<void> cancelReceipt(String paymentId, String reason) =>
      _dio.post('/shifting/payments/$paymentId/cancel', data: {'reason': reason});

  Future<Json> billed(String requestId) async => _map(await _dio.get('/shifting/requests/$requestId/billed'));

  /// link / dismiss / close / reopen a charge that is on a maintenance bill.
  Future<void> settle(String requestId, String action, Json body) =>
      _dio.post('/shifting/requests/$requestId/billed/$action', data: body);

  Future<Json> settings(String societyId) async => _map(await _dio.get('/shifting/settings/$societyId'));
  Future<Json> saveSettings(String societyId, Json body) async =>
      _map(await _dio.put('/shifting/settings/$societyId', data: body));

  Future<Json> register(String societyId, Map<String, String> query) async =>
      _map(await _dio.get('/shifting/register/$societyId', queryParameters: query));
  Future<Uint8List> registerFile(String societyId, Map<String, String> query, String format) =>
      _bytes('/shifting/register/$societyId', {...query, 'format': format});
  Future<Json> billedRegister(String societyId) async => _map(await _dio.get('/shifting/billed/$societyId'));
  Future<Uint8List> billedRegisterFile(String societyId, String format) =>
      _bytes('/shifting/billed/$societyId', {'format': format});
}

final shiftingApiProvider = Provider<ShiftingApi>((_) => ShiftingApi());

final shiftingMeProvider = FutureProvider.autoDispose<Json>((ref) => ref.watch(shiftingApiProvider).me());

final shiftingRequestsProvider = FutureProvider.autoDispose
    .family<List<Json>, String>((ref, societyId) => ref.watch(shiftingApiProvider).requests(societyId));

final shiftingRequestProvider =
    FutureProvider.autoDispose.family<Json, String>((ref, id) => ref.watch(shiftingApiProvider).request(id));

final shiftingBilledProvider =
    FutureProvider.autoDispose.family<Json, String>((ref, id) => ref.watch(shiftingApiProvider).billed(id));

final shiftingUnpaidProvider =
    FutureProvider.autoDispose.family<Json, String>((ref, flatId) => ref.watch(shiftingApiProvider).unpaid(flatId));
