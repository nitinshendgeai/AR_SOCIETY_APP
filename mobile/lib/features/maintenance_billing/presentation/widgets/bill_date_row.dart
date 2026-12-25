import 'package:flutter/material.dart';
import 'package:ar_society_app/core/l10n/app_locale.dart';
import 'package:ar_society_app/features/maintenance_billing/data/maintenance_billing_api.dart';

/// The date the bills being made will carry, with a picker. It cannot be later than today or than the due date, which
/// is what the server accepts.
class BillDateRow extends StatelessWidget {
  final DateTime date;
  final DateTime? dueDate;
  final ValueChanged<DateTime> onPicked;
  const BillDateRow({super.key, required this.date, required this.onPicked, this.dueDate});

  /// The latest date a bill may carry: today, or the due date when that is earlier.
  static DateTime latest(DateTime? dueDate) {
    final today = DateUtils.dateOnly(DateTime.now());
    return dueDate != null && dueDate.isBefore(today) ? DateUtils.dateOnly(dueDate) : today;
  }

  /// [date] brought inside what may be chosen.
  static DateTime clamp(DateTime date, DateTime? dueDate) {
    final last = latest(dueDate);
    return date.isAfter(last) ? last : DateUtils.dateOnly(date);
  }

  @override
  Widget build(BuildContext context) => ListTile(
        key: const Key('bill-date'),
        contentPadding: EdgeInsets.zero,
        leading: const Icon(Icons.event_note_rounded),
        title: Text(context.tr('Bill date')),
        subtitle: Text(formatBillDate(date)),
        trailing: const Icon(Icons.edit_calendar_rounded),
        onTap: () async {
          final picked = await showDatePicker(
            context: context,
            initialDate: clamp(date, dueDate),
            firstDate: DateTime(2020),
            lastDate: latest(dueDate),
          );
          if (picked != null) onPicked(picked);
        },
      );
}
