import 'dart:typed_data';
import 'package:dio/dio.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:ar_society_app/core/api/api_client.dart';

/// One point raised by the checklist: risky wording that is present (with the quoted words and page), a missing
/// protection, or a blank left in the draft — each with a suggested change and suggested clause wording.
class ContractFinding {
  final int no;
  final String title;
  final String severity; // HIGH | MEDIUM | LOW
  final String kind; // risky | missing | blank
  final String issue;
  final String suggestion;
  final String? suggestedWording;
  final String? quote;
  final int? page;
  final String source;
  final List<Map<String, dynamic>> bylawRefs;

  ContractFinding(Map<String, dynamic> j)
      : no = (j['no'] as num?)?.toInt() ?? 0,
        title = (j['title'] ?? '') as String,
        severity = (j['severity'] ?? 'LOW') as String,
        kind = (j['kind'] ?? 'risky') as String,
        issue = (j['issue'] ?? '') as String,
        suggestion = (j['suggestion'] ?? '') as String,
        suggestedWording = j['suggested_wording'] as String?,
        quote = j['quote'] as String?,
        page = (j['page'] as num?)?.toInt(),
        source = (j['source'] ?? 'checklist') as String,
        bylawRefs = [for (final b in (j['bylaw_refs'] as List? ?? const [])) (b as Map).cast<String, dynamic>()];

  String get kindLabel => switch (kind) {
        'missing' => 'Missing clause',
        'blank' => 'Left blank',
        _ => 'Risky wording',
      };
}

class ContractReview {
  final String id;
  final String title;
  final String fileName;
  final String? kindLabel;
  final int pageCount;
  final int high;
  final int medium;
  final int low;
  final int total;
  final bool aiUsed;
  final String? aiNote;
  final String disclaimer;
  final List<String> issues;
  final List<ContractFinding> findings;
  final DateTime? createdAt;

  ContractReview(Map<String, dynamic> j)
      : id = j['id'] as String,
        title = (j['title'] ?? '') as String,
        fileName = (j['file_name'] ?? '') as String,
        kindLabel = j['contract_kind_label'] as String?,
        pageCount = (j['page_count'] as num?)?.toInt() ?? 0,
        high = (((j['summary'] as Map?)?['high']) as num?)?.toInt() ?? 0,
        medium = (((j['summary'] as Map?)?['medium']) as num?)?.toInt() ?? 0,
        low = (((j['summary'] as Map?)?['low']) as num?)?.toInt() ?? 0,
        total = (((j['summary'] as Map?)?['total']) as num?)?.toInt() ?? 0,
        aiUsed = j['ai_used'] == true,
        aiNote = j['ai_note'] as String?,
        disclaimer = (j['disclaimer'] ?? '') as String,
        issues = [for (final x in (j['extraction_issues'] as List? ?? const [])) '$x'],
        findings = [for (final f in (j['findings'] as List? ?? const [])) ContractFinding((f as Map).cast<String, dynamic>())],
        createdAt = j['created_at'] == null ? null : DateTime.tryParse(j['created_at'] as String);
}

class ContractReviewApi {
  final Dio _dio;
  ContractReviewApi({Dio? dio}) : _dio = dio ?? ApiClient.instance;
  static const _base = '/accounts-agent/legal/contract-reviews';

  Future<List<ContractReview>> list() async {
    final r = await _dio.get(_base);
    return [for (final x in (r.data as List)) ContractReview((x as Map).cast<String, dynamic>())];
  }

  Future<ContractReview> get(String id) async =>
      ContractReview(((await _dio.get('$_base/$id')).data as Map).cast<String, dynamic>());

  Future<ContractReview> upload({required List<int> bytes, required String fileName, String? title, String? kind}) async {
    final form = FormData.fromMap({
      'file': MultipartFile.fromBytes(bytes, filename: fileName),
      if (title != null && title.isNotEmpty) 'title': title,
      if (kind != null) 'contract_kind': kind,
    });
    final r = await _dio.post(_base, data: form);
    return ContractReview((r.data as Map).cast<String, dynamic>());
  }

  /// The marked-up PDF: the document with the flagged passages highlighted, then the findings and suggested changes.
  Future<Uint8List> pdf(String id) async {
    final r = await _dio.get<List<int>>('$_base/$id/pdf', options: Options(responseType: ResponseType.bytes));
    return Uint8List.fromList(r.data!);
  }

  Future<void> delete(String id) async => _dio.delete('$_base/$id');
}

final contractReviewApiProvider = Provider<ContractReviewApi>((_) => ContractReviewApi());
final contractReviewsProvider =
    FutureProvider.autoDispose<List<ContractReview>>((ref) => ref.watch(contractReviewApiProvider).list());
final contractReviewProvider =
    FutureProvider.autoDispose.family<ContractReview, String>((ref, id) => ref.watch(contractReviewApiProvider).get(id));
