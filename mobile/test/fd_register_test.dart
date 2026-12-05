import 'package:flutter_test/flutter_test.dart';
import 'package:ar_society_app/features/fd_register/data/fd_api.dart';

Map<String, dynamic> _fd({String status = 'active', int? days = 120, List<Map<String, dynamic>> interest = const []}) => {
      'id': 'f1', 'bank_name': 'Cosmos Bank', 'branch': 'Kothrud', 'fd_number': 'FD-1', 'purpose': 'Sinking fund', 'account_id': null,
      'principal': '100000.00', 'rate_pct': '7.00', 'interest_payout': 'cumulative', 'payout_label': 'Cumulative (paid at maturity)',
      'compounding': 'quarterly', 'start_date': '2026-04-01', 'maturity_date': '2027-04-01', 'tenure_days': 365,
      'maturity_value': '107185.90', 'maturity_from_bank': false, 'expected_interest': '7185.90', 'accrued_interest': '3500.00',
      'interest_received': '0', 'tds_deducted': '0', 'days_to_maturity': days, 'auto_renew': false, 'lien_note': null, 'notes': null,
      'status': status, 'status_label': status, 'closed_on': null, 'amount_received': null, 'close_reason': null,
      'renewed_from_id': null, 'renewed_to_id': null, 'interest': interest,
    };

void main() {
  test('a deposit reads its figures and knows when it is past maturity', () {
    final f = Fd.fromJson(_fd());
    expect(f.principal, 100000);
    expect(f.maturityValue, 107185.90);
    expect(f.isActive, isTrue);
    expect(f.pastMaturity, isFalse);
    expect(Fd.fromJson(_fd(days: -3)).pastMaturity, isTrue);
    expect(Fd.fromJson(_fd(status: 'matured', days: null)).pastMaturity, isFalse);
  });

  test('interest rows come with their tax', () {
    final f = Fd.fromJson(_fd(interest: [
      {'id': 'i1', 'received_on': '2026-09-30', 'amount': '1750.00', 'tds': '175.00', 'note': null},
    ]));
    expect(f.interest.single.amount, 1750);
    expect(f.interest.single.tds, 175);
  });

  test('the register totals read the maps of banks and funds', () {
    final r = FdRegister.fromJson({
      'as_of': '2026-12-05',
      'totals': {'count': 2, 'principal': '150000.00', 'accrued_interest': '5000.00', 'maturity_value': '160000.00',
        'by_bank': {'Cosmos Bank': '100000.00', 'SBI': '50000.00'}, 'by_purpose': {'Sinking fund': '150000.00'}},
      'rows': [_fd()],
    });
    expect(r.totals.byBank['SBI'], 50000);
    expect(r.totals.byPurpose.keys, ['Sinking fund']);
    expect(r.rows.length, 1);
  });

  test('the form body leaves out what was not filled in', () {
    final b = fdBody(
        bank: 'SBI', number: 'FD-2', principal: '50000', rate: '7', payout: 'cumulative', compounding: 'quarterly',
        start: DateTime(2026, 4, 1), maturity: DateTime(2027, 4, 1));
    expect(b['start_date'], '2026-04-01');
    expect(b.containsKey('branch'), isFalse);
    expect(b.containsKey('maturity_value'), isFalse);
    expect(b['auto_renew'], false);
  });

  test('the statement reads its rows', () {
    final s = FyStatement.fromJson({
      'fy': '2026-27', 'accrued': '7000', 'received': '500', 'tds': '50',
      'rows': [{'fd_id': 'f1', 'bank_name': 'SBI', 'fd_number': 'FD-2', 'principal': '100000', 'accrued': '7000', 'received': '500', 'tds': '50', 'not_yet_received': '6500'}],
    });
    expect(s.rows.single.notYetReceived, 6500);
    expect(s.tds, 50);
  });
}
