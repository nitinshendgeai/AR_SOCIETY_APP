import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:ar_society_app/features/auth/presentation/providers/auth_provider.dart';
import 'package:ar_society_app/features/fd_register/data/fd_api.dart';
import 'package:ar_society_app/features/fd_register/presentation/providers/fd_providers.dart';
import 'package:ar_society_app/features/maintenance_billing/presentation/widgets/billing_sheet_frame.dart';
import 'package:ar_society_app/features/vendor/presentation/widgets/procurement_widgets.dart' show DateField;
import 'package:ar_society_app/shared/widgets/app_form.dart';
import 'package:ar_society_app/shared/widgets/app_widgets.dart';

const _funds = ['Sinking fund', 'Repair fund', 'Corpus fund', 'General reserve'];

String _s(double? v) => v == null || v == 0 ? '' : (v % 1 == 0 ? v.toStringAsFixed(0) : v.toString());

/// Add a fixed deposit to the register, or with [fd] change one that is still held. Pops with the saved [Fd].
class FdFormSheet extends ConsumerStatefulWidget {
  final Fd? fd;
  const FdFormSheet({super.key, this.fd});

  @override
  ConsumerState<FdFormSheet> createState() => _FdFormSheetState();
}

class _FdFormSheetState extends ConsumerState<FdFormSheet> {
  final _form = GlobalKey<FormState>();
  late final _bank = TextEditingController(text: widget.fd?.bankName ?? '');
  late final _branch = TextEditingController(text: widget.fd?.branch ?? '');
  late final _number = TextEditingController(text: widget.fd?.fdNumber ?? '');
  late final _purpose = TextEditingController(text: widget.fd?.purpose ?? '');
  late final _principal = TextEditingController(text: _s(widget.fd?.principal));
  late final _rate = TextEditingController(text: _s(widget.fd?.ratePct));
  late final _bankValue = TextEditingController(text: widget.fd?.maturityFromBank == true ? _s(widget.fd?.maturityValue) : '');
  late final _lien = TextEditingController(text: widget.fd?.lienNote ?? '');
  late final _notes = TextEditingController(text: widget.fd?.notes ?? '');
  late String _payout = widget.fd?.interestPayout ?? 'cumulative';
  late String _compounding = widget.fd?.compounding ?? 'quarterly';
  late DateTime? _start = widget.fd?.startDate;
  late DateTime? _maturity = widget.fd?.maturityDate;
  late bool _auto = widget.fd?.autoRenew ?? false;
  bool _saving = false;

  @override
  void dispose() {
    for (final c in [_bank, _branch, _number, _purpose, _principal, _rate, _bankValue, _lien, _notes]) {
      c.dispose();
    }
    super.dispose();
  }

  String? _money(String? v, {bool required = true, double max = 1e11}) {
    final t = (v ?? '').trim();
    if (t.isEmpty) return required ? 'Enter an amount' : null;
    final n = double.tryParse(t);
    return n == null || n <= 0 || n > max ? 'Enter a valid amount' : null;
  }

  Widget _amount(TextEditingController c, String label, {bool required = true, double max = 1e11, String? helper}) => FormFieldBox(
      label: label,
      required: required,
      child: TextFormField(
        controller: c,
        keyboardType: const TextInputType.numberWithOptions(decimal: true),
        inputFormatters: [FilteringTextInputFormatter.allow(RegExp(r'[0-9.]')), LengthLimitingTextInputFormatter(14)],
        decoration: InputDecoration(helperText: helper),
        validator: (v) => _money(v, required: required, max: max),
      ));

