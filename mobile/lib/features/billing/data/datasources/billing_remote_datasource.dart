import 'dart:typed_data';
import 'package:dio/dio.dart';
import 'package:ar_society_app/core/api/api_client.dart';
import 'package:ar_society_app/features/billing/data/models/billing_models.dart';

/// Calls FastAPI /billing/online-payments/* endpoints.
/// API prefix: /api/v1/billing
class BillingRemoteDataSource {
  final Dio _dio;
  BillingRemoteDataSource({Dio? dio}) : _dio = dio ?? ApiClient.instance;

  /// POST /billing/online-payments (multipart: form fields + optional
  /// screenshot file — required only for the online payment modes, see
  /// kScreenshotRequiredModes).
  Future<OnlinePaymentModel> submitOnlinePayment({
    required String flatId,
    required double amount,
    required DateTime paymentDate,
    required String paymentMode,
    String? billId,
    String purpose = 'maintenance',
    String? transactionRef,
    String? bankName,
    String? notes,
    Uint8List? screenshotBytes,
    String? screenshotFileName,
    String screenshotMimeType = 'image/jpeg',
  }) async {
    final formData = FormData.fromMap({
      'flat_id': flatId,
      'amount': amount.toString(),
      'payment_date': paymentDate.toIso8601String().split('T').first,
      'payment_mode': paymentMode,
      'purpose': purpose,
      if (billId != null) 'bill_id': billId,
      if (transactionRef != null && transactionRef.isNotEmpty) 'transaction_ref': transactionRef,
      if (bankName != null && bankName.isNotEmpty) 'bank_name': bankName,
      if (notes != null && notes.isNotEmpty) 'notes': notes,
      if (screenshotBytes != null && screenshotFileName != null)
        'screenshot': MultipartFile.fromBytes(
          screenshotBytes,
          filename: screenshotFileName,
          contentType: DioMediaType.parse(screenshotMimeType),
        ),
    });
    final r = await _dio.post('/billing/online-payments', data: formData);
    return OnlinePaymentModel.fromJson(r.data as Map<String, dynamic>);
  }

  /// GET /billing/bills/flat/{flat_id}
  Future<List<BillModel>> getFlatBills(String flatId, {bool outstandingOnly = false}) async {
    final r = await _dio.get(
      '/billing/bills/flat/$flatId',
      queryParameters: {if (outstandingOnly) 'outstanding_only': true},
    );
    return (r.data as List).map((e) => BillModel.fromJson(e as Map<String, dynamic>)).toList();
  }

  /// GET /billing/online-payments/society/{society_id}
  Future<List<OnlinePaymentModel>> listOnlinePayments(
    String societyId, {
    String? status,
    String? wingId,
    String? flatId,
  }) async {
    // Every page: an imported sheet of advances is longer than one, and each row has to be openable to be corrected.
    const page = 200;
    final all = <OnlinePaymentModel>[];
    while (true) {
      final r = await _dio.get(
        '/billing/online-payments/society/$societyId',
        queryParameters: {
          if (status != null) 'status': status,
          if (wingId != null) 'wing_id': wingId,
          if (flatId != null) 'flat_id': flatId,
          'skip': all.length,
          'limit': page,
        },
      );
      final rows = r.data as List;
      all.addAll(rows.map((e) => OnlinePaymentModel.fromJson(e as Map<String, dynamic>)));
      if (rows.length < page) return all;
    }
  }

  /// GET /billing/online-payments/{id}
  Future<OnlinePaymentModel> getOnlinePayment(String id) async {
    final r = await _dio.get('/billing/online-payments/$id');
    return OnlinePaymentModel.fromJson(r.data as Map<String, dynamic>);
  }

  /// PATCH /billing/online-payments/{id}/status
  Future<OnlinePaymentModel> updateStatus(String id, String status, {String? reviewNotes}) async {
    final r = await _dio.patch(
      '/billing/online-payments/$id/status',
      data: {'status': status, if (reviewNotes != null) 'review_notes': reviewNotes},
    );
    return OnlinePaymentModel.fromJson(r.data as Map<String, dynamic>);
  }

  /// PATCH /billing/online-payments/{id}/date
  Future<OnlinePaymentModel> changePaymentDate(String id, DateTime date, String reason) async {
    final r = await _dio.patch(
      '/billing/online-payments/$id/date',
      data: {'payment_date': date.toIso8601String().split('T').first, 'reason': reason},
    );
    return OnlinePaymentModel.fromJson(r.data as Map<String, dynamic>);
  }

