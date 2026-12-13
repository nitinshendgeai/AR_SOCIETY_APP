import 'dart:typed_data';

import 'package:dio/dio.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:ar_society_app/core/api/api_client.dart';

/// Shown on a bill that was settled against a developer advance, and on the resident's ledger.
const kDeveloperAdvanceNotice =
    'This maintenance demand has been settled against an advance previously paid to the developer. '
    'No new payment was received by the society for this adjustment.';

/// Money arrives from the server as a decimal string; it is only ever shown, never calculated on here.
String advMoney(Object? v) {
  final s = '${v ?? '0'}';
  final d = double.tryParse(s) ?? 0;
  final neg = d < 0;
  final parts = d.abs().toStringAsFixed(2).split('.');
  var whole = parts[0];
  if (whole.length > 3) {
    final tail = whole.substring(whole.length - 3);
    var head = whole.substring(0, whole.length - 3);
    final groups = <String>[];
    while (head.length > 2) {
      groups.insert(0, head.substring(head.length - 2));
      head = head.substring(0, head.length - 2);
    }
    if (head.isNotEmpty) groups.insert(0, head);
    whole = '${groups.join(',')},$tail';
  }
  return '${neg ? '-' : ''}₹$whole.${parts[1]}';
}

/// Reports offered by the server (key → title).
const kAdvanceReports = <String, String>{
  'original_register': 'Original Advance Register',
  'adjustment_register': 'Adjustment Register',
  'resident_balance': 'Resident Advance Balance',
  'developer_recoverable': 'Developer Recoverable',
  'recovery_allocation': 'Recovery Allocation',
  'recovery_outstanding': 'Outstanding Recovery',
  'flat_reconciliation': 'Flat-wise Reconciliation',
  'summary': 'Summary',
  'resident_statement': 'Resident Advance Statement',
  'gl_reconciliation': 'GL Reconciliation',
};

class DeveloperAdvanceApi {
  final Dio _dio;
  DeveloperAdvanceApi({Dio? dio}) : _dio = dio ?? ApiClient.instance;

  static const _base = '/developer-advance';

  Future<Map<String, dynamic>> _get(String path, [Map<String, dynamic>? q]) async =>
      Map<String, dynamic>.from((await _dio.get('$_base$path', queryParameters: q)).data as Map);

  Future<Map<String, dynamic>> _post(String path, Map<String, dynamic> body) async =>
      Map<String, dynamic>.from((await _dio.post('$_base$path', data: body)).data as Map);

  Future<Map<String, dynamic>> dashboard(String societyId) => _get('/society/$societyId/dashboard');
  Future<Map<String, dynamic>> reconciliation(String societyId) => _get('/society/$societyId/reconciliation');
  Future<Map<String, dynamic>> report(String societyId, String key, [Map<String, dynamic>? filters]) =>
      _get('/society/$societyId/reports/$key', filters);

  Future<List<Map<String, dynamic>>> batches(String societyId) async {
    final r = (await _dio.get('$_base/society/$societyId/batches')).data;
    return [for (final b in (r as List)) Map<String, dynamic>.from(b as Map)];
  }

  Future<List<Map<String, dynamic>>> recoveries(String societyId) async {
    final r = (await _dio.get('$_base/society/$societyId/recoveries')).data;
    return [for (final b in (r as List)) Map<String, dynamic>.from(b as Map)];
  }

  Future<Map<String, dynamic>> validateRows(String societyId, String developer, List<Map<String, dynamic>> rows,
          {bool dryRun = true}) =>
      _post('/society/$societyId/import', {'developer_name': developer, 'rows': rows, 'dry_run': dryRun});

  /// Checks (dryRun) or imports a CSV / Excel sheet. A file with any error imports nothing.
  Future<Map<String, dynamic>> importFile(String societyId, String developer, Uint8List bytes, String fileName,
      {required bool dryRun}) async {
    final form = FormData.fromMap({
      'file': MultipartFile.fromBytes(bytes, filename: fileName),
      'developer_name': developer,
      'dry_run': dryRun,
    });
    return Map<String, dynamic>.from((await _dio.post('$_base/society/$societyId/import-file', data: form)).data as Map);
  }

  Future<Map<String, dynamic>> verify(String batchId) => _post('/batches/$batchId/verify', {});
  Future<Map<String, dynamic>> submit(String batchId, String controlTotal) =>
      _post('/batches/$batchId/submit', {'control_total': controlTotal});
  Future<Map<String, dynamic>> handover(String batchId, bool accepted, String reference) =>
      _post('/batches/$batchId/handover', {'accepted': accepted, 'reference': reference});
  Future<Map<String, dynamic>> approve(String batchId, String note) => _post('/batches/$batchId/approve', {'note': note});
  Future<Map<String, dynamic>> post(String batchId, {bool activate = false}) =>
      _post('/batches/$batchId/post', {'activate': activate});
  /// Approve and post in one transaction (for the person who has just seen the preview).
  Future<Map<String, dynamic>> approveAndPost(String batchId, {String? note, bool activate = false}) =>
      _post('/batches/$batchId/approve-and-post', {if (note != null) 'note': note, 'activate': activate});