  Future<void> _save() async {
    if (!_form.currentState!.validate()) return;
    if (_start == null || _maturity == null) return;
    if (!_maturity!.isAfter(_start!)) {
      AppToast.error(context, 'The maturity date must be after the start date');
      return;
    }
    setState(() => _saving = true);
    try {
      final body = fdBody(
          bank: _bank.text.trim(),
          branch: _branch.text.trim(),
          number: _number.text.trim(),
          purpose: _purpose.text.trim(),
          principal: _principal.text.trim(),
          rate: _rate.text.trim(),
          payout: _payout,
          compounding: _compounding,
          start: _start!,
          maturity: _maturity!,
          maturityValue: _bankValue.text.trim(),
          autoRenew: _auto,
          lien: _lien.text.trim(),
          notes: _notes.text.trim());
      final api = ref.read(fdApiProvider);
      final saved = widget.fd == null
          ? await api.create({...body, 'society_id': ref.read(currentUserProvider)?.societyId})
          : await api.update(widget.fd!.id, body);
      if (mounted) Navigator.pop(context, saved);
    } catch (e) {
      if (mounted) {
        setState(() => _saving = false);
        showErrorToast(context, e);
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    return BillingSheetFrame(
      title: widget.fd == null ? 'Add fixed deposit' : 'Edit fixed deposit',
      subtitle: 'The maturity value is worked out from the rate. Enter the bank\'s figure if the deposit certificate states one.',
      child: Form(
        key: _form,
        child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Expanded(
                child: FormFieldBox(
                    label: 'Bank',
                    required: true,
                    child: TextFormField(controller: _bank, maxLength: 100, validator: (v) => (v ?? '').trim().isEmpty ? 'Enter the bank' : null))),
            const SizedBox(width: 12),
            Expanded(child: FormFieldBox(label: 'Branch', child: TextFormField(controller: _branch, maxLength: 100))),
          ]),
          FormFieldBox(
              label: 'FD number',
              required: true,
              child: TextFormField(controller: _number, maxLength: 60, validator: (v) => (v ?? '').trim().isEmpty ? 'Enter the FD number' : null)),
          FormFieldBox(
              label: 'Fund it belongs to',
              child: Autocomplete<String>(
                initialValue: TextEditingValue(text: _purpose.text),
                optionsBuilder: (t) => _funds.where((f) => f.toLowerCase().contains(t.text.toLowerCase())),
                onSelected: (v) => _purpose.text = v,
                fieldViewBuilder: (context, c, focus, _) => TextField(
                    controller: c, focusNode: focus, maxLength: 100, onChanged: (v) => _purpose.text = v,
                    decoration: const InputDecoration(hintText: 'e.g. Sinking fund')),
              )),
          Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Expanded(child: _amount(_principal, 'Principal (₹)')),
            const SizedBox(width: 12),
            Expanded(child: _amount(_rate, 'Rate (% a year)', max: 25)),
          ]),
          const SizedBox(height: 12),
          FormFieldBox(
              label: 'Interest',
              child: DropdownButtonFormField<String>(
                initialValue: _payout,
                isExpanded: true,
                decoration: const InputDecoration(),
                items: [for (final p in kFdPayouts) DropdownMenuItem(value: p.$1, child: Text(p.$2))],
                onChanged: (v) => setState(() => _payout = v ?? _payout),
              )),
          if (_payout == 'cumulative') ...[
            const SizedBox(height: 12),
            FormFieldBox(
                label: 'Compounded',
                child: DropdownButtonFormField<String>(
                  initialValue: _compounding,
                  decoration: const InputDecoration(),
                  items: [for (final p in kFdCompounding) DropdownMenuItem(value: p.$1, child: Text(p.$2))],
                  onChanged: (v) => setState(() => _compounding = v ?? _compounding),
                )),
          ],
          const SizedBox(height: 12),
          Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Expanded(
                child: FormFieldBox(
                    label: 'Start date',
                    required: true,
                    child: DateField(label: '', value: _start, required: true, lastDate: DateTime.now(), onChanged: (d) => setState(() => _start = d)))),
            const SizedBox(width: 12),
            Expanded(
                child: FormFieldBox(
                    label: 'Maturity date',
                    required: true,
                    child: DateField(label: '', value: _maturity, required: true, onChanged: (d) => setState(() => _maturity = d)))),
          ]),
          const SizedBox(height: 12),
          _amount(_bankValue, 'Maturity value as the bank states (₹)', required: false, helper: 'Leave empty to work it out from the rate'),
          const SizedBox(height: 12),
          FormFieldBox(label: 'Lien or pledge', child: TextFormField(controller: _lien, maxLength: 200, decoration: const InputDecoration(hintText: 'e.g. Pledged for an overdraft'))),
          SwitchListTile(contentPadding: EdgeInsets.zero, title: const Text('Renews automatically at maturity'), value: _auto, onChanged: (v) => setState(() => _auto = v)),
          FormFieldBox(label: 'Notes', child: TextFormField(controller: _notes, maxLines: 2, maxLength: 2000)),
          const SizedBox(height: 12),
          AppPrimaryButton(label: widget.fd == null ? 'Add deposit' : 'Save changes', isLoading: _saving, onPressed: _saving ? null : _save),
        ]),
      ),
    );
  }
}
