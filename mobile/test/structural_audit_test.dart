import 'package:flutter_test/flutter_test.dart';
import 'package:ar_society_app/features/structural_audit/data/structural_audit_api.dart';

Map<String, dynamic> _progress() =>
    {'total': 2, 'done': 1, 'percent': 50, 'estimated_cost': '300000.00', 'actual_cost': '270000.00'};

void main() {
  test('an audit reads its report, progress and repairs', () {
    final a = Audit.fromJson({
      'id': 'a1', 'society_id': 's', 'scope': 'Whole society', 'status': 'completed', 'scheduled_for': null,
      'auditor_name': 'R. Patil', 'auditor_registration': 'STE/1', 'audited_on': '2026-11-01', 'report_reference': 'R-9',
      'category': 'C2A', 'category_label': 'C2A: ...', 'cycle_years': 3, 'next_due_on': '2029-11-01', 'due_status': 'ok',
      'summary': 'Cracks', 'fee': '25000.00', 'presented_on': null, 'alert': 'Structurally unsafe',
      'progress': _progress(),
      'actions': [
        {'id': 'x1', 'description': 'Fix slab', 'location': 'Terrace', 'priority': 'high', 'priority_label': 'High', 'estimated_cost': '250000.00',
         'actual_cost': null, 'due_on': '2026-12-01', 'status': 'in_progress', 'status_label': 'In progress', 'done_on': null, 'note': null, 'overdue': true},
      ],
    });
    expect(a.completed, isTrue);
    expect(a.category, 'C2A');
    expect(a.nextDueOn, DateTime(2029, 11, 1));
    expect(a.progress.percent, 50);
    expect(a.progress.actualCost, 270000);
    expect(a.repairs.single.live, isTrue);
    expect(a.repairs.single.overdue, isTrue);
    expect(a.repairs.single.actualCost, isNull);
  });

  test('a planned audit has no report yet', () {
    final r = AuditRow.fromJson({
      'id': 'a2', 'scope': 'Wing A', 'status': 'scheduled', 'scheduled_for': '2027-01-10', 'audited_on': null, 'auditor_name': null,
      'category': null, 'next_due_on': null, 'due_status': 'upcoming', 'progress': {'total': 0, 'done': 0, 'percent': 0, 'estimated_cost': '0', 'actual_cost': '0'},
    });
    expect(r.completed, isFalse);
    expect(r.category, isNull);
    expect(r.dueStatus, 'upcoming');
  });

  test('the summary reads its counts and money', () {
    final s = AuditSummary.fromJson({
      'audits': 2, 'latest_category': 'C1', 'latest_category_label': 'C1: ...', 'latest_audited_on': '2026-11-01', 'next_due_on': null,
      'due_status': 'ok', 'open_actions': 3, 'immediate_open': 1, 'overdue_actions': 2, 'remaining_estimate': '120000.00', 'spent': '22000.00',
      'alert': 'Dangerous',
    });
    expect(s.immediateOpen, 1);
    expect(s.remainingEstimate, 120000);
    expect(s.nextDueOn, isNull);
  });

  test('a report body only carries what applies', () {
    final planned = auditBody(scope: 'Wing A', scheduledFor: DateTime(2027, 1, 10), cycleYears: 3);
    expect(planned.keys, containsAll(['scope', 'scheduled_for', 'cycle_years']));
    expect(planned.containsKey('category'), isFalse);
    final done = auditBody(scope: 'Wing A', auditedOn: DateTime(2026, 11, 1), auditorName: 'R', category: 'C3', cycleYears: 5);
    expect(done['audited_on'], '2026-11-01');
    expect(done['category'], 'C3');
    expect(done.containsKey('scheduled_for'), isFalse);
  });
}
