import 'dart:typed_data';
import 'package:dio/dio.dart';
import 'package:ar_society_app/core/api/api_client.dart';
import 'package:ar_society_app/features/share_register/data/share_register_api.dart' show apiDate;

DateTime? _date(Object? v) => v == null ? null : DateTime.tryParse(v.toString());
double _num(Object? v) => v == null ? 0 : double.tryParse(v.toString()) ?? 0;

class LastNotice {
  final String id, noticeNumber, stage, stageLabel;
  final DateTime issuedOn, payBy;
  LastNotice.fromJson(Map<String, dynamic> j)
      : id = j['id'] as String,
        noticeNumber = j['notice_number'] as String,
        stage = j['stage'] as String,
        stageLabel = j['stage_label'] as String? ?? '',
        issuedOn = _date(j['issued_on']) ?? DateTime.now(),
        payBy = _date(j['pay_by']) ?? DateTime.now();
}

class PlanSummary {
  final String id, planNumber, health, healthLabel;
  final double paid, total;
  PlanSummary.fromJson(Map<String, dynamic> j)
      : id = j['id'] as String,
        planNumber = j['plan_number'] as String,
        health = j['health'] as String,
        healthLabel = j['health_label'] as String? ?? '',
        paid = _num(j['paid']),
        total = _num(j['total']);
}

class OverviewRow {
  final String flatId, flatLabel, nextStep, nextStepLabel;
  final String? memberName, phone;
  final double total, inDefault;
  final int bills, daysOverdue;
  final DateTime? oldestDue;
  final LastNotice? lastNotice;
  final PlanSummary? plan;
  OverviewRow.fromJson(Map<String, dynamic> j)
      : flatId = j['flat_id'] as String,
        flatLabel = j['flat_label'] as String,
        memberName = j['member_name'] as String?,
        phone = j['phone'] as String?,
        total = _num(j['total']),
        inDefault = _num(j['in_default']),
        bills = j['bills'] as int? ?? 0,
        daysOverdue = j['days_overdue'] as int? ?? 0,
        oldestDue = _date(j['oldest_due']),
        lastNotice = j['last_notice'] == null ? null : LastNotice.fromJson(j['last_notice'] as Map<String, dynamic>),
        plan = j['plan'] == null ? null : PlanSummary.fromJson(j['plan'] as Map<String, dynamic>),
        nextStep = j['next_step'] as String,
        nextStepLabel = j['next_step_label'] as String? ?? '';
}

class Overview {
  final int minMonths, flats;
  final double totalOutstanding, inDefault;
  final List<OverviewRow> rows;
  Overview.fromJson(Map<String, dynamic> j)
      : minMonths = j['min_months'] as int? ?? 3,
        flats = j['flats'] as int? ?? 0,
        totalOutstanding = _num(j['total_outstanding']),
        inDefault = _num(j['in_default']),
        rows = [for (final r in j['rows'] as List) OverviewRow.fromJson(r as Map<String, dynamic>)];
}

class NoticeBill {
  final String invoiceNumber, month;
  final DateTime dueDate;
  final double outstanding;
  NoticeBill.fromJson(Map<String, dynamic> j)
      : invoiceNumber = j['invoice_number'] as String,
        month = j['month'] as String? ?? '',
        dueDate = _date(j['due_date']) ?? DateTime.now(),
        outstanding = _num(j['outstanding']);
}

class DuesNotice {
  final String id, noticeNumber, stage, stageLabel, flatId, flatLabel, deliveryMode, status;
  final String? memberName, withdrawReason;
  final DateTime issuedOn, payBy;
  final double totalDue;
  final int notified;
  final List<NoticeBill> bills;
  DuesNotice.fromJson(Map<String, dynamic> j)
      : id = j['id'] as String,
        noticeNumber = j['notice_number'] as String,
        stage = j['stage'] as String,
        stageLabel = j['stage_label'] as String? ?? '',
        flatId = j['flat_id'] as String,
        flatLabel = j['flat_label'] as String,
        memberName = j['member_name'] as String?,
        issuedOn = _date(j['issued_on']) ?? DateTime.now(),
        payBy = _date(j['pay_by']) ?? DateTime.now(),
        totalDue = _num(j['total_due']),
        deliveryMode = j['delivery_mode'] as String? ?? 'app',
        notified = j['notified'] as int? ?? 0,
        status = j['status'] as String,
        withdrawReason = j['withdraw_reason'] as String?,
        bills = [for (final b in j['bills'] as List) NoticeBill.fromJson(b as Map<String, dynamic>)];
  bool get withdrawn => status == 'withdrawn';
}

class PlanInstalment {
  final int no;
  final DateTime dueOn;
  final double amount;
  final String state, stateLabel;
  PlanInstalment.fromJson(Map<String, dynamic> j)
      : no = j['no'] as int,
        dueOn = _date(j['due_on']) ?? DateTime.now(),
        amount = _num(j['amount']),
        state = j['state'] as String,
        stateLabel = j['state_label'] as String? ?? '';
}

class PlanBill {
  final String invoiceNumber;
  final double atAgreement, now;
  PlanBill.fromJson(Map<String, dynamic> j)
      : invoiceNumber = j['invoice_number'] as String,
        atAgreement = _num(j['outstanding_at_agreement']),
        now = _num(j['outstanding_now']);
}

