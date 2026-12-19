import 'dart:typed_data';

import 'package:dio/dio.dart';
import 'package:ar_society_app/core/api/paged.dart';
import 'package:ar_society_app/core/api/api_client.dart';
import 'package:ar_society_app/features/accounts/data/more_registers_api.dart' show MoreRegister;

double _num(Object? v) => double.tryParse(v?.toString() ?? '') ?? 0;
DateTime? _date(Object? v) => v == null ? null : DateTime.parse(v as String);
String _iso(DateTime d) => d.toIso8601String().split('T').first;

/// One line of a bank ledger: a deposit the society recorded, or a payment (cheque, transfer) it made.
class BrsLine {
  final String entryId;
  final String voucherId;
  final String voucherNumber;
  final String voucherType;
  final DateTime date;
  final String? reference;
  final String? narration;
  final String? party;
  final double amount;
  final bool isDeposit;
  final DateTime? clearedDate;
  final int daysPending;

  /// On a statement row's suggestions: the bank's reference agrees with this voucher's.
  final bool referenceMatches;

  /// A cheque or deposit from before the books started in the app (not a voucher), uncleared then.
  final bool isOpening;
  const BrsLine({
    required this.entryId,
    required this.voucherId,
    required this.voucherNumber,
    required this.voucherType,
    required this.date,
    this.reference,
    this.narration,
    this.party,
    required this.amount,
    required this.isDeposit,
    this.clearedDate,
    this.daysPending = 0,
    this.referenceMatches = false,
    this.isOpening = false,
  });

  factory BrsLine.fromJson(Map<String, dynamic> j) => BrsLine(
        entryId: j['entry_id'] as String,
        voucherId: j['voucher_id'] as String,
        voucherNumber: j['voucher_number'] as String,
        voucherType: j['voucher_type'] as String? ?? '',
        date: DateTime.parse(j['date'] as String),
        reference: j['reference'] as String?,
        narration: j['narration'] as String?,
        party: j['party'] as String?,
        amount: _num(j['amount']),
        isDeposit: j['direction'] == 'deposit',
        clearedDate: _date(j['cleared_date']),
        daysPending: (j['days_pending'] as num?)?.toInt() ?? 0,
        referenceMatches: j['reference_matches'] as bool? ?? false,
        isOpening: j['is_opening'] as bool? ?? false,
      );
}

/// The Bank Reconciliation Statement of one bank ledger as on a date.
class BankReconciliation {
  final String accountId;
  final String accountName;
  final DateTime asOn;
  final double balancePerBooks;
  final List<BrsLine> paymentsNotCleared;
  final double paymentsNotClearedTotal;
  final List<BrsLine> depositsNotCleared;
  final double depositsNotClearedTotal;
  final double balancePerBank;
  final int unmatchedStatementRows;

  /// The balance the bank's own statement shows on this day (from the imported PDF, or typed in), and how this
  /// statement compares with it. [status]: reconciled | bank_items_to_book | difference | no_statement_balance.
  final double? statementBalance;
  final String? statementBalanceSource;
  final double? difference;
  final double? unexplained;
  final String status;
  final List<StatementRow> bankOnlyRows;
  final double bankOnlyCredits;
  final double bankOnlyDebits;
  final DateTime? latestStatementAsOn;
  const BankReconciliation({
    required this.accountId,
    required this.accountName,
    required this.asOn,
    required this.balancePerBooks,
    required this.paymentsNotCleared,
    required this.paymentsNotClearedTotal,
    required this.depositsNotCleared,
    required this.depositsNotClearedTotal,
    required this.balancePerBank,
    this.unmatchedStatementRows = 0,
    this.statementBalance,
    this.statementBalanceSource,
    this.difference,
    this.unexplained,
    this.status = 'no_statement_balance',
    this.bankOnlyRows = const [],
    this.bankOnlyCredits = 0,
    this.bankOnlyDebits = 0,
    this.latestStatementAsOn,
  });

  bool get hasStatementBalance => statementBalance != null;
  bool get isReconciled => status == 'reconciled';

  bool get isFullyCleared => paymentsNotCleared.isEmpty && depositsNotCleared.isEmpty;

