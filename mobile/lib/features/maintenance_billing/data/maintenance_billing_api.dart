import 'package:ar_society_app/core/api/retry_interceptor.dart';
import 'dart:typed_data';
import 'package:dio/dio.dart';
import 'package:intl/intl.dart';
import 'package:ar_society_app/features/accounts/data/accounts_api.dart' show apiDate;
import 'package:ar_society_app/core/api/api_client.dart';

// ── Entities ─────────────────────────────────────────────────────────────────

DateTime _date(Object? v) => DateTime.parse(v as String);
String _str(Object? v) => v?.toString() ?? '0';
double amountOf(String v) => double.tryParse(v) ?? 0;

final _rupees = NumberFormat.currency(locale: 'en_IN', symbol: '₹', decimalDigits: 2);
String formatRupees(String v) => _rupees.format(amountOf(v));

/// Whole percent collected, rounded down: 99.6% collected is "99%", not "100%" while money is still outstanding
/// (the dashboard's collection card does the same).
int collectedPercent(double collected, double billed) {
  if (billed <= 0) return 0;
  return collected >= billed ? 100 : (collected / billed * 100).floor();
}

String formatBillDate(DateTime d) => DateFormat('d MMM yyyy').format(d);

/// How a charge head becomes a per-flat amount (backend ChargeBasis). The
/// meaning of [ChargeHead.defaultAmount] depends on it.
const kChargeBases = [
  ('fixed', 'Same for every flat'),
  ('per_sqft', 'Per sq ft of flat area'),
  ('construction_cost_pct', '% of construction cost (yearly)'),
  ('budget_equal', 'Annual budget, split equally'),
  ('budget_area', 'Annual budget, split by area'),
  ('parking', 'Per allotted parking slot'),
  ('service_charge_pct', '% of service charges (monthly)'),
];

String chargeBasisLabel(String v) =>
    kChargeBases.firstWhere((b) => b.$1 == v, orElse: () => (v, v)).$2;

/// Label for the amount field, which means something different per basis.
String chargeAmountFieldLabel(String basis) => switch (basis) {
      'per_sqft' => 'Rate per sq ft per month (₹)',
      'construction_cost_pct' => 'Rate (% per year)',
      'service_charge_pct' => 'Rate (% of service charges)',
      'budget_equal' || 'budget_area' => 'Annual budget (₹)',
      'parking' => 'Rate per slot per month (₹)',
      _ => 'Amount per flat per month (₹)',
    };

String chargeBasisHint(String basis) => switch (basis) {
      'per_sqft' => 'Flat area × rate. Most societies charge ₹2–7 per sq ft.',
      'construction_cost_pct' =>
        'Area × construction cost/sq ft (set in Rules) × % ÷ 12. Bye-laws: sinking fund min 0.25%, repair fund 0.75%.',
      'service_charge_pct' =>
        'A % of the flat\'s service-charge lines on the same bill (the heads marked Service charge), for the months billed — e.g. repair fund 0.75%, sinking fund 0.25% of the monthly maintenance.',
      'budget_equal' => 'Yearly cost ÷ number of flats ÷ 12 — e.g. security, housekeeping staff.',
      'budget_area' => 'Yearly cost shared in proportion to each flat\'s area ÷ 12 — e.g. water, electricity.',
      'parking' => 'Charged per active parking allotment (car rate). A slot\'s own monthly charge overrides this rate.',
      _ => 'Service charges, lift and common electricity are shared equally under the bye-laws.',
    };

/// e.g. "₹2,500 / flat / month", "0.25% of construction cost / yr".
String basisRateLabel(String basis, String? amount) {
  if (amount == null) return '${chargeBasisLabel(basis)} · amount set per society';
  return switch (basis) {
    'per_sqft' => '${formatRupees(amount)} / sq ft / month',
    'construction_cost_pct' => '$amount% of construction cost / yr',
    'service_charge_pct' => '$amount% of service charges',
    'budget_equal' => '${formatRupees(amount)} / yr, split equally',
    'budget_area' => '${formatRupees(amount)} / yr, split by area',
    'parking' => '${formatRupees(amount)} / slot / month',
    _ => '${formatRupees(amount)} / flat / month',
  };
}

/// A ledger a charge can be credited to: a fund or an income ledger of the society.
class CreditLedger {
  final String id;
  final String name;
  final String kind; // fund | income
  const CreditLedger({required this.id, required this.name, required this.kind});
  bool get isFund => kind == 'fund';
  factory CreditLedger.fromJson(Map<String, dynamic> j) =>
      CreditLedger(id: j['id'] as String, name: j['name'] as String, kind: j['kind'] as String);
}

/// An entry in the society's maintenance element master (backend
/// MaintenanceElement) — a kind of charge with its default calculation.
/// Charge heads are created from these.
class MaintenanceElement {
  final String id;
  final String code;
  final String name;
  final String? description;
  final String? byeLawRef;
  final String category;
  /// The society's own category, when the element is in one; [category] is then what it behaves like.
  final String? categoryId;
  final String defaultBasis;
  final String? defaultAmount;
  final bool isServiceCharge;
  final bool gstApplicable;
  final bool isSystem;
  final bool isActive;
  /// Whether this element's charge head bills what the element says: 'in_sync', 'differs', 'actual_expenses',
  /// 'parking_form', 'no_default' or 'no_head'. [billingNote] says why in words.
  final String billingStatus;
  final String billingNote;
  /// Whether the money is a contribution to a fund (null: not said), and the ledger it is credited to.
  final bool? isFundContribution;
  final String? creditLedgerId;

  const MaintenanceElement({
    required this.id,
    required this.code,
    required this.name,
    this.description,
    this.byeLawRef,
    required this.category,
    this.categoryId,
    required this.defaultBasis,
    this.defaultAmount,
    this.isServiceCharge = false,
    this.gstApplicable = true,
    this.isSystem = false,
    this.isActive = true,
    this.billingStatus = 'in_sync',
    this.billingNote = '',
    this.isFundContribution,
    this.creditLedgerId,
  });

  String get rateLabel => basisRateLabel(defaultBasis, defaultAmount);

  factory MaintenanceElement.fromJson(Map<String, dynamic> j) => MaintenanceElement(
        id: j['id'] as String,
        code: j['code'] as String,
        name: j['name'] as String,
        description: j['description'] as String?,
        byeLawRef: j['bye_law_ref'] as String?,
        category: j['category'] as String,
        categoryId: j['category_id'] as String?,
        defaultBasis: j['default_basis'] as String,
        defaultAmount: j['default_amount'] as String?,
        isServiceCharge: j['is_service_charge'] as bool? ?? false,
        gstApplicable: j['gst_applicable'] as bool? ?? true,
        isSystem: j['is_system'] as bool? ?? false,
        isActive: j['is_active'] as bool? ?? true,
        billingStatus: j['billing_status'] as String? ?? 'in_sync',
        billingNote: j['billing_note'] as String? ?? '',
        isFundContribution: j['is_fund_contribution'] as bool?,
        creditLedgerId: j['credit_ledger_id'] as String?,
      );
}

/// A category the society made itself, listed after [kChargeTypes].
class MaintenanceCategory {
  final String id, name, behavesLike;
  final bool isActive;
  const MaintenanceCategory({required this.id, required this.name, required this.behavesLike, this.isActive = true});

  factory MaintenanceCategory.fromJson(Map<String, dynamic> j) => MaintenanceCategory(
      id: j['id'] as String,
      name: j['name'] as String,
      behavesLike: j['behaves_like'] as String,
      isActive: j['is_active'] as bool? ?? true);
}

/// A charge head whose basis or amount differs from the element it was made from: "Update charge heads" would copy
/// the element's default onto it.
class HeadSyncRow {
  final String elementName;
  final String headId;
  final String headName;
  final String fromLabel;
  final String toLabel;

  const HeadSyncRow({required this.elementName, required this.headId, required this.headName,
      required this.fromLabel, required this.toLabel});

  factory HeadSyncRow.fromJson(Map<String, dynamic> j) => HeadSyncRow(
        elementName: j['element_name'] as String? ?? '',
        headId: j['head_id'] as String,
        headName: j['head_name'] as String? ?? '',
        fromLabel: j['from_label'] as String? ?? '',
        toLabel: j['to_label'] as String? ?? '',
      );
}

/// One row of a maintenance sheet as the importer read it: what it matched, how it would bill, what it would do.
class SheetImportRow {
  final int line;
  final String label;
  final String? elementName;
  final String? basis;
  final String? amount;
  final String? perFlatMonth;
  final String action; // create | update | unchanged | skip
  final String? current;
  final String? note;

  const SheetImportRow({required this.line, required this.label, required this.elementName, required this.basis,
      required this.amount, required this.perFlatMonth, required this.action, required this.current, required this.note});

  factory SheetImportRow.fromJson(Map<String, dynamic> j) => SheetImportRow(
        line: (j['line'] as num?)?.toInt() ?? 0,
        label: j['label'] as String? ?? '',
        elementName: j['element_name'] as String?,
        basis: j['basis'] as String?,
        amount: j['amount']?.toString(),
        perFlatMonth: j['per_flat_month']?.toString(),
        action: j['action'] as String? ?? 'skip',
        current: j['current'] as String?,
        note: j['note'] as String?,
      );
}

/// What importing a maintenance sheet would do (or did): the rows, the society's flat count and the totals.
class SheetImportResult {
  final bool applied;
  final int flats;
  final int changed;
  final String totalMonthly;
  final String totalPerFlatMonth;
  final List<SheetImportRow> rows;
  final List<(String, String)> ledgerLinks;
  final bool ledgerLinksNeedAdmin;

  const SheetImportResult({required this.applied, required this.flats, required this.changed, required this.totalMonthly,
      required this.totalPerFlatMonth, required this.rows, required this.ledgerLinks, required this.ledgerLinksNeedAdmin});

  int count(String action) => rows.where((r) => r.action == action).length;
  int get toApply => count('create') + count('update');

  factory SheetImportResult.fromJson(Map<String, dynamic> j) => SheetImportResult(
        applied: j['applied'] as bool? ?? false,
        flats: (j['flats'] as num?)?.toInt() ?? 0,
        changed: (j['changed'] as num?)?.toInt() ?? 0,
        totalMonthly: j['total_monthly']?.toString() ?? '0',
        totalPerFlatMonth: j['total_per_flat_month']?.toString() ?? '0',
        rows: [for (final e in (j['rows'] as List? ?? const [])) SheetImportRow.fromJson(e as Map<String, dynamic>)],
        ledgerLinks: [
          for (final l in (j['ledger_links'] as List? ?? const []))
            ((l as Map<String, dynamic>)['ledger'] as String, l['element'] as String),
        ],
        ledgerLinksNeedAdmin: j['ledger_links_need_admin'] as bool? ?? false,
      );
}

/// A society charge head (backend MaintenanceChargeConfig) — calculated
/// per flat and copied onto every bill as a line item at generation time.
class ChargeHead {
  final String id;
  final String chargeType;
  /// The society's own category, when the head is in one; [chargeType] is then what it behaves like.
  final String? categoryId;
  final String name;
  final String? description;
  final String? defaultAmount;
  final String basis;
  final bool isServiceCharge;
  final bool gstApplicable;
  final String taxPercent;
  final String? elementId;
  final String? elementName;

  /// Billed at what the expense ledgers linked to its element cost over the
  /// last [expenseMonths] months, rather than the typed amount.
  final bool autoFromExpenses;
  final int expenseMonths;

  /// How "budget from expenses" reads the books: `trailing` (the last
  /// [expenseMonths] months, scaled to a year) or `period` (the approved
  /// expenses dated inside each billing cycle, shared out exactly).
  final String expenseMode;

  /// Parking head only: rate for a motorcycle/scooter/cycle slot. Empty
  /// means two-wheelers pay the same as a car.
  final String? twoWheelerRate;
  /// A zone-only head (e.g. Tower Parking AMC) bills just the holders of slots in this parking zone, per slot.
  final String? parkingZoneId;
  final String? parkingZoneName;
  final bool isActive;

  /// The head is billed for cycles that touch these days (both inclusive); null: no limit on that side.
  final DateTime? effectiveFrom, effectiveTo;

  /// The fund or income ledger of a head typed by hand (one made from an element follows the element).
  final String? creditLedgerId;

  const ChargeHead({
    required this.id,
    required this.chargeType,
    this.categoryId,
    required this.name,
    this.description,
    this.defaultAmount,
    this.basis = 'fixed',
    this.isServiceCharge = false,
    this.gstApplicable = true,
    this.taxPercent = '0',
    this.elementId,
    this.elementName,
    this.autoFromExpenses = false,
    this.expenseMonths = 12,
    this.expenseMode = 'trailing',
    this.twoWheelerRate,
    this.parkingZoneId,
    this.parkingZoneName,
    this.isActive = true,
    this.effectiveFrom,
    this.effectiveTo,
    this.creditLedgerId,
  });

  bool get isPeriodExpense => autoFromExpenses && expenseMode == 'period';

