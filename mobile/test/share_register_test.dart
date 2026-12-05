import 'package:flutter_test/flutter_test.dart';
import 'package:ar_society_app/features/share_register/data/share_register_api.dart';

void main() {
  group('share register models', () {
    test('a certificate reads its amounts, share numbers and status from the API', () {
      final c = ShareCertificate.fromJson({
        'id': 'c1', 'flat_id': 'f1', 'flat_label': 'Wing A 101', 'holder_name': 'Asha Mehta',
        'certificate_number': '12', 'share_count': 5, 'face_value': '50.00', 'amount': '250.00',
        'distinctive_from': 1, 'distinctive_to': 5, 'issue_date': '2015-04-01', 'status': 'issued',
        'status_label': 'In force', 'ended_on': null, 'ended_reason': null, 'remarks': null,
      });
      expect(c.amount, 250.0);
      expect(c.faceValue, 50.0);
      expect(c.distinctive, '1 - 5');
      expect(c.inForce, isTrue);
      expect(c.issueDate, DateTime(2015, 4, 1));
    });

    test('a certificate without share numbers has an empty range, and a cancelled one is not in force', () {
      final c = ShareCertificate.fromJson({
        'id': 'c2', 'flat_id': 'f1', 'flat_label': 'A 101', 'holder_name': 'X', 'certificate_number': '1',
        'share_count': 10, 'face_value': '10', 'amount': '100.00', 'distinctive_from': null, 'distinctive_to': null,
        'issue_date': '2020-01-01', 'status': 'cancelled', 'status_label': 'Cancelled', 'ended_on': '2021-02-03',
        'ended_reason': 'Lost',
      });
      expect(c.distinctive, '');
      expect(c.inForce, isFalse);
      expect(c.endedOn, DateTime(2021, 2, 3));
    });

    test('the ledger reads its totals and the flats without shares', () {
      final l = ShareLedger.fromJson({
        'society_id': 's', 'total_shares': 15, 'total_capital': '750.00', 'flats_with_shares': 3,
        'flats_without_shares': ['A 104'],
        'lines': [
          {'flat_id': 'f', 'flat_label': 'A 101', 'holder_name': 'Asha', 'certificate_number': '1',
           'share_count': 5, 'amount': '250.00', 'distinctive': '1 - 5', 'issue_date': '2015-04-01'},
        ],
      });
      expect(l.totalShares, 15);
      expect(l.totalCapital, 750.0);
      expect(l.flatsWithoutShares, ['A 104']);
      expect(l.lines.single.distinctive, '1 - 5');
    });

    test('the nominee register reads each flat\'s total and whether it is complete', () {
      final r = NomineeRegister.fromJson({
        'society_id': 's', 'flats_without_nominee': ['A 102'],
        'rows': [
          {'flat_id': 'f', 'flat_label': 'A 101', 'member_name': 'Asha', 'total_percent': '60.00', 'complete': false,
           'nominees': [
             {'id': 'n1', 'flat_id': 'f', 'flat_label': 'A 101', 'member_name': 'Asha', 'nominee_name': 'Ravi',
              'relationship_to_member': 'Son', 'share_percent': '60.00', 'date_of_birth': '2015-06-01',
              'is_minor': true, 'guardian_name': 'Asha', 'nomination_date': '2020-01-01'},
           ]},
        ],
      });
      final row = r.rows.single;
      expect(row.totalPercent, 60.0);
      expect(row.complete, isFalse);
      expect(row.nominees.single.isMinor, isTrue);
      expect(row.nominees.single.relationship, 'Son');
      expect(r.flatsWithoutNominee, ['A 102']);
    });
  });

  group('formatting', () {
    test('percent drops a trailing .00', () {
      expect(percentLabel(60), '60%');
      expect(percentLabel(33.33), '33.33%');
    });

    test('rupees uses the Indian grouping', () {
      expect(rupees(1234567.5), '₹12,34,567.50');
    });

    test('apiDate pads month and day', () {
      expect(apiDate(DateTime(2026, 1, 5)), '2026-01-05');
    });
  });
}