  factory BankReconciliation.fromJson(Map<String, dynamic> j) => BankReconciliation(
        accountId: j['account_id'] as String,
        accountName: j['account_name'] as String? ?? '',
        asOn: DateTime.parse(j['as_on'] as String),
        balancePerBooks: _num(j['balance_per_books']),
        paymentsNotCleared: [
          for (final l in (j['payments_not_cleared'] as List? ?? const [])) BrsLine.fromJson(l as Map<String, dynamic>)
        ],
        paymentsNotClearedTotal: _num(j['payments_not_cleared_total']),
        depositsNotCleared: [
          for (final l in (j['deposits_not_cleared'] as List? ?? const [])) BrsLine.fromJson(l as Map<String, dynamic>)
        ],
        depositsNotClearedTotal: _num(j['deposits_not_cleared_total']),
        balancePerBank: _num(j['balance_per_bank']),
        unmatchedStatementRows: (j['unmatched_statement_rows'] as num?)?.toInt() ?? 0,
        statementBalance: j['statement_balance'] == null ? null : _num(j['statement_balance']),
        statementBalanceSource: j['statement_balance_source'] as String?,
        difference: j['difference'] == null ? null : _num(j['difference']),
        unexplained: j['unexplained'] == null ? null : _num(j['unexplained']),
        status: j['status'] as String? ?? 'no_statement_balance',
        bankOnlyRows: [
          for (final r in (j['bank_only_rows'] as List? ?? const [])) StatementRow.fromJson(r as Map<String, dynamic>)
        ],
        bankOnlyCredits: _num(j['bank_only_credits']),
        bankOnlyDebits: _num(j['bank_only_debits']),
        latestStatementAsOn: _date((j['latest_statement'] as Map?)?['as_on']),
      );
}

/// One row of an imported bank statement.
class StatementRow {
  final String id;
  final DateTime txnDate;
  final String description;
  final String? reference;
  final double amount;
  final bool isCredit;
  final String? bankAccountId;
  final String matchStatus; // unmatched | matched | ignored
  final String? matchedEntryId;
  final String? matchedReceiptNumber;
  const StatementRow({
    required this.id,
    required this.txnDate,
    required this.description,
    this.reference,
    required this.amount,
    required this.isCredit,
    this.bankAccountId,
    required this.matchStatus,
    this.matchedEntryId,
    this.matchedReceiptNumber,
  });

  bool get isUnmatched => matchStatus == 'unmatched';
  bool get isMatched => matchStatus == 'matched';

  factory StatementRow.fromJson(Map<String, dynamic> j) => StatementRow(
        id: j['id'] as String,
        txnDate: DateTime.parse(j['txn_date'] as String),
        description: j['description'] as String? ?? '',
        reference: j['reference'] as String?,
        amount: _num(j['amount']),
        isCredit: (j['direction'] as String? ?? 'credit') == 'credit',
        bankAccountId: j['bank_account_id'] as String?,
        matchStatus: j['match_status'] as String? ?? 'unmatched',
        matchedEntryId: j['matched_entry_id'] as String?,
        matchedReceiptNumber: j['matched_submission_receipt_number'] as String?,
      );
}

class ResetResult {
  final int lines;
  final int rows;
  final int ignored;
  const ResetResult({required this.lines, required this.rows, required this.ignored});
  bool get isEmpty => lines == 0 && rows == 0 && ignored == 0;
}

class AutoMatchResult {
  final int matched;
  final int leftForAPerson;
  /// of those left: rows with no entry of that amount in the books, and rows more than one entry could be
  final int leftNoEntry;
  final int leftMoreThanOne;
  const AutoMatchResult(
      {required this.matched, required this.leftForAPerson, this.leftNoEntry = 0, this.leftMoreThanOne = 0});
}

/// The bank reconciliation endpoints: the statement and clearing in `/accounts/bank-reconciliation`, and the imported
/// statement rows in `/billing/bank-reconciliation` (shared with the resident-payment matching screen).
class BankReconciliationApi {
  final Dio _dio;
  BankReconciliationApi({Dio? dio}) : _dio = dio ?? ApiClient.instance;

