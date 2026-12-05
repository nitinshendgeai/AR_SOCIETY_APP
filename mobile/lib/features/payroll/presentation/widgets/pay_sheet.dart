import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:ar_society_app/features/maintenance_billing/presentation/widgets/billing_sheet_frame.dart';
import 'package:ar_society_app/features/payroll/data/payroll_api.dart';
import 'package:ar_society_app/features/payroll/presentation/providers/payroll_providers.dart';
import 'package:ar_society_app/features/share_register/data/share_register_api.dart' show rupees;
import 'package:ar_society_app/features/vendor/presentation/widgets/procurement_widgets.dart' show DateField;
import 'package:ar_society_app/shared/widgets/app_form.dart';
import 'package:ar_society_app/shared/widgets/app_widgets.dart';

/// Record salary as paid, for one payslip or for everyone not yet paid. Pops with the updated [Run].
class PaySheet extends ConsumerStatefulWidget {
  final Run run;
  final Payslip? payslip;
  const PaySheet({super.key, required this.run, this.payslip});

  @override
  ConsumerState<PaySheet> createState() => _PaySheetState();
}

class _PaySheetState extends ConsumerState<PaySheet> {
  final _form = GlobalKey<FormState>();
  final _ref = TextEditingController();
  String _mode = 'bank_transfer';
  DateTime? _on = DateTime.now();
  bool _saving = false;

  @override
  void dispose() {
    _ref.dispose();
    super.dispose();
  }

  Future<void> _save() async {
    if (!_form.currentState!.validate()) return;
    setState(() => _saving = true);
    try {
      final run = await ref.read(payrollApiProvider).pay(widget.run.id,
          on: _on!,
          mode: _mode,
          reference: _ref.text.trim().isEmpty ? null : _ref.text.trim(),
          payslipIds: widget.payslip == null ? null : [widget.payslip!.id]);
      ref.invalidate(payrollRunsProvider);
      ref.invalidate(payrollRegisterProvider);
      if (mounted) {
        AppToast.success(context, 'Payment recorded');
        Navigator.pop(context, run);
      }
    } catch (e) {
      if (mounted) {
        setState(() => _saving = false);
        showErrorToast(context, e);
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    final unpaid = widget.run.payslips.where((p) => !p.paid).toList();
    final amount = widget.payslip != null ? widget.payslip!.net : unpaid.fold<double>(0, (s, p) => s + p.net);
    final who = widget.payslip != null ? widget.payslip!.staffName : '${unpaid.length} staff not yet paid';
    return BillingSheetFrame(
      title: 'Record payment',
      subtitle: '$who · ${rupees(amount)} · ${widget.run.label}',
      child: Form(
        key: _form,
        child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          FormFieldBox(
              label: 'Paid on',
              required: true,
              child: DateField(label: '', value: _on, required: true, lastDate: DateTime.now(), onChanged: (d) => setState(() => _on = d))),
          const SizedBox(height: 12),
          FormFieldBox(
              label: 'Paid by',
              child: DropdownButtonFormField<String>(
                initialValue: _mode,
                decoration: const InputDecoration(),
                items: [for (final m in kPayModes) DropdownMenuItem(value: m.$1, child: Text(m.$2))],
                onChanged: (v) => setState(() => _mode = v ?? _mode),
              )),
          const SizedBox(height: 12),
          FormFieldBox(label: 'Reference', child: TextFormField(controller: _ref, maxLength: 120)),
          AppPrimaryButton(label: 'Record payment', isLoading: _saving, onPressed: _saving ? null : _save),
        ]),
      ),
    );
  }
}
