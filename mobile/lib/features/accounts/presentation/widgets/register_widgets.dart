import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:ar_society_app/core/theme/app_theme.dart';
import 'package:ar_society_app/features/accounts/data/accounts_api.dart'
    show financialYearBounds, financialYearOf, financialYearStart, formatAccountsDate, formatInr, kVoucherScopes;
import 'package:ar_society_app/features/accounts/presentation/providers/accounts_providers.dart' show financialYearsProvider;
import 'package:ar_society_app/features/auth/presentation/providers/auth_provider.dart' show currentUserProvider;
import 'package:ar_society_app/shared/widgets/app_widgets.dart' show AppFilterPill;

/// The period every report and register shows: one financial year (1 April to 31 March), or - when the accountant
/// needs it - chosen dates. The choice is shared by all of them (see [registerPeriodProvider]), so picking
/// FY 2025-26 on one screen shows FY 2025-26 on the next.
class RegisterPeriod {
  /// '2026-27'; null means the current financial year.
  final String? fy;
  final DateTimeRange? custom;
  const RegisterPeriod.financialYear([this.fy]) : custom = null;
  const RegisterPeriod.dates(DateTimeRange this.custom) : fy = null;

  static const currentYear = RegisterPeriod.financialYear();

  bool get isCustom => custom != null;

  /// The financial year this period is, as '2026-27'.
  String get fyLabel => fy ?? financialYearOf(DateTime.now());

  /// Whether this is the financial year we are in now (its end is still ahead).
  bool get isCurrentYear => !isCustom && fyLabel == financialYearOf(DateTime.now());

  /// (from, to): the whole financial year, or the chosen dates.
  (DateTime?, DateTime?) get range {
    final c = custom;
    if (c != null) return (c.start, c.end);
    final (start, end) = financialYearBounds(fyLabel);
    return (start, end);
  }

  /// The day a point-in-time report (balances, outstanding) is taken as on: the end of a finished year, today for
  /// the year in progress, the last chosen day for custom dates.
  DateTime get asOf {
    final today = DateTime.now();
    final end = range.$2 ?? today;
    return end.isAfter(today) ? DateTime(today.year, today.month, today.day) : end;
  }

  @override
  bool operator ==(Object other) => other is RegisterPeriod && other.fy == fy && other.custom == custom;

  @override
  int get hashCode => Object.hash(fy, custom);
}

/// The financial year (or dates) every report and register is showing, shared across the accounts screens.
final registerPeriodProvider = StateProvider<RegisterPeriod>((_) => RegisterPeriod.currentYear);

/// The financial-year picker at the top of a report or register: choose the year and the screen shows that year's
/// figures. "Dates…" is there for the odd range that is not a whole year.
class RegisterPeriodBar extends ConsumerWidget {
  /// Shown instead of the shared choice (a screen opened on a given range, e.g. from a statement); null: the shared one.
  final RegisterPeriod? value;
  /// Called after the user picks a year or dates, so a screen can drop such a range and follow the shared choice.
  final ValueChanged<RegisterPeriod>? onChanged;
  /// false for the statements, which are always a whole financial year.
  final bool allowDates;
  const RegisterPeriodBar({super.key, this.value, this.onChanged, this.allowDates = true});

  Future<void> _pickCustom(BuildContext context, WidgetRef ref, RegisterPeriod value) async {
    final today = DateTime.now();
    final (start, end) = value.range;
    final picked = await showDateRangePicker(
      context: context,
      firstDate: DateTime(2000),
      lastDate: DateTime(today.year + 1, 12, 31),
      initialDateRange: value.custom ?? DateTimeRange(start: start ?? financialYearStart(today), end: end ?? today),
    );
    if (picked != null) _set(ref, RegisterPeriod.dates(picked));
  }

  void _set(WidgetRef ref, RegisterPeriod p) {
    ref.read(registerPeriodProvider.notifier).state = p;
    onChanged?.call(p);
  }

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    // Read the shared year first: inside `??` the nullable left side would make `watch` return a nullable value.
    final RegisterPeriod shared = ref.watch(registerPeriodProvider);
    final RegisterPeriod value = this.value ?? shared;
    final societyId = ref.watch(currentUserProvider)?.societyId;
    final years = societyId == null ? null : ref.watch(financialYearsProvider(societyId)).valueOrNull;
    final current = financialYearOf(DateTime.now());
    // Every year the books cover, newest first; before they load, this year and the one before.
    final options = <(String, String)>[
      if (years != null && years.isNotEmpty)
        for (final y in years)
          (y.fy, 'FY ${y.fy}${y.isCurrent ? ' · current' : y.isClosed ? ' · closed' : ''}')
      else ...[
        (current, 'FY $current · current'),
        (_previous(current), 'FY ${_previous(current)}'),
      ],
    ];
    if (!value.isCustom && !options.any((o) => o.$1 == value.fyLabel)) {
      options.add((value.fyLabel, 'FY ${value.fyLabel}'));
    }
    final (from, to) = value.range;
    return Wrap(spacing: 10, runSpacing: 8, crossAxisAlignment: WrapCrossAlignment.center, children: [
      const Icon(Icons.calendar_month_rounded, size: 18),
      DropdownButton<String>(
        key: const ValueKey('financial-year-picker'),
        value: value.isCustom ? null : value.fyLabel,
        hint: const Text('Financial year'),
        underline: const SizedBox.shrink(),
        items: [for (final (fy, label) in options) DropdownMenuItem(value: fy, child: Text(label))],
        onChanged: (fy) {
          if (fy != null) _set(ref, RegisterPeriod.financialYear(fy));
        },
      ),
      if (from != null && to != null)
        Text('${formatAccountsDate(from)} – ${formatAccountsDate(to)}',
            style: TextStyle(fontSize: 12, color: AppTheme.textSecondary)),
      if (allowDates)
        ChoiceChip(
          key: const ValueKey('financial-year-dates'),
          avatar: const Icon(Icons.date_range_rounded, size: 16),
          label: const Text('Dates…'),
          selected: value.isCustom,
          onSelected: (_) => _pickCustom(context, ref, value),
        ),
    ]);
  }

  static String _previous(String fy) {
    final start = int.parse(fy.substring(0, 4)) - 1;
    return '$start-${((start + 1) % 100).toString().padLeft(2, '0')}';
  }
}