  Future<BankReconciliation> statement(String societyId, {String? accountId, DateTime? asOn}) async {
    final r = await _dio.get('/accounts/bank-reconciliation/$societyId', queryParameters: {
      if (accountId != null) 'account_id': accountId,
      if (asOn != null) 'as_on': _iso(asOn),
    });
    return BankReconciliation.fromJson(r.data as Map<String, dynamic>);
  }

  /// A report the bank is tallied with (`brs`, `uncleared`, `bank-only`, `monthly`) as on a date, in the shared
  /// register shape.
  Future<MoreRegister> report(String societyId, String kind, {String? accountId, DateTime? asOn}) async {
    final r = await _dio.get('/accounts/bank-reconciliation/$societyId/report/$kind', queryParameters: {
      if (accountId != null) 'account_id': accountId,
      if (asOn != null) 'as_on': _iso(asOn),
    });
    return MoreRegister.fromJson(Map<String, dynamic>.from(r.data as Map));
  }

  /// The same report as a PDF (`pdf`) or an Excel sheet (`xlsx`).
  Future<Uint8List> reportFile(String societyId, String kind, String format, {String? accountId, DateTime? asOn}) async {
    final r = await _dio.get<List<int>>('/accounts/bank-reconciliation/$societyId/report/$kind',
        queryParameters: {
          'format': format,
          if (accountId != null) 'account_id': accountId,
          if (asOn != null) 'as_on': _iso(asOn),
        },
        options: Options(responseType: ResponseType.bytes));
    return Uint8List.fromList(r.data!);
  }

  Future<List<BrsLine>> cleared(String societyId, {String? accountId, DateTime? dateFrom}) async {
    final r = await _dio.get('/accounts/bank-reconciliation/$societyId/cleared', queryParameters: {
      if (accountId != null) 'account_id': accountId,
      if (dateFrom != null) 'date_from': _iso(dateFrom),
    });
    return [for (final l in r.data as List) BrsLine.fromJson(l as Map<String, dynamic>)];
  }

  Future<int> clear(String societyId, List<String> entryIds, DateTime clearedOn) async {
    final r = await _dio.post('/accounts/bank-reconciliation/$societyId/clear',
        data: {'entry_ids': entryIds, 'cleared_date': _iso(clearedOn)});
    return (r.data['cleared'] as num).toInt();
  }

  Future<int> unclear(String societyId, List<String> entryIds) async {
    final r = await _dio.post('/accounts/bank-reconciliation/$societyId/unclear', data: {'entry_ids': entryIds});
    return (r.data['uncleared'] as num).toInt();
  }

  /// The imported statement rows of ONE bank ledger, each line once (the server hides a copy saved with no bank when the
  /// same line is stored against a bank, and lists a row with no bank under the default bank only).
  Future<List<StatementRow>> rows(String societyId, {String? accountId}) async {
    final rows = await getAllPages(_dio, '/accounts/bank-reconciliation/$societyId/rows',
        query: {if (accountId != null) 'account_id': accountId}, pageSize: 1000);
    return rows.map(StatementRow.fromJson).toList();
  }

  /// Imports the bank's statement (credits and debits) for one bank ledger: the bank's own "Account Statement" PDF, or
  /// a CSV. A PDF that does not add up is refused by the server and nothing is stored.
  Future<StatementImportResult> importStatement(String societyId,
      {required Uint8List bytes, required String fileName, String? accountId}) async {
    final isPdf = fileName.toLowerCase().endsWith('.pdf');
    final r = await _dio.post(
      '/billing/bank-reconciliation/society/$societyId/import',
      queryParameters: {'include_debits': true, 'detail': true, if (accountId != null) 'bank_account_id': accountId},
      data: FormData.fromMap({
        'statement': MultipartFile.fromBytes(bytes,
            filename: fileName, contentType: DioMediaType.parse(isPdf ? 'application/pdf' : 'text/csv')),
      }),
    );
    return StatementImportResult.fromJson(r.data as Map<String, dynamic>);
  }

