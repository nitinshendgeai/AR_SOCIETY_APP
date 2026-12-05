import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:ar_society_app/features/cheque_register/presentation/providers/cheque_providers.dart';
import 'package:ar_society_app/features/maintenance_billing/presentation/widgets/billing_sheet_frame.dart';
import 'package:ar_society_app/features/vendor/presentation/widgets/procurement_widgets.dart' show DateField;
import 'package:ar_society_app/shared/widgets/app_form.dart';
import 'package:ar_society_app/shared/widgets/app_widgets.dart';

/// Record a new cheque book: the bank and the first and last leaf. Pops with the new [ChequeBook].
class ChequeBookSheet extends ConsumerStatefulWidget {
  const ChequeBookSheet({super.key});

  @override
  ConsumerState<ChequeBookSheet> createState() => _ChequeBookSheetState();
}

class _ChequeBookSheetState extends ConsumerState<ChequeBookSheet> {
  final _form = GlobalKey<FormState>();
  final _bank = TextEditingController();
  final _label = TextEditingController();
  final _first = TextEditingController();
  final _last = TextEditingController();
  DateTime? _on = DateTime.now();
  bool _saving = false;

  @override
  void dispose() {
    for (final c in [_bank, _label, _first, _last]) {
      c.dispose();
    }
    super.dispose();
  }

  Future<void> _save() async {
    if (!_form.currentState!.validate()) return;
    final first = int.parse(_first.text.trim()), last = int.parse(_last.text.trim());
    if (last < first) {
      AppToast.error(context, 'The last cheque number cannot be below the first');
      return;
    }
    setState(() => _saving = true);
    try {
      final b = await ref.read(chequeApiProvider).createBook(bank: _bank.text.trim(), label: _label.text.trim(), first: first, last: last, receivedOn: _on);
      if (mounted) Navigator.pop(context, b);
    } catch (e) {
      if (mounted) {
        setState(() => _saving = false);
        showErrorToast(context, e);
      }
    }
  }

  String? _num(String? v) => int.tryParse((v ?? '').trim()) == null ? 'Enter a number' : null;

  @override
  Widget build(BuildContext context) => BillingSheetFrame(
        title: 'New cheque book',
        child: Form(
          key: _form,
          child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
            FormFieldBox(
                label: 'Bank', required: true, child: TextFormField(controller: _bank, maxLength: 100, validator: (v) => (v ?? '').trim().isEmpty ? 'Enter the bank' : null)),
            const SizedBox(height: 12),
            FormFieldBox(label: 'Account (last digits or name)', child: TextFormField(controller: _label, maxLength: 60)),
            const SizedBox(height: 12),
            Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Expanded(
                  child: FormFieldBox(
                      label: 'First cheque no.',
                      required: true,
                      child: TextFormField(
                          controller: _first,
                          keyboardType: TextInputType.number,
                          inputFormatters: [FilteringTextInputFormatter.digitsOnly, LengthLimitingTextInputFormatter(9)],
                          validator: _num))),
              const SizedBox(width: 12),
              Expanded(
                  child: FormFieldBox(
                      label: 'Last cheque no.',
                      required: true,
                      child: TextFormField(
                          controller: _last,
                          keyboardType: TextInputType.number,
                          inputFormatters: [FilteringTextInputFormatter.digitsOnly, LengthLimitingTextInputFormatter(9)],
                          validator: _num))),
            ]),
            const SizedBox(height: 12),
            FormFieldBox(label: 'Received on', child: DateField(label: '', value: _on, onChanged: (d) => setState(() => _on = d))),
            const SizedBox(height: 12),
            AppPrimaryButton(label: 'Add book', isLoading: _saving, onPressed: _saving ? null : _save),
          ]),
        ),
      );
}
