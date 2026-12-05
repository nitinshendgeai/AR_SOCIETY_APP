import 'dart:typed_data';
import 'package:dio/dio.dart';
import 'package:ar_society_app/core/api/api_client.dart';
import 'package:ar_society_app/features/share_register/data/share_register_api.dart' show apiDate;

DateTime? _date(Object? v) => v == null ? null : DateTime.tryParse(v.toString());
double _num(Object? v) => v == null ? 0 : double.tryParse(v.toString()) ?? 0;

/// (api value, label)
const kFdPayouts = <(String, String)>[
  ('cumulative', 'Cumulative (paid at maturity)'),
  ('monthly', 'Interest paid monthly'),
  ('quarterly', 'Interest paid quarterly'),
  ('half_yearly', 'Interest paid half-yearly'),
  ('yearly', 'Interest paid yearly'),
];

const kFdCompounding = <(String, String)>[
  ('quarterly', 'Quarterly'),
  ('monthly', 'Monthly'),
  ('half_yearly', 'Half-yearly'),
  ('yearly', 'Yearly'),
];

class FdInterestRow {
  final String id;
  final DateTime receivedOn;
  final double amount, tds;
  final String? note;
  FdInterestRow.fromJson(Map<String, dynamic> j)
      : id = j['id'] as String,
        receivedOn = _date(j['received_on']) ?? DateTime.now(),
        amount = _num(j['amount']),
        tds = _num(j['tds']),
        note = j['note'] as String?;
}

class Fd {
  final String id, bankName, fdNumber, interestPayout, payoutLabel, compounding, status, statusLabel;
  final String? branch, purpose, lienNote, notes, closeReason, renewedFromId, renewedToId;
  final double principal, ratePct, maturityValue, expectedInterest, accruedInterest, interestReceived, tdsDeducted;
  final double? amountReceived;
  final DateTime startDate, maturityDate;
  final DateTime? closedOn;
  final int tenureDays;
  final int? daysToMaturity;
  final bool maturityFromBank, autoRenew;
  final List<FdInterestRow> interest;
  Fd.fromJson(Map<String, dynamic> j)
      : id = j['id'] as String,
        bankName = j['bank_name'] as String,
        branch = j['branch'] as String?,
        fdNumber = j['fd_number'] as String,
        purpose = j['purpose'] as String?,
        principal = _num(j['principal']),
        ratePct = _num(j['rate_pct']),
        interestPayout = j['interest_payout'] as String,
        payoutLabel = j['payout_label'] as String? ?? '',
        compounding = j['compounding'] as String? ?? 'quarterly',
        startDate = _date(j['start_date']) ?? DateTime.now(),
        maturityDate = _date(j['maturity_date']) ?? DateTime.now(),
        tenureDays = j['tenure_days'] as int? ?? 0,
        maturityValue = _num(j['maturity_value']),
        maturityFromBank = j['maturity_from_bank'] as bool? ?? false,
        expectedInterest = _num(j['expected_interest']),
        accruedInterest = _num(j['accrued_interest']),
        interestReceived = _num(j['interest_received']),
        tdsDeducted = _num(j['tds_deducted']),
        daysToMaturity = j['days_to_maturity'] as int?,
        autoRenew = j['auto_renew'] as bool? ?? false,
        lienNote = j['lien_note'] as String?,
        notes = j['notes'] as String?,
        status = j['status'] as String,
        statusLabel = j['status_label'] as String? ?? '',
        closedOn = _date(j['closed_on']),
        amountReceived = j['amount_received'] == null ? null : _num(j['amount_received']),
        closeReason = j['close_reason'] as String?,
        renewedFromId = j['renewed_from_id'] as String?,
        renewedToId = j['renewed_to_id'] as String?,
        interest = [for (final i in j['interest'] as List) FdInterestRow.fromJson(i as Map<String, dynamic>)];
  bool get isActive => status == 'active';
  bool get pastMaturity => isActive && (daysToMaturity ?? 0) < 0;
}

class FdTotals {
  final int count;
  final double principal, accruedInterest, maturityValue;
  final Map<String, double> byBank, byPurpose;
  FdTotals.fromJson(Map<String, dynamic> j)
      : count = j['count'] as int? ?? 0,
        principal = _num(j['principal']),
        accruedInterest = _num(j['accrued_interest']),
        maturityValue = _num(j['maturity_value']),
        byBank = {for (final e in (j['by_bank'] as Map? ?? const {}).entries) e.key as String: _num(e.value)},
        byPurpose = {for (final e in (j['by_purpose'] as Map? ?? const {}).entries) e.key as String: _num(e.value)};
}

class FdRegister {
  final FdTotals totals;
  final List<Fd> rows;
  FdRegister.fromJson(Map<String, dynamic> j)
      : totals = FdTotals.fromJson(j['totals'] as Map<String, dynamic>),
        rows = [for (final r in j['rows'] as List) Fd.fromJson(r as Map<String, dynamic>)];
}

class LadderBucket {
  final String key, label;
  final int count;
  final double principal, maturityValue;
  final List<Fd> fds;
  LadderBucket.fromJson(Map<String, dynamic> j)
      : key = j['key'] as String,
        label = j['label'] as String,
        count = j['count'] as int? ?? 0,
        principal = _num(j['principal']),
        maturityValue = _num(j['maturity_value']),
        fds = [for (final f in j['fds'] as List) Fd.fromJson(f as Map<String, dynamic>)];
}