  Future<List<BrsLine>> suggestions(String societyId, String rowId) async {
    final r = await _dio.get('/accounts/bank-reconciliation/$societyId/rows/$rowId/suggestions');
    return [for (final l in r.data as List) BrsLine.fromJson(l as Map<String, dynamic>)];
  }

  Future<void> match(String societyId, String rowId, String entryId) async {
    await _dio.post('/accounts/bank-reconciliation/$societyId/rows/$rowId/match', data: {'entry_id': entryId});
  }

  Future<void> unmatch(String societyId, String rowId) async {
    await _dio.post('/accounts/bank-reconciliation/$societyId/rows/$rowId/unmatch');
  }

  /// Brings back a row that was ignored, to match or book it.
  Future<void> unignore(String societyId, String rowId) async {
    await _dio.post('/accounts/bank-reconciliation/$societyId/rows/$rowId/unignore');
  }

  /// Starts a bank ledger's reconciliation over. Nothing is deleted. With [dryRun] only the counts come back.
  Future<ResetResult> reset(String societyId, {String? accountId, bool dryRun = false}) async {
    final r = await _dio.post('/accounts/bank-reconciliation/$societyId/reset',
        data: {if (accountId != null) 'account_id': accountId, 'dry_run': dryRun});
    final j = r.data as Map<String, dynamic>;
    return ResetResult(
      lines: (j['lines_cleared'] as num).toInt(),
      rows: (j['rows_released'] as num).toInt(),
      ignored: (j['rows_unignored'] as num).toInt(),
    );
  }

  Future<AutoMatchResult> autoMatch(String societyId, {String? accountId}) async {
    final r = await _dio.post('/accounts/bank-reconciliation/$societyId/auto-match',
        queryParameters: {if (accountId != null) 'account_id': accountId});
    return AutoMatchResult(
        matched: (r.data['matched'] as num).toInt(),
        leftForAPerson: (r.data['left_for_a_person'] as num).toInt(),
        leftNoEntry: (r.data['left_no_entry'] as num?)?.toInt() ?? 0,
        leftMoreThanOne: (r.data['left_more_than_one'] as num?)?.toInt() ?? 0);
  }

  /// Matches the lines of the books and the bank statement rows the treasurer ticked (same side, same total): one bank
  /// row may clear several lines, or several rows one line.
  Future<void> matchSelected(String societyId, {required List<String> rowIds, required List<String> entryIds}) async {
    await _dio.post('/accounts/bank-reconciliation/$societyId/match-selected',
        data: {'row_ids': rowIds, 'entry_ids': entryIds});
  }

  /// Keeps the closing balance the bank statement shows on a day (a PDF import stores it by itself).
  /// Opening uncleared items of a bank ledger: cheques issued and deposits made before the books started in the app
  /// that the bank had not cleared by then.
  Future<List<OpeningItem>> openingItems(String societyId, {String? accountId}) async {
    final r = await _dio.get('/accounts/bank-reconciliation/$societyId/opening-items',
        queryParameters: {if (accountId != null) 'account_id': accountId});
    return [for (final e in r.data as List) OpeningItem.fromJson(e as Map<String, dynamic>)];
  }

  Future<OpeningItem> addOpeningItem(String societyId,
      {required String accountId,
      required DateTime date,
      required bool isDeposit,
      required double amount,
      String? reference,
      String? description}) async {
    final r = await _dio.post('/accounts/bank-reconciliation/$societyId/opening-items', data: {
      'account_id': accountId,
      'item_date': _iso(date),
      'direction': isDeposit ? 'deposit' : 'payment',
      'amount': amount.toStringAsFixed(2),
      if (reference != null && reference.trim().isNotEmpty) 'reference': reference.trim(),
      if (description != null && description.trim().isNotEmpty) 'description': description.trim(),
    });
    return OpeningItem.fromJson(r.data as Map<String, dynamic>);
  }

  Future<void> deleteOpeningItem(String societyId, String itemId) async {
    await _dio.delete('/accounts/bank-reconciliation/$societyId/opening-items/$itemId');
  }

  Future<void> setStatementBalance(String societyId,
      {required String accountId, required DateTime asOn, required double balance}) async {
    await _dio.put('/accounts/bank-reconciliation/$societyId/statement-balance',
        data: {'account_id': accountId, 'as_on': _iso(asOn), 'balance': balance.toStringAsFixed(2)});
  }