  String get rateLabel {
    final base = basisRateLabel(basis, defaultAmount ?? '0');
    if (basis != 'parking' || twoWheelerRate == null) return base;
    return '$base (2-wheeler ${formatRupees(twoWheelerRate!)})';
  }

  factory ChargeHead.fromJson(Map<String, dynamic> j) => ChargeHead(
        id: j['id'] as String,
        chargeType: j['charge_type'] as String,
        categoryId: j['category_id'] as String?,
        name: j['name'] as String,
        description: j['description'] as String?,
        defaultAmount: j['default_amount'] as String?,
        basis: j['basis'] as String? ?? ((j['is_per_sqft'] as bool? ?? false) ? 'per_sqft' : 'fixed'),
        isServiceCharge: j['is_service_charge'] as bool? ?? false,
        gstApplicable: j['gst_applicable'] as bool? ?? true,
        taxPercent: _str(j['tax_percent']),
        elementId: j['element_id'] as String?,
        elementName: j['element_name'] as String?,
        autoFromExpenses: j['auto_from_expenses'] as bool? ?? false,
        expenseMonths: j['expense_months'] as int? ?? 12,
        expenseMode: j['expense_mode'] as String? ?? 'trailing',
        twoWheelerRate: j['two_wheeler_rate'] as String?,
        parkingZoneId: j['parking_zone_id'] as String?,
        parkingZoneName: j['parking_zone_name'] as String?,
        isActive: j['is_active'] as bool? ?? true,
        effectiveFrom: j['effective_from'] == null ? null : _date(j['effective_from']),
        effectiveTo: j['effective_to'] == null ? null : _date(j['effective_to']),
        creditLedgerId: j['credit_ledger_id'] as String?,
      );
}

/// Society-wide calculation rules (backend MaintenanceSettings).
class MaintenanceRules {
  final String? constructionCostPerSqft;
  final String interestRatePct;
  final int interestGraceDays;
  final String nonOccupancyPct;
  final bool gstEnabled;
  final String gstRatePct;
  final String gstThresholdMonthly;
  // Printed on bills so members know where to pay.
  final String? bankAccountName;
  final String? bankName;
  final String? bankAccountNumber;
  final String? bankIfsc;
  final String? upiId;
  final String? billNotes;

  /// How the bill prints: 'standard' (the heads grouped into a fixed list) or 'classic' (every head on its own line, a
  /// slip for the last receipt at the foot).
  final String billLayout;

  /// The order the Boxed bill lists its particulars in: 'elements' (the society's element order) or 'amount' (the
  /// largest amount first).
  final String particularsOrder;

  /// "Billing in this app starts on": when set, each flat is billed from its possession date (never before this
  /// date) or from the end of its last bill, to the end of the cycle.
  final DateTime? billingStartDate;

  /// A payment entered by an admin / committee member is posted as approved at once (no second approver).
  final bool autoApproveAdminExpenses;

  /// Each bill is rounded to the nearest whole rupee; the difference is shown on the bill as "Round off".
  final bool roundToRupee;

  /// 50: each bill is rounded UP to the next multiple of 50 (1,234.56 becomes 1,250; 1,260 becomes 1,300); 0: not.
  /// It takes the place of [roundToRupee] when set.
  final int roundUpStep;

  const MaintenanceRules({
    this.constructionCostPerSqft,
    this.interestRatePct = '12',
    this.interestGraceDays = 0,
    this.nonOccupancyPct = '0',
    this.gstEnabled = false,
    this.gstRatePct = '18',
    this.gstThresholdMonthly = '7500',
    this.bankAccountName,
    this.bankName,
    this.bankAccountNumber,
    this.bankIfsc,
    this.upiId,
    this.billNotes,
    this.billLayout = 'standard',
    this.particularsOrder = 'amount',
    this.billingStartDate,
    this.autoApproveAdminExpenses = false,
    this.roundToRupee = false,
    this.roundUpStep = 0,
  });

  factory MaintenanceRules.fromJson(Map<String, dynamic> j) => MaintenanceRules(
        constructionCostPerSqft: j['construction_cost_per_sqft'] as String?,
        interestRatePct: _str(j['interest_rate_pct']),
        interestGraceDays: j['interest_grace_days'] as int? ?? 0,
        nonOccupancyPct: _str(j['non_occupancy_pct']),
        gstEnabled: j['gst_enabled'] as bool? ?? false,
        gstRatePct: _str(j['gst_rate_pct']),
        gstThresholdMonthly: _str(j['gst_threshold_monthly']),
        bankAccountName: j['bank_account_name'] as String?,
        bankName: j['bank_name'] as String?,
        bankAccountNumber: j['bank_account_number'] as String?,
        bankIfsc: j['bank_ifsc'] as String?,
        upiId: j['upi_id'] as String?,
        billNotes: j['bill_notes'] as String?,
        billLayout: j['bill_layout'] as String? ?? 'standard',
        particularsOrder: j['particulars_order'] as String? ?? 'amount',
        billingStartDate:
            j['billing_start_date'] == null ? null : DateTime.parse(j['billing_start_date'] as String),
        autoApproveAdminExpenses: j['auto_approve_admin_expenses'] as bool? ?? false,
        roundToRupee: j['round_to_rupee'] as bool? ?? false,
        roundUpStep: (j['round_up_step'] as num?)?.toInt() ?? 0,
      );
}

/// [items] largest [amount] first; equal amounts keep their original order.
List<T> sortedByAmountDesc<T>(List<T> items, double Function(T) amount) {
  final indexed = [for (var i = 0; i < items.length; i++) (i, items[i])];
  indexed.sort((a, b) {
    final c = amount(b.$2).compareTo(amount(a.$2));
    return c != 0 ? c : a.$1.compareTo(b.$1);
  });
  return [for (final e in indexed) e.$2];
}

class PreviewLine {
  final String description;
  final String amount;
  final String taxAmount;
  final String total;
  /// How the amount is worked out from the charge head's settings (e.g. "₹2 per sq ft per month × 600 sq ft × 1 mo");
  /// empty for a line with nothing to explain.
  final String calc;
  /// Where the head's amount comes from: 'actual' (the cycle's approved expenses), 'average' (recent spend, as a
  /// yearly budget), 'typed' (the rate on the charge head) or '' for a line that is not a charge head (a fine, interest).
  final String source;

  const PreviewLine({required this.description, required this.amount,
      required this.taxAmount, required this.total, this.calc = '', this.source = ''});

  factory PreviewLine.fromJson(Map<String, dynamic> j) => PreviewLine(
        description: j['description'] as String,
        amount: _str(j['amount']),
        taxAmount: _str(j['tax_amount']),
        total: _str(j['total']),
        calc: j['calc'] as String? ?? '',
        source: j['source'] as String? ?? '',
      );
}

/// How one charge head bills in this preview (see [PreviewLine.source]). [billed] is false for a head set to bill actual
/// expenses when nothing was spent in the period: it puts no line on any bill.
class PreviewHead {
  final String name;
  final String source;
  final String? elementName;
  final bool billed;
  final bool zone;

  const PreviewHead({required this.name, required this.source, this.elementName, this.billed = true, this.zone = false});

  factory PreviewHead.fromJson(Map<String, dynamic> j) => PreviewHead(
        name: j['name'] as String? ?? '',
        source: j['source'] as String? ?? 'typed',
        elementName: j['element_name'] as String?,
        billed: j['billed'] as bool? ?? true,
        zone: j['zone'] as bool? ?? false,
      );
}

class FlatPreview {
  final String flatId;
  final String flatLabel;
  final double? areaSqft;
  final String? occupancy;
  final String previousDues;
  final List<PreviewLine> lines;
  final String tax;
  final String total;
  /// The rounding to a whole rupee inside [total] ('0' when the society does not round).
  final String roundOff;
  /// The days this flat's bill charges for, and how many months that is (more than the cycle's own for a flat
  /// billed from its possession date or last bill; part of it for one that took possession during the cycle).
  final DateTime? periodStart;
  final DateTime? periodEnd;
  final String? months;
  /// Interest on arrears inside [total].
  final String interest;

  /// The bill's lines, largest amount first (ties keep the bill's own order), so the heaviest charges read first.
  List<PreviewLine> get linesByAmount => sortedByAmountDesc(lines, (l) => amountOf(l.total));

  const FlatPreview({required this.flatId, required this.flatLabel, this.areaSqft,
      this.occupancy, required this.previousDues, required this.lines,
      required this.tax, required this.total, this.roundOff = '0', this.periodStart, this.periodEnd, this.months,
      this.interest = '0'});

  factory FlatPreview.fromJson(Map<String, dynamic> j) => FlatPreview(
        flatId: j['flat_id'] as String,
        flatLabel: j['flat_label'] as String,
        areaSqft: (j['area_sqft'] as num?)?.toDouble(),
        occupancy: j['occupancy'] as String?,
        previousDues: _str(j['previous_dues']),
        lines: [for (final e in (j['lines'] as List)) PreviewLine.fromJson(e as Map<String, dynamic>)],
        tax: _str(j['tax']),
        total: _str(j['total']),
        roundOff: _str(j['round_off'] ?? '0'),
        periodStart: j['period_start'] == null ? null : DateTime.parse(j['period_start'] as String),
        periodEnd: j['period_end'] == null ? null : DateTime.parse(j['period_end'] as String),
        months: j['months'] as String?,
        interest: _str(j['interest'] ?? '0'),
      );
}

/// Dry run of bill generation for a cycle — exactly what Generate would create.
/// One voucher in the pool of a head that bills a period's actual expenses.
class ExpenseSource {
  final String voucherNumber;
  final DateTime voucherDate;
  final String ledgerName;
  final String amount;

  const ExpenseSource({required this.voucherNumber, required this.voucherDate,
      required this.ledgerName, required this.amount});

  factory ExpenseSource.fromJson(Map<String, dynamic> j) => ExpenseSource(
        voucherNumber: j['voucher_number'] as String? ?? '',
        voucherDate: _date(j['voucher_date']),
        ledgerName: j['ledger_name'] as String? ?? '',
        amount: _str(j['amount']),
      );
}

/// The working of a charge head that bills the cycle's actual expenses: what
/// was spent, how it is shared and the rate.
class ExpenseAllocation {
  final String chargeName;
  final String? elementName;
  final String method; // area | equal
  final DateTime periodStart;
  final DateTime periodEnd;
  final String poolAmount;
  final String allocatedAmount;
  final int eligibleFlats;
  final String rate;
  final String pendingAmount;
  final List<ExpenseSource> sources;

  const ExpenseAllocation({
    required this.chargeName,
    this.elementName,
    required this.method,
    required this.periodStart,
    required this.periodEnd,
    required this.poolAmount,
    required this.allocatedAmount,
    required this.eligibleFlats,
    required this.rate,
    this.pendingAmount = '0',
    this.sources = const [],
  });

  bool get byArea => method == 'area';

  /// The shares add up to the expenses to the paisa.
  bool get reconciled => poolAmount == allocatedAmount;

  factory ExpenseAllocation.fromJson(Map<String, dynamic> j) => ExpenseAllocation(
        chargeName: j['charge_name'] as String? ?? '',
        elementName: j['element_name'] as String?,
        method: j['method'] as String? ?? 'equal',
        periodStart: _date(j['period_start']),
        periodEnd: _date(j['period_end']),
        poolAmount: _str(j['pool_amount']),
        allocatedAmount: _str(j['allocated_amount']),
        eligibleFlats: j['eligible_flats'] as int? ?? 0,
        rate: _str(j['rate']),
        pendingAmount: _str(j['pending_amount']),
        sources: [for (final e in (j['sources'] as List? ?? const [])) ExpenseSource.fromJson(e as Map<String, dynamic>)],
      );
}

/// A ledger holding approved spend in the cycle that no maintenance element covers.
class UnlinkedLedger {
  final String accountId;
  final String name;
  final String amount;
  const UnlinkedLedger({required this.accountId, required this.name, required this.amount});
  factory UnlinkedLedger.fromJson(Map<String, dynamic> j) => UnlinkedLedger(
        accountId: j['account_id'] as String,
        name: j['name'] as String? ?? '',
        amount: _str(j['amount']),
      );
}

/// An element with approved spend in the cycle that no head bills as actual expenses.
class UncoveredElement {
  final String elementId;
  final String elementName;
  final String amount;

  /// A charge head exists for the element (billing a typed rate or an estimate) – false means none does.
  final bool hasHead;
  const UncoveredElement(
      {required this.elementId, required this.elementName, required this.amount, this.hasHead = false});
  factory UncoveredElement.fromJson(Map<String, dynamic> j) => UncoveredElement(
        elementId: j['element_id'] as String,
        elementName: j['element_name'] as String? ?? '',
        amount: _str(j['amount']),
        hasHead: j['has_head'] as bool? ?? false,
      );
}

