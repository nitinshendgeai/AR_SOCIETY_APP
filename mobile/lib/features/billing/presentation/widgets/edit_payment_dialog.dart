import 'package:flutter/material.dart';
import 'package:ar_society_app/core/l10n/app_locale.dart';
import 'package:ar_society_app/core/theme/app_theme.dart';
import 'package:ar_society_app/features/billing/domain/entities/billing_entities.dart';
import 'package:ar_society_app/shared/widgets/app_form.dart' show FormFieldBox;

/// The fields of an advance that can be corrected. Pops the request body for PUT /billing/online-payments/{id},
/// or nothing when cancelled.
class EditPaymentDialog extends StatefulWidget {
  final OnlinePaymentEntity payment;
  const EditPaymentDialog({super.key, required this.payment});

  @override
  State<EditPaymentDialog> createState() => _EditPaymentDialogState();
}

class _EditPaymentDialogState extends State<EditPaymentDialog> {
  final _form = GlobalKey<FormState>();
  late DateTime _date = widget.payment.paymentDate;
  late String _mode = widget.payment.paymentMode;
  late final _amount = TextEditingController(text: widget.payment.amount);
  late final _ref = TextEditingController(text: widget.payment.transactionRef ?? '');
  late final _bank = TextEditingController(text: widget.payment.bankName ?? '');
  late final _notes = TextEditingController(text: widget.payment.notes ?? '');
  final _reason = TextEditingController();

  @override
  void dispose() {
    for (final c in [_amount, _ref, _bank, _notes, _reason]) {
      c.dispose();
    }
    super.dispose();
  }

  Future<void> _pickDate() async {
    final now = DateTime.now();
    final first = DateTime(2000);
    final picked = await showDatePicker(
      context: context,
      initialDate: _date.isBefore(first) || _date.isAfter(now) ? now : _date,
      firstDate: first,
      lastDate: now,
    );
    if (picked != null) setState(() => _date = picked);
  }

  void _save() {
    if (!_form.currentState!.validate()) return;
    Navigator.pop(context, <String, dynamic>{
      'payment_date': _date.toIso8601String().split('T').first,
      'amount': _amount.text.trim().replaceAll(',', ''),
      'payment_mode': _mode,
      'transaction_ref': _ref.text.trim(),
      'bank_name': _bank.text.trim(),
      'notes': _notes.text.trim(),
      'reason': _reason.text.trim(),
    });
  }

  Widget _text(String key, String label, TextEditingController c,
          {TextInputType? keyboard, String? Function(String?)? validator}) =>
      Padding(
        padding: const EdgeInsets.only(bottom: 12),
        child: FormFieldBox(
          label: context.tr(label),
          child: TextFormField(
            key: Key(key),
            controller: c,
            keyboardType: keyboard,
            validator: validator,
            decoration: const InputDecoration(),
          ),
        ),
      );

  @override
  Widget build(BuildContext context) {
    final modes = [
      for (final m in kPaymentModes) m.$1,
      if (!kPaymentModes.any((m) => m.$1 == widget.payment.paymentMode)) widget.payment.paymentMode,
    ];
    return AlertDialog(
      title: Text(context.tr('Edit payment')),
      content: SizedBox(
        width: 420,
        child: SingleChildScrollView(
          child: Form(
            key: _form,
            child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.stretch, children: [
              Text(
                context.tr('The old accounting entry is cancelled and posted again with the new details.'),
                style: TextStyle(fontSize: 12.5, color: AppTheme.textSecondary),
              ),
              const SizedBox(height: 12),
              Padding(
                padding: const EdgeInsets.only(bottom: 12),
                child: FormFieldBox(
                  label: context.tr('Payment Date'),
                  child: OutlinedButton.icon(
                    key: const Key('edit-payment-date'),
                    onPressed: _pickDate,
                    icon: const Icon(Icons.edit_calendar_rounded, size: 18),
                    label: Text('${_date.day}/${_date.month}/${_date.year}'),
                  ),
                ),
              ),
              _text('edit-payment-amount', 'Amount', _amount,
                  keyboard: const TextInputType.numberWithOptions(decimal: true), validator: (v) {
                final n = double.tryParse((v ?? '').trim().replaceAll(',', ''));
                return n == null || n <= 0 ? context.tr('Enter an amount more than zero') : null;
              }),
              Padding(
                padding: const EdgeInsets.only(bottom: 12),
                child: FormFieldBox(
                  label: context.tr('Payment Mode'),
                  child: DropdownButtonFormField<String>(
                    key: const Key('edit-payment-mode'),
                    value: _mode,
                    isExpanded: true,
                    items: [for (final m in modes) DropdownMenuItem(value: m, child: Text(paymentModeLabel(m)))],
                    onChanged: (v) => setState(() => _mode = v ?? _mode),
                    decoration: const InputDecoration(),
                  ),
                ),
              ),
              _text('edit-payment-ref', 'Transaction Ref', _ref),
              _text('edit-payment-bank', 'Bank', _bank),
              _text('edit-payment-notes', 'Notes', _notes),
              _text('edit-payment-reason', 'Reason', _reason,
                  validator: (v) => (v ?? '').trim().length < 3 ? context.tr('Write why it is being changed') : null),
            ]),
          ),
        ),
      ),
      actions: [
        TextButton(onPressed: () => Navigator.pop(context), child: Text(context.tr('Cancel'))),
        ElevatedButton(key: const Key('edit-payment-save'), onPressed: _save, child: Text(context.tr('Save'))),
      ],
    );
  }
}
