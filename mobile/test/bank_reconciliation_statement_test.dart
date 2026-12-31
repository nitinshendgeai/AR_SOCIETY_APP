import 'dart:typed_data';

import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:ar_society_app/features/accounts/data/accounts_api.dart' show formatAccountsDate;
import 'package:ar_society_app/core/theme/app_theme.dart';
import 'package:ar_society_app/features/accounts/data/accounts_api.dart' show LedgerAccount;
import 'package:ar_society_app/features/accounts/data/bank_reconciliation_api.dart';
import 'package:ar_society_app/features/accounts/data/more_registers_api.dart' show MoreRegister;
import 'package:ar_society_app/features/accounts/presentation/providers/accounts_providers.dart';
import 'package:ar_society_app/features/accounts/presentation/providers/bank_reconciliation_providers.dart';
import 'package:ar_society_app/features/accounts/presentation/screens/bank_reconciliation_statement_screen.dart';
import 'package:ar_society_app/features/auth/domain/entities/user_entity.dart';
import 'package:ar_society_app/features/auth/presentation/providers/auth_provider.dart';

Map<String, dynamic> _line(String no, String amount, String direction,
        {String? party, String? ref, bool refMatch = false}) =>
    {
      'entry_id': 'e-$no',
      'voucher_id': 'v-$no',
      'voucher_number': no,
      'voucher_type': 'payment',
      'date': '2026-10-06',
      'reference': ref,
      'narration': null,
      'party': party,
      'amount': amount,
      'direction': direction,
      'cleared_date': null,
      'days_pending': 12,
      'reference_matches': refMatch,
    };

BankReconciliation _brs({bool cleared = false}) => BankReconciliation.fromJson(_brsJson(cleared: cleared));

Map<String, dynamic> _brsJson({bool cleared = false}) => {
      'account_id': 'sbi',
      'account_name': 'SBI Savings',
      'as_on': '2026-10-25',
      'balance_per_books': '103000.00',
      'payments_not_cleared':
          cleared ? [] : [_line('PV/2026-27/0007', '2000.00', 'payment', party: 'Sparkle Services')],
      'payments_not_cleared_total': cleared ? '0.00' : '2000.00',
      'deposits_not_cleared': cleared ? [] : [_line('RV/2026-27/0012', '5000.00', 'deposit')],
      'deposits_not_cleared_total': cleared ? '0.00' : '5000.00',
      'balance_per_bank': cleared ? '103000.00' : '100000.00',
      'unmatched_statement_rows': 1,
    };

StatementRow _row(String id, {String status = 'unmatched', String? account = 'sbi', bool credit = false}) =>
    StatementRow.fromJson({
      'id': id,
      'txn_date': '2026-10-20',
      'description': 'CHQ 000123',
      'reference': '000123',
      'amount': '2000.00',
      'direction': credit ? 'credit' : 'debit',
      'bank_account_id': account,
      'match_status': status,
      'matched_entry_id': status == 'matched' ? 'e-x' : null,
    });

class _FakeApi extends BankReconciliationApi {
  _FakeApi({this.brs, this.rowList = const [], this.suggested = const [], this.clearedList = const []})
      : super(dio: Dio());
  final BankReconciliation? brs;
  final List<StatementRow> rowList;
  final List<BrsLine> suggested;
  final List<BrsLine> clearedList;
  final clearCalls = <(List<String>, DateTime)>[];
  final uncleared = <List<String>>[];
  final matches = <(String, String)>[];
  final booked = <(String, String)>[];
  final selectedMatches = <(List<String>, List<String>)>[];
  final openingList = <OpeningItem>[];
  final addedOpening = <(bool, double, String?)>[]; // (deposit?, amount, reference)
  final removedOpening = <String>[];
  final rowsFor = <String?>[]; // the bank ledger each rows request was for
  DateTime? clearedFrom; // how far back the Cleared tab asked
  final balances = <(DateTime, double)>[];
  var autoMatched = 0;
  AutoMatchResult autoResult = const AutoMatchResult(matched: 2, leftForAPerson: 1);
  var imported = 0;

  @override
  Future<BankReconciliation> statement(String societyId, {String? accountId, DateTime? asOn}) async => brs ?? _brs();

  @override
  Future<List<BrsLine>> cleared(String societyId, {String? accountId, DateTime? dateFrom}) async {
    clearedFrom = dateFrom;
    return clearedList;
  }

