import 'package:dio/dio.dart';
import 'package:intl/intl.dart';
import 'package:ar_society_app/core/api/api_client.dart';

DateTime? _date(Object? v) => v == null ? null : DateTime.tryParse(v.toString());
double _num(Object? v) => v == null ? 0 : double.tryParse(v.toString()) ?? 0;

String apiDate(DateTime d) =>
    '${d.year.toString().padLeft(4, '0')}-${d.month.toString().padLeft(2, '0')}-${d.day.toString().padLeft(2, '0')}';

final _rupees = NumberFormat.currency(locale: 'en_IN', symbol: '₹', decimalDigits: 2);
String rupees(double v) => _rupees.format(v);

/// Percent without a trailing ".00" (60.00 -> "60", 33.33 -> "33.33").
String percentLabel(double v) => '${v % 1 == 0 ? v.toStringAsFixed(0) : v.toStringAsFixed(2)}%';

/// (api value, label)
const kCertificateStatuses = <(String, String)>[
  ('issued', 'In force'),
  ('cancelled', 'Cancelled'),
  ('transferred', 'Transferred'),
];

/// A share certificate of the register.
class ShareCertificate {
  final String id;
  final String flatId;
  final String flatLabel;
  final String holderName;
  final String certificateNumber;
  final int shareCount;
  final double faceValue;
  final double amount;
  final int? distinctiveFrom;
  final int? distinctiveTo;
  final DateTime issueDate;
  final String status; // issued | cancelled | transferred
  final String statusLabel;
  final DateTime? endedOn;
  final String? endedReason;
  final String? remarks;

  ShareCertificate.fromJson(Map<String, dynamic> j)
      : id = j['id'] as String,
        flatId = j['flat_id'] as String,
        flatLabel = j['flat_label'] as String? ?? '',
        holderName = j['holder_name'] as String,
        certificateNumber = j['certificate_number'] as String,
        shareCount = j['share_count'] as int,
        faceValue = _num(j['face_value']),
        amount = _num(j['amount']),
        distinctiveFrom = j['distinctive_from'] as int?,
        distinctiveTo = j['distinctive_to'] as int?,
        issueDate = _date(j['issue_date']) ?? DateTime.now(),
        status = j['status'] as String? ?? 'issued',
        statusLabel = j['status_label'] as String? ?? '',
        endedOn = _date(j['ended_on']),
        endedReason = j['ended_reason'] as String?,
        remarks = j['remarks'] as String?;

  bool get inForce => status == 'issued';
  String get distinctive => distinctiveFrom == null ? '' : '$distinctiveFrom - $distinctiveTo';
}

class LedgerLine {
  final String flatLabel;
  final String holderName;
  final String certificateNumber;
  final int shareCount;
  final double amount;
  final String distinctive;
  LedgerLine.fromJson(Map<String, dynamic> j)
      : flatLabel = j['flat_label'] as String? ?? '',
        holderName = j['holder_name'] as String,
        certificateNumber = j['certificate_number'] as String,
        shareCount = j['share_count'] as int,
        amount = _num(j['amount']),
        distinctive = j['distinctive'] as String? ?? '';
}

class ShareLedger {
  final List<LedgerLine> lines;
  final int totalShares;
  final double totalCapital;
  final int flatsWithShares;
  final List<String> flatsWithoutShares;
  ShareLedger.fromJson(Map<String, dynamic> j)
      : lines = [for (final l in j['lines'] as List) LedgerLine.fromJson(l as Map<String, dynamic>)],
        totalShares = j['total_shares'] as int,
        totalCapital = _num(j['total_capital']),
        flatsWithShares = j['flats_with_shares'] as int,
        flatsWithoutShares = [for (final f in j['flats_without_shares'] as List) f as String];
}

class ShareNominee {
  final String id;
  final String flatId;
  final String flatLabel;
  final String memberName;
  final String nomineeName;
  final String? relationship;
  final double sharePercent;
  final DateTime? dateOfBirth;
  final bool isMinor;
  final String? guardianName;
  final String? phone;
  final String? address;
  final DateTime nominationDate;
  final String? remarks;

