import 'dart:typed_data';

import 'package:dio/dio.dart';
import 'package:ar_society_app/core/api/api_client.dart';
import 'package:ar_society_app/features/share_register/data/share_register_api.dart' show apiDate;

DateTime? _date(Object? v) => v == null ? null : DateTime.tryParse(v.toString());
double _num(Object? v) => v == null ? 0 : double.tryParse(v.toString()) ?? 0;

const kMonthNames = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December'];
String monthLabel(int year, int month) => '${kMonthNames[month - 1]} $year';

/// (api value, label)
const kPayModes = <(String, String)>[
  ('bank_transfer', 'Bank transfer'),
  ('upi', 'UPI'),
  ('cash', 'Cash'),
  ('cheque', 'Cheque'),
];

/// The statutory and overtime rules the society pays by. [isDefault] is true until the society saves its own.
class PayrollSettings {
  final double pfWageCeiling;
  final bool pfCapWages;
  final double pfEmployerPct;
  final double esiGrossCeiling;
  final double esiEmployerPct;
  final double overtimeMultiplier;
  final bool isDefault;
  PayrollSettings.fromJson(Map<String, dynamic> j)
      : pfWageCeiling = _num(j['pf_wage_ceiling']),
        pfCapWages = j['pf_cap_wages'] as bool? ?? true,
        pfEmployerPct = _num(j['pf_employer_pct']),
        esiGrossCeiling = _num(j['esi_gross_ceiling']),
        esiEmployerPct = _num(j['esi_employer_pct']),
        overtimeMultiplier = _num(j['overtime_multiplier']),
        isDefault = j['is_default'] as bool? ?? false;
}

class Advance {
  final String id;
  final String staffId;
  final String staffName;
  final double amount;
  final DateTime givenOn;
  final String? reason;
  final double monthlyRecovery;
  final double recovered;
  final double outstanding;
  final String status;
  final String? closeNote;
  Advance.fromJson(Map<String, dynamic> j)
      : id = j['id'] as String,
        staffId = j['staff_id'] as String,
        staffName = j['staff_name'] as String? ?? '',
        amount = _num(j['amount']),
        givenOn = _date(j['given_on']) ?? DateTime.now(),
        reason = j['reason'] as String?,
        monthlyRecovery = _num(j['monthly_recovery']),
        recovered = _num(j['recovered']),
        outstanding = _num(j['outstanding']),
        status = j['status'] as String? ?? 'open',
        closeNote = j['close_note'] as String?;
  bool get open => status == 'open';
}

class RunRow {
  final String id;
  final int year;
  final int month;
  final String status;
  final String statusLabel;
  final int staff;
  final double net;
  final int paid;
  RunRow.fromJson(Map<String, dynamic> j)
      : id = j['id'] as String,
        year = j['year'] as int,
        month = j['month'] as int,
        status = j['status'] as String,
        statusLabel = j['status_label'] as String? ?? '',
        staff = j['staff'] as int? ?? 0,
        net = _num(j['net']),
        paid = j['paid'] as int? ?? 0;
  String get label => monthLabel(year, month);
}

class Payslip {
  final String id;
  final String staffId;
  final String staffName;
  final String? employeeCode;
  final int workingDays;
  final double paidDays;
  final double overtimeHours;
  final double basic, hra, conveyance, medical, special, shiftAllowance, overtimePay, bonus, gross;
  final double pfEmployee, esiEmployee, tds, advanceRecovery, otherDeduction, totalDeductions, net;
  final double pfEmployer, esiEmployer;
  final bool pfApplies, esiApplies;
  final String? adjustmentNote;
  final List<String> notes;
  final DateTime? paidOn;
  final String? payMode;
  final String? payReference;
  Payslip.fromJson(Map<String, dynamic> j)
      : id = j['id'] as String,
        staffId = j['staff_id'] as String,
        staffName = j['staff_name'] as String,
        employeeCode = j['employee_code'] as String?,
        workingDays = j['working_days'] as int? ?? 0,
        paidDays = _num(j['paid_days']),
        overtimeHours = _num(j['overtime_hours']),
        basic = _num(j['basic']),
        hra = _num(j['hra']),
        conveyance = _num(j['conveyance']),
        medical = _num(j['medical']),
        special = _num(j['special']),
        shiftAllowance = _num(j['shift_allowance']),
        overtimePay = _num(j['overtime_pay']),
        bonus = _num(j['bonus']),
        gross = _num(j['gross']),
        pfEmployee = _num(j['pf_employee']),
        esiEmployee = _num(j['esi_employee']),
        tds = _num(j['tds']),
        advanceRecovery = _num(j['advance_recovery']),
        otherDeduction = _num(j['other_deduction']),
        totalDeductions = _num(j['total_deductions']),
        net = _num(j['net']),
        pfEmployer = _num(j['pf_employer']),
        esiEmployer = _num(j['esi_employer']),
        pfApplies = j['pf_applies'] as bool? ?? false,
        esiApplies = j['esi_applies'] as bool? ?? false,
        adjustmentNote = j['adjustment_note'] as String?,
        notes = [for (final n in (j['notes'] as List? ?? const [])) n as String],
        paidOn = _date(j['paid_on']),
        payMode = j['pay_mode'] as String?,
        payReference = j['pay_reference'] as String?;
  bool get paid => paidOn != null;
}

class Skipped {
  final String staffName;
  final String reason;
  Skipped.fromJson(Map<String, dynamic> j)
      : staffName = j['staff_name'] as String,
        reason = j['reason'] as String;
}

