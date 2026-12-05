import 'package:flutter_test/flutter_test.dart';
import 'package:ar_society_app/features/cheque_register/data/cheque_api.dart';

Map<String, dynamic> _c({String direction = 'received', String status = 'held', Map<String, dynamic> extra = const {}}) => {
      'id': 'c1', 'direction': direction, 'cheque_book_id': null, 'flat_id': null, 'voucher_id': null, 'receipt_id': null,
      'cheque_number': '555001', 'cheque_date': '2026-12-05', 'bank_name': 'HDFC Bank', 'party_name': 'Mrs Rao', 'amount': '4000.00',
      'purpose': null, 'status': status, 'status_label': status, 'status_date': null, 'deposited_on': null, 'cleared_on': null,
      'status_note': null, 'bounce_charge': null, 'post_dated': false, 'ready_to_deposit': true, 'stale': false, 'age_days': 0,
      'bank_cleared_on': null, 'receipt_reversed': null, ...extra,
    };

void main() {
  test('a cheque reads its figures and flags', () {
    final c = Cheque.fromJson(_c());
    expect(c.amount, 4000);
    expect(c.readyToDeposit, isTrue);
    expect(c.isIssued, isFalse);
    expect(c.isOpen, isTrue);
    expect(Cheque.fromJson(_c(status: 'cleared')).isOpen, isFalse);
  });

  test('the actions follow the state of the cheque', () {
    List<String> acts(Cheque c) => [for (final a in chequeActions(c)) a.$1];
    expect(acts(Cheque.fromJson(_c())), ['deposit', 'return']);
    expect(acts(Cheque.fromJson(_c(status: 'deposited'))), ['clear', 'bounce']);
    expect(acts(Cheque.fromJson(_c(status: 'bounced'))), ['reopen', 'return']);
    expect(acts(Cheque.fromJson(_c(status: 'cleared'))), isEmpty);
    expect(acts(Cheque.fromJson(_c(direction: 'issued', status: 'issued'))), ['clear', 'cancel', 'stop']);
    expect(acts(Cheque.fromJson(_c(direction: 'issued', status: 'stopped'))), isEmpty);
  });

  test('a cheque book reads its leaves and the ones skipped', () {
    final b = ChequeBook.fromJson({
      'id': 'b1', 'bank_name': 'Cosmos Bank', 'account_label': '4521', 'first_number': 100001, 'last_number': 100010, 'status': 'active',
      'leaves': 10, 'used': 2, 'cancelled': 0, 'remaining': 8, 'next_number': 100005, 'skipped': [100002, 100003],
    });
    expect(b.title, 'Cosmos Bank · 4521');
    expect(b.skipped, [100002, 100003]);
    expect(b.nextNumber, 100005);
    expect(b.isActive, isTrue);
  });

  test('the register reads its totals', () {
    final r = ChequeRegister.fromJson({
      'direction': 'received', 'as_of': '2026-12-05', 'rows': [_c()],
      'totals': [{'status': 'held', 'label': 'In hand', 'count': 1, 'amount': '4000.00'}],
      'open_count': 1, 'open_amount': '4000.00', 'stale_count': 0, 'post_dated_count': 0, 'ready_count': 1,
    });
    expect(r.rows.length, 1);
    expect(r.totals.single.amount, 4000);
    expect(r.openAmount, 4000);
  });

  test('the body leaves out what was not filled in', () {
    final b = chequeBody(direction: 'issued', number: '100001', date: DateTime(2026, 12, 5), party: 'ABC', amount: '500', bookId: 'b1');
    expect(b['cheque_date'], '2026-12-05');
    expect(b['cheque_book_id'], 'b1');
    expect(b.containsKey('bank_name'), isFalse);
    expect(b.containsKey('purpose'), isFalse);
  });
}