  @override
  Future<int> clear(String societyId, List<String> entryIds, DateTime clearedOn) async {
    clearCalls.add((entryIds, clearedOn));
    return entryIds.length;
  }

  @override
  Future<int> unclear(String societyId, List<String> entryIds) async {
    uncleared.add(entryIds);
    return entryIds.length;
  }

  @override
  Future<List<StatementRow>> rows(String societyId, {String? accountId}) async {
    rowsFor.add(accountId);
    return rowList;
  }

  @override
  Future<List<BrsLine>> suggestions(String societyId, String rowId) async => suggested;

  @override
  Future<void> match(String societyId, String rowId, String entryId) async => matches.add((rowId, entryId));

  @override
  Future<void> matchSelected(String societyId, {required List<String> rowIds, required List<String> entryIds}) async =>
      selectedMatches.add((rowIds, entryIds));

  @override
  Future<List<OpeningItem>> openingItems(String societyId, {String? accountId}) async => List.of(openingList);

  @override
  Future<OpeningItem> addOpeningItem(String societyId,
      {required String accountId,
      required DateTime date,
      required bool isDeposit,
      required double amount,
      String? reference,
      String? description}) async {
    addedOpening.add((isDeposit, amount, reference));
    final item = OpeningItem(
        id: 'o${openingList.length + 1}', date: date, isDeposit: isDeposit, amount: amount, reference: reference);
    openingList.add(item);
    return item;
  }

  @override
  Future<void> deleteOpeningItem(String societyId, String itemId) async {
    removedOpening.add(itemId);
    openingList.removeWhere((i) => i.id == itemId);
  }

  @override
  Future<void> book(String societyId, String rowId, String ledgerId, {String? narration}) async =>
      booked.add((rowId, ledgerId));

  @override
  Future<void> setStatementBalance(String societyId,
          {required String accountId, required DateTime asOn, required double balance}) async =>
      balances.add((asOn, balance));

  @override
  Future<AutoMatchResult> autoMatch(String societyId, {String? accountId}) async {
    autoMatched++;
    return autoResult;
  }

  final reportsAsked = <(String, String?)>[]; // (kind, bank ledger)

  @override
  Future<MoreRegister> report(String societyId, String kind, {String? accountId, DateTime? asOn}) async {
    reportsAsked.add((kind, accountId));
    return MoreRegister.fromJson({
      'kind': kind,
      'title': 'Bank Reconciliation Statement',
      'subtitle': 'SBI Savings · as on 25-10-2026',
      'columns': [
        {'key': 'particulars', 'label': 'Particulars', 'phone': true},
        {'key': 'total', 'label': 'Total Rs.', 'right': true, 'phone': true},
      ],
      'rows': [
        {'particulars': 'Balance as per books', 'total': '1,03,000.00'},
      ],
      'totals': [
        {'label': 'Difference', 'value': 'Rs. 0.00'},
      ],
      'statuses': [],
    });
  }

  @override
  Future<StatementImportResult> importStatement(String societyId,
      {required Uint8List bytes, required String fileName, String? accountId}) async {
    imported++;
    return const StatementImportResult(imported: 1);
  }
}

LedgerAccount _bank(String id, String name, {bool def = false}) => LedgerAccount.fromJson({
      'id': id,
      'group_id': 'g',
      'name': name,
      'is_bank': true,
      'is_default_bank': def,
      'is_system': false,
      'is_active': true,
      'opening_balance': '0',
      'opening_type': 'dr',
    });

LedgerAccount _ledger(String id, String name, {String? key}) => LedgerAccount.fromJson({
      'id': id,
      'group_id': 'g',
      'name': name,
      'system_key': key,
      'is_bank': false,
      'is_cash': false,
      'is_system': true,
      'is_active': true,
      'opening_balance': '0',
      'opening_type': 'dr',
    });

Widget _screen(_FakeApi api, {List<LedgerAccount>? ledgers}) => ProviderScope(
      overrides: [
        currentUserProvider.overrideWithValue(const UserEntity(
            id: 'u1',
            email: 'a@b.c',
            fullName: 'Asha',
            roles: ['Society Admin'],
            societyId: 's1',
            termsAccepted: true)),
        bankReconciliationApiProvider.overrideWithValue(api),
        ledgersProvider.overrideWith(
            (ref, id) async => ledgers ?? [_bank('hdfc', 'HDFC Current'), _bank('sbi', 'SBI Savings', def: true)]),
      ],
      child: MaterialApp(theme: AppTheme.lightTheme, home: const BankReconciliationStatementScreen()),
    );