class Run {
  final String id;
  final int year;
  final int month;
  final String status;
  final String statusLabel;
  final DateTime? finalizedOn;
  final int staff, paid;
  final double gross, deductions, net, pfEmployer, esiEmployer, netPaid;
  final List<Payslip> payslips;
  final List<Skipped> skipped;
  Run.fromJson(Map<String, dynamic> j)
      : id = j['id'] as String,
        year = j['year'] as int,
        month = j['month'] as int,
        status = j['status'] as String,
        statusLabel = j['status_label'] as String? ?? '',
        finalizedOn = _date(j['finalized_on']),
        staff = (j['totals'] as Map)['staff'] as int? ?? 0,
        paid = (j['totals'] as Map)['paid'] as int? ?? 0,
        gross = _num((j['totals'] as Map)['gross']),
        deductions = _num((j['totals'] as Map)['deductions']),
        net = _num((j['totals'] as Map)['net']),
        pfEmployer = _num((j['totals'] as Map)['pf_employer']),
        esiEmployer = _num((j['totals'] as Map)['esi_employer']),
        netPaid = _num((j['totals'] as Map)['net_paid']),
        payslips = [for (final p in j['payslips'] as List) Payslip.fromJson(p as Map<String, dynamic>)],
        skipped = [for (final s in (j['skipped'] as List? ?? const [])) Skipped.fromJson(s as Map<String, dynamic>)];
  String get label => monthLabel(year, month);
  bool get isDraft => status == 'draft';
  bool get isFinalized => status == 'finalized';
  bool get isPaid => status == 'paid';
}

class RegisterRow {
  final int year;
  final int month;
  final String staffName;
  final String? employeeCode;
  final double net;
  final DateTime? paidOn;
  final String? payModeLabel;
  final String? payReference;
  RegisterRow.fromJson(Map<String, dynamic> j)
      : year = j['year'] as int,
        month = j['month'] as int,
        staffName = j['staff_name'] as String,
        employeeCode = j['employee_code'] as String?,
        net = _num(j['net']),
        paidOn = _date(j['paid_on']),
        payModeLabel = j['pay_mode_label'] as String?,
        payReference = j['pay_reference'] as String?;
}

class Register {
  final List<RegisterRow> rows;
  final double totalNet, totalPaid, totalUnpaid;
  Register.fromJson(Map<String, dynamic> j)
      : rows = [for (final r in j['rows'] as List) RegisterRow.fromJson(r as Map<String, dynamic>)],
        totalNet = _num(j['total_net']),
        totalPaid = _num(j['total_paid']),
        totalUnpaid = _num(j['total_unpaid']);
}

class PayrollApi {
  final Dio _dio;
  PayrollApi({Dio? dio}) : _dio = dio ?? ApiClient.instance;

  Run _run(Response r) => Run.fromJson(r.data as Map<String, dynamic>);

  Future<PayrollSettings> settings(String societyId) async =>
      PayrollSettings.fromJson((await _dio.get('/payroll/settings/$societyId')).data as Map<String, dynamic>);

  Future<void> saveSettings(Map<String, dynamic> body) => _dio.put('/payroll/settings', data: body);

  Future<List<Advance>> advances(String societyId) async {
    final r = await _dio.get('/payroll/advances/society/$societyId');
    return [for (final a in r.data as List) Advance.fromJson(a as Map<String, dynamic>)];
  }

  Future<void> addAdvance(Map<String, dynamic> body) => _dio.post('/payroll/advances', data: body);

  Future<void> waiveAdvance(String id, String note) => _dio.post('/payroll/advances/$id/waive', data: {'note': note});

  Future<List<RunRow>> runs(String societyId) async {
    final r = await _dio.get('/payroll/runs/society/$societyId');
    return [for (final x in r.data as List) RunRow.fromJson(x as Map<String, dynamic>)];
  }

  Future<Run> run(String id) async => _run(await _dio.get('/payroll/runs/$id'));

  Future<Run> createRun(int year, int month) async => _run(await _dio.post('/payroll/runs', data: {'year': year, 'month': month}));

  Future<Run> recalculate(String id) async => _run(await _dio.post('/payroll/runs/$id/recalculate'));

  Future<Run> adjust(String runId, String payslipId, {required double bonus, required double otherDeduction, String? note}) async =>
      _run(await _dio.post('/payroll/runs/$runId/payslips/$payslipId/adjust', data: {
        'bonus': bonus.toString(),
        'other_deduction': otherDeduction.toString(),
        if (note != null) 'note': note,
      }));

  Future<Run> finalize(String id) async => _run(await _dio.post('/payroll/runs/$id/finalize'));

  Future<Run> pay(String id, {required DateTime on, required String mode, String? reference, List<String>? payslipIds}) async =>
      _run(await _dio.post('/payroll/runs/$id/pay', data: {
        'paid_on': apiDate(on),
        'mode': mode,
        if (reference != null) 'reference': reference,
        if (payslipIds != null) 'payslip_ids': payslipIds,
      }));

  /// One payslip on the society's letterhead (finalized runs only).
  Future<Uint8List> payslipPdf(String runId, String payslipId) async {
    final r = await _dio.get<List<int>>('/payroll/runs/$runId/payslips/$payslipId/pdf', options: Options(responseType: ResponseType.bytes));
    return Uint8List.fromList(r.data!);
  }

  Future<Register> register(String societyId, {int? year, int? month}) async => Register.fromJson((await _dio.get(
          '/payroll/register/$societyId',
          queryParameters: {if (year != null) 'year': year, if (month != null) 'month': month}))
      .data as Map<String, dynamic>);
}