/// The month-end checklist for a cycle: what in the books would leave the bills short of what was spent.
class CycleReadiness {
  final bool applies;
  final bool ready;
  final int pendingCount;
  final String pendingAmount;
  final List<UnlinkedLedger> unlinkedLedgers;
  final List<UncoveredElement> uncoveredElements;
  final List<String> headsWithoutSpend;

  const CycleReadiness({
    this.applies = false,
    this.ready = true,
    this.pendingCount = 0,
    this.pendingAmount = '0',
    this.unlinkedLedgers = const [],
    this.uncoveredElements = const [],
    this.headsWithoutSpend = const [],
  });

  factory CycleReadiness.fromJson(Map<String, dynamic> j) => CycleReadiness(
        applies: j['applies'] as bool? ?? false,
        ready: j['ready'] as bool? ?? true,
        pendingCount: j['pending_count'] as int? ?? 0,
        pendingAmount: _str(j['pending_amount']),
        unlinkedLedgers: [
          for (final e in (j['unlinked_ledgers'] as List? ?? const [])) UnlinkedLedger.fromJson(e as Map<String, dynamic>)
        ],
        uncoveredElements: [
          for (final e in (j['uncovered_elements'] as List? ?? const []))
            UncoveredElement.fromJson(e as Map<String, dynamic>)
        ],
        headsWithoutSpend: [for (final e in (j['heads_without_spend'] as List? ?? const [])) e as String],
      );
}

/// What changed when charge heads were switched to actual expenses in one step.
class BillActualResult {
  final List<ChargeHead> changed;
  final List<({String name, String reason})> skipped;
  const BillActualResult({required this.changed, required this.skipped});
  factory BillActualResult.fromJson(Map<String, dynamic> j) => BillActualResult(
        changed: [for (final e in (j['changed'] as List? ?? const [])) ChargeHead.fromJson(e as Map<String, dynamic>)],
        skipped: [
          for (final e in (j['skipped'] as List? ?? const []))
            (name: (e as Map)['name'] as String? ?? '', reason: e['reason'] as String? ?? '')
        ],
      );
}

/// The interest on arrears a cycle's bills would carry: the total, how many flats it falls on, and the rate.
class InterestFigures {
  final double total;
  final int flats;
  final String? ratePct;
  const InterestFigures({this.total = 0, this.flats = 0, this.ratePct});

  factory InterestFigures.fromJson(Map<String, dynamic>? j) => j == null
      ? const InterestFigures()
      : InterestFigures(
          total: amountOf(_str(j['total'])), flats: (j['flats'] as num?)?.toInt() ?? 0, ratePct: j['rate_pct'] as String?);
}

/// One bill of a cycle that still owes something, and why (see the server's payment_check).
class OwingBill {
  final String billId;
  final String invoiceNumber;
  final String flatLabel;
  final String memberName;
  final String total;
  final String paid;
  final String outstanding;
  final String receivedOnFlat;
  final String notSetOff;
  final String reason;
  final String reasonText;
  const OwingBill({
    required this.billId, required this.invoiceNumber, required this.flatLabel, required this.memberName,
    required this.total, required this.paid, required this.outstanding, required this.receivedOnFlat,
    required this.notSetOff, required this.reason, required this.reasonText,
  });

  factory OwingBill.fromJson(Map<String, dynamic> j) => OwingBill(
        billId: j['bill_id'] as String,
        invoiceNumber: j['invoice_number'] as String? ?? '',
        flatLabel: j['flat_label'] as String? ?? '',
        memberName: j['member_name'] as String? ?? '',
        total: _str(j['total']),
        paid: _str(j['paid']),
        outstanding: _str(j['outstanding']),
        receivedOnFlat: _str(j['received_on_flat']),
        notSetOff: _str(j['not_set_off']),
        reason: j['reason'] as String? ?? '',
        reasonText: j['reason_text'] as String? ?? '',
      );
}

class PaymentCheck {
  final int bills;
  final int paid;
  final int owing;
  final double notSetOffAmount;
  final List<({String reason, String text, int count, String outstanding})> byReason;
  final List<OwingBill> rows;
  const PaymentCheck({
    this.bills = 0, this.paid = 0, this.owing = 0, this.notSetOffAmount = 0, this.byReason = const [],
    this.rows = const [],
  });

  factory PaymentCheck.fromJson(Map<String, dynamic> j) {
    final s = j['summary'] as Map<String, dynamic>;
    return PaymentCheck(
      bills: (s['bills'] as num?)?.toInt() ?? 0,
      paid: (s['paid'] as num?)?.toInt() ?? 0,
      owing: (s['owing'] as num?)?.toInt() ?? 0,
      notSetOffAmount: amountOf(_str(s['not_set_off_amount'])),
      byReason: [
        for (final e in (s['by_reason'] as List? ?? const []))
          (
            reason: (e as Map)['reason'] as String,
            text: e['text'] as String,
            count: (e['count'] as num).toInt(),
            outstanding: _str(e['outstanding']),
          )
      ],
      rows: [for (final e in (j['bills'] as List? ?? const [])) OwingBill.fromJson(e as Map<String, dynamic>)],
    );
  }
}

class CyclePreview {
  final InterestFigures interest;
  final int months;
  final int flatsCount;
  final String total;
  final List<String> warnings;
  final List<ExpenseAllocation> expenseAllocations;
  final CycleReadiness readiness;
  final DateTime? cycleStart;
  final DateTime? cycleEnd;
  final DateTime? dueDate;
  final List<FlatPreview> flats;
  /// Every active charge head and how it bills, heads on actual expenses first.
  final List<PreviewHead> heads;
  /// Why Generate would be refused (a fund charge with no ledger, a charge already billed). Empty: it can go ahead.
  final List<String> blockers;

  const CyclePreview({this.interest = const InterestFigures(), required this.months, required this.flatsCount, required this.total,
      required this.warnings, this.expenseAllocations = const [], this.readiness = const CycleReadiness(),
      this.cycleStart, this.cycleEnd, this.dueDate, required this.flats, this.heads = const [], this.blockers = const []});

  factory CyclePreview.fromJson(Map<String, dynamic> j) => CyclePreview(
        interest: InterestFigures.fromJson(j['interest'] as Map<String, dynamic>?),
        months: j['months'] as int? ?? 1,
        flatsCount: j['flats_count'] as int? ?? 0,
        total: _str(j['total']),
        warnings: [for (final w in (j['warnings'] as List? ?? const [])) w as String],
        blockers: [for (final b in (j['blockers'] as List? ?? const [])) b as String],
        expenseAllocations: [
          for (final e in (j['expense_allocations'] as List? ?? const []))
            ExpenseAllocation.fromJson(e as Map<String, dynamic>)
        ],
        cycleStart: j['cycle_start'] == null ? null : _date(j['cycle_start']),
        cycleEnd: j['cycle_end'] == null ? null : _date(j['cycle_end']),
        dueDate: j['due_date'] == null ? null : _date(j['due_date']),
        readiness: j['readiness'] == null
            ? const CycleReadiness()
            : CycleReadiness.fromJson(j['readiness'] as Map<String, dynamic>),
        flats: [for (final e in (j['flats'] as List)) FlatPreview.fromJson(e as Map<String, dynamic>)],
        heads: [for (final e in (j['heads'] as List? ?? const [])) PreviewHead.fromJson(e as Map<String, dynamic>)],
      );
}

/// The parking part of a cycle's bills for the holders of slots in a zone with its own charge heads (Tower Parking
/// AMC, meter electricity, wallet, fire AMC...). A dry run: nothing is saved.
class TowerParkingPreview {
  final String cycleName;
  final int months;
  final String total;
  final List<TowerZoneSummary> zones;
  final List<TowerHolderPreview> flats;
  final List<String> warnings;

  const TowerParkingPreview({required this.cycleName, required this.months, required this.total,
      required this.zones, required this.flats, this.warnings = const []});

  factory TowerParkingPreview.fromJson(Map<String, dynamic> j) => TowerParkingPreview(
        cycleName: j['cycle_name'] as String? ?? '',
        months: j['months'] as int? ?? 1,
        total: _str(j['total']),
        zones: [for (final e in (j['zones'] as List? ?? const [])) TowerZoneSummary.fromJson(e as Map<String, dynamic>)],
        flats: [for (final e in (j['flats'] as List? ?? const [])) TowerHolderPreview.fromJson(e as Map<String, dynamic>)],
        warnings: [for (final w in (j['warnings'] as List? ?? const [])) w as String],
      );
}

class TowerZoneSummary {
  final String zoneId;
  final String zoneName;
  final List<String> heads;
  final int holders;
  final int slots;
  final String total;

  const TowerZoneSummary({required this.zoneId, required this.zoneName, required this.heads,
      required this.holders, required this.slots, required this.total});

  factory TowerZoneSummary.fromJson(Map<String, dynamic> j) => TowerZoneSummary(
        zoneId: j['zone_id'] as String,
        zoneName: j['zone_name'] as String? ?? 'Zone',
        heads: [for (final h in (j['heads'] as List? ?? const [])) h as String],
        holders: j['holders'] as int? ?? 0,
        slots: j['slots'] as int? ?? 0,
        total: _str(j['total']),
      );
}

class TowerHolderPreview {
  final String flatLabel;
  final String zoneId;
  final String zoneName;
  final int slots;
  final List<TowerLine> lines;
  final String total;

  const TowerHolderPreview({required this.flatLabel, required this.zoneId, required this.zoneName,
      required this.slots, required this.lines, required this.total});

  factory TowerHolderPreview.fromJson(Map<String, dynamic> j) => TowerHolderPreview(
        flatLabel: j['flat_label'] as String? ?? '',
        zoneId: j['zone_id'] as String? ?? '',
        zoneName: j['zone_name'] as String? ?? 'Zone',
        slots: j['slots'] as int? ?? 0,
        lines: [for (final e in (j['lines'] as List? ?? const [])) TowerLine.fromJson(e as Map<String, dynamic>)],
        total: _str(j['total']),
      );
}

class TowerLine {
  final String description;
  final String total;
  /// True for a zone-only head (Tower Parking AMC...); false for the general car-parking charge.
  final bool isZoneHead;
  /// How the amount is worked out from the charge head's settings.
  final String calc;
  /// Where the head's amount comes from: 'actual', 'average' or 'typed' (see [PreviewLine.source]).
  final String source;

  const TowerLine({required this.description, required this.total, required this.isZoneHead, this.calc = '',
      this.source = ''});

  factory TowerLine.fromJson(Map<String, dynamic> j) => TowerLine(
        description: j['description'] as String? ?? '',
        total: _str(j['total']),
        isZoneHead: j['is_zone_head'] as bool? ?? false,
        calc: j['calc'] as String? ?? '',
        source: j['source'] as String? ?? '',
      );
}

/// The parking billing form: the Tower zone, the car and bike rates and each shared parking cost, saved in one step.
class ParkingSetup {
  final String? zoneId;
  final List<ParkingZoneOption> zones;
  final String? carRate;
  final String? bikeRate;
  final List<ParkingCostItem> items;

  const ParkingSetup({this.zoneId, this.zones = const [], this.carRate, this.bikeRate, this.items = const []});

  factory ParkingSetup.fromJson(Map<String, dynamic> j) => ParkingSetup(
        zoneId: j['zone_id'] as String?,
        zones: [for (final e in (j['zones'] as List? ?? const [])) ParkingZoneOption.fromJson(e as Map<String, dynamic>)],
        carRate: j['car_rate'] as String?,
        bikeRate: j['bike_rate'] as String?,
        items: [for (final e in (j['items'] as List? ?? const [])) ParkingCostItem.fromJson(e as Map<String, dynamic>)],
      );
}

class ParkingZoneOption {
  final String id;
  final String name;
  const ParkingZoneOption({required this.id, required this.name});
  factory ParkingZoneOption.fromJson(Map<String, dynamic> j) =>
      ParkingZoneOption(id: j['id'] as String, name: j['name'] as String? ?? 'Zone');
}

/// One shared parking cost (Tower AMC, meter bill, wallet salary, fire AMC). [mode]: 'actual' (the cycle's approved
/// expenses), 'monthly' (a fixed total per month shared over the slots) or 'per_slot' (a fixed amount per slot).
class ParkingCostItem {
  final String code;
  final String label;
  final String headName;
  final bool enabled;
  final String mode;
  final String? amount;
  final int ledgersLinked;

  const ParkingCostItem({required this.code, required this.label, required this.headName, required this.enabled,
      required this.mode, this.amount, this.ledgersLinked = 0});

  factory ParkingCostItem.fromJson(Map<String, dynamic> j) => ParkingCostItem(
        code: j['code'] as String,
        label: j['label'] as String? ?? '',
        headName: j['head_name'] as String? ?? '',
        enabled: j['enabled'] as bool? ?? false,
        mode: j['mode'] as String? ?? 'actual',
        amount: j['amount'] as String?,
        ledgersLinked: j['ledgers_linked'] as int? ?? 0,
      );
}

