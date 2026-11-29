import 'package:flutter_test/flutter_test.dart';
import 'package:ar_society_app/features/maintenance_billing/data/maintenance_billing_api.dart';

void main() {
  test('an element carries whether its charge head bills its default, and an older answer reads as in sync', () {
    final differs = MaintenanceElement.fromJson({
      'id': 'e1', 'code': 'lift_maintenance', 'name': 'Lift Maintenance', 'category': 'maintenance',
      'default_basis': 'per_sqft', 'default_amount': '2.00',
      'billing_status': 'differs', 'billing_note': '“Lift” bills ₹1.80 / sq ft / month; the default is ₹2.00 / sq ft / month',
    });
    expect(differs.billingStatus, 'differs');
    expect(differs.billingNote, contains('1.80'));
    final old = MaintenanceElement.fromJson({
      'id': 'e2', 'code': 'x', 'name': 'X', 'category': 'other', 'default_basis': 'fixed',
    });
    expect(old.billingStatus, 'in_sync');
    expect(old.billingNote, '');
  });

  test('a head-sync row reads what the head bills now and what the element default is', () {
    final r = HeadSyncRow.fromJson({
      'element_name': 'Lift Maintenance', 'head_id': 'h1', 'head_name': 'Lift Maintenance',
      'from_label': '₹1.80 / sq ft / month', 'to_label': '₹2.00 / sq ft / month',
    });
    expect(r.headId, 'h1');
    expect(r.fromLabel, '₹1.80 / sq ft / month');
    expect(r.toLabel, '₹2.00 / sq ft / month');
  });
}
