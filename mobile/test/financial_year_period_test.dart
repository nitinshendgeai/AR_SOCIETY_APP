import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:ar_society_app/features/accounts/data/accounts_api.dart';
import 'package:ar_society_app/features/accounts/presentation/widgets/register_widgets.dart';

void main() {
  test('a date falls in the Indian financial year 1 April to 31 March', () {
    expect(financialYearOf(DateTime(2026, 4, 1)), '2026-27');
    expect(financialYearOf(DateTime(2027, 3, 31)), '2026-27');
    expect(financialYearOf(DateTime(2026, 3, 31)), '2025-26');
    expect(financialYearOf(DateTime(2099, 12, 31)), '2099-00');                // the label wraps the century
    expect(financialYearBounds('2025-26'), (DateTime(2025, 4, 1), DateTime(2026, 3, 31)));
  });

  test('a period is a whole financial year, or the dates chosen', () {
    const p = RegisterPeriod.financialYear('2024-25');
    expect(p.range, (DateTime(2024, 4, 1), DateTime(2025, 3, 31)));
    expect(p.isCustom, isFalse);
    expect(p.isCurrentYear, isFalse);
    expect(p.fyLabel, '2024-25');

    final dates = RegisterPeriod.dates(DateTimeRange(start: DateTime(2025, 1, 5), end: DateTime(2025, 2, 9)));
    expect(dates.range, (DateTime(2025, 1, 5), DateTime(2025, 2, 9)));
    expect(dates.isCustom, isTrue);
    expect(dates.isCurrentYear, isFalse);

    expect(RegisterPeriod.currentYear.fyLabel, financialYearOf(DateTime.now()));
    expect(RegisterPeriod.currentYear.isCurrentYear, isTrue);
    expect(const RegisterPeriod.financialYear('2024-25') == p, isTrue);
  });

  test('a point-in-time report is taken as on the end of a finished year, today for the year in progress', () {
    expect(const RegisterPeriod.financialYear('2024-25').asOf, DateTime(2025, 3, 31));
    final today = DateTime.now();
    expect(RegisterPeriod.currentYear.asOf, DateTime(today.year, today.month, today.day));
  });

  test('the choice of year is shared through one provider', () {
    final container = ProviderContainer();
    addTearDown(container.dispose);
    expect(container.read(registerPeriodProvider), RegisterPeriod.currentYear);
    container.read(registerPeriodProvider.notifier).state = const RegisterPeriod.financialYear('2023-24');
    expect(container.read(registerPeriodProvider).range, (DateTime(2023, 4, 1), DateTime(2024, 3, 31)));
  });
}