/// [wanted] (the first of a month) kept inside the months the period covers: a finished year opens on its last
/// month, the year in progress on this month, and a month already inside is left alone.
DateTime monthWithinPeriod(RegisterPeriod p, DateTime wanted) {
  final (from, to) = p.range;
  if (from == null || to == null) return wanted;
  final first = DateTime(from.year, from.month), last = DateTime(to.year, to.month);
  if (!wanted.isBefore(first) && !wanted.isAfter(last)) return wanted;
  final now = DateTime(DateTime.now().year, DateTime.now().month);
  return now.isBefore(first) || now.isAfter(last) ? last : now;
}

/// A row of labelled figures in a white card: a register's totals.
class RegisterTotals extends StatelessWidget {
  final List<(String, String)> figures;
  const RegisterTotals({super.key, required this.figures});

  @override
  Widget build(BuildContext context) {
    return Container(
      padding: const EdgeInsets.all(16),
      decoration: BoxDecoration(color: AppTheme.cardBg, borderRadius: BorderRadius.circular(AppTheme.radiusM)),
      child: Wrap(spacing: 28, runSpacing: 12, children: [
        for (final (label, value) in figures)
          Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Text(label, style: TextStyle(fontSize: 11.5, color: AppTheme.textSecondary, fontWeight: FontWeight.w600)),
            const SizedBox(height: 3),
            Text(value,
                style: const TextStyle(
                    fontSize: 15, fontWeight: FontWeight.w700, fontFeatures: [FontFeature.tabularFigures()])),
          ]),
      ]),
    );
  }
}

/// Whoever made an entry, as a small "by Asha Kulkarni" line or cell.
class EnteredBy extends StatelessWidget {
  final String? name;
  final String prefix;
  const EnteredBy(this.name, {super.key, this.prefix = ''});

  @override
  Widget build(BuildContext context) => Text(
        (name == null || name!.isEmpty) ? '—' : '$prefix$name',
        maxLines: 1,
        overflow: TextOverflow.ellipsis,
        style: TextStyle(fontSize: 13, color: AppTheme.textPrimary),
      );
}

/// How an invoice or bill stands, as the words a register shows.
({String label, Color color}) registerStatus(String status) => switch (status) {
      'paid' => (label: 'Paid', color: AppTheme.success),
      'partially_paid' || 'part_paid' => (label: 'Part paid', color: AppTheme.warning),
      'overdue' => (label: 'Overdue', color: AppTheme.error),
      'cancelled' => (label: 'Cancelled', color: AppTheme.textSecondary),
      'unpaid' => (label: 'Unpaid', color: AppTheme.warning),
      'issued' => (label: 'Issued', color: AppTheme.primary),
      'generated' => (label: 'Generated', color: AppTheme.textSecondary),
      _ => (label: status, color: AppTheme.textSecondary),
    };

String inr(num v) => v == 0 ? '' : formatInr(v);

/// Residents' accounts (bills, what flats paid, advances, deposits), the society's own operations (vendors, salaries,
/// repairs), or everything. [value] is `members`, `society` or null for all; the same names the server's `scope` takes.
class ScopePills extends StatelessWidget {
  final String? value;
  final ValueChanged<String?> onChanged;
  final String allLabel;
  const ScopePills({super.key, required this.value, required this.onChanged, this.allLabel = 'All'});

  @override
  Widget build(BuildContext context) => Wrap(spacing: 8, runSpacing: 8, children: [
        for (final (v, label) in [(null, allLabel), ...kVoucherScopes])
          AppFilterPill(key: Key('scope-${v ?? 'all'}'), label: label, selected: value == v, onTap: () => onChanged(v)),
      ]);
}

/// A line under a scoped book or report saying what is and isn't counted.
String scopeNote(String? scope) => switch (scope) {
      'members' => "Residents' vouchers only. The accounts' opening balances are not included.",
      'society' => "Operations only. The accounts' opening balances are not included.",
      _ => '',
    };

