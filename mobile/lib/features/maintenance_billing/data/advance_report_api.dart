import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:ar_society_app/core/api/api_client.dart';

double _n(Object? v) => double.tryParse(v?.toString() ?? '') ?? 0;

/// What one month's bill took of the flat's advance.
class AdvanceMonthCell {
  final double billed, adjusted, due;
  final bool issued;
  const AdvanceMonthCell(this.billed, this.adjusted, this.due, this.issued);
  factory AdvanceMonthCell.fromJson(Map<String, dynamic> j) =>
      AdvanceMonthCell(_n(j['billed']), _n(j['adjusted']), _n(j['due']), j['issued'] as bool? ?? true);
}

class AdvanceMonth {
  final String cycleId, label;
  const AdvanceMonth(this.cycleId, this.label);
}

class AdvanceRow {
  final String flatLabel, memberName;
  final double advanceAmount, advanceLeft, totalBilled, totalAdjusted, totalDue;
  final List<String> advanceDates; // yyyy-mm-dd, oldest first
  final Map<String, AdvanceMonthCell> months; // by cycle id
  const AdvanceRow({
    required this.flatLabel, required this.memberName, required this.advanceAmount, required this.advanceLeft,
    required this.totalBilled, required this.totalAdjusted, required this.totalDue, required this.advanceDates,
    required this.months,
  });
  factory AdvanceRow.fromJson(Map<String, dynamic> j) => AdvanceRow(
        flatLabel: j['flat_label'] as String? ?? '',
        memberName: j['member_name'] as String? ?? '',
        advanceAmount: _n(j['advance_amount']),
        advanceLeft: _n(j['advance_left']),
        totalBilled: _n(j['total_billed']),
        totalAdjusted: _n(j['total_adjusted']),
        totalDue: _n(j['total_due']),
        advanceDates: [for (final d in (j['advance_dates'] as List? ?? const [])) d.toString()],
        months: {
          for (final e in (j['months'] as Map? ?? const {}).entries)
            e.key.toString(): AdvanceMonthCell.fromJson(Map<String, dynamic>.from(e.value as Map)),
        },
      );
}

class AdvanceReport {
  final List<String> wings;
  final List<AdvanceMonth> months;
  final List<AdvanceRow> rows;
  final double advanceAmount, advanceLeft, totalBilled, totalAdjusted, totalDue;
  final Map<String, AdvanceMonthCell> monthTotals;
  const AdvanceReport({
    required this.wings, required this.months, required this.rows, required this.advanceAmount,
    required this.advanceLeft, required this.totalBilled, required this.totalAdjusted, required this.totalDue,
    required this.monthTotals,
  });
  factory AdvanceReport.fromJson(Map<String, dynamic> j) {
    final t = j['totals'] as Map<String, dynamic>? ?? const {};
    return AdvanceReport(
      wings: [for (final w in (j['wings'] as List? ?? const [])) w.toString()],
      months: [
        for (final m in (j['months'] as List? ?? const []))
          AdvanceMonth((m as Map)['cycle_id'] as String, m['label'] as String? ?? ''),
      ],
      rows: [for (final r in (j['rows'] as List? ?? const [])) AdvanceRow.fromJson(r as Map<String, dynamic>)],
      advanceAmount: _n(t['advance_amount']),
      advanceLeft: _n(t['advance_left']),
      totalBilled: _n(t['total_billed']),
      totalAdjusted: _n(t['total_adjusted']),
      totalDue: _n(t['total_due']),
      monthTotals: {
        for (final e in (t['months'] as Map? ?? const {}).entries)
          e.key.toString(): AdvanceMonthCell.fromJson({...Map<String, dynamic>.from(e.value as Map), 'issued': true}),
      },
    );
  }
}

/// FastAPI /billing/advance-report/{society_id}.
class AdvanceReportApi {
  Future<AdvanceReport> report(String societyId, {String? wing}) async {
    final r = await ApiClient.instance.get('/billing/advance-report/$societyId',
        queryParameters: {if (wing != null) 'wing': wing});
    return AdvanceReport.fromJson(r.data as Map<String, dynamic>);
  }
}

final advanceReportProvider = FutureProvider.autoDispose.family<AdvanceReport, ({String societyId, String? wing})>(
  (ref, k) => AdvanceReportApi().report(k.societyId, wing: k.wing),
);
