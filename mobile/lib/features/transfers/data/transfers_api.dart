import 'package:dio/dio.dart';
import 'package:ar_society_app/core/api/api_client.dart';
import 'package:ar_society_app/features/share_register/data/share_register_api.dart' show apiDate;

DateTime? _date(Object? v) => v == null ? null : DateTime.tryParse(v.toString());
double _num(Object? v) => v == null ? 0 : double.tryParse(v.toString()) ?? 0;

/// (api value, label)
const kTransferTypes = <(String, String)>[
  ('sale', 'Sale'),
  ('gift', 'Gift'),
  ('inheritance', 'Inheritance'),
  ('other', 'Other'),
];

const kTransferStatuses = <(String, String)>[
  ('applied', 'Applied'),
  ('approved', 'Approved'),
  ('completed', 'Completed'),
  ('rejected', 'Rejected'),
  ('withdrawn', 'Withdrawn'),
];

/// The society's transfer charges; a null rate means that charge does not apply.
class TransferSettings {
  final double? transferFee;
  final double? entranceFee;
  final double? shareFee;
  final double? premiumPercent;
  final double? premiumCap;
  final double? premiumMinimum;
  TransferSettings.fromJson(Map<String, dynamic> j)
      : transferFee = _opt(j['transfer_fee']),
        entranceFee = _opt(j['entrance_fee']),
        shareFee = _opt(j['share_fee']),
        premiumPercent = _opt(j['premium_percent']),
        premiumCap = _opt(j['premium_cap']),
        premiumMinimum = _opt(j['premium_minimum']);
}

double? _opt(Object? v) => v == null ? null : double.tryParse(v.toString());

class FeeBreakdown {
  final double transferFee;
  final double premium;
  final double entranceFee;
  final double shareFee;
  final double total;
  final List<String> notes;
  FeeBreakdown.fromJson(Map<String, dynamic> j)
      : transferFee = _num(j['transfer_fee']),
        premium = _num(j['premium']),
        entranceFee = _num(j['entrance_fee']),
        shareFee = _num(j['share_fee']),
        total = _num(j['total']),
        notes = [for (final n in (j['notes'] as List? ?? const [])) n as String];
}

class ChecklistItem {
  final String id;
  final String label;
  final bool required;
  final bool done;
  final DateTime? doneOn;
  ChecklistItem.fromJson(Map<String, dynamic> j)
      : id = j['id'] as String,
        label = j['label'] as String,
        required = j['required'] as bool? ?? true,
        done = j['done'] as bool? ?? false,
        doneOn = _date(j['done_on']);
}

class TransferEvent {
  final String event;
  final DateTime on;
  final String? note;
  TransferEvent.fromJson(Map<String, dynamic> j)
      : event = j['event'] as String,
        on = _date(j['happened_on']) ?? DateTime.now(),
        note = j['note'] as String?;

  String get label => event.replaceAll('_', ' ').replaceFirstMapped(RegExp(r'^.'), (m) => m[0]!.toUpperCase());
}

/// A line of the applications list.
class TransferRow {
  final String id;
  final String number;
  final String flatLabel;
  final String type;
  final String typeLabel;
  final String status;
  final String statusLabel;
  final String transferor;
  final String transferee;
  final DateTime appliedOn;
  final double totalFees;
  final bool feesPaid;
  final int checklistDone;
  final int checklistTotal;
  final String? nocNumber;
  TransferRow.fromJson(Map<String, dynamic> j)
      : id = j['id'] as String,
        number = j['application_number'] as String,
        flatLabel = j['flat_label'] as String? ?? '',
        type = j['transfer_type'] as String,
        typeLabel = j['type_label'] as String? ?? '',
        status = j['status'] as String,
        statusLabel = j['status_label'] as String? ?? '',
        transferor = j['transferor_name'] as String,
        transferee = j['transferee_name'] as String,
        appliedOn = _date(j['applied_on']) ?? DateTime.now(),
        totalFees = _num(j['total_fees']),
        feesPaid = j['fees_paid'] as bool? ?? false,
        checklistDone = j['checklist_done'] as int? ?? 0,
        checklistTotal = j['checklist_total'] as int? ?? 0,
        nocNumber = j['noc_number'] as String?;

  bool get open => status == 'applied' || status == 'approved';
}

class TransferApplication {
  final String id;
  final String flatId;
  final String flatLabel;
  final String number;
  final String type;
  final String typeLabel;
  final String status;
  final String statusLabel;
  final String transferor;
  final String transferee;
  final String? phone;
  final String? email;
  final String? heirRelationship;
  final double? consideration;
  final DateTime appliedOn;
  final FeeBreakdown fees;
  final DateTime? feesPaidOn;
  final String? feesReference;
  final double duesNow;
  final String? duesOverrideReason;
  final DateTime? approvedOn;
  final String? approvalReference;
  final String? decisionNote;
  final String? nocNumber;
  final String? noDuesNumber;
  final DateTime? completedOn;
  final String? shareCertificateId;
  final List<ChecklistItem> checklist;
  final List<TransferEvent> events;
  final List<String> blockers;