  ShareNominee.fromJson(Map<String, dynamic> j)
      : id = j['id'] as String,
        flatId = j['flat_id'] as String,
        flatLabel = j['flat_label'] as String? ?? '',
        memberName = j['member_name'] as String,
        nomineeName = j['nominee_name'] as String,
        relationship = j['relationship_to_member'] as String?,
        sharePercent = _num(j['share_percent']),
        dateOfBirth = _date(j['date_of_birth']),
        isMinor = j['is_minor'] as bool? ?? false,
        guardianName = j['guardian_name'] as String?,
        phone = j['phone'] as String?,
        address = j['address'] as String?,
        nominationDate = _date(j['nomination_date']) ?? DateTime.now(),
        remarks = j['remarks'] as String?;
}

/// One flat's nominations and whether they add up to 100%.
class NomineeRow {
  final String flatId;
  final String flatLabel;
  final String memberName;
  final List<ShareNominee> nominees;
  final double totalPercent;
  final bool complete;
  NomineeRow.fromJson(Map<String, dynamic> j)
      : flatId = j['flat_id'] as String,
        flatLabel = j['flat_label'] as String? ?? '',
        memberName = j['member_name'] as String? ?? '',
        nominees = [for (final n in j['nominees'] as List) ShareNominee.fromJson(n as Map<String, dynamic>)],
        totalPercent = _num(j['total_percent']),
        complete = j['complete'] as bool? ?? false;
}

class NomineeRegister {
  final List<NomineeRow> rows;
  final List<String> flatsWithoutNominee;
  NomineeRegister.fromJson(Map<String, dynamic> j)
      : rows = [for (final r in j['rows'] as List) NomineeRow.fromJson(r as Map<String, dynamic>)],
        flatsWithoutNominee = [for (final f in j['flats_without_nominee'] as List) f as String];
}

class ShareRegisterApi {
  final Dio _dio;
  ShareRegisterApi({Dio? dio}) : _dio = dio ?? ApiClient.instance;

  Future<ShareLedger> ledger(String societyId) async =>
      ShareLedger.fromJson((await _dio.get('/shares/ledger/society/$societyId')).data as Map<String, dynamic>);

  Future<List<ShareCertificate>> certificates(String societyId, {String? status}) async {
    final r = await _dio.get('/shares/certificates/society/$societyId',
        queryParameters: {if (status != null) 'status': status});
    return [for (final c in r.data as List) ShareCertificate.fromJson(c as Map<String, dynamic>)];
  }

  Future<ShareCertificate> issue(Map<String, dynamic> body) async =>
      ShareCertificate.fromJson((await _dio.post('/shares/certificates', data: body)).data as Map<String, dynamic>);

  Future<ShareCertificate> cancel(String id, {required DateTime on, required String reason}) async =>
      ShareCertificate.fromJson((await _dio
              .post('/shares/certificates/$id/cancel', data: {'ended_on': apiDate(on), 'reason': reason}))
          .data as Map<String, dynamic>);

  Future<ShareCertificate> transfer(String id, Map<String, dynamic> body) async =>
      ShareCertificate.fromJson(
          (await _dio.post('/shares/certificates/$id/transfer', data: body)).data as Map<String, dynamic>);

  Future<NomineeRegister> nominees(String societyId) async =>
      NomineeRegister.fromJson((await _dio.get('/shares/nominees/society/$societyId')).data as Map<String, dynamic>);

  Future<ShareNominee> addNominee(Map<String, dynamic> body) async =>
      ShareNominee.fromJson((await _dio.post('/shares/nominees', data: body)).data as Map<String, dynamic>);

  Future<ShareNominee> updateNominee(String id, Map<String, dynamic> body) async =>
      ShareNominee.fromJson((await _dio.patch('/shares/nominees/$id', data: body)).data as Map<String, dynamic>);

  Future<void> removeNominee(String id) => _dio.delete('/shares/nominees/$id');
}