class DuesPlan {
  final String id, planNumber, flatId, flatLabel, approvalReference, status, statusLabel, health, healthLabel;
  final String? memberName, closeReason, notes;
  final DateTime agreedOn;
  final DateTime? closedOn;
  final double totalCovered, paid, outstanding;
  final int instalmentCount, graceDays;
  final bool waiveInterest;
  final List<PlanBill> bills;
  final List<PlanInstalment> instalments;
  DuesPlan.fromJson(Map<String, dynamic> j)
      : id = j['id'] as String,
        planNumber = j['plan_number'] as String,
        flatId = j['flat_id'] as String,
        flatLabel = j['flat_label'] as String,
        memberName = j['member_name'] as String?,
        agreedOn = _date(j['agreed_on']) ?? DateTime.now(),
        approvalReference = j['approval_reference'] as String? ?? '',
        totalCovered = _num(j['total_covered']),
        paid = _num(j['paid']),
        outstanding = _num(j['outstanding']),
        instalmentCount = j['instalment_count'] as int? ?? 0,
        graceDays = j['grace_days'] as int? ?? 0,
        waiveInterest = j['waive_interest'] as bool? ?? false,
        status = j['status'] as String,
        statusLabel = j['status_label'] as String? ?? '',
        health = j['health'] as String,
        healthLabel = j['health_label'] as String? ?? '',
        closedOn = _date(j['closed_on']),
        closeReason = j['close_reason'] as String?,
        notes = j['notes'] as String?,
        bills = [for (final b in j['bills'] as List) PlanBill.fromJson(b as Map<String, dynamic>)],
        instalments = [for (final i in j['instalments'] as List) PlanInstalment.fromJson(i as Map<String, dynamic>)];
  bool get isActive => status == 'active';
}

class PlanPreview {
  final String flatLabel;
  final double total;
  final List<NoticeBill> bills;
  final List<PlanInstalment> instalments;
  PlanPreview.fromJson(Map<String, dynamic> j)
      : flatLabel = j['flat_label'] as String,
        total = _num(j['total']),
        bills = [for (final b in j['bills'] as List) NoticeBill.fromJson(b as Map<String, dynamic>)],
        instalments = [for (final i in j['instalments'] as List) PlanInstalment.fromJson(i as Map<String, dynamic>)];
}

/// (api value, label)
const kDeliveryModes = <(String, String)>[
  ('app', 'App notification'),
  ('hand', 'By hand'),
  ('post', 'By post'),
  ('email', 'By email'),
];

Map<String, dynamic> planBody({
  required String flatId,
  required int count,
  required DateTime firstDueOn,
  required String reference,
  int graceDays = 7,
  bool waiveInterest = false,
  String? notes,
}) =>
    {
      'flat_id': flatId,
      'instalment_count': count,
      'first_due_on': apiDate(firstDueOn),
      'approval_reference': reference,
      'grace_days': graceDays,
      'waive_interest': waiveInterest,
      if (notes != null && notes.isNotEmpty) 'notes': notes,
    };

class DuesRecoveryApi {
  final Dio _dio;
  DuesRecoveryApi({Dio? dio}) : _dio = dio ?? ApiClient.instance;

  Future<Overview> overview(String societyId) async =>
      Overview.fromJson((await _dio.get('/dues-recovery/society/$societyId/overview')).data as Map<String, dynamic>);

  Future<List<DuesNotice>> notices(String societyId, String flatId) async {
    final r = await _dio.get('/dues-recovery/notices/society/$societyId', queryParameters: {'flat_id': flatId});
    return [for (final n in r.data as List) DuesNotice.fromJson(n as Map<String, dynamic>)];
  }

  Future<DuesNotice> issue({required String flatId, required String stage, required int payWithinDays, required String delivery, required bool sendInApp}) async =>
      DuesNotice.fromJson((await _dio.post('/dues-recovery/notices', data: {
        'flat_id': flatId,
        'stage': stage,
        'pay_within_days': payWithinDays,
        'delivery_mode': delivery,
        'send_in_app': sendInApp,
      }))
          .data as Map<String, dynamic>);

  Future<DuesNotice> withdraw(String id, String reason) async =>
      DuesNotice.fromJson((await _dio.post('/dues-recovery/notices/$id/withdraw', data: {'reason': reason})).data as Map<String, dynamic>);

  Future<Uint8List> noticePdf(String id) async {
    final r = await _dio.get<List<int>>('/dues-recovery/notices/$id/pdf', options: Options(responseType: ResponseType.bytes));
    return Uint8List.fromList(r.data!);
  }

  Future<PlanPreview> previewPlan(Map<String, dynamic> body) async =>
      PlanPreview.fromJson((await _dio.post('/dues-recovery/plans/preview', data: body)).data as Map<String, dynamic>);

  Future<DuesPlan> createPlan(Map<String, dynamic> body) async =>
      DuesPlan.fromJson((await _dio.post('/dues-recovery/plans', data: body)).data as Map<String, dynamic>);

  Future<DuesPlan> plan(String id) async => DuesPlan.fromJson((await _dio.get('/dues-recovery/plans/$id')).data as Map<String, dynamic>);

  Future<DuesPlan> markBroken(String id, String reason) async =>
      DuesPlan.fromJson((await _dio.post('/dues-recovery/plans/$id/broken', data: {'reason': reason})).data as Map<String, dynamic>);

  Future<DuesPlan> cancelPlan(String id, String reason) async =>
      DuesPlan.fromJson((await _dio.post('/dues-recovery/plans/$id/cancel', data: {'reason': reason})).data as Map<String, dynamic>);
}
