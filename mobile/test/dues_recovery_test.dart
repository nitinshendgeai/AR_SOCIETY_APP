import 'package:flutter_test/flutter_test.dart';
import 'package:ar_society_app/features/dues_recovery/data/dues_recovery_api.dart';

Map<String, dynamic> _row({String step = 'first_notice', Map<String, dynamic>? plan, Map<String, dynamic>? notice}) => {
      'flat_id': 'f1', 'flat_label': 'A 101', 'member_name': 'Asha Rao', 'phone': null, 'total': '5000.00', 'in_default': '2500.00',
      'bills': 2, 'oldest_due': '2026-05-18', 'days_overdue': 200, 'last_notice': notice, 'plan': plan, 'next_step': step,
      'next_step_label': 'Send a first notice',
    };

void main() {
  test('the overview reads each defaulter and the next step', () {
    final o = Overview.fromJson({
      'min_months': 3, 'flats': 1, 'total_outstanding': '5000.00', 'in_default': '2500.00',
      'rows': [
        _row(plan: {'id': 'p1', 'plan_number': 'PP/2026-27/0001', 'health': 'behind', 'health_label': 'Behind', 'paid': '1250', 'total': '5000'}),
      ],
    });
    expect(o.flats, 1);
    expect(o.inDefault, 2500);
    expect(o.rows.single.lastNotice, isNull);
    expect(o.rows.single.plan!.health, 'behind');
    expect(o.rows.single.daysOverdue, 200);
  });

  test('a notice keeps the bills it listed and knows when it is withdrawn', () {
    final n = DuesNotice.fromJson({
      'id': 'n1', 'notice_number': 'DN/2026-27/0001', 'stage': 'first', 'stage_label': 'First notice', 'flat_id': 'f1',
      'flat_label': 'A 101', 'member_name': null, 'issued_on': '2026-12-05', 'pay_by': '2026-12-20', 'total_due': '5000.00',
      'delivery_mode': 'hand', 'notified': 0, 'status': 'withdrawn', 'withdraw_reason': 'Sent in error',
      'bills': [{'invoice_number': 'INV-1', 'month': 'May 2026', 'due_date': '2026-05-18', 'outstanding': '2500.00'}],
    });
    expect(n.withdrawn, isTrue);
    expect(n.bills.single.outstanding, 2500);
    expect(n.totalDue, 5000);
  });

  test('a plan reads its instalments and says whether it is active', () {
    final p = DuesPlan.fromJson({
      'id': 'p1', 'plan_number': 'PP/2026-27/0001', 'flat_id': 'f1', 'flat_label': 'A 101', 'member_name': null,
      'agreed_on': '2026-12-05', 'approval_reference': 'MC 5', 'total_covered': '5000', 'paid': '1250', 'outstanding': '3750',
      'instalment_count': 4, 'grace_days': 7, 'waive_interest': true, 'status': 'active', 'status_label': 'Active',
      'health': 'on_track', 'health_label': 'On track', 'closed_on': null, 'close_reason': null, 'notes': null,
      'bills': [{'invoice_number': 'INV-1', 'outstanding_at_agreement': '2500', 'outstanding_now': '1250'}],
      'instalments': [
        {'no': 1, 'due_on': '2026-12-20', 'amount': '1250', 'state': 'paid', 'state_label': 'Paid'},
        {'no': 2, 'due_on': '2027-01-20', 'amount': '1250', 'state': 'upcoming', 'state_label': 'Upcoming'},
      ],
    });
    expect(p.isActive, isTrue);
    expect(p.instalments.map((i) => i.state), ['paid', 'upcoming']);
    expect(p.bills.single.now, 1250);
  });

  test('the plan body leaves out empty notes', () {
    final b = planBody(flatId: 'f1', count: 4, firstDueOn: DateTime(2027, 1, 20), reference: 'MC 5');
    expect(b['first_due_on'], '2027-01-20');
    expect(b.containsKey('notes'), isFalse);
    expect(b['waive_interest'], false);
  });
}