class FyRow {
  final String bankName, fdNumber;
  final double principal, accrued, received, tds, notYetReceived;
  FyRow.fromJson(Map<String, dynamic> j)
      : bankName = j['bank_name'] as String,
        fdNumber = j['fd_number'] as String,
        principal = _num(j['principal']),
        accrued = _num(j['accrued']),
        received = _num(j['received']),
        tds = _num(j['tds']),
        notYetReceived = _num(j['not_yet_received']);
}

class FyStatement {
  final String fy;
  final double accrued, received, tds;
  final List<FyRow> rows;
  FyStatement.fromJson(Map<String, dynamic> j)
      : fy = j['fy'] as String,
        accrued = _num(j['accrued']),
        received = _num(j['received']),
        tds = _num(j['tds']),
        rows = [for (final r in j['rows'] as List) FyRow.fromJson(r as Map<String, dynamic>)];
}

Map<String, dynamic> fdBody({
  required String bank,
  String? branch,
  required String number,
  String? purpose,
  required String principal,
  required String rate,
  required String payout,
  required String compounding,
  required DateTime start,
  required DateTime maturity,
  String? maturityValue,
  bool autoRenew = false,
  String? lien,
  String? notes,
}) =>
    {
      'bank_name': bank,
      if (branch != null && branch.isNotEmpty) 'branch': branch,
      'fd_number': number,
      if (purpose != null && purpose.isNotEmpty) 'purpose': purpose,
      'principal': principal,
      'rate_pct': rate,
      'interest_payout': payout,
      'compounding': compounding,
      'start_date': apiDate(start),
      'maturity_date': apiDate(maturity),
      if (maturityValue != null && maturityValue.isNotEmpty) 'maturity_value': maturityValue,
      'auto_renew': autoRenew,
      if (lien != null && lien.isNotEmpty) 'lien_note': lien,
      if (notes != null && notes.isNotEmpty) 'notes': notes,
    };

class FdApi {
  final Dio _dio;
  FdApi({Dio? dio}) : _dio = dio ?? ApiClient.instance;

  Fd _fd(Response r) => Fd.fromJson(r.data as Map<String, dynamic>);

  /// [status] 'open' for the deposits still held, '' for all of them.
  Future<FdRegister> register(String societyId, {String status = 'open'}) async =>
      FdRegister.fromJson((await _dio.get('/fixed-deposits/society/$societyId', queryParameters: {'status': status})).data as Map<String, dynamic>);

  Future<List<LadderBucket>> ladder(String societyId) async {
    final r = await _dio.get('/fixed-deposits/society/$societyId/maturities');
    return [for (final b in (r.data as Map<String, dynamic>)['buckets'] as List) LadderBucket.fromJson(b as Map<String, dynamic>)];
  }

  Future<FyStatement> statement(String societyId, {String? fy}) async => FyStatement.fromJson(
      (await _dio.get('/fixed-deposits/society/$societyId/interest', queryParameters: {if (fy != null) 'fy': fy})).data as Map<String, dynamic>);

  Future<Uint8List> registerPdf(String societyId) async {
    final r = await _dio.get<List<int>>('/fixed-deposits/society/$societyId/pdf', options: Options(responseType: ResponseType.bytes));
    return Uint8List.fromList(r.data!);
  }

  Future<Fd> get(String id) async => _fd(await _dio.get('/fixed-deposits/$id'));

  Future<Fd> create(Map<String, dynamic> body) async => _fd(await _dio.post('/fixed-deposits', data: body));

  Future<Fd> update(String id, Map<String, dynamic> body) async => _fd(await _dio.put('/fixed-deposits/$id', data: body));

  Future<Fd> addInterest(String id, {required DateTime on, required String amount, String tds = '0', String? note}) async =>
      _fd(await _dio.post('/fixed-deposits/$id/interest', data: {
        'received_on': apiDate(on),
        'amount': amount,
        'tds': tds.isEmpty ? '0' : tds,
        if (note != null && note.isNotEmpty) 'note': note,
      }));

  Future<Fd> removeInterest(String id, String interestId) async => _fd(await _dio.delete('/fixed-deposits/$id/interest/$interestId'));

  Future<Fd> close(String id, {required DateTime on, required String received, String interest = '0', String tds = '0', String? reason}) async =>
      _fd(await _dio.post('/fixed-deposits/$id/close', data: {
        'closed_on': apiDate(on),
        'amount_received': received,
        'interest': interest.isEmpty ? '0' : interest,
        'tds': tds.isEmpty ? '0' : tds,
        if (reason != null && reason.isNotEmpty) 'reason': reason,
      }));

  /// Closes the deposit into a new one; returns the new deposit.
  Future<Fd> renew(String id, Map<String, dynamic> body) async => _fd(await _dio.post('/fixed-deposits/$id/renew', data: body));

  Future<Fd> cancel(String id, String reason) async => _fd(await _dio.post('/fixed-deposits/$id/cancel', data: {'reason': reason}));
}
