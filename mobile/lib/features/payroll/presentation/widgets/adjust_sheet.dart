import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:ar_society_app/features/maintenance_billing/presentation/widgets/billing_sheet_frame.dart';
import 'package:ar_society_app/features/payroll/data/payroll_api.dart';
import 'package:ar_society_app/features/payroll/presentation/providers/payroll_providers.dart';
import 'package:ar_society_app/shared/widgets/app_form.dart';
import 'package:ar_society_app/shared/widgets/app_widgets.dart';

/// Add a bonus or another deduction to a draft payslip. Pops with the updated [Run].
class AdjustSheet extends ConsumerStatefulWidget {
  final Run run;
  final Payslip payslip;
  const AdjustSheet({super.key, required this.run, required this.payslip});

  @override
  ConsumerState<AdjustSheet> createState() => _AdjustSheetState();
}

class _AdjustSheetState extends ConsumerState<AdjustSheet> {
  final _form = GlobalKey<FormState>();
  static String _s(double v) => v == 0 ? '' : (v % 1 == 0 ? v.toStringAsFixed(0) : v.toString());
  late final _bonus = TextEditingController(text: _s(widget.payslip.bonus));
  late final _other = TextEditingController(text: _s(widget.payslip.otherDeduction));
  late final _note = TextEditingController(text: widget.payslip.adjustmentNote ?? '');
  bool _saving = false;

  @override
  void dispose() {
    for (final c in [_bonus, _other, _note]) {
      c.dispose();
    }
    super.dispose();
  }

  String? _money(String? v) {
    final t = (v ?? '').trim();
    if (t.isEmpty) return null;
    final n = double.tryParse(t);
    return n == null || n < 0 || n > 1e8 ? 'Enter a valid amount' : null;
  }

  Future<void> _save() async {
    if (!_form.currentState!.validate()) return;
    setState(() => _saving = true);
    try {
      final run = await ref.read(payrollApiProvider).adjust(widget.run.id, widget.payslip.id,
          bonus: double.tryParse(_bonus.text.trim()) ?? 0,
          otherDeduction: double.tryParse(_other.text.trim()) ?? 0,
          note: _note.text.trim().isEmpty ? null : _note.text.trim());
      ref.invalidate(payrollRunsProvider);
      if (mounted) Navigator.pop(context, run);
    } catch (e) {
      if (mounted) {
        setState(() => _saving = false);
        showErrorToast(context, e);
      }
    }
  }

  Widget _field(TextEditingController c, String label) => Expanded(
        child: FormFieldBox(
            label: label,
            child: TextFormField(
              controller: c,
              keyboardType: const TextInputType.numberWithOptions(decimal: true),
              inputFormatters: [FilteringTextInputFormatter.allow(RegExp(r'[0-9.]')), LengthLimitingTextInputFormatter(12)],
              validator: _money,
            )),
      );

  @override
  Widget build(BuildContext context) => BillingSheetFrame(
        title: 'Adjust ${widget.payslip.staffName}',
        subtitle: 'A bonus adds to gross pay. Another deduction comes off net pay, which never goes below zero.',
        child: Form(
          key: _form,
          child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
            Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
              _field(_bonus, 'Bonus (₹)'),
              const SizedBox(width: 12),
              _field(_other, 'Other deduction (₹)'),
            ]),
            const SizedBox(height: 12),
            FormFieldBox(label: 'Note', child: TextFormField(controller: _note, maxLength: 300)),
            AppPrimaryButton(label: 'Save adjustment', isLoading: _saving, onPressed: _saving ? null : _save),
          ]),
        ),
      );
}
