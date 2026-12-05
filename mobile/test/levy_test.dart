import 'package:flutter_test/flutter_test.dart';
import 'package:ar_society_app/features/levy/data/levy_api.dart';

Map<String, dynamic> _breakdown({List<String> blockers = const []}) => {
      'base': '900000.00', 'contingency': '45000.00', 'professional': '45000.00', 'requirement': '990000.00', 'fund_available': '0',
      'amount_to_collect': '990000', 'flats_charged': 3, 'flats_exempt': 1, 'average_share': '330000.00', 'notes': [], 'blockers': blockers,
    };

Map<String, dynamic> _plan({String status = 'draft', List<String> blockers = const []}) => {
      'id': 'p1', 'society_id': 's', 'title': 'Terrace repairs', 'purpose': null, 'audit_id': null, 'audit_scope': null,
      'works_cost': '900000.00', 'other_cost': '0', 'contingency_pct': '5', 'professional_pct': '5', 'fund_available': '0',
      'basis': 'equal', 'basis_label': 'Equal share per flat', 'instalment_count': 2, 'first_due_on': '2027-01-15', 'status': status,
      'status_label': status, 'approved_on': null, 'approval_reference': null, 'cancel_reason': null, 'breakdown': _breakdown(blockers: blockers),
      'shares': [
        {'flat_id': 'f1', 'flat_label': 'A 101', 'area_sqft': 500.0, 'amount': '330000', 'exempt_reason': null, 'instalments': [
          {'no': 1, 'due_on': '2027-01-15', 'amount': '165000'}, {'no': 2, 'due_on': '2027-02-15', 'amount': '165000'}]},
        {'flat_id': 'f2', 'flat_label': 'A 102', 'area_sqft': null, 'amount': '0', 'exempt_reason': 'Society office', 'instalments': []},
      ],
    };

void main() {
  test('a plan reads its breakdown, shares and instalments', () {
    final p = LevyPlan.fromJson(_plan());
    expect(p.isDraft, isTrue);
    expect(p.breakdown.amountToCollect, 990000);
    expect(p.breakdown.flatsExempt, 1);
    expect(p.shares.first.instalments.map((i) => i.amount), [165000, 165000]);
    expect(p.shares.first.instalments.last.dueOn, DateTime(2027, 2, 15));
    expect(p.shares.last.exempt, isTrue);
    expect(p.shares.last.areaSqft, isNull);
  });

  test('blockers come through so the plan cannot be approved from the screen', () {
    final p = LevyPlan.fromJson(_plan(blockers: ['Area is missing for 1 flat(s): A 102.']));
    expect(p.breakdown.blockers.single, contains('Area is missing'));
  });

  test('an approved plan is not a draft', () {
    final p = LevyPlan.fromJson(_plan(status: 'approved'));
    expect(p.isApproved, isTrue);
    expect(p.isDraft, isFalse);
  });

  test('the request body fills blanks with zero and dates the way the API reads them', () {
    final b = planBody(title: 'T', worksCost: '100', contingencyPct: '', basis: 'area', instalmentCount: 3, firstDueOn: DateTime(2027, 1, 5));
    expect(b['contingency_pct'], '0');
    expect(b['other_cost'], '0');
    expect(b['first_due_on'], '2027-01-05');
    expect(b['basis'], 'area');
    expect(b.containsKey('audit_id'), isFalse);
  });

  test('a row of the list reads its amount', () {
    final r = PlanRow.fromJson({
      'id': 'p', 'title': 'T', 'status': 'approved', 'status_label': 'Approved', 'basis_label': 'Equal share per flat', 'amount_to_collect': '990000.00',
      'instalment_count': 1, 'first_due_on': '2027-01-15', 'approved_on': '2026-12-01',
    });
    expect(r.amountToCollect, 990000);
    expect(r.approvedOn, DateTime(2026, 12, 1));
  });
}