void _phone(WidgetTester t) {
  t.view.physicalSize = const Size(390, 2000);
  t.view.devicePixelRatio = 1;
  addTearDown(t.view.reset);
}

Future<void> _tab(WidgetTester t, String key) async {
  await t.tap(find.byKey(ValueKey('tab-$key')));
  await t.pumpAndSettle();
}

bool _leftBar(WidgetTester t, String key, Color color) => t
    .widgetList<DecoratedBox>(find.ancestor(of: find.byKey(ValueKey(key)), matching: find.byType(DecoratedBox)))
    .any((d) {
  final b = d.decoration;
  return b is BoxDecoration && b.border is Border && (b.border! as Border).left.color == color;
});

void main() {
  testWidgets('three tabs and one row of actions: Upload, Auto reconcile, Start over', (t) async {
    _phone(t);
    await t.pumpWidget(_screen(_FakeApi()));
    await t.pumpAndSettle();
    expect(find.text('Bank Receipts'), findsOneWidget);
    expect(find.text('Bank Payments'), findsOneWidget);
    expect(find.text('BRS Summary'), findsOneWidget);
    expect(find.byKey(const ValueKey('upload-statement')), findsOneWidget);
    expect(find.byKey(const ValueKey('auto-reconcile')), findsOneWidget);
    expect(find.byKey(const ValueKey('start-over')), findsOneWidget);
    expect(find.byKey(const ValueKey('auto-reconcile-hint')), findsOneWidget);
    // the old tabs are gone
    expect(find.text('Bank rows'), findsNothing);
    expect(find.text('Statement'), findsNothing);
  });

  testWidgets('Bank Receipts lists only receipts and bank credits; Bank Payments only payments and bank debits',
      (t) async {
    _phone(t);
    await t.pumpWidget(_screen(_FakeApi(rowList: [_row('rDebit'), _row('rCredit', credit: true)])));
    await t.pumpAndSettle();
    expect(find.text('Receipts in our books (1)'), findsOneWidget);
    expect(find.text('Credits in the bank statement (1)'), findsOneWidget);
    expect(find.byKey(const ValueKey('match-entry-e-RV/2026-27/0012')), findsOneWidget);
    expect(find.byKey(const ValueKey('match-entry-e-PV/2026-27/0007')), findsNothing);
    expect(find.byKey(const ValueKey('match-row-rCredit')), findsOneWidget);
    expect(find.byKey(const ValueKey('match-row-rDebit')), findsNothing);

    await _tab(t, 'payments');
    expect(find.text('Payments in our books (1)'), findsOneWidget);
    expect(find.text('Debits in the bank statement (1)'), findsOneWidget);
    expect(find.byKey(const ValueKey('match-entry-e-PV/2026-27/0007')), findsOneWidget);
    expect(find.textContaining('Sparkle Services'), findsOneWidget);
    expect(find.byKey(const ValueKey('match-row-rDebit')), findsOneWidget);
    expect(find.byKey(const ValueKey('match-row-rCredit')), findsNothing);
  });

  testWidgets('ticking entries alone offers Mark cleared, which sends them with the day the bank cleared them',
      (t) async {
    _phone(t);
    final api = _FakeApi();
    await t.pumpWidget(_screen(api));
    await t.pumpAndSettle();
    await _tab(t, 'payments');
    expect(find.byKey(const ValueKey('mark-cleared')), findsNothing); // nothing ticked yet
    await t.tap(find.byKey(const ValueKey('match-entry-e-PV/2026-27/0007')));
    await t.pumpAndSettle();
    await t.tap(find.byKey(const ValueKey('mark-cleared')));
    await t.pumpAndSettle();
    await t.tap(find.text('OK')); // the date picker, on today
    await t.pumpAndSettle();
    expect(api.clearCalls, hasLength(1));
    expect(api.clearCalls.single.$1, ['e-PV/2026-27/0007']);
    final today = DateTime.now();
    expect(api.clearCalls.single.$2, DateTime(today.year, today.month, today.day));
    expect(find.byKey(const ValueKey('mark-cleared')), findsNothing); // the selection is cleared
  });

  testWidgets('ticking an entry and a bank row of the same total enables Match, which sends both', (t) async {
    _phone(t);
    final api = _FakeApi(rowList: [_row('r1')]); // a bank debit of 2,000
    await t.pumpWidget(_screen(api));
    await t.pumpAndSettle();
    await _tab(t, 'payments');
    FilledButton button() => t.widget<FilledButton>(find.byKey(const ValueKey('match-selected')));
    expect(button().onPressed, isNull); // nothing ticked
    await t.tap(find.byKey(const ValueKey('match-entry-e-PV/2026-27/0007')));
    await t.tap(find.byKey(const ValueKey('match-row-r1')));
    await t.pumpAndSettle();
    expect(find.text('Totals agree: ready to match.'), findsOneWidget);
    await t.tap(find.byKey(const ValueKey('match-selected')));
    await t.pumpAndSettle();
    expect(api.selectedMatches, hasLength(1));
    expect(api.selectedMatches.single.$1, ['r1']);
    expect(api.selectedMatches.single.$2, ['e-PV/2026-27/0007']);
  });

  testWidgets('totals that differ say by how much and cannot be matched', (t) async {
    _phone(t);
    final api = _FakeApi(rowList: [_row('r1', credit: true)]); // a bank credit of 2,000
    await t.pumpWidget(_screen(api));
    await t.pumpAndSettle();
    await t.tap(find.byKey(const ValueKey('match-entry-e-RV/2026-27/0012'))); // a receipt of 5,000
    await t.tap(find.byKey(const ValueKey('match-row-r1')));
    await t.pumpAndSettle();
    expect(find.textContaining('The totals differ by ₹3,000.00'), findsOneWidget);
    expect(t.widget<FilledButton>(find.byKey(const ValueKey('match-selected'))).onPressed, isNull);
    expect(api.selectedMatches, isEmpty);
  });

  testWidgets('our books are blue and the bank statement is purple, with a label on each side', (t) async {
    _phone(t);
    await t.pumpWidget(_screen(_FakeApi(rowList: [_row('r1', credit: true)])));
    await t.pumpAndSettle();
    expect(find.text('From your books'), findsOneWidget);
    expect(find.text('From the bank statement'), findsOneWidget);
    expect(t.widget<Icon>(find.byIcon(Icons.menu_book_rounded)).color, AppTheme.primary);
    expect(t.widget<Icon>(find.byIcon(Icons.account_balance_rounded)).color, AppTheme.secondary);
    expect(_leftBar(t, 'match-entry-e-RV/2026-27/0012', AppTheme.primary), isTrue);
    expect(_leftBar(t, 'match-row-r1', AppTheme.secondary), isTrue);
    await t.tap(find.byKey(const ValueKey('match-entry-e-RV/2026-27/0012')));
    await t.tap(find.byKey(const ValueKey('match-row-r1')));
    await t.pumpAndSettle();
    Color tick(String key) => t.widget<CheckboxListTile>(find.byKey(ValueKey(key))).activeColor!;
    expect(tick('match-entry-e-RV/2026-27/0012'), AppTheme.primary);
    expect(tick('match-row-r1'), AppTheme.secondary);
  });

  testWidgets('each side has its own search, and it filters only its own list', (t) async {
    _phone(t);
    StatementRow bankRow(String id, String description) => StatementRow.fromJson({
          'id': id, 'txn_date': '2026-10-20', 'description': description, 'amount': '2000.00', 'direction': 'debit',
          'bank_account_id': 'sbi', 'match_status': 'unmatched',
        });
    final json = _brsJson();
    json['payments_not_cleared'] = [
      _line('PV/2026-27/0007', '2000.00', 'payment', party: 'Sparkle Services'),
      _line('PV/2026-27/0009', '700.00', 'payment', party: 'Lift Co'),
    ];
    await t.pumpWidget(_screen(_FakeApi(
        brs: BankReconciliation.fromJson(json),
        rowList: [bankRow('ra', 'NEFT ASHA KULKARNI'), bankRow('rb', 'CHQ PAID 555')])));
    await t.pumpAndSettle();
    await _tab(t, 'payments');
    await t.enterText(find.byKey(const ValueKey('row-search-payments')), 'asha');
    await t.pumpAndSettle();
    expect(find.byKey(const ValueKey('match-row-ra')), findsOneWidget);
    expect(find.byKey(const ValueKey('match-row-rb')), findsNothing);
    expect(find.byKey(const ValueKey('match-entry-e-PV/2026-27/0009')), findsOneWidget); // the books are not filtered
    await t.enterText(find.byKey(const ValueKey('entry-search-payments')), 'lift');
    await t.pumpAndSettle();
    expect(find.byKey(const ValueKey('match-entry-e-PV/2026-27/0009')), findsOneWidget);
    expect(find.byKey(const ValueKey('match-entry-e-PV/2026-27/0007')), findsNothing);
    expect(find.byKey(const ValueKey('match-row-ra')), findsOneWidget); // the bank rows keep their own search
  });

  testWidgets('a bank row opens the entries it could be, and Match sends it', (t) async {
    _phone(t);
    final api = _FakeApi(
      rowList: [_row('r1'), _row('r2', account: 'hdfc')],
      suggested: [BrsLine.fromJson(_line('PV/2026-27/0007', '2000.00', 'payment', ref: '000123', refMatch: true))],
    );
    await t.pumpWidget(_screen(api));
    await t.pumpAndSettle();
    await _tab(t, 'payments');
    expect(find.byKey(const ValueKey('match-row-r2')), findsNothing); // another bank account
    await t.tap(find.byKey(const ValueKey('row-open-r1')));
    await t.pumpAndSettle();
    expect(find.text('Could be'), findsOneWidget);
    expect(find.textContaining('reference agrees'), findsOneWidget);
    await t.tap(find.byKey(const ValueKey('match-PV/2026-27/0007')));
    await t.pumpAndSettle();
    expect(api.matches, [('r1', 'e-PV/2026-27/0007')]);
  });

  testWidgets('a bank row with nothing in the books says so and still offers Ignore', (t) async {
    _phone(t);
    await t.pumpWidget(_screen(_FakeApi(rowList: [_row('r1', credit: true)])));
    await t.pumpAndSettle();
    await t.tap(find.byKey(const ValueKey('row-open-r1')));
    await t.pumpAndSettle();
    expect(find.textContaining('No payment or deposit of this amount is waiting'), findsOneWidget);
    expect(find.text('Not in the books — ignore this row'), findsOneWidget);
  });

  testWidgets('Cleared shows the cleared entries of 90 days and the matched bank rows; Undo takes one back', (t) async {
    _phone(t);
    final l = BrsLine.fromJson({..._line('PV/2026-27/0003', '900.00', 'payment'), 'cleared_date': '2026-10-10'});
    final api = _FakeApi(clearedList: [l], rowList: [_row('r3', status: 'matched')]);
    await t.pumpWidget(_screen(api));
    await t.pumpAndSettle();
    await _tab(t, 'payments');
    await t.tap(find.byKey(const ValueKey('view-cleared')));
    await t.pumpAndSettle();
    expect(find.byKey(const ValueKey('cleared-e-PV/2026-27/0003')), findsOneWidget);
    expect(find.byKey(const ValueKey('row-r3')), findsOneWidget);
    expect(find.byKey(const ValueKey('match-entry-e-PV/2026-27/0007')), findsNothing); // pending ones are hidden
    expect(find.byKey(const ValueKey('match-selected')), findsNothing);
    expect(DateTime.now().difference(api.clearedFrom!).inDays, inInclusiveRange(89, 90));
    await t.tap(find.byKey(const ValueKey('undo-e-PV/2026-27/0003')));
    await t.pumpAndSettle();
    expect(api.uncleared, [
      ['e-PV/2026-27/0003']
    ]);
  });

  testWidgets('All shows pending and cleared together', (t) async {
    _phone(t);
    final l = BrsLine.fromJson({..._line('PV/2026-27/0003', '900.00', 'payment'), 'cleared_date': '2026-10-10'});
    await t.pumpWidget(_screen(_FakeApi(clearedList: [l])));
    await t.pumpAndSettle();
    await _tab(t, 'payments');
    await t.tap(find.byKey(const ValueKey('view-all')));
    await t.pumpAndSettle();
    expect(find.byKey(const ValueKey('cleared-e-PV/2026-27/0003')), findsOneWidget);
    expect(find.byKey(const ValueKey('match-entry-e-PV/2026-27/0007')), findsOneWidget);
  });

  testWidgets('BRS Summary: books, not cleared, and the balance per the bank', (t) async {
    _phone(t);
    await t.pumpWidget(_screen(_FakeApi()));
    await t.pumpAndSettle();
    await _tab(t, 'summary');
    expect(find.textContaining('SBI Savings as on'), findsOneWidget); // the default bank is chosen
    expect(find.text('₹1,03,000.00'), findsOneWidget);
    expect(find.text('+ ₹2,000.00'), findsOneWidget);
    expect(find.text('− ₹5,000.00'), findsOneWidget);
    expect(find.text('₹1,00,000.00'), findsOneWidget);
  });

  testWidgets('BRS Summary: when everything is cleared it says so', (t) async {
    _phone(t);
    await t.pumpWidget(_screen(_FakeApi(brs: _brs(cleared: true))));
    await t.pumpAndSettle();
    await _tab(t, 'summary');
    expect(find.text('Everything is cleared'), findsOneWidget);
  });

  testWidgets('a bank statement balance that agrees says Reconciled', (t) async {
    _phone(t);
    final api = _FakeApi(
        brs: BankReconciliation.fromJson({
      ..._brsJson(cleared: true),
      'statement_balance': '103000.00',
      'statement_balance_source': 'pdf',
      'difference': '0.00',
      'unexplained': '0.00',
      'status': 'reconciled',
    }));
    await t.pumpWidget(_screen(api));
    await t.pumpAndSettle();
    await _tab(t, 'summary');
    expect(find.text('Balance as per the bank statement'), findsOneWidget);
    expect(find.textContaining('Reconciled — the books agree with the bank statement'), findsOneWidget);
    expect(find.text('Enter balance'), findsNothing);
  });

  testWidgets('without a statement balance it offers to enter one, and saves it for the day', (t) async {
    _phone(t);
    final api = _FakeApi();
    await t.pumpWidget(_screen(api));
    await t.pumpAndSettle();
    await _tab(t, 'summary');
    expect(find.textContaining('Not checked against the bank statement yet'), findsOneWidget);
    await t.tap(find.byKey(const ValueKey('enter-statement-balance')));
    await t.pumpAndSettle();
    await t.enterText(find.byKey(const ValueKey('statement-balance-field')), '1,00,000');
    await t.tap(find.text('Save'));
    await t.pumpAndSettle();
    expect(api.balances, hasLength(1));
    expect(api.balances.single.$2, 100000);
  });

  testWidgets('the bank\'s own items are listed in purple, and Record in books sends the row to the ledger', (t) async {
    _phone(t);
    final api = _FakeApi(
        brs: BankReconciliation.fromJson({
      ..._brsJson(cleared: true),
      'statement_balance': '102975.00',
      'statement_balance_source': 'pdf',
      'difference': '25.00',
      'unexplained': '0.00',
      'status': 'bank_items_to_book',
      'bank_only_rows': [
        {'id': 'b1', 'txn_date': '2026-10-20', 'description': 'SMS CHARGES', 'reference': 'SMS1', 'amount': '25.00',
         'direction': 'debit', 'match_status': 'unmatched'}
      ],
    }));
    await t.pumpWidget(_screen(api, ledgers: [
      _bank('sbi', 'SBI Savings', def: true),
      _ledger('bc', 'Bank Charges', key: 'bank_charges'),
      _ledger('misc', 'Miscellaneous Expenses'),
    ]));
    await t.pumpAndSettle();
    await _tab(t, 'summary');
    expect(t.widget<Text>(find.text('In the bank, not in your books')).style?.color, AppTheme.secondary);
    expect(find.textContaining('exactly the bank\'s own items'), findsOneWidget);
    expect(_leftBar(t, 'row-b1', AppTheme.secondary), isTrue);
    await t.tap(find.byKey(const ValueKey('row-b1')));
    await t.pumpAndSettle();
    expect(find.text('Not in your books yet?'), findsOneWidget);
    expect(find.text('Bank Charges'), findsOneWidget); // a bank debit is offered to Bank Charges
    await t.tap(find.byKey(const ValueKey('book-row')));
    await t.pumpAndSettle();
    expect(api.booked, [('b1', 'bc')]);
  });

  testWidgets('opens on the day of the last bank statement, and says how to bring an ignored line back', (t) async {
    _phone(t);
    final api = _FakeApi(
        brs: BankReconciliation.fromJson({
      ..._brsJson(cleared: true),
      'statement_balance': '102975.00',
      'difference': '25.00',
      'unexplained': '0.00',
      'status': 'bank_items_to_book',
      'latest_statement': {'as_on': '2026-10-31', 'balance': '102975.00'},
      'bank_only_rows': [
        {'id': 'b1', 'txn_date': '2026-10-20', 'description': 'SMS CHARGES', 'amount': '25.00', 'direction': 'debit',
         'match_status': 'ignored'}
      ],
    }));
    await t.pumpWidget(_screen(api));
    await t.pumpAndSettle();
    await _tab(t, 'summary');
    expect(find.text(formatAccountsDate(DateTime(2026, 10, 31))), findsOneWidget);
    expect(find.textContaining('bring it back first'), findsOneWidget);
    expect(find.text('Ignored'), findsOneWidget);
  });

  testWidgets('equal balances with bank items still to record say so, not Reconciled', (t) async {
    _phone(t);
    final api = _FakeApi(
        brs: BankReconciliation.fromJson({
      ..._brsJson(cleared: true),
      'statement_balance': '103000.00',
      'statement_balance_source': 'pdf',
      'difference': '0.00',
      'unexplained': '0.00',
      'status': 'bank_items_to_book',
      'bank_only_rows': [
        {'id': 'b1', 'txn_date': '2026-10-10', 'description': 'SMS CHARGES', 'amount': '25.00', 'direction': 'debit',
         'match_status': 'unmatched'},
        {'id': 'b2', 'txn_date': '2026-10-11', 'description': 'INTEREST', 'amount': '25.00', 'direction': 'credit',
         'match_status': 'unmatched'},
      ],
    }));
    await t.pumpWidget(_screen(api));
    await t.pumpAndSettle();
    await _tab(t, 'summary');
    expect(find.textContaining('The balances agree, but the bank\'s own items'), findsOneWidget);
    expect(find.textContaining('Reconciled — the books agree'), findsNothing);
  });

  testWidgets('BRS Summary offers the four tally reports, each as PDF and Excel, and opens one', (t) async {
    _phone(t);
    final api = _FakeApi();
    await t.pumpWidget(_screen(api));
    await t.pumpAndSettle();
    await _tab(t, 'summary');
    final list = find.byType(ListView).last;
    for (final kind in ['brs', 'uncleared', 'bank-only', 'monthly']) {
      await t.dragUntilVisible(find.byKey(ValueKey('report-$kind')), list, const Offset(0, -200));
      await t.pumpAndSettle();
      expect(find.byKey(ValueKey('report-pdf-$kind')), findsOneWidget);
      expect(find.byKey(ValueKey('report-xlsx-$kind')), findsOneWidget);
    }
    await t.ensureVisible(find.byKey(const ValueKey('report-brs')));
    await t.pumpAndSettle();
    await t.tap(find.byKey(const ValueKey('report-brs')));
    await t.pumpAndSettle();
    expect(api.reportsAsked, [('brs', 'sbi')]);
    expect(find.text('Balance as per books'), findsOneWidget);
    expect(find.text('Rs. 0.00'), findsOneWidget);
    expect(find.byKey(const ValueKey('report-sheet-pdf')), findsOneWidget);
    expect(find.byKey(const ValueKey('report-sheet-xlsx')), findsOneWidget);
  });

  testWidgets('the rows of the chosen bank are asked for, so another bank\'s rows are not listed here', (t) async {
    _phone(t);
    final api = _FakeApi(rowList: [_row('r1')]);
    await t.pumpWidget(_screen(api));
    await t.pumpAndSettle();
    expect(api.rowsFor, isNotEmpty);
    expect(api.rowsFor.toSet(), {'sbi'}); // the default bank, and only that one
  });

  testWidgets('opening uncleared items: listed, added for the chosen bank, removed while not cleared', (t) async {
    _phone(t);
    final api = _FakeApi()
      ..openingList.addAll([
        OpeningItem(id: 'o1', date: DateTime(2026, 9, 28), isDeposit: false, amount: 2000, reference: '555'),
        OpeningItem(
            id: 'o2', date: DateTime(2026, 9, 29), isDeposit: true, amount: 3000, clearedDate: DateTime(2026, 10, 2)),
      ]);
    await t.pumpWidget(_screen(api));
    await t.pumpAndSettle();
    await _tab(t, 'summary');
    await t.tap(find.byKey(const ValueKey('opening-items')));
    await t.pumpAndSettle();
    expect(find.text('Opening uncleared items'), findsWidgets);
    expect(find.byKey(const ValueKey('opening-o1')), findsOneWidget);
    expect(find.byKey(const ValueKey('remove-o1')), findsOneWidget); // not cleared: can be removed
    expect(find.byKey(const ValueKey('remove-o2')), findsNothing); // cleared: stays

    await t.tap(find.byKey(const ValueKey('opening-date')));
    await t.pumpAndSettle();
    await t.tap(find.text('OK'));
    await t.pumpAndSettle();
    await t.enterText(find.byKey(const ValueKey('opening-amount')), '1500');
    await t.enterText(find.byKey(const ValueKey('opening-ref')), '777');
    await t.ensureVisible(find.byKey(const ValueKey('opening-add')));
    await t.tap(find.byKey(const ValueKey('opening-add')));
    await t.pumpAndSettle();
    expect(api.addedOpening.single.$1, isFalse); // a cheque issued, the default
    expect(api.addedOpening.single.$2, 1500);
    expect(api.addedOpening.single.$3, '777');

    await t.ensureVisible(find.byKey(const ValueKey('remove-o1')));
    await t.tap(find.byKey(const ValueKey('remove-o1')));
    await t.pumpAndSettle();
    expect(api.removedOpening, ['o1']);
  });

  testWidgets('an opening item is listed with the payments not yet cleared', (t) async {
    _phone(t);
    final json = _brsJson();
    json['payments_not_cleared'] = [
      {..._line('OPENING/280926/AB12', '2000.00', 'payment', ref: '555'), 'voucher_type': 'opening', 'is_opening': true},
      ...(json['payments_not_cleared'] as List),
    ];
    final b = BankReconciliation.fromJson(json);
    expect(b.paymentsNotCleared.first.isOpening, isTrue);
    expect(b.paymentsNotCleared.last.isOpening, isFalse);
    await t.pumpWidget(_screen(_FakeApi(brs: b)));
    await t.pumpAndSettle();
    await _tab(t, 'payments');
    expect(find.byKey(const ValueKey('match-entry-e-OPENING/280926/AB12')), findsOneWidget);
  });

  testWidgets('Auto reconcile says what it did and what it left', (t) async {
    _phone(t);
    final api = _FakeApi();
    await t.pumpWidget(_screen(api));
    await t.pumpAndSettle();
    await t.tap(find.byKey(const ValueKey('auto-reconcile')));
    await t.pumpAndSettle();
    expect(api.autoMatched, 1);
    expect(find.text('2 matched on their own · 1 left for you'), findsOneWidget);
  });

  testWidgets('Auto reconcile says why rows were left', (t) async {
    _phone(t);
    final api = _FakeApi()
      ..autoResult = const AutoMatchResult(matched: 3, leftForAPerson: 2, leftNoEntry: 1, leftMoreThanOne: 1);
    await t.pumpWidget(_screen(api));
    await t.pumpAndSettle();
    await t.tap(find.byKey(const ValueKey('auto-reconcile')));
    await t.pumpAndSettle();
    expect(find.text('3 matched on their own · 2 left for you (1 with no entry in the books, 1 could be more than one entry)'),
        findsOneWidget);
  });

  testWidgets('a wide screen shows the books and the bank side by side', (t) async {
    t.view.physicalSize = const Size(900, 1000);
    t.view.devicePixelRatio = 1;
    addTearDown(t.view.reset);
    await t.pumpWidget(_screen(_FakeApi(rowList: [_row('r1', credit: true)])));
    await t.pumpAndSettle();
    Offset panel(IconData icon) => t.getTopLeft(find.ancestor(of: find.byIcon(icon), matching: find.byType(Card)).first);
    final books = panel(Icons.menu_book_rounded);
    final bank = panel(Icons.account_balance_rounded);
    expect(bank.dx, greaterThan(books.dx));
    expect((bank.dy - books.dy).abs(), lessThan(4));
  });

  testWidgets('without a bank ledger there is nothing to reconcile and it says how to start', (t) async {
    _phone(t);
    await t.pumpWidget(_screen(_FakeApi(), ledgers: const []));
    await t.pumpAndSettle();
    expect(find.text('No bank account yet'), findsOneWidget);
  });
}
