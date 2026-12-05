import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:ar_society_app/features/auth/presentation/providers/auth_provider.dart';
import 'package:ar_society_app/features/maintenance_billing/presentation/widgets/billing_sheet_frame.dart';
import 'package:ar_society_app/features/payroll/data/payroll_api.dart';
import 'package:ar_society_app/features/payroll/presentation/providers/payroll_providers.dart';
import 'package:ar_society_app/shared/widgets/app_form.dart';
import 'package:ar_society_app/shared/widgets/app_widgets.dart';

/// The PF, ESI and overtime rules payroll is calculated by.
class PayrollSettingsSheet extends ConsumerStatefulWidget {
  final PayrollSettings current;
  const PayrollSettingsSheet({super.key, required this.current});

  @override
  ConsumerState<PayrollSettingsSheet> createState() => _PayrollSettingsSheetState();
}

class _PayrollSettingsSheetState extends ConsumerState<PayrollSettingsSheet> {
  final _form = GlobalKey<FormState>();
  static String _s(double v) => v % 1 == 0 ? v.toStringAsFixed(0) : v.toString();
  late final _pfCeiling = TextEditingController(text: _s(widget.current.pfWageCeiling));
  late final _pfEmployer = TextEditingController(text: _s(widget.current.pfEmployerPct));
  late final _esiCeiling = TextEditingController(text: _s(widget.current.esiGrossCeiling));
  late final _esiEmployer = TextEditingController(text: _s(widget.current.esiEmployerPct));
  late final _ot = TextEditingController(text: _s(widget.current.overtimeMultiplier));
  late bool _cap = widget.current.pfCapWages;
  bool _saving = false;

  @override
  void dispose() {
    for (final c in [_pfCeiling, _pfEmployer, _esiCeiling, _esiEmployer, _ot]) {
      c.dispose();
    }
    super.dispose();
  }

  String? _range(String? v, double min, double max, {bool minExclusive = false}) {
    final n = double.tryParse((v ?? '').trim());
    if (n == null) return 'Enter a number';
    if (n < min || (minExclusive && n == min) || n > max) return 'Enter a value between ${_s(min)} and ${_s(max)}';
    return null;
  }

  Future<void> _save() async {
    if (!_form.currentState!.validate()) return;
    setState(() => _saving = true);
    try {
      await ref.read(payrollApiProvider).saveSettings({
        'society_id': ref.read(currentUserProvider)?.societyId,
        'pf_wage_ceiling': _pfCeiling.text.trim(),
        'pf_cap_wages': _cap,
        'pf_employer_pct': _pfEmployer.text.trim(),
        'esi_gross_ceiling': _esiCeiling.text.trim(),
        'esi_employer_pct': _esiEmployer.text.trim(),
        'overtime_multiplier': _ot.text.trim(),
      });
      ref.invalidate(payrollSettingsProvider);
      if (mounted) {
        AppToast.success(context, 'Payroll rules saved');
        Navigator.pop(context, true);
      }
    } catch (e) {
      if (mounted) {
        setState(() => _saving = false);
        showErrorToast(context, e);
      }
    }
  }

  Widget _field(TextEditingController c, String label, String? Function(String?) validator, {String? helper}) => Padding(
        padding: const EdgeInsets.only(bottom: 12),
        child: FormFieldBox(
            label: label,
            child: TextFormField(
              controller: c,
              keyboardType: const TextInputType.numberWithOptions(decimal: true),
              inputFormatters: [FilteringTextInputFormatter.allow(RegExp(r'[0-9.]')), LengthLimitingTextInputFormatter(12)],
              decoration: InputDecoration(helperText: helper),
              validator: validator,
            )),
      );

  @override
  Widget build(BuildContext context) => BillingSheetFrame(
        title: 'Payroll rules',
        subtitle: widget.current.isDefault
            ? 'These are starting values, not yet confirmed by the society. Check them against the current PF and ESI rules before running payroll.'
            : 'Applied to every payroll run. A run already calculated keeps its figures until it is recalculated.',
        child: Form(
          key: _form,
          child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
            _field(_pfCeiling, 'PF wage ceiling (₹ a month)', (v) => _range(v, 0, 1e7, minExclusive: true)),
            SwitchListTile(
              contentPadding: EdgeInsets.zero,
              title: const Text('Calculate PF on wages up to the ceiling only'),
              value: _cap,
              onChanged: (v) => setState(() => _cap = v),
            ),
            _field(_pfEmployer, 'Employer PF (%)', (v) => _range(v, 0, 100)),
            _field(_esiCeiling, 'ESI gross ceiling (₹ a month)', (v) => _range(v, 0, 1e7, minExclusive: true),
                helper: 'ESI applies only to staff whose monthly gross is within this'),
            _field(_esiEmployer, 'Employer ESI (%)', (v) => _range(v, 0, 100)),
            _field(_ot, 'Overtime multiplier', (v) => _range(v, 1, 5), helper: 'Used when a salary structure has no overtime rate'),
            AppPrimaryButton(label: 'Save rules', isLoading: _saving, onPressed: _saving ? null : _save),
          ]),
        ),
      );
}