class BillingCycle {
  final String id;
  final String name;
  final DateTime cycleStart;
  final DateTime cycleEnd;
  final DateTime dueDate;
  final String frequency;
  final bool isFinalized;
  final bool canRegenerate;
  final bool canDelete; // not billed: nothing issued, so the cycle can be deleted
  final String? notes;
  final int billsCount;
  final int generatedCount;
  final int paidCount;
  final int overdueCount;
  final String totalBilled;
  final String totalCollected;
  final String totalOutstanding;

  /// The same three figures for bills already sent to residents; bills made but not yet issued are a preview that
  /// nobody owes. The headers and dashboards add these up; the cycle's own card keeps the totals above.
  final String issuedBilled;
  final String issuedCollected;
  final String issuedOutstanding;

  const BillingCycle({
    required this.id,
    required this.name,
    required this.cycleStart,
    required this.cycleEnd,
    required this.dueDate,
    required this.frequency,
    required this.isFinalized,
    this.canRegenerate = false,
    this.canDelete = false,
    this.notes,
    this.billsCount = 0,
    this.generatedCount = 0,
    this.paidCount = 0,
    this.overdueCount = 0,
    this.totalBilled = '0',
    this.totalCollected = '0',
    this.totalOutstanding = '0',
    String? issuedBilled,
    String? issuedCollected,
    String? issuedOutstanding,
  })  : issuedBilled = issuedBilled ?? totalBilled,
        issuedCollected = issuedCollected ?? totalCollected,
        issuedOutstanding = issuedOutstanding ?? totalOutstanding;

  /// Bills exist but none have been sent to residents yet.
  bool get awaitingIssue => generatedCount > 0;

  /// No bill is issued or paid (cancelled ones do not count), so the bills can be thrown away and made again. The
  /// server decides; see `can_regenerate`.

  factory BillingCycle.fromJson(Map<String, dynamic> j) => BillingCycle(
        id: j['id'] as String,
        name: j['name'] as String,
        cycleStart: _date(j['cycle_start']),
        cycleEnd: _date(j['cycle_end']),
        dueDate: _date(j['due_date']),
        frequency: j['frequency'] as String? ?? 'monthly',
        isFinalized: j['is_finalized'] as bool? ?? false,
        canRegenerate: j['can_regenerate'] as bool? ?? false,
        canDelete: j['can_delete'] as bool? ?? false,
        notes: j['notes'] as String?,
        billsCount: j['bills_count'] as int? ?? 0,
        generatedCount: j['generated_count'] as int? ?? 0,
        paidCount: j['paid_count'] as int? ?? 0,
        overdueCount: j['overdue_count'] as int? ?? 0,
        totalBilled: _str(j['total_billed']),
        totalCollected: _str(j['total_collected']),
        totalOutstanding: _str(j['total_outstanding']),
        // An older server that does not send the issued figures gets the totals.
        issuedBilled: j['issued_billed'] == null ? null : _str(j['issued_billed']),
        issuedCollected: j['issued_collected'] == null ? null : _str(j['issued_collected']),
        issuedOutstanding: j['issued_outstanding'] == null ? null : _str(j['issued_outstanding']),
      );
}

class BillLineItem {
  final String description;
  final String amount;
  final String taxAmount;
  final String total;

  const BillLineItem({required this.description, required this.amount,
      required this.taxAmount, required this.total});

  factory BillLineItem.fromJson(Map<String, dynamic> j) => BillLineItem(
        description: j['description'] as String,
        amount: _str(j['amount']),
        taxAmount: _str(j['tax_amount']),
        total: _str(j['total']),
      );
}

/// The bill as its printed table gives it: the charged heads (largest first), the Current Bill Amount, the
/// arrears / interest / round-off rows and the total payable.
class BillSummary {
  final List<({String label, String amount})> heads;
  final String currentBillAmount;
  final List<({String label, String amount})> rows;
  final String payable;

  const BillSummary({required this.heads, required this.currentBillAmount, required this.rows, required this.payable});

  factory BillSummary.fromJson(Map<String, dynamic> j) => BillSummary(
        heads: [
          for (final e in (j['heads'] as List? ?? const []))
            (label: (e as Map)['name'] as String, amount: _str(e['amount']))
        ],
        currentBillAmount: _str(j['current_bill_amount']),
        rows: [
          for (final e in (j['rows'] as List? ?? const []))
            (label: (e as Map)['label'] as String, amount: _str(e['amount']))
        ],
        payable: _str(j['payable']),
      );
}

/// A receipt whose advance this bill uses, and every bill it was adjusted in up to this one.
class BillAdvanceReceipt {
  final String reference;
  final DateTime? paidOn;
  final String? received;
  final String adjusted;
  final String? balance;
  final List<({String invoiceNumber, String month, String amount, bool thisBill})> bills;

  const BillAdvanceReceipt(
      {required this.reference, this.paidOn, this.received, required this.adjusted, this.balance, this.bills = const []});

  factory BillAdvanceReceipt.fromJson(Map<String, dynamic> j) => BillAdvanceReceipt(
        reference: j['reference'] as String,
        paidOn: j['paid_on'] == null ? null : DateTime.parse(j['paid_on'] as String),
        received: j['received']?.toString(),
        adjusted: _str(j['adjusted']),
        balance: j['balance']?.toString(),
        bills: [
          for (final e in (j['bills'] as List? ?? const []))
            (
              invoiceNumber: (e as Map)['invoice_number'] as String,
              month: e['month'] as String,
              amount: _str(e['amount']),
              thisBill: e['this_bill'] == true,
            )
        ],
      );
}

class BillAdvance {
  /// The bill is not issued yet: this is what issuing it will adjust.
  final bool projected;
  final List<BillAdvanceReceipt> receipts;

  const BillAdvance({required this.projected, required this.receipts});

  factory BillAdvance.fromJson(Map<String, dynamic> j) => BillAdvance(
        projected: j['projected'] == true,
        receipts: [
          for (final e in (j['receipts'] as List? ?? const []))
            BillAdvanceReceipt.fromJson(e as Map<String, dynamic>)
        ],
      );
}

class BillPayment {
  final String receiptNumber;
  final DateTime paymentDate;
  final String amount;
  final String paymentMode;
  final String? transactionRef;

  const BillPayment({required this.receiptNumber, required this.paymentDate,
      required this.amount, required this.paymentMode, this.transactionRef});

  factory BillPayment.fromJson(Map<String, dynamic> j) => BillPayment(
        receiptNumber: j['receipt_number'] as String,
        paymentDate: _date(j['payment_date']),
        amount: _str(j['amount']),
        paymentMode: j['payment_mode'] as String,
        transactionRef: j['transaction_ref'] as String?,
      );
}

class MaintenanceBill {
  final String id;
  final String cycleId;
  final String? cycleName;
  final String flatId;
  final String? flatNumber;
  final String? wingId;
  final String? wingName;
  final String? residentName;
  final String invoiceNumber;
  final String status;
  final bool isOverdue;
  final DateTime billDate;
  final DateTime dueDate;
  final String subtotal;
  final String taxAmount;
  final String penaltyAmount;
  final String totalAmount;
  final String paidAmount;
  final String outstanding;
  final String? cancellationReason;
  final String previousDues;
  /// This bill's balance plus the flat's unpaid earlier bills, as of today. The cycle's bill list and the bill detail send it.
  final String? totalDue;
  /// The rounding to a whole rupee inside [totalAmount] (negative: rounded down).
  final String roundOff;
  final List<BillLineItem> lineItems;
  final List<BillPayment> payments;
  /// The printed bill's table; null from an older server, when the screen lists the charges instead.
  final BillSummary? summary;
  final BillAdvance? advance;

  const MaintenanceBill({
    required this.id,
    required this.cycleId,
    this.cycleName,
    required this.flatId,
    this.flatNumber,
    this.wingId,
    this.wingName,
    this.residentName,
    required this.invoiceNumber,
    required this.status,
    this.isOverdue = false,
    required this.billDate,
    required this.dueDate,
    this.subtotal = '0',
    this.taxAmount = '0',
    this.penaltyAmount = '0',
    required this.totalAmount,
    required this.paidAmount,
    required this.outstanding,
    this.cancellationReason,
    this.previousDues = '0',
    this.totalDue,
    this.roundOff = '0',
    this.lineItems = const [],
    this.payments = const [],
    this.summary,
    this.advance,
  });

  String get flatLabel => [wingName, flatNumber].whereType<String>().join(' / ');
  bool get isGenerated => status == 'generated';
  /// Paid means nothing is left to pay on an issued bill: the balance already has payments and advance adjustments
  /// taken off, so a bill settled by an advance is paid even if its status never moved.
  bool get isPaid =>
      status == 'paid' || (!isCancelled && !isGenerated && status != 'draft' && amountOf(outstanding) <= 0);
  bool get isCancelled => status == 'cancelled';
  bool get canRecordPayment => !isPaid && !isCancelled && amountOf(outstanding) > 0;

  /// Overdue is derived server-side from due date + outstanding, since no
  /// job flips bill_status to `overdue` on its own.
  String get displayStatus => isOverdue ? 'overdue' : (isPaid ? 'paid' : status);

  factory MaintenanceBill.fromJson(Map<String, dynamic> j) => MaintenanceBill(
        id: j['id'] as String,
        cycleId: j['cycle_id'] as String,
        cycleName: j['cycle_name'] as String?,
        flatId: j['flat_id'] as String,
        flatNumber: j['flat_number'] as String?,
        wingId: j['wing_id'] as String?,
        wingName: j['wing_name'] as String?,
        residentName: j['resident_name'] as String?,
        invoiceNumber: j['invoice_number'] as String,
        status: j['bill_status'] as String,
        isOverdue: j['is_overdue'] as bool? ?? false,
        billDate: _date(j['bill_date']),
        dueDate: _date(j['due_date']),
        subtotal: _str(j['subtotal']),
        taxAmount: _str(j['tax_amount']),
        penaltyAmount: _str(j['penalty_amount']),
        totalAmount: _str(j['total_amount']),
        paidAmount: _str(j['paid_amount']),
        outstanding: _str(j['outstanding']),
        cancellationReason: j['cancellation_reason'] as String?,
        previousDues: _str(j['previous_dues']),
        totalDue: j['total_due'] == null ? null : _str(j['total_due']),
        roundOff: _str(j['round_off'] ?? '0'),
        lineItems: [
          for (final e in (j['line_items'] as List? ?? const []))
            BillLineItem.fromJson(e as Map<String, dynamic>)
        ],
        payments: [
          for (final e in (j['payments'] as List? ?? const []))
            BillPayment.fromJson(e as Map<String, dynamic>)
        ],
        summary: j['summary'] is Map<String, dynamic>
            ? BillSummary.fromJson(j['summary'] as Map<String, dynamic>)
            : null,
        advance: j['advance'] is Map<String, dynamic>
            ? BillAdvance.fromJson(j['advance'] as Map<String, dynamic>)
            : null,
      );
}

class MyBillsSummary {
  final String totalOutstanding;
  final int openCount;
  final int overdueCount;
  final List<MaintenanceBill> bills;

  const MyBillsSummary({required this.totalOutstanding, required this.openCount,
      required this.overdueCount, required this.bills});

  factory MyBillsSummary.fromJson(Map<String, dynamic> j) => MyBillsSummary(
        totalOutstanding: _str(j['total_outstanding']),
        openCount: j['open_count'] as int? ?? 0,
        overdueCount: j['overdue_count'] as int? ?? 0,
        bills: [
          for (final e in (j['bills'] as List? ?? const []))
            MaintenanceBill.fromJson(e as Map<String, dynamic>)
        ],
      );
}

/// One line of a resident's ledger: a bill raised (debit) or a payment received (credit), with the running balance.
class MyLedgerLine {
  final String date;
  final String narration;
  final String debit;
  final String credit;
  final String balance;
  final String drCr;

  const MyLedgerLine({required this.date, required this.narration, required this.debit, required this.credit,
      required this.balance, required this.drCr});

  factory MyLedgerLine.fromJson(Map<String, dynamic> j) => MyLedgerLine(
        date: _str(j['date']),
        narration: _str(j['narration']),
        debit: _str(j['debit']),
        credit: _str(j['credit']),
        balance: _str(j['balance']),
        drCr: _str(j['balance_dr_cr']),
      );
}

/// A resident's account with the society for one flat. [balance] is shown without a sign: [drCr] "Dr" means the
/// resident owes it, "Cr" means they are in credit.
class MyLedgerFlat {
  final String flatId;
  final String flatLabel;
  final String dues;
  final String advance;
  final String balance;
  final String drCr;
  final List<MyLedgerLine> lines;

  const MyLedgerFlat({required this.flatId, required this.flatLabel, required this.dues, required this.advance,
      required this.balance, required this.drCr, required this.lines});

  bool get settled => amountOf(balance) == 0;