  /// PUT /billing/online-payments/{id}: correct an advance not yet set off against any bill (society admin).
  Future<OnlinePaymentModel> editPayment(String id, Map<String, dynamic> data) async {
    final r = await _dio.put('/billing/online-payments/$id', data: data);
    return OnlinePaymentModel.fromJson(r.data as Map<String, dynamic>);
  }

  /// GET /billing/online-payments/{id}/screenshot
  Future<Uint8List> getScreenshotBytes(String id) async {
    final r = await _dio.get<List<int>>(
      '/billing/online-payments/$id/screenshot',
      options: Options(responseType: ResponseType.bytes),
    );
    return Uint8List.fromList(r.data!);
  }

  /// GET /billing/online-payments/{id}/receipt
  Future<Uint8List> getReceiptPdfBytes(String id) async {
    final r = await _dio.get<List<int>>(
      '/billing/online-payments/$id/receipt',
      options: Options(responseType: ResponseType.bytes),
    );
    return Uint8List.fromList(r.data!);
  }

  /// GET /billing/online-payments/society/{society_id}/export
  Future<String> exportCsv(String societyId, {String? status, String? wingId, String? flatId}) async {
    final r = await _dio.get<String>(
      '/billing/online-payments/society/$societyId/export',
      queryParameters: {
        if (status != null) 'status': status,
        if (wingId != null) 'wing_id': wingId,
        if (flatId != null) 'flat_id': flatId,
      },
      options: Options(responseType: ResponseType.plain),
    );
    return r.data!;
  }

  /// POST /billing/bank-reconciliation/society/{society_id}/import
  /// (multipart upload: the bank's statement PDF, or a CSV — Date, Description, Amount, optional Reference)
  Future<List<BankStatementEntryModel>> importBankStatement(
    String societyId, {
    required Uint8List csvBytes,
    required String fileName,
  }) async {
    final formData = FormData.fromMap({
      'statement': MultipartFile.fromBytes(csvBytes, filename: fileName,
          contentType: DioMediaType.parse(fileName.toLowerCase().endsWith('.pdf') ? 'application/pdf' : 'text/csv')),
    });
    final r = await _dio.post(
      '/billing/bank-reconciliation/society/$societyId/import',
      data: formData,
    );
    return (r.data as List)
        .map((e) => BankStatementEntryModel.fromJson(e as Map<String, dynamic>))
        .toList();
  }

  /// GET /billing/bank-reconciliation/society/{society_id}
  Future<List<BankStatementEntryModel>> listBankStatementEntries(
    String societyId, {
    String? matchStatus,
    int skip = 0,
    int limit = 100,
  }) async {
    final r = await _dio.get(
      '/billing/bank-reconciliation/society/$societyId',
      queryParameters: {
        if (matchStatus != null) 'match_status': matchStatus,
        'skip': skip,
        'limit': limit,
      },
    );
    return (r.data as List)
        .map((e) => BankStatementEntryModel.fromJson(e as Map<String, dynamic>))
        .toList();
  }

  /// GET /billing/bank-reconciliation/{entry_id}/candidates
  Future<List<OnlinePaymentModel>> getBankMatchCandidates(String entryId) async {
    final r = await _dio.get('/billing/bank-reconciliation/$entryId/candidates');
    return (r.data as List)
        .map((e) => OnlinePaymentModel.fromJson(e as Map<String, dynamic>))
        .toList();
  }

  /// POST /billing/bank-reconciliation/{entry_id}/confirm
  Future<BankStatementEntryModel> confirmBankMatch(String entryId, String submissionId) async {
    final r = await _dio.post(
      '/billing/bank-reconciliation/$entryId/confirm',
      data: {'submission_id': submissionId},
    );
    return BankStatementEntryModel.fromJson(r.data as Map<String, dynamic>);
  }

  /// POST /billing/bank-reconciliation/{entry_id}/ignore
  Future<BankStatementEntryModel> ignoreBankEntry(String entryId, {String? reason}) async {
    final r = await _dio.post(
      '/billing/bank-reconciliation/$entryId/ignore',
      data: {if (reason != null) 'reason': reason},
    );
    return BankStatementEntryModel.fromJson(r.data as Map<String, dynamic>);
  }
}
