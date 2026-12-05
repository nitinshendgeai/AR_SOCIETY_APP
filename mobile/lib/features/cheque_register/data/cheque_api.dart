import 'dart:typed_data';
import 'package:dio/dio.dart';
import 'package:ar_society_app/core/api/api_client.dart';
import 'package:ar_society_app/features/share_register/data/share_register_api.dart' show apiDate;

DateTime? _date(Object? v) => v == null ? null : DateTime.tryParse(v.toString());
double _num(Object? v) => v == null ? 0 : double.tryParse(v.toString()) ?? 0;

class ChequeBook {
  final String id, bankName, status;
  final String? accountLabel, notes;
  final int firstNumber, lastNumber, leaves, used, cancelled, remaining;
  final int? nextNumber;
  final List<int> skipped;
  final DateTime? receivedOn;
  ChequeBook.fromJson(Map<String, dynamic> j)
      : id = j['id'] as String,
        bankName = j['bank_name'] as String,
        accountLabel = j['account_label'] as String?,
        notes = j['notes'] as String?,
        status = j['status'] as String? ?? 'active',
        firstNumber = j['first_number'] as int,
        lastNumber = j['last_number'] as int,
        leaves = j['leaves'] as int? ?? 0,
        used = j['used'] as int? ?? 0,
        cancelled = j['cancelled'] as int? ?? 0,
        remaining = j['remaining'] as int? ?? 0,
        nextNumber = j['next_number'] as int?,
        skipped = [for (final s in (j['skipped'] as List? ?? const [])) s as int],
        receivedOn = _date(j['received_on']);
  bool get isActive => status == 'active';
  String get title => '$bankName${accountLabel == null ? '' : ' · $accountLabel'}';
}

class Cheque {
  final String id, direction, chequeNumber, bankName, partyName, status, statusLabel;
  final String? chequeBookId, purpose, statusNote, voucherId, receiptId;
  final double amount;
  final double? bounceCharge;
  final DateTime chequeDate;
  final DateTime? statusDate, depositedOn, clearedOn, bankClearedOn;
  final bool postDated, readyToDeposit, stale;
  final bool? receiptReversed;
  final int ageDays;
  Cheque.fromJson(Map<String, dynamic> j)
      : id = j['id'] as String,
        direction = j['direction'] as String,
        chequeBookId = j['cheque_book_id'] as String?,
        voucherId = j['voucher_id'] as String?,
        receiptId = j['receipt_id'] as String?,
        chequeNumber = j['cheque_number'] as String,
        chequeDate = _date(j['cheque_date']) ?? DateTime.now(),
        bankName = j['bank_name'] as String,
        partyName = j['party_name'] as String,
        amount = _num(j['amount']),
        purpose = j['purpose'] as String?,
        status = j['status'] as String,
        statusLabel = j['status_label'] as String? ?? '',
        statusDate = _date(j['status_date']),
        depositedOn = _date(j['deposited_on']),
        clearedOn = _date(j['cleared_on']),
        statusNote = j['status_note'] as String?,
        bounceCharge = j['bounce_charge'] == null ? null : _num(j['bounce_charge']),
        postDated = j['post_dated'] as bool? ?? false,
        readyToDeposit = j['ready_to_deposit'] as bool? ?? false,
        stale = j['stale'] as bool? ?? false,
        ageDays = j['age_days'] as int? ?? 0,
        bankClearedOn = _date(j['bank_cleared_on']),
        receiptReversed = j['receipt_reversed'] as bool?;
  bool get isIssued => direction == 'issued';
  bool get isOpen => isIssued ? status == 'issued' : (status == 'held' || status == 'deposited');
}

class StatusTotal {
  final String status, label;
  final int count;
  final double amount;
  StatusTotal.fromJson(Map<String, dynamic> j)
      : status = j['status'] as String,
        label = j['label'] as String,
        count = j['count'] as int? ?? 0,
        amount = _num(j['amount']);
}

