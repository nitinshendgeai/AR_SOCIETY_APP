import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:ar_society_app/features/auth/presentation/providers/auth_provider.dart';
import 'package:ar_society_app/features/maintenance_billing/presentation/widgets/billing_sheet_frame.dart';
import 'package:ar_society_app/features/payroll/presentation/providers/payroll_providers.dart';
import 'package:ar_society_app/features/share_register/data/share_register_api.dart' show apiDate;
import 'package:ar_society_app/features/staff/data/repositories/staff_repository.dart';
import 'package:ar_society_app/features/staff/domain/entities/staff_entities.dart';
import 'package:ar_society_app/features/staff/presentation/providers/staff_providers.dart';
import 'package:ar_society_app/features/vendor/presentation/widgets/procurement_widgets.dart' show DateField;
import 'package:ar_society_app/shared/widgets/app_form.dart';
import 'package:ar_society_app/shared/widgets/app_widgets.dart';

/// Give a staff member an advance and set how much is recovered from each month's pay.
class AdvanceSheet extends ConsumerStatefulWidget {
  const AdvanceSheet({super.key});

  @override
  ConsumerState<AdvanceSheet> createState() => _AdvanceSheetState();
}

class _AdvanceSheetState extends ConsumerState<AdvanceSheet> {
  final _form = GlobalKey<FormState>();
  final _amount = TextEditingController();
  final _recovery = TextEditingController();
  final _reason = TextEditingController();
  String? _staff;
  DateTime? _given = DateTime.now();
  bool _saving = false;
  List<StaffEntity> _people = const [];

  @override
  void initState() {
    super.initState();
    final society = ref.read(currentUserProvider)?.societyId;
    if (society != null) {
      ref.read(staffRepositoryProvider).listStaff(society).then((r) {
        if (mounted && r is StaffSuccess<List<StaffEntity>>) setState(() => _people = r.data);
      });
    }
  }

  @override
  void dispose() {
    for (final c in [_amount, _recovery, _reason]) {
      c.dispose();
    }
    super.dispose();
  }

  String? _money(String? v) {
    final n = double.tryParse((v ?? '').trim());
    return n == null || n <= 0 || n > 1e8 ? 'Enter an amount above zero' : null;
  }

  Future<void> _save() async {
    if (!_form.currentState!.validate()) return;
    final amount = double.parse(_amount.text.trim());
    final recovery = double.parse(_recovery.text.trim());
    if (recovery > amount) {
      AppToast.error(context, 'The monthly recovery cannot be more than the advance');
      return;
    }
    setState(() => _saving = true);
    try {
      await ref.read(payrollApiProvider).addAdvance({
        'staff_id': _staff,
        'amount': _amount.text.trim(),
        'monthly_recovery': _recovery.text.trim(),
        'given_on': apiDate(_given!),
        if (_reason.text.trim().isNotEmpty) 'reason': _reason.text.trim(),
      });
      ref.invalidate(payrollAdvancesProvider);
      if (mounted) {
        AppToast.success(context, 'Advance recorded');
        Navigator.pop(context, true);
      }
    } catch (e) {
      if (mounted) {
        setState(() => _saving = false);
        showErrorToast(context, e);
      }
    }
  }

  Widget _money_(TextEditingController c, String label) => FormFieldBox(
      label: label,
      required: true,
      child: TextFormField(
        controller: c,
        keyboardType: const TextInputType.numberWithOptions(decimal: true),
        inputFormatters: [FilteringTextInputFormatter.allow(RegExp(r'[0-9.]')), LengthLimitingTextInputFormatter(12)],
        validator: _money,
      ));

  @override
  Widget build(BuildContext context) => BillingSheetFrame(
        title: 'Give an advance',
        subtitle: 'The monthly recovery is taken from pay when a payroll run is finalized, until the advance is cleared.',
        child: Form(
          key: _form,
          child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
            FormFieldBox(
                label: 'Staff member',
                required: true,
                child: DropdownButtonFormField<String>(
                  initialValue: _staff,
                  isExpanded: true,
                  decoration: const InputDecoration(),
                  items: [for (final s in _people) DropdownMenuItem(value: s.id, child: Text('${s.fullName} (${s.employeeCode})'))],
                  onChanged: (v) => setState(() => _staff = v),
                  validator: (v) => v == null ? 'Choose the staff member' : null,
                )),
            const SizedBox(height: 12),
            Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Expanded(child: _money_(_amount, 'Advance (₹)')),
              const SizedBox(width: 12),
              Expanded(child: _money_(_recovery, 'Recovered a month (₹)')),
            ]),
            const SizedBox(height: 12),
            FormFieldBox(
                label: 'Given on',
                required: true,
                child: DateField(label: '', value: _given, required: true, lastDate: DateTime.now(), onChanged: (d) => setState(() => _given = d))),
            const SizedBox(height: 12),
            FormFieldBox(label: 'Reason', child: TextFormField(controller: _reason, maxLength: 300)),
            AppPrimaryButton(label: 'Record advance', isLoading: _saving, onPressed: _saving ? null : _save),
          ]),
        ),
      );
}
