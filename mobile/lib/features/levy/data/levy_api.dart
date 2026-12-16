import 'package:dio/dio.dart';
import 'package:ar_society_app/core/api/api_client.dart';
import 'package:ar_society_app/features/share_register/data/share_register_api.dart' show apiDate;

DateTime? _date(Object? v) => v == null ? null : DateTime.tryParse(v.toString());
double _num(Object? v) => v == null ? 0 : double.tryParse(v.toString()) ?? 0;

/// (api value, label)
const kLevyBases = <(String, String)>[
  ('equal', 'Equal share per flat'),
  ('area', 'In proportion to area'),
];

class Breakdown {
  final double base, contingency, professional, requirement, fundAvailable, amountToCollect, averageShare;
  final int flatsCharged, flatsExempt;
  final List<String> notes, blockers;
  Breakdown.fromJson(Map<String, dynamic> j)
      : base = _num(j['base']),
        contingency = _num(j['contingency']),
        professional = _num(j['professional']),
        requirement = _num(j['requirement']),
        fundAvailable = _num(j['fund_available']),
        amountToCollect = _num(j['amount_to_collect']),
        averageShare = _num(j['average_share']),
        flatsCharged = j['flats_charged'] as int? ?? 0,
        flatsExempt = j['flats_exempt'] as int? ?? 0,
        notes = [for (final n in (j['notes'] as List? ?? const [])) n as String],
        blockers = [for (final n in (j['blockers'] as List? ?? const [])) n as String];
}

class Instalment {
  final int no;
  final DateTime dueOn;
  final double amount;
  Instalment.fromJson(Map<String, dynamic> j)
      : no = j['no'] as int,
        dueOn = _date(j['due_on']) ?? DateTime.now(),
        amount = _num(j['amount']);
}

class FlatShare {
  final String flatId;
  final String label;
  final double? areaSqft;
  final double amount;
  final String? exemptReason;
  final List<Instalment> instalments;
  FlatShare.fromJson(Map<String, dynamic> j)
      : flatId = j['flat_id'] as String,
        label = j['flat_label'] as String,
        areaSqft = j['area_sqft'] == null ? null : _num(j['area_sqft']),
        amount = _num(j['amount']),
        exemptReason = j['exempt_reason'] as String?,
        instalments = [for (final i in j['instalments'] as List) Instalment.fromJson(i as Map<String, dynamic>)];
  bool get exempt => exemptReason != null;
}

class LevyPlan {
  final String id;
  final String title;
  final String? purpose;
  final String? auditId;
  final String? auditScope;
  final double worksCost, otherCost, contingencyPct, professionalPct, fundAvailable;
  final String basis;
  final String basisLabel;
  final int instalmentCount;
  final DateTime firstDueOn;
  final String status;
  final String statusLabel;
  final DateTime? approvedOn;
  final String? approvalReference;
  final String? cancelReason;
  /// What the levy is collected for: a fund or income ledger (null: not chosen yet).
  final String? creditLedgerId, creditLedgerName, creditKind;
  final Breakdown breakdown;
  final List<FlatShare> shares;
  LevyPlan.fromJson(Map<String, dynamic> j)
      : id = j['id'] as String,
        title = j['title'] as String,
        purpose = j['purpose'] as String?,
        auditId = j['audit_id'] as String?,
        auditScope = j['audit_scope'] as String?,
        worksCost = _num(j['works_cost']),
        otherCost = _num(j['other_cost']),
        contingencyPct = _num(j['contingency_pct']),
        professionalPct = _num(j['professional_pct']),
        fundAvailable = _num(j['fund_available']),
        basis = j['basis'] as String,
        basisLabel = j['basis_label'] as String? ?? '',
        instalmentCount = j['instalment_count'] as int? ?? 1,
        firstDueOn = _date(j['first_due_on']) ?? DateTime.now(),
        status = j['status'] as String,
        statusLabel = j['status_label'] as String? ?? '',
        approvedOn = _date(j['approved_on']),
        approvalReference = j['approval_reference'] as String?,
        cancelReason = j['cancel_reason'] as String?,
        creditLedgerId = j['credit_ledger_id'] as String?,
        creditLedgerName = j['credit_ledger_name'] as String?,
        creditKind = j['credit_kind'] as String?,
        breakdown = Breakdown.fromJson(j['breakdown'] as Map<String, dynamic>),
        shares = [for (final s in j['shares'] as List) FlatShare.fromJson(s as Map<String, dynamic>)];
  bool get isDraft => status == 'draft';
  bool get isApproved => status == 'approved';
}

class PlanRow {
  final String id;
  final String title;
  final String status;
  final String statusLabel;
  final String basisLabel;
  final double amountToCollect;
  final int instalmentCount;
  final DateTime firstDueOn;
  final DateTime? approvedOn;
  PlanRow.fromJson(Map<String, dynamic> j)
      : id = j['id'] as String,
        title = j['title'] as String,
        status = j['status'] as String,
        statusLabel = j['status_label'] as String? ?? '',
        basisLabel = j['basis_label'] as String? ?? '',
        amountToCollect = _num(j['amount_to_collect']),
        instalmentCount = j['instalment_count'] as int? ?? 1,
        firstDueOn = _date(j['first_due_on']) ?? DateTime.now(),
        approvedOn = _date(j['approved_on']);
}

