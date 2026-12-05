import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:ar_society_app/features/auth/presentation/providers/auth_provider.dart';
import 'package:ar_society_app/features/cheque_register/data/cheque_api.dart';
import 'package:ar_society_app/features/cheque_register/presentation/providers/cheque_providers.dart';
import 'package:ar_society_app/features/maintenance_billing/presentation/widgets/billing_sheet_frame.dart';
import 'package:ar_society_app/features/vendor/presentation/widgets/procurement_widgets.dart' show DateField;
import 'package:ar_society_app/shared/widgets/app_form.dart';
import 'package:ar_society_app/shared/widgets/app_widgets.dart';

/// Record a cheque issued (from a cheque book) or received, or correct one still open. Pops with the saved [Cheque].
class ChequeFormSheet extends ConsumerStatefulWidget {
  final String direction;
  final Cheque? cheque;
  const ChequeFormSheet({super.key, required this.direction, this.cheque});

  @override
  ConsumerState<ChequeFormSheet> createState() => _ChequeFormSheetState();
}

class _ChequeFormSheetState extends ConsumerState<ChequeFormSheet> {
  final _form = GlobalKey<FormState>();
  late final _number = TextEditingController(text: widget.cheque?.chequeNumber ?? '');
  late final _bank = TextEditingController(text: widget.cheque?.bankName ?? '');
  late final _party = TextEditingController(text: widget.cheque?.partyName ?? '');
  late final _amount = TextEditingController(text: widget.cheque?.amount.toStringAsFixed(2) ?? '');
  late final _purpose = TextEditingController(text: widget.cheque?.purpose ?? '');
  late DateTime? _date = widget.cheque?.chequeDate ?? DateTime.now();
  String? _bookId;
  bool _saving = false;

  bool get _issued => widget.direction == 'issued';

  @override
  void initState() {
    super.initState();
    _bookId = widget.cheque?.chequeBookId;
  }

  @override
  void dispose() {
    for (final c in [_number, _bank, _party, _amount, _purpose]) {
      c.dispose();
    }
    super.dispose();
  }

  Future<void> _save() async {
    if (!_form.currentState!.validate() || _date == null) return;
    if (_issued && _bookId == null && _bank.text.trim().isEmpty) {
      AppToast.error(context, 'Pick the cheque book, or name the bank');
      return;
    }
    setState(() => _saving = true);
    try {
      final body = chequeBody(
          direction: widget.direction,
          bookId: _issued ? _bookId : null,
          number: _number.text.trim(),
          date: _date!,
          bank: _bank.text.trim(),
          party: _party.text.trim(),
          amount: _amount.text.trim(),
          purpose: _purpose.text.trim());
      final api = ref.read(chequeApiProvider);
      final c = widget.cheque == null ? await api.create(body) : await api.update(widget.cheque!.id, body);
      if (mounted) Navigator.pop(context, c);
    } catch (e) {
      if (mounted) {
        setState(() => _saving = false);
        showErrorToast(context, e);
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    final societyId = ref.watch(currentUserProvider)?.societyId;
    final books = _issued && societyId != null ? (ref.watch(chequeBooksProvider(societyId)).valueOrNull ?? const <ChequeBook>[]) : const <ChequeBook>[];
    final active = [for (final b in books) if (b.isActive || b.id == _bookId) b];
    final book = active.where((b) => b.id == _bookId).firstOrNull;
    return BillingSheetFrame(
      title: widget.cheque == null ? (_issued ? 'Cheque issued' : 'Cheque received') : 'Change cheque',
      child: Form(
        key: _form,
        child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          if (_issued && active.isNotEmpty) ...[
            FormFieldBox(
                label: 'Cheque book',
                child: DropdownButtonFormField<String?>(
                  initialValue: _bookId,
                  isExpanded: true,
                  decoration: const InputDecoration(),
                  items: [
                    const DropdownMenuItem<String?>(value: null, child: Text('Not from a book')),
                    for (final b in active) DropdownMenuItem<String?>(value: b.id, child: Text('${b.title} (${b.firstNumber}-${b.lastNumber})')),
                  ],
                  onChanged: (v) => setState(() {
                    _bookId = v;
                    final b = active.where((x) => x.id == v).firstOrNull;
                    if (b != null && widget.cheque == null && b.nextNumber != null) _number.text = '${b.nextNumber}';
                  }),
                )),
            const SizedBox(height: 12),
          ],
          FormFieldBox(
              label: 'Cheque number',
              required: true,
              child: TextFormField(
                  controller: _number,
                  keyboardType: TextInputType.number,
                  inputFormatters: [FilteringTextInputFormatter.digitsOnly, LengthLimitingTextInputFormatter(12)],
                  validator: (v) {
                    final t = (v ?? '').trim();
                    if (t.isEmpty) return 'Enter the cheque number';
                    final n = int.tryParse(t);
                    if (book != null && n != null && (n < book.firstNumber || n > book.lastNumber)) {
                      return 'Between ${book.firstNumber} and ${book.lastNumber}';
                    }
                    return null;
                  })),
          const SizedBox(height: 12),
          FormFieldBox(label: 'Cheque date', required: true, child: DateField(label: '', value: _date, required: true, onChanged: (d) => setState(() => _date = d))),
          const SizedBox(height: 12),
          if (!_issued || _bookId == null) ...[
            FormFieldBox(
                label: _issued ? 'Our bank' : 'Drawn on (bank)',
                required: true,
                child: TextFormField(controller: _bank, maxLength: 100, validator: (v) => (v ?? '').trim().isEmpty ? 'Enter the bank' : null)),
            const SizedBox(height: 12),
          ],
          FormFieldBox(
              label: _issued ? 'Paid to' : 'Received from',
              required: true,
              child: TextFormField(controller: _party, maxLength: 150, validator: (v) => (v ?? '').trim().isEmpty ? 'Enter a name' : null)),
          const SizedBox(height: 12),
          FormFieldBox(
              label: 'Amount (₹)',
              required: true,
              child: TextFormField(
                  controller: _amount,
                  keyboardType: const TextInputType.numberWithOptions(decimal: true),
                  inputFormatters: [FilteringTextInputFormatter.allow(RegExp(r'[0-9.]')), LengthLimitingTextInputFormatter(14)],
                  validator: (v) => (double.tryParse((v ?? '').trim()) ?? 0) <= 0 ? 'Enter the amount' : null)),
          const SizedBox(height: 12),
          FormFieldBox(label: 'Purpose', child: TextFormField(controller: _purpose, maxLength: 200)),
          const SizedBox(height: 12),
          AppPrimaryButton(label: 'Save', isLoading: _saving, onPressed: _saving ? null : _save),
        ]),
      ),
    );
  }
}