  factory MyLedgerFlat.fromJson(Map<String, dynamic> j) => MyLedgerFlat(
        flatId: _str(j['flat_id']),
        flatLabel: _str(j['flat_label']),
        dues: _str(j['dues']),
        advance: _str(j['advance']),
        balance: _str(j['balance']),
        drCr: _str(j['balance_dr_cr']),
        lines: [
          for (final e in (j['lines'] as List? ?? const [])) MyLedgerLine.fromJson(e as Map<String, dynamic>)
        ],
      );
}

class MyLedger {
  final String asOf;
  final List<MyLedgerFlat> flats;
  const MyLedger({required this.asOf, required this.flats});

  factory MyLedger.fromJson(Map<String, dynamic> j) => MyLedger(
        asOf: _str(j['as_of']),
        flats: [for (final e in (j['flats'] as List? ?? const [])) MyLedgerFlat.fromJson(e as Map<String, dynamic>)],
      );
}

const kChargeTypes = [
  ('maintenance', 'Maintenance'),
  ('water', 'Water'),
  ('parking', 'Parking'),
  ('sinking_fund', 'Sinking Fund'),
  ('repair_fund', 'Repair Fund'),
  ('amenities', 'Amenities'),
  ('special_assessment', 'Special Assessment'),
  ('other', 'Other'),
];

String chargeTypeLabel(String v) =>
    kChargeTypes.firstWhere((c) => c.$1 == v, orElse: () => (v, v)).$2;

String billStatusLabel(String v) => switch (v) {
      'generated' => 'Not Issued',
      'issued' => 'Issued',
      'partially_paid' => 'Part Paid',
      'paid' => 'Paid',
      'overdue' => 'Overdue',
      'cancelled' => 'Cancelled',
      _ => v,
    };

// ── Fines and additional charges on a flat ───────────────────────────────────

/// A fine or additional charge on one flat; it goes on the flat's next
/// maintenance bill (every bill, when recurring).
class FlatCharge {
  final String id;
  final String flatId;
  final String flatNumber;
  final String? wingName;
  final String kind; // fine | extra
  final String title;
  final String? reason;
  final String amount;
  final bool gstApplicable;
  final DateTime effectiveDate;
  final bool recurring;
  final DateTime? endDate;
  final String status; // active | billed | cancelled
  final String? invoiceNumber;
  final String? cancelReason;
  /// Nothing says whether it is a fund or income yet, so no bill can be made with it.
  final bool needsLedger;
  final String? creditLedgerName;
  final String? creditLedgerId;
  final String? billId;
  /// What raised it (an amenity booking, a parking violation); null when entered by hand.
  final String? sourceType;
  /// Something the server wants the person to know about a charge just added (it may charge a flat twice).
  final String? warning;

  const FlatCharge({
    required this.id,
    required this.flatId,
    required this.flatNumber,
    this.wingName,
    required this.kind,
    required this.title,
    this.reason,
    required this.amount,
    this.gstApplicable = false,
    required this.effectiveDate,
    this.recurring = false,
    this.endDate,
    required this.status,
    this.invoiceNumber,
    this.cancelReason,
    this.creditLedgerName,
    this.needsLedger = false,
    this.creditLedgerId,
    this.billId,
    this.sourceType,
    this.warning,
  });

  bool get canEdit => status == 'active' && sourceType == null;
  bool get isFine => kind == 'fine';
  bool get canCancel => status == 'active';
  String get flatLabel => wingName == null || wingName!.isEmpty ? flatNumber : '$wingName / $flatNumber';

  String get statusLabel => switch (status) {
        'billed' => invoiceNumber == null ? 'On a bill' : 'On bill $invoiceNumber',
        'cancelled' => 'Cancelled',
        _ => recurring ? 'Every bill' : 'Waiting for next bill',
      };

  factory FlatCharge.fromJson(Map<String, dynamic> j) => FlatCharge(
        id: j['id'] as String,
        flatId: j['flat_id'] as String,
        flatNumber: j['flat_number'] as String? ?? '',
        wingName: j['wing_name'] as String?,
        kind: j['kind'] as String,
        title: j['title'] as String,
        reason: j['reason'] as String?,
        amount: _str(j['amount']),
        gstApplicable: j['gst_applicable'] as bool? ?? false,
        effectiveDate: _date(j['effective_date']),
        recurring: j['recurring'] as bool? ?? false,
        endDate: j['end_date'] == null ? null : _date(j['end_date']),
        status: j['status'] as String,
        invoiceNumber: j['invoice_number'] as String?,
        cancelReason: j['cancel_reason'] as String?,
        creditLedgerName: j['credit_ledger_name'] as String?,
        needsLedger: j['needs_ledger'] as bool? ?? false,
        creditLedgerId: j['credit_ledger_id'] as String?,
        billId: j['bill_id'] as String?,
        sourceType: j['source_type'] as String?,
        warning: j['warning'] as String?,
      );
}

// ── API ──────────────────────────────────────────────────────────────────────

/// FastAPI /billing maintenance-bill endpoints. Errors propagate as
/// DioException; screens surface them via showErrorToast.
/// One charge head's suggested amount from recent vendor bills (backend
/// services/budget_suggestions.py). [suggestedAmount] is in the unit of the
/// head's basis — annual budget, ₹ per flat per month or ₹ per sq ft per
/// month — and is null when no matching bills were found.
class BudgetSuggestion {
  final String chargeId;
  final String chargeName;
  final String basis;
  final String? currentAmount;
  final List<String> expenseHeads;
  final String spent;
  final String annualEstimate;
  final String? suggestedAmount;
  final bool autoFromExpenses;

  const BudgetSuggestion({
    required this.chargeId,
    required this.chargeName,
    required this.basis,
    this.currentAmount,
    required this.expenseHeads,
    required this.spent,
    required this.annualEstimate,
    this.suggestedAmount,
    this.autoFromExpenses = false,
  });

  factory BudgetSuggestion.fromJson(Map<String, dynamic> j) => BudgetSuggestion(
        chargeId: j['charge_id'] as String,
        chargeName: j['charge_name'] as String,
        basis: j['basis'] as String,
        currentAmount: j['current_amount'] as String?,
        expenseHeads: [for (final c in j['expense_heads'] as List) c as String],
        spent: _str(j['spent']),
        annualEstimate: _str(j['annual_estimate']),
        suggestedAmount: j['suggested_amount'] as String?,
        autoFromExpenses: j['auto_from_expenses'] as bool? ?? false,
      );
}

class BudgetSuggestions {
  final DateTime periodStart;
  final DateTime periodEnd;
  final int monthsCovered;
  final List<BudgetSuggestion> suggestions;

  /// Expense ledgers (name, amount spent) that count towards no maintenance element.
  final List<(String, String)> unlinked;

  const BudgetSuggestions({
    required this.periodStart,
    required this.periodEnd,
    required this.monthsCovered,
    required this.suggestions,
    required this.unlinked,
  });

  factory BudgetSuggestions.fromJson(Map<String, dynamic> j) => BudgetSuggestions(
        periodStart: _date(j['period_start']),
        periodEnd: _date(j['period_end']),
        monthsCovered: j['months_covered'] as int? ?? 0,
        suggestions: [
          for (final s in j['suggestions'] as List) BudgetSuggestion.fromJson(s as Map<String, dynamic>)
        ],
        unlinked: [
          for (final u in j['unlinked'] as List)
            ((u as Map<String, dynamic>)['name'] as String, _str(u['spent']))
        ],
      );
}

// ── Bill estimate ────────────────────────────────────────────────────────────

/// What one element comes to for the month across the society, as it stands and with the what-if applied.
class EstimateElement {
  final String element;
  final String currentTotal;
  final String estimateTotal;
  final String change;
  final String? changePct;
  final String? currentPerSqft;
  final String? estimatePerSqft;
  final bool adjusted;
  /// Billed by flat area in this estimate (a rate per sq ft, or its total spread over the flats by area).
  final bool byArea;

  const EstimateElement({
    required this.element,
    required this.currentTotal,
    required this.estimateTotal,
    required this.change,
    this.changePct,
    this.currentPerSqft,
    this.estimatePerSqft,
    this.adjusted = false,
    this.byArea = false,
  });

  factory EstimateElement.fromJson(Map<String, dynamic> j) => EstimateElement(
        element: j['element'] as String,
        currentTotal: _str(j['current_total']),
        estimateTotal: _str(j['estimate_total']),
        change: _str(j['change']),
        changePct: j['change_pct']?.toString(),
        currentPerSqft: j['current_per_sqft']?.toString(),
        estimatePerSqft: j['estimate_per_sqft']?.toString(),
        adjusted: j['adjusted'] as bool? ?? false,
        byArea: j['by_area'] as bool? ?? false,
      );
}

/// One element's amount on a flat's estimated bill.
class EstimateLine {
  final String element;
  final String current;
  final String estimate;
  const EstimateLine({required this.element, required this.current, required this.estimate});

  factory EstimateLine.fromJson(Map<String, dynamic> j) => EstimateLine(
        element: j['element'] as String,
        current: _str(j['current']),
        estimate: _str(j['estimate']),
      );
}

/// A flat's estimated bill for the month.
class EstimateFlat {
  final String flatLabel;
  final double? areaSqft;
  final List<EstimateLine> lines;
  final String tax;
  final String roundOff;
  final String currentTotal;
  final String estimateTotal;
  final String change;
  final String? currentPerSqft;
  final String? estimatePerSqft;

  const EstimateFlat({
    required this.flatLabel,
    this.areaSqft,
    required this.lines,
    this.tax = '0',
    this.roundOff = '0',
    required this.currentTotal,
    required this.estimateTotal,
    required this.change,
    this.currentPerSqft,
    this.estimatePerSqft,
  });

  factory EstimateFlat.fromJson(Map<String, dynamic> j) => EstimateFlat(
        flatLabel: j['flat_label'] as String? ?? '',
        areaSqft: (j['area_sqft'] as num?)?.toDouble(),
        lines: [for (final e in (j['lines'] as List? ?? const [])) EstimateLine.fromJson(e as Map<String, dynamic>)],
        tax: _str(j['tax']),
        roundOff: _str(j['round_off']),
        currentTotal: _str(j['current_total']),
        estimateTotal: _str(j['estimate_total']),
        change: _str(j['change']),
        currentPerSqft: j['current_per_sqft']?.toString(),
        estimatePerSqft: j['estimate_per_sqft']?.toString(),
      );
}

class BillEstimate {
  final String month; // 2026-12
  final String monthLabel;
  final bool adjusted;
  final int flatsCount;
  final double totalAreaSqft;
  final List<EstimateElement> elements;
  final List<EstimateFlat> flats;
  final String current;
  final String estimate;
  final String change;
  final String? currentPerSqft;
  final String? estimatePerSqft;
  final List<String> notes;

  const BillEstimate({
    required this.month,
    required this.monthLabel,
    required this.adjusted,
    required this.flatsCount,
    required this.totalAreaSqft,
    required this.elements,
    required this.flats,
    required this.current,
    required this.estimate,
    required this.change,
    this.currentPerSqft,
    this.estimatePerSqft,
    this.notes = const [],
  });

  factory BillEstimate.fromJson(Map<String, dynamic> j) {
    final t = j['totals'] as Map<String, dynamic>;
    return BillEstimate(
      month: j['month'] as String,
      monthLabel: j['month_label'] as String? ?? '',
      adjusted: j['adjusted'] as bool? ?? false,
      flatsCount: j['flats_count'] as int? ?? 0,
      totalAreaSqft: (j['total_area_sqft'] as num?)?.toDouble() ?? 0,
      elements: [for (final e in (j['elements'] as List? ?? const [])) EstimateElement.fromJson(e as Map<String, dynamic>)],
      flats: [for (final e in (j['flats'] as List? ?? const [])) EstimateFlat.fromJson(e as Map<String, dynamic>)],
      current: _str(t['current']),
      estimate: _str(t['estimate']),
      change: _str(t['change']),
      currentPerSqft: t['current_per_sqft']?.toString(),
      estimatePerSqft: t['estimate_per_sqft']?.toString(),
      notes: [for (final n in (j['notes'] as List? ?? const [])) n as String],
    );
  }
}

/// One what-if on an element: raised or lowered by [percent], set to the monthly total [targetTotal], or billed at
/// [perSqft] a sq ft (at most one of the three). [byArea] spreads its total (as it stands, or after the percentage or
/// total) over the flats by their areas, so each flat pays its area x the rate; with none of the three it alone is the
/// change: the same society total, shared by area.
class EstimateChange {
  final String element;
  final double? percent;
  final double? targetTotal;
  final double? perSqft;
  final bool byArea;
  const EstimateChange(this.element, {this.percent, this.targetTotal, this.perSqft, this.byArea = false});

  Map<String, dynamic> toJson() => {
        'element': element,
        if (percent != null) 'percent': percent,
        if (targetTotal != null) 'target_total': targetTotal,
        if (perSqft != null) 'per_sqft': perSqft,
        if (byArea) 'by_area': true,
      };
}

// ── Budget planner ───────────────────────────────────────────────────────────

