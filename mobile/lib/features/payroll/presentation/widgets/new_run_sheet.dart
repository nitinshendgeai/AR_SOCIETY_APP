import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:ar_society_app/features/maintenance_billing/presentation/widgets/billing_sheet_frame.dart';
import 'package:ar_society_app/features/payroll/data/payroll_api.dart';
import 'package:ar_society_app/features/payroll/presentation/providers/payroll_providers.dart';
import 'package:ar_society_app/shared/widgets/app_form.dart';
import 'package:ar_society_app/shared/widgets/app_widgets.dart';

/// Start a month's payroll. Pops with the new run's id.
class NewRunSheet extends ConsumerStatefulWidget {
  const NewRunSheet({super.key});

  @override
  ConsumerState<NewRunSheet> createState() => _NewRunSheetState();
}

class _NewRunSheetState extends ConsumerState<NewRunSheet> {
  late int _year;
  late int _month;
  bool _saving = false;

  @override
  void initState() {
    super.initState();
    final prev = DateTime(DateTime.now().year, DateTime.now().month - 1);
    _year = prev.year;
    _month = prev.month;
  }

  Future<void> _create() async {
    setState(() => _saving = true);
    try {
      final run = await ref.read(payrollApiProvider).createRun(_year, _month);
      ref.invalidate(payrollRunsProvider);
      if (mounted) Navigator.pop(context, run.id);
    } catch (e) {
      if (mounted) {
        setState(() => _saving = false);
        showErrorToast(context, e);
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    final now = DateTime.now();
    return BillingSheetFrame(
      title: 'New payroll run',
      subtitle: 'Pay is calculated from each staff member\'s salary structure and the month\'s attendance. Only staff with a salary structure are included.',
      child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        Row(children: [
          Expanded(
            child: FormFieldBox(
                label: 'Month',
                child: DropdownButtonFormField<int>(
                  initialValue: _month,
                  isExpanded: true,
                  decoration: const InputDecoration(),
                  items: [for (var m = 1; m <= 12; m++) DropdownMenuItem(value: m, child: Text(kMonthNames[m - 1]))],
                  onChanged: (v) => setState(() => _month = v ?? _month),
                )),
          ),
          const SizedBox(width: 12),
          Expanded(
            child: FormFieldBox(
                label: 'Year',
                child: DropdownButtonFormField<int>(
                  initialValue: _year,
                  decoration: const InputDecoration(),
                  items: [for (var y = now.year; y >= now.year - 3; y--) DropdownMenuItem(value: y, child: Text('$y'))],
                  onChanged: (v) => setState(() => _year = v ?? _year),
                )),
          ),
        ]),
        const SizedBox(height: 16),
        AppPrimaryButton(label: 'Calculate ${monthLabel(_year, _month)}', isLoading: _saving, onPressed: _saving ? null : _create),
      ]),
    );
  }
}