class ChequeRegister {
  final String direction;
  final List<Cheque> rows;
  final List<StatusTotal> totals;
  final int openCount, staleCount, postDatedCount, readyCount;
  final double openAmount;
  ChequeRegister.fromJson(Map<String, dynamic> j)
      : direction = j['direction'] as String,
        rows = [for (final r in j['rows'] as List) Cheque.fromJson(r as Map<String, dynamic>)],
        totals = [for (final t in j['totals'] as List) StatusTotal.fromJson(t as Map<String, dynamic>)],
        openCount = j['open_count'] as int? ?? 0,
        openAmount = _num(j['open_amount']),
        staleCount = j['stale_count'] as int? ?? 0,
        postDatedCount = j['post_dated_count'] as int? ?? 0,
        readyCount = j['ready_count'] as int? ?? 0;
}

/// What can be done to a cheque in each state: (action, label).
List<(String, String)> chequeActions(Cheque c) {
  if (c.isIssued) {
    return c.status == 'issued' ? const [('clear', 'Mark cleared'), ('cancel', 'Cancel'), ('stop', 'Stop payment')] : const [];
  }
  switch (c.status) {
    case 'held':
      return const [('deposit', 'Deposit'), ('return', 'Return to payer')];
    case 'deposited':
      return const [('clear', 'Mark cleared'), ('bounce', 'Bounced')];
    case 'bounced':
      return const [('reopen', 'Hold again'), ('return', 'Return to payer')];
    case 'returned':
      return const [('reopen', 'Hold again')];
    default:
      return const [];
  }
}

Map<String, dynamic> chequeBody({
  required String direction,
  String? bookId,
  required String number,
  required DateTime date,
  String? bank,
  required String party,
  required String amount,
  String? purpose,
}) =>
    {
      'direction': direction,
      if (bookId != null) 'cheque_book_id': bookId,
      'cheque_number': number,
      'cheque_date': apiDate(date),
      if (bank != null && bank.isNotEmpty) 'bank_name': bank,
      'party_name': party,
      'amount': amount,
      if (purpose != null && purpose.isNotEmpty) 'purpose': purpose,
    };

class ChequeApi {
  final Dio _dio;
  ChequeApi({Dio? dio}) : _dio = dio ?? ApiClient.instance;

  Cheque _c(Response r) => Cheque.fromJson(r.data as Map<String, dynamic>);

  /// [status]: '' for all, or open, stale, ready, post_dated or one status.
  Future<ChequeRegister> register(String societyId, {required String direction, String status = '', String search = ''}) async =>
      ChequeRegister.fromJson((await _dio.get('/cheques/society/$societyId', queryParameters: {
        'direction': direction,
        if (status.isNotEmpty) 'status': status,
        if (search.isNotEmpty) 'search': search,
      })).data as Map<String, dynamic>);

  Future<List<ChequeBook>> books(String societyId) async {
    final r = await _dio.get('/cheques/society/$societyId/books');
    return [for (final b in r.data as List) ChequeBook.fromJson(b as Map<String, dynamic>)];
  }

  Future<ChequeBook> createBook({required String bank, String? label, required int first, required int last, DateTime? receivedOn}) async =>
      ChequeBook.fromJson((await _dio.post('/cheques/books', data: {
        'bank_name': bank,
        if (label != null && label.isNotEmpty) 'account_label': label,
        'first_number': first,
        'last_number': last,
        if (receivedOn != null) 'received_on': apiDate(receivedOn),
      })).data as Map<String, dynamic>);

  Future<ChequeBook> closeBook(String id) async => ChequeBook.fromJson((await _dio.post('/cheques/books/$id/close')).data as Map<String, dynamic>);

  Future<Cheque> create(Map<String, dynamic> body) async => _c(await _dio.post('/cheques', data: body));

  Future<Cheque> update(String id, Map<String, dynamic> body) async => _c(await _dio.put('/cheques/$id', data: body));

  Future<Cheque> act(String id, String action, {DateTime? on, String? note, String? charge}) async => _c(await _dio.post('/cheques/$id/action', data: {
        'action': action,
        if (on != null) 'on': apiDate(on),
        if (note != null && note.isNotEmpty) 'note': note,
        if (charge != null && charge.isNotEmpty) 'bounce_charge': charge,
      }));

  Future<Uint8List> pdf(String societyId, String direction) async {
    final r = await _dio.get<List<int>>('/cheques/society/$societyId/pdf',
        queryParameters: {'direction': direction}, options: Options(responseType: ResponseType.bytes));
    return Uint8List.fromList(r.data!);
  }
}