/// The three periods a plan reports, with their words.
const planPeriods = <(String, String)>[('monthly', 'Monthly'), ('quarterly', 'Quarterly'), ('yearly', 'Yearly')];

/// How many months each period is, to scale a monthly figure.
const planPeriodMonths = <String, int>{'monthly': 1, 'quarterly': 3, 'yearly': 12};

/// One line of the plan: what an element or common area costs the society, per [period] (month | quarter | year), and
/// how it is shared ([split]: area | equal).
class PlanLineInput {
  final String name;
  final double amount;
  final String split;
  final String period;
  const PlanLineInput(this.name, this.amount, {this.split = 'area', this.period = 'month'});

  Map<String, dynamic> toJson() => {'name': name, 'amount': amount, 'split': split, 'period': period};
}

Map<String, String> _periodMap(Object? v, String fallback) {
  final m = (v as Map?)?.cast<String, dynamic>() ?? const {};
  return {for (final (k, _) in planPeriods) k: _str(m[k] ?? fallback)};
}

class PlanLine {
  final String name;
  final String amount; // as typed, per [period]
  final String period;
  final String split;
  final String? ratePerSqft;
  final String? perFlat;
  final Map<String, String> byPeriod; // monthly | quarterly | yearly
  const PlanLine({
    required this.name,
    required this.amount,
    this.period = 'month',
    required this.split,
    this.ratePerSqft,
    this.perFlat,
    this.byPeriod = const {},
  });

  factory PlanLine.fromJson(Map<String, dynamic> j) => PlanLine(
        name: j['name'] as String,
        amount: _str(j['amount']),
        period: j['period'] as String? ?? 'month',
        split: j['split'] as String? ?? 'area',
        ratePerSqft: j['rate_per_sqft']?.toString(),
        perFlat: j['per_flat']?.toString(),
        byPeriod: _periodMap(j['by_period'], j['amount']?.toString() ?? '0'),
      );
}

class PlanShare {
  final String name;
  final String amount;
  const PlanShare(this.name, this.amount);
}

/// One flat's figures for one period: its total, its rate per sq ft, its share of each line, and (when compared) what
/// the charge heads would bill it for the same period.
class PlanFlatPeriod {
  final String total;
  final String? perSqft;
  final List<PlanShare> shares;
  final String? current;
  final String? change;
  const PlanFlatPeriod({required this.total, this.perSqft, required this.shares, this.current, this.change});

  factory PlanFlatPeriod.fromJson(Map<String, dynamic> j) => PlanFlatPeriod(
        total: _str(j['total']),
        perSqft: j['per_sqft']?.toString(),
        shares: [
          for (final s in (j['shares'] as List? ?? const [])) PlanShare((s as Map)['name'] as String, _str(s['amount']))
        ],
        current: j['current']?.toString(),
        change: j['change']?.toString(),
      );
}

/// What one flat would pay under the plan: monthly, quarterly and yearly.
class PlanFlat {
  final String flatLabel;
  final double? areaSqft;
  final Map<String, PlanFlatPeriod> byPeriod;
  const PlanFlat({required this.flatLabel, this.areaSqft, required this.byPeriod});

  factory PlanFlat.fromJson(Map<String, dynamic> j) {
    final monthly = PlanFlatPeriod.fromJson(j);
    final by = (j['by_period'] as Map?)?.cast<String, dynamic>();
    return PlanFlat(
      flatLabel: j['flat_label'] as String? ?? '',
      areaSqft: (j['area_sqft'] as num?)?.toDouble(),
      // an older server sends the monthly figures only
      byPeriod: {
        for (final (k, _) in planPeriods)
          k: by?[k] is Map ? PlanFlatPeriod.fromJson((by![k] as Map).cast<String, dynamic>()) : monthly,
      },
    );
  }

  PlanFlatPeriod of(String period) => byPeriod[period] ?? byPeriod['monthly']!;
  String get wing => flatLabel.contains(' / ') ? flatLabel.substring(0, flatLabel.lastIndexOf(' / ')) : '';
  String get number => flatLabel.contains(' / ') ? flatLabel.substring(flatLabel.lastIndexOf(' / ') + 3) : flatLabel;
}

/// The society's figures for one period.
class PlanPeriod {
  final String total;
  final String? ratePerSqft; // the lines shared by area
  final String perFlatEqual; // the lines shared equally
  final String? averagePerSqft;
  final String collected; // what the flats would pay together
  final String shortfall; // total less collected (more than the budget when negative)
  const PlanPeriod({
    required this.total,
    this.ratePerSqft,
    required this.perFlatEqual,
    this.averagePerSqft,
    required this.collected,
    required this.shortfall,
  });

  factory PlanPeriod.fromJson(Map<String, dynamic> j) => PlanPeriod(
        total: _str(j['total']),
        ratePerSqft: j['rate_per_sqft']?.toString(),
        perFlatEqual: _str(j['per_flat_equal']),
        averagePerSqft: j['average_per_sqft']?.toString(),
        collected: _str(j['collected']),
        shortfall: _str(j['shortfall']),
      );
}

class BillPlan {
  final List<PlanLine> lines;
  final Map<String, PlanPeriod> periods; // monthly | quarterly | yearly
  final double areaTotalSqft;
  final String areaSource; // flats | typed
  final double flatsAreaSqft;
  final int flatsCount;
  final List<PlanFlat> flats;
  final bool compared;
  final String? monthLabel;
  final String? currentTotal; // monthly
  final List<String> notes;

  const BillPlan({
    required this.lines,
    required this.periods,
    required this.areaTotalSqft,
    this.areaSource = 'flats',
    this.flatsAreaSqft = 0,
    required this.flatsCount,
    required this.flats,
    required this.compared,
    this.monthLabel,
    this.currentTotal,
    this.notes = const [],
  });

  factory BillPlan.fromJson(Map<String, dynamic> j) {
    final t = j['totals'] as Map<String, dynamic>?;
    final monthly = PlanPeriod.fromJson({
      'total': j['total'],
      'rate_per_sqft': j['rate_per_sqft'],
      'per_flat_equal': j['per_flat_equal'],
      'average_per_sqft': j['average_per_sqft'],
      'collected': j['collected'] ?? j['total'],
      'shortfall': '0',
    });
    final per = (j['periods'] as Map?)?.cast<String, dynamic>();
    return BillPlan(
      lines: [for (final e in (j['lines'] as List? ?? const [])) PlanLine.fromJson(e as Map<String, dynamic>)],
      periods: {
        for (final (k, _) in planPeriods)
          k: per?[k] is Map ? PlanPeriod.fromJson((per![k] as Map).cast<String, dynamic>()) : monthly,
      },
      areaTotalSqft: (j['area_total_sqft'] as num?)?.toDouble() ?? 0,
      areaSource: j['area_source'] as String? ?? 'flats',
      flatsAreaSqft: (j['flats_area_sqft'] as num?)?.toDouble() ?? (j['area_total_sqft'] as num?)?.toDouble() ?? 0,
      flatsCount: j['flats_count'] as int? ?? 0,
      flats: [for (final e in (j['flats'] as List? ?? const [])) PlanFlat.fromJson(e as Map<String, dynamic>)],
      compared: j['compared'] as bool? ?? false,
      monthLabel: j['month_label'] as String?,
      currentTotal: t?['current']?.toString(),
      notes: [for (final n in (j['notes'] as List? ?? const [])) n as String],
    );
  }

  PlanPeriod of(String period) => periods[period] ?? periods['monthly']!;
}

String _isoDay(DateTime d) =>
    '${d.year}-${d.month.toString().padLeft(2, '0')}-${d.day.toString().padLeft(2, '0')}';

class MaintenanceBillingApi {
  final Dio _dio;
  MaintenanceBillingApi({Dio? dio}) : _dio = dio ?? ApiClient.instance;

  List<T> _list<T>(Object? data, T Function(Map<String, dynamic>) f) =>
      [for (final e in data as List) f(e as Map<String, dynamic>)];

  Future<List<ChargeHead>> listChargeHeads(String societyId) async =>
      _list((await _dio.get('/billing/charges/$societyId')).data, ChargeHead.fromJson);

  Future<ChargeHead> createChargeHead({
    required String societyId,
    String? elementId,
    required String chargeType,
    String? categoryId,
    required String name,
    required String amount,
    required String basis,
    required bool isServiceCharge,
    required bool gstApplicable,
    String taxPercent = '0',
    bool autoFromExpenses = false,
    int expenseMonths = 12,
    String expenseMode = 'trailing',
    String? twoWheelerRate,
    String? parkingZoneId,
    DateTime? effectiveFrom,
    DateTime? effectiveTo,
    String? creditLedgerId,
  }) async {
    final r = await _dio.post('/billing/charges', data: {
      'society_id': societyId,
      if (elementId != null) 'element_id': elementId,
      'charge_type': chargeType,
      if (categoryId != null) 'category_id': categoryId,
      'name': name,
      'default_amount': amount,
      'basis': basis,
      'is_service_charge': isServiceCharge,
      'gst_applicable': gstApplicable,
      'tax_percent': taxPercent,
      'auto_from_expenses': autoFromExpenses,
      'expense_months': expenseMonths,
      'expense_mode': expenseMode,
      if (twoWheelerRate != null) 'two_wheeler_rate': twoWheelerRate,
      if (parkingZoneId != null) 'parking_zone_id': parkingZoneId,
      if (effectiveFrom != null) 'effective_from': apiDate(effectiveFrom),
      if (effectiveTo != null) 'effective_to': apiDate(effectiveTo),
      if (creditLedgerId != null) 'credit_ledger_id': creditLedgerId,
    });
    return ChargeHead.fromJson(r.data as Map<String, dynamic>);
  }

  /// Suggested charge-head amounts from what the last [months] cost on the
  /// expense ledgers linked to each element.
  Future<BudgetSuggestions> budgetSuggestions(String societyId, {int months = 12}) async {
    final r = await _dio.get('/billing/charges/$societyId/budget-suggestions',
        queryParameters: {'months': months});
    return BudgetSuggestions.fromJson(r.data as Map<String, dynamic>);
  }

  /// Put the chosen heads on "actual expenses of each billing cycle"; the ones that cannot say why.
  /// [elementIds] are elements with spend but no head: one is made for each (or its head switched).
  Future<BillActualResult> billActualExpenses(String societyId, List<String> chargeIds,
      {List<String> elementIds = const []}) async {
    final r = await _dio.post('/billing/charges/$societyId/bill-actual-expenses',
        data: {'charge_ids': chargeIds, 'element_ids': elementIds});
    return BillActualResult.fromJson(r.data as Map<String, dynamic>);
  }

  /// Approve every payment waiting for approval (the caller's own wait for another approver when there is one).
  /// Returns (approved, left for another approver).
  Future<({int approved, int leftForAnother})> approvePendingPayments(String societyId,
      {DateTime? from, DateTime? to}) async {
    String d(DateTime x) => '${x.year.toString().padLeft(4, '0')}-${x.month.toString().padLeft(2, '0')}-${x.day.toString().padLeft(2, '0')}';
    final r = await _dio.post('/accounts/vouchers/$societyId/approve-pending',
        data: {if (from != null) 'date_from': d(from), if (to != null) 'date_to': d(to)});
    final m = r.data as Map<String, dynamic>;
    return (approved: m['approved'] as int? ?? 0, leftForAnother: m['left_for_another_approver'] as int? ?? 0);
  }

  Future<ChargeHead> updateChargeHead(String id, Map<String, dynamic> changes) async {
    final r = await _dio.patch('/billing/charges/$id', data: changes);
    return ChargeHead.fromJson(r.data as Map<String, dynamic>);
  }

  Future<List<MaintenanceElement>> listElements(String societyId, {bool includeInactive = false}) async =>
      _list(
        (await _dio.get('/billing/elements/$societyId',
                queryParameters: {'include_inactive': includeInactive}))
            .data,
        MaintenanceElement.fromJson,
      );

  /// Adds the standard elements and ledgers the society is missing and links every standard expense ledger that has
  /// no link yet. Returns the links made as (ledger, element) and how many were already linked.
  Future<({List<(String, String)> linked, int alreadyLinked})> applyStandardLinks(String societyId) async {
    final r = await _dio.post('/billing/elements/$societyId/apply-standard-links');
    final j = r.data as Map<String, dynamic>;
    final linked = [
      for (final l in (j['linked'] as List? ?? const []))
        ((l as Map<String, dynamic>)['ledger'] as String, l['element'] as String),
    ];
    return (linked: linked, alreadyLinked: (j['already_linked'] as num?)?.toInt() ?? 0);
  }

  Future<List<HeadSyncRow>> headSyncPreview(String societyId) async {
    final r = await _dio.get('/billing/elements/$societyId/head-sync');
    return [for (final e in ((r.data as Map<String, dynamic>)['differences'] as List? ?? const []))
      HeadSyncRow.fromJson(e as Map<String, dynamic>)];
  }

