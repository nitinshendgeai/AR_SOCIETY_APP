import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:ar_society_app/features/fd_register/data/fd_api.dart';
import 'package:ar_society_app/features/fd_register/presentation/providers/fd_providers.dart';
import 'package:ar_society_app/features/maintenance_billing/presentation/widgets/billing_sheet_frame.dart';
import 'package:ar_society_app/features/vendor/presentation/widgets/procurement_widgets.dart' show DateField;
import 'package:ar_society_app/shared/widgets/app_form.dart';
import 'package:ar_society_app/shared/widgets/app_widgets.dart';

/// Record interest the bank has paid on a deposit, with the tax it deducted. Pops with the updated [Fd].
class FdInterestSheet extends ConsumerStatefulWidget {
  final Fd fd;
  const FdInterestSheet({super.key, required this.fd});

  @override
  ConsumerState<FdInterestSheet> createState() => _FdInterestSheetState();
}

class _FdInterestSheetState extends ConsumerState<FdInterestSheet> {
  final _form = GlobalKey<FormState>();
  final _amount = TextEditingController();
  final _tds = TextEditingController();
  final _note = TextEditingController();
  DateTime? _on = DateTime.now();
  bool _saving = false;

  @override
  void dispose() {
    _amount.dispose();
    _tds.dispose();
    _note.dispose();
    super.dispose();
  }

  Future<void> _save() async {
    if (!_form.currentState!.validate() || _on == null) return;
    final tds = double.tryParse(_tds.text.trim()) ?? 0;
    if (tds > (double.tryParse(_amount.text.trim()) ?? 0)) {
      AppToast.error(context, 'The tax cannot be more than the interest');
      return;
    }
    setState(() => _saving = true);
    try {
      final f = await ref.read(fdApiProvider).addInterest(widget.fd.id, on: _on!, amount: _amount.text.trim(), tds: _tds.text.trim(), note: _note.text.trim());
      if (mounted) Navigator.pop(context, f);
    } catch (e) {
      if (mounted) {
        setState(() => _saving = false);
        showErrorToast(context, e);
      }
    }
  }

  List<TextInputFormatter> get _fmt => [FilteringTextInputFormatter.allow(RegExp(r'[0-9.]')), LengthLimitingTextInputFormatter(14)];

  @override
  Widget build(BuildContext context) => BillingSheetFrame(
        title: 'Interest received',
        subtitle: '${widget.fd.bankName} · ${widget.fd.fdNumber}',
        child: Form(
          key: _form,
          child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
            FormFieldBox(label: 'Received on', required: true, child: DateField(label: '', value: _on, required: true, lastDate: DateTime.now(), onChanged: (d) => setState(() => _on = d))),
            const SizedBox(height: 12),
            FormFieldBox(
                label: 'Interest (₹)',
                required: true,
                child: TextFormField(
                    controller: _amount,
                    keyboardType: const TextInputType.numberWithOptions(decimal: true),
                    inputFormatters: _fmt,
                    validator: (v) => (double.tryParse((v ?? '').trim()) ?? 0) <= 0 ? 'Enter the interest' : null)),
            const SizedBox(height: 12),
            FormFieldBox(
                label: 'Tax deducted at source (₹)',
                child: TextFormField(controller: _tds, keyboardType: const TextInputType.numberWithOptions(decimal: true), inputFormatters: _fmt)),
            const SizedBox(height: 12),
            FormFieldBox(label: 'Note', child: TextFormField(controller: _note, maxLength: 200)),
            const SizedBox(height: 12),
            AppPrimaryButton(label: 'Record', isLoading: _saving, onPressed: _saving ? null : _save),
          ]),
        ),
      );
}
