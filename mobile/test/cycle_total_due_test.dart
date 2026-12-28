import 'package:flutter_test/flutter_test.dart';
import 'package:ar_society_app/features/maintenance_billing/data/maintenance_billing_api.dart';

Map<String, dynamic> _json({String? totalDue}) => {
      'id': 'b', 'cycle_id': 'c', 'flat_id': 'f', 'invoice_number': 'INV-1', 'bill_status': 'generated',
      'bill_date': '2030-12-01', 'due_date': '2030-12-10', 'subtotal': '4418.00', 'tax_amount': '0', 'penalty_amount': '0',
      'discount_amount': '0', 'total_amount': '4418.00', 'paid_amount': '0', 'outstanding': '4418.00',
      if (totalDue != null) 'total_due': totalDue,
    };

void main() {
  test('a bill carries what the flat owes in all when the server says so', () {
    expect(MaintenanceBill.fromJson(_json(totalDue: '5273.00')).totalDue, '5273.00');
    expect(MaintenanceBill.fromJson(_json()).totalDue, isNull);
  });
}