  /// Copy each element's default basis and amount onto the chosen charge heads (future bills only). Returns how many
  /// were changed and the reasons for the ones left alone.
  Future<({int changed, List<String> skipped})> applyHeadSync(String societyId, List<String> headIds) async {
    final r = await _dio.post('/billing/elements/$societyId/head-sync', data: {'head_ids': headIds});
    final j = r.data as Map<String, dynamic>;
    return (
      changed: (j['changed'] as List? ?? const []).length,
      skipped: [for (final e in (j['skipped'] as List? ?? const [])) '${(e as Map)['name']}: ${e['reason']}'],
    );
  }

  /// Read a maintenance sheet (CSV / Excel) and work out what it would do to the charge heads; with [apply] make the
  /// changes. The file is read again by the server on apply, so what is applied is what the preview showed.
  Future<SheetImportResult> importSheet(String societyId, Uint8List bytes, String fileName, {bool apply = false}) async {
    final form = FormData.fromMap({'sheet': MultipartFile.fromBytes(bytes, filename: fileName)});
    final r = await _dio.post('/billing/elements/$societyId/sheet-import',
        data: form, queryParameters: {'apply': apply});
    return SheetImportResult.fromJson(r.data as Map<String, dynamic>);
  }

  Future<List<MaintenanceCategory>> listCategories(String societyId) async => _list(
        (await _dio.get('/billing/categories/$societyId', queryParameters: {'include_inactive': true})).data,
        MaintenanceCategory.fromJson,
      );

  Future<MaintenanceCategory> createCategory(String societyId, String name, String behavesLike) async {
    final r = await _dio.post('/billing/categories',
        data: {'society_id': societyId, 'name': name, 'behaves_like': behavesLike});
    return MaintenanceCategory.fromJson(r.data as Map<String, dynamic>);
  }

  Future<void> updateCategory(String id, Map<String, dynamic> changes) async {
    await _dio.patch('/billing/categories/$id', data: changes);
  }

  Future<MaintenanceElement> createElement(String societyId, Map<String, dynamic> fields) async {
    final r = await _dio.post('/billing/elements', data: {'society_id': societyId, ...fields});
    return MaintenanceElement.fromJson(r.data as Map<String, dynamic>);
  }

  Future<List<CreditLedger>> creditLedgers(String societyId) async =>
      _list((await _dio.get('/billing/credit-ledgers/$societyId')).data, CreditLedger.fromJson);

  Future<MaintenanceElement> updateElement(String id, Map<String, dynamic> changes) async {
    final r = await _dio.patch('/billing/elements/$id', data: changes);
    return MaintenanceElement.fromJson(r.data as Map<String, dynamic>);
  }

  /// Bulk-creates charge heads from elements; items are (elementId, amount
  /// or null for the element's default). Elements already in use are skipped.
  Future<List<ChargeHead>> createChargesFromElements(
      String societyId, List<(String, String?)> items) async {
    final r = await _dio.post('/billing/charges/from-elements', data: {
      'society_id': societyId,
      'items': [
        for (final (id, amount) in items) {'element_id': id, if (amount != null) 'amount': amount}
      ],
    });
    return _list(r.data, ChargeHead.fromJson);
  }

  Future<MaintenanceRules> getRules(String societyId) async {
    final r = await _dio.get('/billing/maintenance-settings/$societyId');
    return MaintenanceRules.fromJson(r.data as Map<String, dynamic>);
  }

  Future<MaintenanceRules> updateRules(String societyId, Map<String, dynamic> changes) async {
    final r = await _dio.put('/billing/maintenance-settings/$societyId', data: changes);
    return MaintenanceRules.fromJson(r.data as Map<String, dynamic>);
  }

  /// Why each bill of the cycle that still owes something is not paid.
  Future<PaymentCheck> paymentCheck(String cycleId) async {
    final r = await _dio.get('/billing/cycles/$cycleId/payment-check');
    return PaymentCheck.fromJson(r.data as Map<String, dynamic>);
  }

  Future<CyclePreview> previewCycle(String cycleId) async {
    // The whole society is worked out here: give it time rather than timing out and asking again
    final r = await _dio.get('/billing/cycles/$cycleId/preview', options: _longRunning);
    return CyclePreview.fromJson(r.data as Map<String, dynamic>);
  }

  Future<ParkingSetup> getParkingSetup(String societyId) async =>
      ParkingSetup.fromJson((await _dio.get('/billing/parking-setup/$societyId')).data as Map<String, dynamic>);

  Future<ParkingSetup> saveParkingSetup(String societyId, Map<String, dynamic> body) async =>
      ParkingSetup.fromJson((await _dio.put('/billing/parking-setup/$societyId', data: body)).data as Map<String, dynamic>);

  Future<TowerParkingPreview> towerParkingPreview(String cycleId) async {
    // The whole society is worked out here: give it time rather than timing out and asking again
    final r = await _dio.get('/billing/cycles/$cycleId/tower-parking-preview', options: _longRunning);
    return TowerParkingPreview.fromJson(r.data as Map<String, dynamic>);
  }

  Future<List<BillingCycle>> listCycles(String societyId) async =>
      _list((await _dio.get('/billing/cycles/$societyId')).data, BillingCycle.fromJson);

  Future<BillingCycle> getCycle(String cycleId) async {
    final r = await _dio.get('/billing/cycles/detail/$cycleId');
    return BillingCycle.fromJson(r.data as Map<String, dynamic>);
  }

  Future<BillingCycle> createCycle({
    required String societyId,
    required String name,
    required DateTime start,
    required DateTime end,
    required DateTime dueDate,
    String frequency = 'monthly',
  }) async {
    String d(DateTime v) => v.toIso8601String().split('T').first;
    final r = await _dio.post('/billing/cycles', data: {
      'society_id': societyId,
      'name': name,
      'cycle_start': d(start),
      'cycle_end': d(end),
      'due_date': d(dueDate),
      'frequency': frequency,
    });
    return BillingCycle.fromJson(r.data as Map<String, dynamic>);
  }

  /// Corrects a cycle's due date; the bills of the cycle follow.
  /// Correct a cycle's name and/or period. The bills' periods move with it (see the server). Returns the cycle and how
  /// many bills moved.
  Future<({BillingCycle cycle, int billsMoved})> updateCycle(String cycleId,
      {String? name, DateTime? cycleStart, DateTime? cycleEnd}) async {
    String day(DateTime d) => d.toIso8601String().split('T').first;
    final r = await _dio.patch('/billing/cycles/$cycleId', data: {
      if (name != null) 'name': name,
      if (cycleStart != null) 'cycle_start': day(cycleStart),
      if (cycleEnd != null) 'cycle_end': day(cycleEnd),
    });
    final j = r.data as Map<String, dynamic>;
    return (cycle: BillingCycle.fromJson(j), billsMoved: (j['bills_period_moved'] as num?)?.toInt() ?? 0);
  }

  Future<BillingCycle> setCycleDueDate(String cycleId, DateTime dueDate) async {
    final r = await _dio.patch('/billing/cycles/$cycleId/due-date',
        data: {'due_date': dueDate.toIso8601String().split('T').first});
    return BillingCycle.fromJson(r.data as Map<String, dynamic>);
  }

  /// Making or issuing every bill of a society takes longer than the 15 seconds an ordinary request is given.
  static final _longRunning = Options(receiveTimeout: const Duration(minutes: 3));

  /// Next month's (or [month]'s, as "2026-12") bills flat by flat and element by element, with the what-if [changes].
  /// Nothing is saved.
  Future<BillEstimate> estimateBills(String societyId, {String? month, List<EstimateChange> changes = const []}) async {
    final r = await _dio.post('/billing/estimate', data: {
      'society_id': societyId,
      if (month != null) 'month': month,
      'adjustments': [for (final c in changes) c.toJson()],
    });
    return BillEstimate.fromJson(r.data as Map<String, dynamic>);
  }

  /// The budget planner: [lines] shared over the flats by area (or equally): total, rate per sq ft and each flat's
  /// share, beside what the charge heads would bill it now when [compare]. Nothing is saved.
  /// [totalAreaSqft]: the society's total area when typed (otherwise the flats' areas are added up).
  Future<BillPlan> planMaintenance(String societyId, List<PlanLineInput> lines,
      {bool compare = true, double? totalAreaSqft}) async {
    final r = await _dio.post('/billing/estimate/plan', data: {
      'society_id': societyId,
      'compare': compare,
      if (totalAreaSqft != null) 'total_area_sqft': totalAreaSqft,
      'lines': [for (final l in lines) l.toJson()],
    });
    return BillPlan.fromJson(r.data as Map<String, dynamic>);
  }

  /// [chargeInterest] false: the arrears come forward but no interest is charged on them (asked of the person first).
  Future<int> generateBills(String cycleId, {bool chargeInterest = true, DateTime? billDate}) async {
    final r = await _dio.post('/billing/cycles/$cycleId/generate-bills',
        queryParameters: {'charge_interest': chargeInterest, if (billDate != null) 'bill_date': _isoDay(billDate)},
        options: _longRunning);
    return (r.data as Map<String, dynamic>)['bills_generated'] as int;
  }

  /// The bills of chosen flats only; a flat that already has a bill in the cycle is refused by the server.
  Future<int> generateSelected(String cycleId, List<String> flatIds,
      {bool chargeInterest = true, DateTime? billDate}) async {
    final r = await _dio.post('/billing/cycles/$cycleId/generate-selected',
        data: {'flat_ids': flatIds, if (billDate != null) 'bill_date': _isoDay(billDate)}, queryParameters: {'charge_interest': chargeInterest}, options: _longRunning);
    return (r.data as Map<String, dynamic>)['bills_generated'] as int;
  }

  /// Deletes the cycle's bills that were never issued or paid; the cycle stays. Returns how many went.
  Future<int> deleteBills(String cycleId) async {
    final r = await _dio.post('/billing/cycles/$cycleId/delete-bills', options: _longRunning);
    return ((r.data as Map<String, dynamic>)['bills_removed'] as num?)?.toInt() ?? 0;
  }

  /// Deletes the cycle's unissued (and cancelled) bills and makes them again from today's charges, rules and
  /// expenses; bills that are issued or paid stay, and the server refuses when none can be replaced. Returns how many
  /// bills were made.
  /// Delete a cycle that has not been billed (nothing issued), with any bills made for it. Returns how many bills
  /// went with it.
  Future<int> deleteCycle(String cycleId) async {
    final r = await _dio.delete('/billing/cycles/$cycleId', options: _longRunning);
    return (r.data['bills_removed'] as num?)?.toInt() ?? 0;
  }

  Future<int> regenerateBills(String cycleId, {bool chargeInterest = true, DateTime? billDate}) async {
    final r = await _dio.post('/billing/cycles/$cycleId/regenerate-bills',
        queryParameters: {'charge_interest': chargeInterest, if (billDate != null) 'bill_date': _isoDay(billDate)},
        options: _longRunning);
    return (r.data as Map<String, dynamic>)['bills_generated'] as int;
  }

  Future<int> issueAll(String cycleId, {String? wingId}) async {
    final r = await _dio.post('/billing/cycles/$cycleId/issue-all',
        queryParameters: {if (wingId != null) 'wing_id': wingId}, options: _longRunning);
    final data = r.data as Map<String, dynamic>;
    // A run that stopped part-way is reported, never shown as a success; the bills already issued stay issued.
    if (data['complete'] == false) {
      throw Exception(data['message'] as String? ?? 'Issue All did not finish. Run it again for the remaining bills.');
    }
    return data['bills_issued'] as int;
  }

  Future<List<MaintenanceBill>> cycleBills(String cycleId) async =>
      _list((await _dio.get('/billing/cycles/$cycleId/bills')).data, MaintenanceBill.fromJson);

  Future<MaintenanceBill> getBill(String billId) async {
    final r = await _dio.get('/billing/bills/$billId');
    return MaintenanceBill.fromJson(r.data as Map<String, dynamic>);
  }

  Future<MaintenanceBill> issueBill(String billId) async {
    final r = await _dio.post('/billing/bills/$billId/issue');
    return MaintenanceBill.fromJson(r.data as Map<String, dynamic>);
  }

  Future<MaintenanceBill> cancelBill(String billId, String reason) async {
    final r = await _dio.post('/billing/bills/$billId/cancel', data: {'reason': reason});
    return MaintenanceBill.fromJson(r.data as Map<String, dynamic>);
  }

  /// Every bill of a cycle in one PDF, flat by flat (cancelled bills left out).
  /// Every bill of a cycle is drawn by the server while the request waits, which for a whole society takes longer than
  /// the app's usual time limit.
  static const _allBillsTimeout = Duration(minutes: 5);

  /// Never tried again by itself: the server draws every bill afresh each time, so retries pile the same heavy work
  /// on it while the first is still running.
  static Options _allBills() => Options(
      responseType: ResponseType.bytes,
      receiveTimeout: _allBillsTimeout,
      extra: {RetryInterceptor.skip: true});

