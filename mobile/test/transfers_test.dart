import 'package:flutter_test/flutter_test.dart';
import 'package:ar_society_app/features/transfers/data/transfers_api.dart';

Map<String, dynamic> _app({String status = 'applied'}) => {
      'id': 'a1', 'flat_id': 'f1', 'flat_label': 'Wing A 101', 'application_number': 'TRF/2026-27/0001',
      'transfer_type': 'sale', 'type_label': 'Sale', 'status': status, 'status_label': 'Applied',
      'transferor_name': 'Asha Mehta', 'transferee_name': 'Rohan Shah', 'transferee_phone': '9876543210',
      'transferee_email': null, 'heir_relationship': null, 'consideration': '5000000.00', 'applied_on': '2026-12-01',
      'fees': {'transfer_fee': '5000.00', 'premium': '20000.00', 'entrance_fee': '100.00', 'share_fee': '50.00',
               'total': '25150.00', 'notes': ['The premium is held at the society\'s cap.']},
      'fees_paid_on': null, 'fees_reference': null, 'dues_now': '1500.00', 'dues_override_reason': null,
      'approved_on': null, 'approval_reference': null, 'decision_note': null, 'noc_number': null,
      'no_dues_number': null, 'completed_on': null, 'share_certificate_id': null,
      'checklist': [
        {'id': 'c1', 'position': 1, 'code': 'sale_agreement', 'label': 'Agreement for sale', 'required': true,
         'done': true, 'done_on': '2026-12-02', 'note': null},
        {'id': 'c2', 'position': 2, 'code': 'lender_noc', 'label': 'Lender NOC', 'required': false, 'done': false},
      ],
      'events': [{'id': 'e1', 'event': 'document_received', 'happened_on': '2026-12-02', 'note': 'Agreement for sale'}],
      'blockers': ['1 required document(s) not yet received', 'Transfer fees not yet received'],
    };

void main() {
  test('an application reads its fees, checklist, timeline and blockers', () {
    final a = TransferApplication.fromJson(_app());
    expect(a.fees.total, 25150.0);
    expect(a.fees.premium, 20000.0);
    expect(a.fees.notes.single, contains('cap'));
    expect(a.consideration, 5000000.0);
    expect(a.duesNow, 1500.0);
    expect(a.checklist.first.done, isTrue);
    expect(a.checklist.last.required, isFalse);
    expect(a.events.single.label, 'Document received');
    expect(a.blockers, hasLength(2));
    expect(a.isApplied, isTrue);
    expect(a.open, isTrue);
  });

  test('only applied and approved applications are open', () {
    expect(TransferApplication.fromJson(_app(status: 'approved')).open, isTrue);
    for (final s in ['completed', 'rejected', 'withdrawn']) {
      expect(TransferApplication.fromJson(_app(status: s)).open, isFalse, reason: s);
    }
  });

  test('a list row reads the checklist progress and fee state', () {
    final r = TransferRow.fromJson({
      'id': 'a1', 'application_number': 'TRF/2026-27/0002', 'flat_label': 'A 102', 'transfer_type': 'gift',
      'type_label': 'Gift', 'status': 'approved', 'status_label': 'Approved', 'transferor_name': 'X',
      'transferee_name': 'Y', 'applied_on': '2026-12-03', 'total_fees': '5150.00', 'fees_paid': true,
      'checklist_done': 3, 'checklist_total': 5, 'noc_number': null, 'completed_on': null,
    });
    expect(r.totalFees, 5150.0);
    expect(r.feesPaid, isTrue);
    expect('${r.checklistDone}/${r.checklistTotal}', '3/5');
    expect(r.open, isTrue);
  });

  test('settings keep a blank rate as null, not zero', () {
    final s = TransferSettings.fromJson({
      'transfer_fee': '5000.00', 'entrance_fee': null, 'share_fee': null, 'premium_percent': '2.000',
      'premium_cap': '20000.00', 'premium_minimum': null,
    });
    expect(s.transferFee, 5000.0);
    expect(s.entranceFee, isNull);
    expect(s.premiumPercent, 2.0);
    expect(s.premiumMinimum, isNull);
  });
}