  /// Records a bank-only row (charges, interest, a direct credit) in the books against [ledgerId]; it is cleared at once.
  Future<void> book(String societyId, String rowId, String ledgerId, {String? narration}) async {
    await _dio.post('/accounts/bank-reconciliation/$societyId/rows/$rowId/book',
        data: {'account_id': ledgerId, if (narration != null && narration.trim().isNotEmpty) 'narration': narration.trim()});
  }

  Future<void> ignore(String rowId, String? reason) async {
    await _dio.post('/billing/bank-reconciliation/$rowId/ignore', data: {if (reason != null) 'reason': reason});
  }
}

/// What an imported statement added, in words for the person who imported it.
class StatementImportResult {
  final int imported;
  final int skippedDuplicates;
  final bool isPdf;
  final bool totalsChecked;
  final bool balancesChecked;
  final DateTime? periodFrom;
  final DateTime? periodTo;

  /// The day the statement's closing balance was stored for (the reconciliation is checked as on this day).
  final DateTime? statementDate;
  const StatementImportResult({
    required this.imported,
    this.skippedDuplicates = 0,
    this.isPdf = false,
    this.totalsChecked = false,
    this.balancesChecked = false,
    this.periodFrom,
    this.periodTo,
    this.statementDate,
  });

  factory StatementImportResult.fromJson(Map<String, dynamic> j) {
    final s = Map<String, dynamic>.from(j['summary'] as Map? ?? const {});
    return StatementImportResult(
      imported: (s['imported'] as num?)?.toInt() ?? (j['entries'] as List? ?? const []).length,
      skippedDuplicates: (s['skipped_duplicates'] as num?)?.toInt() ?? 0,
      isPdf: s['file_type'] == 'pdf',
      totalsChecked: s['totals_checked'] == true,
      balancesChecked: s['balances_checked'] == true,
      periodFrom: DateTime.tryParse('${s['period_from'] ?? ''}'),
      periodTo: DateTime.tryParse('${s['period_to'] ?? ''}'),
      statementDate: DateTime.tryParse('${s['statement_date'] ?? ''}'),
    );
  }

  String message(String Function(DateTime) formatDate) {
    final lines = '$imported ${imported == 1 ? 'line' : 'lines'}';
    final dupes = '$skippedDuplicates already imported';
    final head = imported == 0 && skippedDuplicates > 0
        ? 'Nothing new: all $skippedDuplicates lines in this statement were already imported'
        : 'Imported $lines from the statement';
    return [
      head,
      if (periodFrom != null && periodTo != null) '${formatDate(periodFrom!)} to ${formatDate(periodTo!)}',
      if (imported > 0 && skippedDuplicates > 0) dupes,
      if (totalsChecked && balancesChecked)
        'balances and totals checked against the statement'
      else if (totalsChecked)
        'totals checked against the statement'
      else if (balancesChecked)
        'balances checked against the statement',
    ].join(' · ');
  }
}

/// A cheque the society issued, or a deposit it made, before its books started in the app that the bank had not cleared
/// by then. The opening balance already counts it, so the statement adds (a payment) or takes off (a deposit) its amount
/// until the bank clears it, like any uncleared line.
class OpeningItem {
  final String id;
  final DateTime date;
  final bool isDeposit;
  final double amount;
  final String? reference;
  final String? description;
  final DateTime? clearedDate;
  const OpeningItem({
    required this.id,
    required this.date,
    required this.isDeposit,
    required this.amount,
    this.reference,
    this.description,
    this.clearedDate,
  });

  bool get isCleared => clearedDate != null;

  factory OpeningItem.fromJson(Map<String, dynamic> j) => OpeningItem(
        id: (j['id'] ?? j['entry_id']) as String,
        date: DateTime.parse(j['date'] as String),
        isDeposit: j['direction'] == 'deposit',
        amount: _num(j['amount']),
        reference: j['reference'] as String?,
        description: j['description'] as String?,
        clearedDate: _date(j['cleared_date']),
      );
}