  /// [withReceipts] false leaves out the each flat's last receipt.
  Future<Uint8List> cycleBillsPdf(String cycleId, {bool withReceipts = true}) async {
    final r = await _dio.get<List<int>>(
      '/billing/cycles/$cycleId/bills.pdf',
      queryParameters: {if (!withReceipts) 'with_receipts': false},
      options: _allBills(),
    );
    return Uint8List.fromList(r.data!);
  }

  /// The cycle's bills as an Excel sheet: flat, resident, total, paid and outstanding.
  Future<Uint8List> cycleBillsExcel(String cycleId) async {
    final r = await _dio.get<List<int>>(
      '/billing/cycles/$cycleId/bills.xlsx',
      options: Options(responseType: ResponseType.bytes),
    );
    return Uint8List.fromList(r.data!);
  }

  /// Every bill of a cycle as its own PDF in one ZIP, each named Wing_Flat_Cycle.pdf (cancelled bills left out).
  Future<Uint8List> cycleBillsZip(String cycleId, {bool withReceipts = true}) async {
    final r = await _dio.get<List<int>>(
      '/billing/cycles/$cycleId/bills.zip',
      queryParameters: {if (!withReceipts) 'with_receipts': false},
      options: _allBills(),
    );
    return Uint8List.fromList(r.data!);
  }

  Future<Uint8List> billPdf(String billId, {bool withReceipts = true}) async {
    final r = await _dio.get<List<int>>(
      '/billing/bills/$billId/pdf',
      queryParameters: {if (!withReceipts) 'with_receipts': false},
      options: Options(responseType: ResponseType.bytes),
    );
    return Uint8List.fromList(r.data!);
  }

  /// A payment's receipt — its own document, for payments on a bill or on
  /// account (receipts are never printed on the bill).
  Future<Uint8List> receiptPdf(String receiptNumber) async {
    final r = await _dio.get<List<int>>(
      '/billing/receipts/${Uri.encodeComponent(receiptNumber)}/pdf',
      options: Options(responseType: ResponseType.bytes),
    );
    return Uint8List.fromList(r.data!);
  }

  Future<MyBillsSummary> myBills({String? flatId}) async {
    final r = await _dio.get('/billing/bills/me', queryParameters: {if (flatId != null) 'flat_id': flatId});
    return MyBillsSummary.fromJson(r.data as Map<String, dynamic>);
  }

  /// GET /billing/bills/me/ledger: the caller's own flats only; the server refuses any other flat.
  Future<MyLedger> myLedger({String? flatId}) async {
    final r = await _dio.get('/billing/bills/me/ledger', queryParameters: {if (flatId != null) 'flat_id': flatId});
    return MyLedger.fromJson(r.data as Map<String, dynamic>);
  }

  Future<List<FlatCharge>> listFlatCharges(String societyId, {String? status}) async => _list(
        (await _dio.get('/billing/flat-charges/society/$societyId',
                queryParameters: {if (status != null) 'status': status, 'limit': 500}))
            .data,
        FlatCharge.fromJson,
      );

  /// Each let-out flat and why its latest bill has, or has no, non-occupancy charge.
  Future<Map<String, dynamic>> nonOccupancyCheck(String societyId) async =>
      Map<String, dynamic>.from((await _dio.get('/billing/noc-check/society/$societyId')).data as Map);

  Future<List<FlatCharge>> flatChargesOfFlat(String flatId) async =>
      _list((await _dio.get('/billing/flat-charges/flat/$flatId')).data, FlatCharge.fromJson);

  Future<FlatCharge> createFlatCharge({
    required String societyId,
    required String flatId,
    required String kind,
    required String title,
    String? reason,
    required String amount,
    bool gstApplicable = false,
    required DateTime effectiveDate,
    bool recurring = false,
    DateTime? endDate,
    String? creditLedgerId,
  }) async {
    final r = await _dio.post('/billing/flat-charges', data: {
      'society_id': societyId,
      if (creditLedgerId != null) 'credit_ledger_id': creditLedgerId,
      'flat_id': flatId,
      'kind': kind,
      'title': title,
      if (reason != null && reason.isNotEmpty) 'reason': reason,
      'amount': amount,
      'gst_applicable': gstApplicable,
      'effective_date': DateFormat('yyyy-MM-dd').format(effectiveDate),
      'recurring': recurring,
      if (recurring && endDate != null) 'end_date': DateFormat('yyyy-MM-dd').format(endDate),
    });
    return FlatCharge.fromJson(r.data as Map<String, dynamic>);
  }

  /// The same fine or extra charge on many flats: [flatIds], or every rented (tenant occupied) flat when [rented].
  /// [dryRun] only reports what would be added: {flats, created, skipped, flat_labels, skipped_flats}.
  Future<Map<String, dynamic>> createFlatChargesBulk({
    required String societyId,
    List<String>? flatIds,
    bool rented = false,
    required String kind,
    required String title,
    String? reason,
    required String amount,
    bool gstApplicable = false,
    required DateTime effectiveDate,
    bool recurring = false,
    DateTime? endDate,
    String? creditLedgerId,
    bool dryRun = false,
  }) async {
    final r = await _dio.post('/billing/flat-charges/bulk', data: {
      'society_id': societyId,
      if (creditLedgerId != null) 'credit_ledger_id': creditLedgerId,
      if (!rented) 'flat_ids': flatIds,
      'rented': rented,
      'kind': kind,
      'title': title,
      if (reason != null && reason.isNotEmpty) 'reason': reason,
      'amount': amount,
      'gst_applicable': gstApplicable,
      'effective_date': DateFormat('yyyy-MM-dd').format(effectiveDate),
      'recurring': recurring,
      if (recurring && endDate != null) 'end_date': DateFormat('yyyy-MM-dd').format(endDate),
      'dry_run': dryRun,
    });
    return Map<String, dynamic>.from(r.data as Map);
  }

  /// The whole charge as it should now read; the flat and the kind stay.
  Future<FlatCharge> updateFlatCharge(
    String id, {
    required String title,
    String? reason,
    required String amount,
    required bool gstApplicable,
    required DateTime effectiveDate,
    required bool recurring,
    DateTime? endDate,
    String? creditLedgerId,
  }) async {
    final r = await _dio.put('/billing/flat-charges/$id', data: {
      'title': title,
      'reason': reason,
      'amount': amount,
      'gst_applicable': gstApplicable,
      'effective_date': DateFormat('yyyy-MM-dd').format(effectiveDate),
      'recurring': recurring,
      'end_date': recurring && endDate != null ? DateFormat('yyyy-MM-dd').format(endDate) : null,
      'credit_ledger_id': creditLedgerId,
    });
    return FlatCharge.fromJson(r.data as Map<String, dynamic>);
  }

  Future<FlatCharge> setFlatChargeLedger(String id, String ledgerId) async {
    final r = await _dio.post('/billing/flat-charges/$id/ledger', data: {'credit_ledger_id': ledgerId});
    return FlatCharge.fromJson(r.data as Map<String, dynamic>);
  }

  Future<FlatCharge> cancelFlatCharge(String id, String reason) async {
    final r = await _dio.post('/billing/flat-charges/$id/cancel', data: {'reason': reason});
    return FlatCharge.fromJson(r.data as Map<String, dynamic>);
  }

  Future<List<InterestWaiver>> listInterestWaivers(String societyId, {String status = 'active'}) async => _list(
        (await _dio.get('/billing/interest-waivers/society/$societyId', queryParameters: {'status': status})).data,
        InterestWaiver.fromJson,
      );

  Future<InterestWaiver> createInterestWaiver({
    required String societyId,
    required String flatId,
    required String mode,
    String? ratePct,
    required DateTime from,
    DateTime? to,
    required String reason,
  }) async {
    final fmt = DateFormat('yyyy-MM-dd');
    final r = await _dio.post('/billing/interest-waivers', data: {
      'society_id': societyId,
      'flat_id': flatId,
      'mode': mode,
      if (mode == 'rate' && ratePct != null) 'rate_pct': ratePct,
      'from_date': fmt.format(from),
      if (to != null) 'to_date': fmt.format(to),
      'reason': reason,
    });
    return InterestWaiver.fromJson(r.data as Map<String, dynamic>);
  }

  Future<InterestWaiver> cancelInterestWaiver(String id, String reason) async {
    final r = await _dio.post('/billing/interest-waivers/$id/cancel', data: {'reason': reason});
    return InterestWaiver.fromJson(r.data as Map<String, dynamic>);
  }

  Future<List<CreditNote>> listCreditNotes(String societyId) async =>
      _list((await _dio.get('/billing/credit-notes/society/$societyId')).data, CreditNote.fromJson);

  /// The charges billed to the flat, and how much of each can still be credited.
  Future<List<CreditableCharge>> creditableCharges(String societyId, String flatId) async => _list(
        (await _dio.get('/billing/credit-notes/society/$societyId/creditable', queryParameters: {'flat_id': flatId})).data,
        CreditableCharge.fromJson,
      );

  Future<CreditNote> createCreditNote({
    required String societyId,
    required String flatId,
    required CreditableCharge charge,
    required String amount,
    required String reason,
    String? billReference,
  }) async {
    final r = await _dio.post('/billing/credit-notes', data: {
      'society_id': societyId,
      'flat_id': flatId,
      'head': charge.head,
      'ledger_id': charge.ledgerId,
      'amount': amount,
      'reason': reason,
      if ((billReference ?? '').isNotEmpty) 'bill_reference': billReference,
    });
    return CreditNote.fromJson(r.data as Map<String, dynamic>);
  }

  Future<void> approveCreditNote(String id) => _dio.post('/billing/credit-notes/$id/approve');

  Future<void> rejectCreditNote(String id, String reason) =>
      _dio.post('/billing/credit-notes/$id/reject', data: {'reason': reason});

  Future<void> cancelCreditNote(String id, String reason) =>
      _dio.post('/billing/credit-notes/$id/cancel', data: {'reason': reason});
}

/// A credit to one flat against a charge already billed to it. Nothing changes until a second person approves it.
class CreditNote {
  final String id, number, flatLabel, head, amount, remaining, reason, status;
  final String? billReference, createdBy, decidedBy, closeReason, approveBlocked;
  final bool canApprove;
  final List<({String invoiceNumber, String amount})> adjustments;

  CreditNote.fromJson(Map<String, dynamic> j)
      : id = j['id'] as String,
        number = j['number'] as String,
        flatLabel = '${j['wing_name'] ?? ''} / ${j['flat_number'] ?? ''}',
        head = j['head'] as String,
        amount = _str(j['amount']),
        remaining = _str(j['remaining']),
        reason = j['reason'] as String,
        status = j['status'] as String,
        billReference = j['bill_reference'] as String?,
        createdBy = j['created_by_name'] as String?,
        decidedBy = j['decided_by_name'] as String?,
        closeReason = j['close_reason'] as String?,
        approveBlocked = j['approve_blocked'] as String?,
        canApprove = j['can_approve'] == true,
        adjustments = [
          for (final e in (j['adjustments'] as List? ?? const []))
            (invoiceNumber: (e as Map)['invoice_number'] as String, amount: _str(e['amount']))
        ];
}

class CreditableCharge {
  final String head, ledgerId, billed, available;

  CreditableCharge.fromJson(Map<String, dynamic> j)
      : head = j['head'] as String,
        ledgerId = j['ledger_id'] as String,
        billed = _str(j['billed']),
        available = _str(j['available']);
}

/// A concession on the interest charged on one flat's arrears: none at all
/// (`waive`) or a lower rate (`rate`), for the days from [from] to [to].
class InterestWaiver {
  final String id;
  final String flatId;
  final String flatNumber;
  final String? wingName;
  final String mode; // waive | rate
  final String? ratePct;
  final DateTime from;
  final DateTime? to;
  final String reason;
  final String status; // active | cancelled

  const InterestWaiver({
    required this.id,
    required this.flatId,
    required this.flatNumber,
    this.wingName,
    required this.mode,
    this.ratePct,
    required this.from,
    this.to,
    required this.reason,
    this.status = 'active',
  });

  String get flatLabel => wingName == null || wingName!.isEmpty ? flatNumber : '$wingName / $flatNumber';

  String get title => mode == 'waive' ? 'No interest' : 'Interest at ${_trimRate(ratePct ?? '0')}% a year';

  static String _trimRate(String v) {
    final n = double.tryParse(v);
    return n == null ? v : (n == n.roundToDouble() ? n.toStringAsFixed(0) : n.toString());
  }

  factory InterestWaiver.fromJson(Map<String, dynamic> j) => InterestWaiver(
        id: j['id'] as String,
        flatId: j['flat_id'] as String,
        flatNumber: j['flat_number'] as String? ?? '',
        wingName: j['wing_name'] as String?,
        mode: j['mode'] as String? ?? 'waive',
        ratePct: j['rate_pct'] as String?,
        from: DateTime.parse(j['from_date'] as String),
        to: j['to_date'] == null ? null : DateTime.parse(j['to_date'] as String),
        reason: j['reason'] as String? ?? '',
        status: j['status'] as String? ?? 'active',
      );
}
