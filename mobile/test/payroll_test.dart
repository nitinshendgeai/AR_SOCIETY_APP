import 'package:flutter_test/flutter_test.dart';
import 'package:ar_society_app/features/payroll/data/payroll_api.dart';

Map<String, dynamic> _slip({bool paid = false}) => {
      'id': 'p1', 'staff_id': 's1', 'staff_name': 'Ramesh Guard', 'employee_code': 'E1', 'working_days': 26, 'paid_days': '24.50',
      'absent_days': '1.00', 'overtime_hours': '4.00', 'basic': '11000.00', 'hra': '2000.00', 'conveyance': '1000.00', 'medical': '0',
      'special': '0', 'shift_allowance': '0', 'overtime_pay': '461.54', 'bonus': '500.00', 'gross': '14961.54', 'pf_employee': '1320',
      'esi_employee': '113', 'tds': '0', 'advance_recovery': '1000.00', 'other_deduction': '0', 'total_deductions': '2433', 'net': '12528.54',
      'pf_employer': '1320', 'esi_employer': '486', 'pf_applies': true, 'esi_applies': true, 'adjustment_note': 'Diwali',
      'notes': ['PF is on wages up to the ceiling'], 'paid_on': paid ? '2026-11-30' : null, 'pay_mode': paid ? 'upi' : null, 'pay_reference': null,
    };

void main() {
  test('a run reads its totals, payslips and skipped staff', () {
    final run = Run.fromJson({
      'id': 'r1', 'society_id': 'x', 'year': 2026, 'month': 11, 'status': 'finalized', 'status_label': 'Finalized', 'finalized_on': '2026-12-01',
      'totals': {'staff': 1, 'gross': '14961.54', 'deductions': '2433.00', 'net': '12528.54', 'pf_employer': '1320', 'esi_employer': '486', 'paid': 0, 'net_paid': '0'},
      'payslips': [_slip()],
      'skipped': [{'staff_id': 's2', 'staff_name': 'No Structure', 'reason': 'No salary structure'}],
    });
    expect(run.label, 'November 2026');
    expect(run.isFinalized, isTrue);
    expect(run.net, 12528.54);
    expect(run.payslips.single.paidDays, 24.5);
    expect(run.payslips.single.paid, isFalse);
    expect(run.payslips.single.notes, ['PF is on wages up to the ceiling']);
    expect(run.skipped.single.staffName, 'No Structure');
  });

  test('a paid payslip knows it is paid', () {
    expect(Payslip.fromJson(_slip(paid: true)).paid, isTrue);
  });

  test('an advance is open until it is closed or waived', () {
    Advance a(String status) => Advance.fromJson({
          'id': 'a', 'staff_id': 's', 'staff_name': 'R', 'amount': '5000', 'given_on': '2026-11-01', 'monthly_recovery': '1000',
          'recovered': '1000', 'outstanding': '4000', 'status': status,
        });
    expect(a('open').open, isTrue);
    expect(a('waived').open, isFalse);
    expect(a('open').outstanding, 4000);
  });

  test('the register and rule settings read their numbers', () {
    final reg = Register.fromJson({
      'rows': [
        {'payslip_id': 'p', 'year': 2026, 'month': 11, 'staff_id': 's', 'staff_name': 'R', 'employee_code': null, 'net': '100', 'paid_on': '2026-11-30', 'pay_mode': 'upi', 'pay_mode_label': 'UPI', 'pay_reference': 'U1'}
      ],
      'total_net': '100', 'total_paid': '100', 'total_unpaid': '0',
    });
    expect(reg.rows.single.payModeLabel, 'UPI');
    expect(reg.totalUnpaid, 0);
    final s = PayrollSettings.fromJson({
      'pf_wage_ceiling': '15000', 'pf_cap_wages': true, 'pf_employer_pct': '12', 'esi_gross_ceiling': '21000', 'esi_employer_pct': '3.25',
      'overtime_multiplier': '2', 'is_default': true,
    });
    expect(s.isDefault, isTrue);
    expect(s.esiEmployerPct, 3.25);
    expect(monthLabel(2026, 1), 'January 2026');
  });
}