class PostResult {
  final int posted, alreadyPosted, flats;
  final double total;
  PostResult.fromJson(Map<String, dynamic> j)
      : posted = j['posted'] as int? ?? 0,
        alreadyPosted = j['already_posted'] as int? ?? 0,
        flats = j['flats'] as int? ?? 0,
        total = _num(j['total']);
}

class TrackInstalment {
  final int no;
  final DateTime dueOn;
  final double amount;
  final String state, stateLabel;
  final String? invoiceNumber;
  TrackInstalment.fromJson(Map<String, dynamic> j)
      : no = j['no'] as int,
        dueOn = _date(j['due_on']) ?? DateTime.now(),
        amount = _num(j['amount']),
        state = j['state'] as String,
        stateLabel = j['state_label'] as String? ?? '',
        invoiceNumber = j['invoice_number'] as String?;
}

class TrackFlat {
  final String flatId, label;
  final double amount, settled, outstanding;
  final List<TrackInstalment> instalments;
  TrackFlat.fromJson(Map<String, dynamic> j)
      : flatId = j['flat_id'] as String,
        label = j['flat_label'] as String,
        amount = _num(j['amount']),
        settled = _num(j['settled']),
        outstanding = _num(j['outstanding']),
        instalments = [for (final i in j['instalments'] as List) TrackInstalment.fromJson(i as Map<String, dynamic>)];
}

class LevyTracking {
  final double total, posted, billed, settled, outstanding, notPosted;
  final String note;
  final List<TrackFlat> flats;
  LevyTracking.fromJson(Map<String, dynamic> j)
      : total = _num(j['total']),
        posted = _num(j['posted']),
        billed = _num(j['billed']),
        settled = _num(j['settled']),
        outstanding = _num(j['outstanding']),
        notPosted = _num(j['not_posted']),
        note = j['note'] as String? ?? '',
        flats = [for (final f in j['flats'] as List) TrackFlat.fromJson(f as Map<String, dynamic>)];
  bool get fullyPosted => notPosted <= 0;
}

Map<String, dynamic> planBody({
  required String title,
  String? purpose,
  String? auditId,
  required String worksCost,
  String otherCost = '0',
  String contingencyPct = '0',
  String professionalPct = '0',
  String fundAvailable = '0',
  required String basis,
  required int instalmentCount,
  required DateTime firstDueOn,
  String? creditLedgerId,
}) =>
    {
      'title': title,
      if (purpose != null) 'purpose': purpose,
      if (auditId != null) 'audit_id': auditId,
      'works_cost': worksCost,
      'other_cost': otherCost.isEmpty ? '0' : otherCost,
      'contingency_pct': contingencyPct.isEmpty ? '0' : contingencyPct,
      'professional_pct': professionalPct.isEmpty ? '0' : professionalPct,
      'fund_available': fundAvailable.isEmpty ? '0' : fundAvailable,
      'basis': basis,
      'instalment_count': instalmentCount,
      'first_due_on': apiDate(firstDueOn),
      if (creditLedgerId != null) 'credit_ledger_id': creditLedgerId,
    };

class LevyApi {
  final Dio _dio;
  LevyApi({Dio? dio}) : _dio = dio ?? ApiClient.instance;

  LevyPlan _plan(Response r) => LevyPlan.fromJson(r.data as Map<String, dynamic>);

  Future<List<PlanRow>> list(String societyId) async {
    final r = await _dio.get('/levy-plans/society/$societyId');
    return [for (final x in r.data as List) PlanRow.fromJson(x as Map<String, dynamic>)];
  }

  Future<LevyPlan> get(String id) async => _plan(await _dio.get('/levy-plans/$id'));

  Future<LevyPlan> preview(Map<String, dynamic> body) async => _plan(await _dio.post('/levy-plans/preview', data: body));

  Future<LevyPlan> create(Map<String, dynamic> body) async => _plan(await _dio.post('/levy-plans', data: body));

  Future<LevyPlan> update(String id, Map<String, dynamic> body) async => _plan(await _dio.put('/levy-plans/$id', data: body));

  Future<LevyPlan> exempt(String id, String flatId, String reason) async =>
      _plan(await _dio.post('/levy-plans/$id/exemptions', data: {'flat_id': flatId, 'reason': reason}));

  Future<LevyPlan> unexempt(String id, String flatId) async => _plan(await _dio.delete('/levy-plans/$id/exemptions/$flatId'));

  Future<LevyPlan> approve(String id, {required DateTime on, required String reference}) async =>
      _plan(await _dio.post('/levy-plans/$id/approve', data: {'approved_on': apiDate(on), 'approval_reference': reference}));

  Future<LevyPlan> cancel(String id, String reason) async => _plan(await _dio.post('/levy-plans/$id/cancel', data: {'reason': reason}));

  Future<PostResult> post(String id, {String? creditLedgerId}) async => PostResult.fromJson((await _dio.post(
          '/levy-plans/$id/post', data: {if (creditLedgerId != null) 'credit_ledger_id': creditLedgerId}))
      .data as Map<String, dynamic>);

  Future<LevyTracking> tracking(String id) async =>
      LevyTracking.fromJson((await _dio.get('/levy-plans/$id/tracking')).data as Map<String, dynamic>);
}
