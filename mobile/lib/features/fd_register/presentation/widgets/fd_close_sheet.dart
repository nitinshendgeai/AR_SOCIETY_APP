import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:ar_society_app/features/fd_register/data/fd_api.dart';
import 'package:ar_society_app/features/fd_register/presentation/providers/fd_providers.dart';
import 'package:ar_society_app/features/maintenance_billing/data/maintenance_billing_api.dart' show formatBillDate;
import 'package:ar_society_app/features/maintenance_billing/presentation/widgets/billing_sheet_frame.dart';
import 'package:ar_society_app/features/share_register/data/share_register_api.dart' show apiDate;
import 'package:ar_society_app/features/vendor/presentation/widgets/procurement_widgets.dart' show DateField;
import 'package:ar_society_app/shared/widgets/app_form.dart';
import 'package:ar_society_app/shared/widgets/app_widgets.dart';

/// Close a deposit when the bank pays it out, or renew it into a new one. Pops with the closed [Fd], or with the new one
/// when it is renewed.
class FdCloseSheet extends ConsumerStatefulWidget {
  final Fd fd;
  const FdCloseSheet({super.key, required this.fd});

  @override
  ConsumerState<FdCloseSheet> createState() => _FdCloseSheetState();
}

class _FdCloseSheetState extends ConsumerState<FdCloseSheet> {
  final _form = GlobalKey<FormState>();
  late final _received = TextEditingController(text: widget.fd.maturityValue.toStringAsFixed(2));
  late final _interest = TextEditingController(text: widget.fd.expectedInterest > 0 && widget.fd.interestPayout == 'cumulative' ? widget.fd.expectedInterest.toStringAsFixed(2) : '');
  final _tds = TextEditingController();
  final _reason = TextEditingController();
  final _newNumber = TextEditingController();
  late final _newPrincipal = TextEditingController(text: widget.fd.maturityValue.toStringAsFixed(2));
  late final _newRate = TextEditingController(text: widget.fd.ratePct.toString());
  DateTime? _on = DateTime.now();
  DateTime? _newMaturity;
  bool _renew = false;
  bool _saving = false;

  @override
  void dispose() {
    for (final c in [_received, _interest, _tds, _reason, _newNumber, _newPrincipal, _newRate]) {
      c.dispose();
    }
    super.dispose();
  }

  bool get _early => _on != null && _on!.isBefore(widget.fd.maturityDate);

  Future<void> _save() async {
    if (!_form.currentState!.validate() || _on == null) return;
    if (_early && _reason.text.trim().isEmpty) {
      AppToast.error(context, 'Give the reason for closing before the maturity date');
      return;
    }
    if (_renew && _newMaturity == null) {
      AppToast.error(context, 'Choose the new maturity date');
      return;
    }
    setState(() => _saving = true);
    try {
      final api = ref.read(fdApiProvider);
      final Fd result;
      if (_renew) {
        result = await api.renew(widget.fd.id, {
          'closed_on': apiDate(_on!),
          'amount_received': _received.text.trim(),
          'interest': _interest.text.trim().isEmpty ? '0' : _interest.text.trim(),
          'tds': _tds.text.trim().isEmpty ? '0' : _tds.text.trim(),
          if (_reason.text.trim().isNotEmpty) 'reason': _reason.text.trim(),
          'new_fd_number': _newNumber.text.trim(),
          'new_principal': _newPrincipal.text.trim(),
          'new_rate_pct': _newRate.text.trim(),
          'new_maturity_date': apiDate(_newMaturity!),
          'new_interest_payout': widget.fd.interestPayout,
          'new_compounding': widget.fd.compounding,
        });
      } else {
        result = await api.close(widget.fd.id, on: _on!, received: _received.text.trim(), interest: _interest.text.trim(), tds: _tds.text.trim(), reason: _reason.text.trim());
      }
      if (mounted) Navigator.pop(context, result);
    } catch (e) {
      if (mounted) {
        setState(() => _saving = false);
        showErrorToast(context, e);
      }
    }
  }

  Widget _amount(TextEditingController c, String label, {bool required = false}) => FormFieldBox(
      label: label,
      required: required,
      child: TextFormField(
        controller: c,
        keyboardType: const TextInputType.numberWithOptions(decimal: true),
        inputFormatters: [FilteringTextInputFormatter.allow(RegExp(r'[0-9.]')), LengthLimitingTextInputFormatter(14)],
        validator: (v) {
          final t = (v ?? '').trim();
          if (t.isEmpty) return required ? 'Enter an amount' : null;
          final n = double.tryParse(t);
          return n == null || n < 0 || (required && n == 0) ? 'Enter a valid amount' : null;
        },
      ));

  @override
  Widget build(BuildContext context) => BillingSheetFrame(
        title: _renew ? 'Renew deposit' : 'Close deposit',
        subtitle: '${widget.fd.bankName} · ${widget.fd.fdNumber} · matures ${formatBillDate(widget.fd.maturityDate)}',
        child: Form(
          key: _form,
          child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
            SegmentedButton<bool>(
              segments: const [ButtonSegment(value: false, label: Text('Paid out')), ButtonSegment(value: true, label: Text('Renew into a new FD'))],
              selected: {_renew},
              onSelectionChanged: (s) => setState(() => _renew = s.first),
            ),
            const SizedBox(height: 12),
            FormFieldBox(label: 'Closed on', required: true, child: DateField(label: '', value: _on, required: true, lastDate: DateTime.now(), onChanged: (d) => setState(() => _on = d))),
            const SizedBox(height: 12),
            _amount(_received, 'Amount the bank paid (₹)', required: true),
            const SizedBox(height: 12),
            Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Expanded(child: _amount(_interest, 'Interest in it (₹)')),
              const SizedBox(width: 12),
              Expanded(child: _amount(_tds, 'Tax deducted (₹)')),
            ]),
            if (_early) ...[
              const SizedBox(height: 12),
              FormFieldBox(label: 'Reason for closing early', required: true, child: TextFormField(controller: _reason, maxLength: 300)),
            ],
            if (_renew) ...[
              const SizedBox(height: 12),
              const Text('The new deposit', style: TextStyle(fontWeight: FontWeight.w800)),
              const SizedBox(height: 8),
              FormFieldBox(label: 'New FD number', required: true, child: TextFormField(controller: _newNumber, maxLength: 60, validator: (v) => (v ?? '').trim().isEmpty ? 'Enter the FD number' : null)),
              Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
                Expanded(child: _amount(_newPrincipal, 'Principal (₹)', required: true)),
                const SizedBox(width: 12),
                Expanded(child: _amount(_newRate, 'Rate (% a year)', required: true)),
              ]),
              const SizedBox(height: 12),
              FormFieldBox(label: 'Maturity date', required: true, child: DateField(label: '', value: _newMaturity, required: true, onChanged: (d) => setState(() => _newMaturity = d))),
            ],
            const SizedBox(height: 16),
            AppPrimaryButton(label: _renew ? 'Close and renew' : 'Close deposit', isLoading: _saving, onPressed: _saving ? null : _save),
          ]),
        ),
      );
}