  TransferApplication.fromJson(Map<String, dynamic> j)
      : id = j['id'] as String,
        flatId = j['flat_id'] as String,
        flatLabel = j['flat_label'] as String? ?? '',
        number = j['application_number'] as String,
        type = j['transfer_type'] as String,
        typeLabel = j['type_label'] as String? ?? '',
        status = j['status'] as String,
        statusLabel = j['status_label'] as String? ?? '',
        transferor = j['transferor_name'] as String,
        transferee = j['transferee_name'] as String,
        phone = j['transferee_phone'] as String?,
        email = j['transferee_email'] as String?,
        heirRelationship = j['heir_relationship'] as String?,
        consideration = _opt(j['consideration']),
        appliedOn = _date(j['applied_on']) ?? DateTime.now(),
        fees = FeeBreakdown.fromJson(j['fees'] as Map<String, dynamic>),
        feesPaidOn = _date(j['fees_paid_on']),
        feesReference = j['fees_reference'] as String?,
        duesNow = _num(j['dues_now']),
        duesOverrideReason = j['dues_override_reason'] as String?,
        approvedOn = _date(j['approved_on']),
        approvalReference = j['approval_reference'] as String?,
        decisionNote = j['decision_note'] as String?,
        nocNumber = j['noc_number'] as String?,
        noDuesNumber = j['no_dues_number'] as String?,
        completedOn = _date(j['completed_on']),
        shareCertificateId = j['share_certificate_id'] as String?,
        checklist = [for (final c in j['checklist'] as List) ChecklistItem.fromJson(c as Map<String, dynamic>)],
        events = [for (final e in j['events'] as List) TransferEvent.fromJson(e as Map<String, dynamic>)],
        blockers = [for (final b in (j['blockers'] as List? ?? const [])) b as String];

  bool get isApplied => status == 'applied';
  bool get isApproved => status == 'approved';
  bool get open => isApplied || isApproved;
}

class TransfersApi {
  final Dio _dio;
  TransfersApi({Dio? dio}) : _dio = dio ?? ApiClient.instance;

  TransferApplication _app(Response r) => TransferApplication.fromJson(r.data as Map<String, dynamic>);

  Future<List<TransferRow>> list(String societyId) async {
    final r = await _dio.get('/transfers/society/$societyId');
    return [for (final x in r.data as List) TransferRow.fromJson(x as Map<String, dynamic>)];
  }

  Future<TransferApplication> get(String id) async => _app(await _dio.get('/transfers/$id'));

  Future<TransferApplication> create(Map<String, dynamic> body) async => _app(await _dio.post('/transfers', data: body));

  Future<TransferSettings> settings(String societyId) async =>
      TransferSettings.fromJson((await _dio.get('/transfers/settings/$societyId')).data as Map<String, dynamic>);

  Future<void> saveSettings(Map<String, dynamic> body) => _dio.put('/transfers/settings', data: body);

  Future<FeeBreakdown> calculate({required String type, double? consideration, String? societyId}) async =>
      FeeBreakdown.fromJson((await _dio.post('/transfers/calculate', data: {
        'transfer_type': type,
        if (consideration != null) 'consideration': consideration.toString(),
        if (societyId != null) 'society_id': societyId,
      }))
          .data as Map<String, dynamic>);

  Future<TransferApplication> setChecklist(String id, String itemId, bool done) async =>
      _app(await _dio.post('/transfers/$id/checklist/$itemId', data: {'done': done}));

  Future<TransferApplication> feesPaid(String id, DateTime on, String? reference) async => _app(await _dio.post(
      '/transfers/$id/fees-paid', data: {'paid_on': apiDate(on), if (reference != null) 'reference': reference}));

  Future<TransferApplication> approve(String id,
          {required DateTime on, required String reference, String? note, String? duesOverrideReason}) async =>
      _app(await _dio.post('/transfers/$id/approve', data: {
        'approved_on': apiDate(on),
        'approval_reference': reference,
        if (note != null) 'note': note,
        if (duesOverrideReason != null) 'dues_override_reason': duesOverrideReason,
      }));

  Future<TransferApplication> reject(String id, String reason) async =>
      _app(await _dio.post('/transfers/$id/reject', data: {'reason': reason}));

  Future<TransferApplication> withdraw(String id, String reason) async =>
      _app(await _dio.post('/transfers/$id/withdraw', data: {'reason': reason}));

  Future<TransferApplication> issueNoc(String id, {bool alsoNoDues = false}) async =>
      _app(await _dio.post('/transfers/$id/noc', data: {'also_no_dues': alsoNoDues}));

  Future<TransferApplication> complete(String id, {required DateTime on, Map<String, dynamic>? shareCertificate}) async =>
      _app(await _dio.post('/transfers/$id/complete',
          data: {'completed_on': apiDate(on), if (shareCertificate != null) 'share_certificate': shareCertificate}));
}