  Future<Map<String, dynamic>> recordRecovery(String societyId, Map<String, dynamic> body) =>
      _post('/society/$societyId/recoveries', body);
  Future<Map<String, dynamic>> allocate(String recoveryId, List<Map<String, dynamic>> allocations) =>
      _post('/recoveries/$recoveryId/allocate', {'allocations': allocations});
  /// The words the screens show (field hints, panels, the error guide). Static text, no figures.
  Future<Map<String, dynamic>> help() => _get('/help');

  /// Where the society stands in the migration, from the real batch states, with what this person may do.
  Future<Map<String, dynamic>> guide(String societyId) => _get('/society/$societyId/guide');

  /// What a message from the server means: what happened, why, how to correct it, whether approval is needed.
  Future<Map<String, dynamic>> explainError(String message) => _post('/help/explain-error', {'message': message});

  Future<Uint8List> templateCsv() async {
    final r = await _dio.get<List<int>>('$_base/import/template', options: Options(responseType: ResponseType.bytes));
    return Uint8List.fromList(r.data!);
  }

  Future<Map<String, dynamic>> preview(String batchId) => _get('/batches/$batchId/preview');
  Future<Map<String, dynamic>> reject(String batchId, String reason) => _post('/batches/$batchId/reject', {'reason': reason});

  /// Posted advances, with what the developer still owes on each (for allocating a payment).
  Future<List<Map<String, dynamic>>> advances(String societyId) async {
    final r = (await _dio.get('$_base/society/$societyId/records', queryParameters: {'limit': 500})).data as Map;
    return [for (final x in (r['items'] as List)) Map<String, dynamic>.from(x as Map)];
  }

  Future<Map<String, dynamic>> reverseRecovery(String recoveryId, String reason) =>
      _post('/recoveries/$recoveryId/reverse', {'reason': reason});
  Future<Map<String, dynamic>> reverseAdjustment(String adjustmentId, String reason) =>
      _post('/adjustments/$adjustmentId/reverse', {'reason': reason});

  Future<List<Map<String, dynamic>>> developers(String societyId) async {
    final r = (await _dio.get('$_base/society/$societyId/developers')).data;
    return [for (final b in (r as List)) Map<String, dynamic>.from(b as Map)];
  }
}

final developerAdvanceApiProvider = Provider<DeveloperAdvanceApi>((ref) => DeveloperAdvanceApi());

final developerAdvanceDashboardProvider =
    FutureProvider.autoDispose.family<Map<String, dynamic>, String>((ref, sid) => ref.read(developerAdvanceApiProvider).dashboard(sid));

final developerAdvanceReconciliationProvider = FutureProvider.autoDispose
    .family<Map<String, dynamic>, String>((ref, sid) => ref.read(developerAdvanceApiProvider).reconciliation(sid));

typedef AdvanceReportKey = ({String societyId, String key});

final developerAdvanceReportProvider = FutureProvider.autoDispose.family<Map<String, dynamic>, AdvanceReportKey>(
    (ref, k) => ref.read(developerAdvanceApiProvider).report(k.societyId, k.key));

final developerAdvanceBatchesProvider = FutureProvider.autoDispose
    .family<List<Map<String, dynamic>>, String>((ref, sid) => ref.read(developerAdvanceApiProvider).batches(sid));

final developerAdvanceRecoveriesProvider = FutureProvider.autoDispose
    .family<List<Map<String, dynamic>>, String>((ref, sid) => ref.read(developerAdvanceApiProvider).recoveries(sid));

final developerAdvanceHelpProvider =
    FutureProvider<Map<String, dynamic>>((ref) => ref.read(developerAdvanceApiProvider).help());

final developerAdvanceGuideProvider =
    FutureProvider.autoDispose.family<Map<String, dynamic>, String>((ref, sid) => ref.read(developerAdvanceApiProvider).guide(sid));

/// Whole paise of a rupee amount typed as text ("1250.5" → 125050), or null when it is not a valid amount.
/// Used only to compare what was typed, never to work out a balance.
int? paiseOf(String text) {
  final m = RegExp(r'^\s*(\d+)(?:\.(\d{1,2}))?\s*$').firstMatch(text);
  if (m == null) return null;
  final frac = (m.group(2) ?? '').padRight(2, '0');
  return int.parse(m.group(1)!) * 100 + int.parse(frac.isEmpty ? '0' : frac);
}
