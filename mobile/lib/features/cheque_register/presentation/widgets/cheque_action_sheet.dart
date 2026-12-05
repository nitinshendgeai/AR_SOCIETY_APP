import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:ar_society_app/features/cheque_register/data/cheque_api.dart';
import 'package:ar_society_app/features/cheque_register/presentation/providers/cheque_providers.dart';
import 'package:ar_society_app/features/maintenance_billing/presentation/widgets/billing_sheet_frame.dart';
import 'package:ar_society_app/features/vendor/presentation/widgets/procurement_widgets.dart' show DateField;
import 'package:ar_society_app/shared/widgets/app_form.dart';
import 'package:ar_society_app/shared/widgets/app_widgets.dart';

const _needsReason = {'bounce', 'cancel', 'stop', 'return'};

/// Move a cheque on: deposit, clear, bounce, return, cancel or stop. Pops with the updated [Cheque].
class ChequeActionSheet extends ConsumerStatefulWidget {
  final Cheque cheque;
  final String action;
  final String label;
  const ChequeActionSheet({super.key, required this.cheque, required this.action, required this.label});

  @override
  ConsumerState<ChequeActionSheet> createState() => _ChequeActionSheetState();
}

class _ChequeActionSheetState extends ConsumerState<ChequeActionSheet> {
  final _form = GlobalKey<FormState>();
  final _note = TextEditingController();
  final _charge = TextEditingController();
  DateTime? _on = DateTime.now();
  bool _saving = false;

  @override
  void dispose() {
    _note.dispose();
    _charge.dispose();
    super.dispose();
  }

  Future<void> _save() async {
    if (!_form.currentState!.validate() || _on == null) return;
    setState(() => _saving = true);
    try {
      final c = await ref.read(chequeApiProvider).act(widget.cheque.id, widget.action, on: _on, note: _note.text.trim(), charge: _charge.text.trim());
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
    final reason = _needsReason.contains(widget.action);
    final c = widget.cheque;
    return BillingSheetFrame(
      title: widget.label,
      subtitle: '${c.bankName} · ${c.chequeNumber} · ${c.partyName}',
      child: Form(
        key: _form,
        child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          if (widget.action != 'reopen') ...[
            FormFieldBox(label: 'Date', required: true, child: DateField(label: '', value: _on, required: true, onChanged: (d) => setState(() => _on = d))),
            const SizedBox(height: 12),
          ],
          if (widget.action == 'bounce') ...[
            FormFieldBox(
                label: 'Bank charge (₹)',
                child: TextFormField(
                    controller: _charge,
                    keyboardType: const TextInputType.numberWithOptions(decimal: true),
                    inputFormatters: [FilteringTextInputFormatter.allow(RegExp(r'[0-9.]')), LengthLimitingTextInputFormatter(10)])),
            const SizedBox(height: 12),
          ],
          FormFieldBox(
              label: reason ? 'Reason' : 'Note',
              required: reason,
              child: TextFormField(
                  controller: _note,
                  maxLength: 300,
                  validator: (v) => reason && (v ?? '').trim().isEmpty ? 'Say why' : null)),
          if (widget.action == 'bounce' && c.receiptId != null)
            const Padding(
                padding: EdgeInsets.only(bottom: 12),
                child: Text('This cheque is linked to a receipt. Reverse that receipt separately so the member\'s dues come back.',
                    style: TextStyle(fontSize: 12))),
          AppPrimaryButton(label: widget.label, isLoading: _saving, onPressed: _saving ? null : _save),
        ]),
      ),
    );
  }
}
