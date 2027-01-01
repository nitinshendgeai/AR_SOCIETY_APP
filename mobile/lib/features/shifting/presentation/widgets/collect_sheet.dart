import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:intl/intl.dart';

import 'package:ar_society_app/core/api/api_client.dart' show friendlyErrorMessage;
import 'package:ar_society_app/core/l10n/app_locale.dart';
import 'package:ar_society_app/features/shifting/data/shifting_api.dart';
import 'package:ar_society_app/features/shifting/presentation/widgets/shifting_widgets.dart';
import 'package:ar_society_app/shared/widgets/app_form.dart';
import 'package:ar_society_app/shared/widgets/app_widgets.dart';

/// Records the money against an approved request and issues the receipt. The amount is the request's own. Closes with
/// true once saved; the society's usual cash or bank ledger is used.
class CollectSheet extends ConsumerStatefulWidget {
  final Json request;
  const CollectSheet({super.key, required this.request});

  @override
  ConsumerState<CollectSheet> createState() => _CollectSheetState();
}

class _CollectSheetState extends ConsumerState<CollectSheet> {
  final _ref = TextEditingController();
  final _bank = TextEditingController();
  final _remarks = TextEditingController();
  DateTime _date = DateTime.now();
  String _mode = 'cash';
  String? _error;
  bool _saving = false;

  @override
  void dispose() {
    _ref.dispose();
    _bank.dispose();
    _remarks.dispose();
    super.dispose();
  }

  Future<void> _save() async {
    if (_saving) return;
    if (_mode != 'cash' && _ref.text.trim().isEmpty) {
      setState(() => _error = context.tr('Enter the reference or cheque number'));
      return;
    }
    setState(() {
      _saving = true;
      _error = null;
    });
    try {
      await ref.read(shiftingApiProvider).collect('${widget.request['id']}', {
        'payment_date': DateFormat('yyyy-MM-dd').format(_date),
        'payment_mode': _mode,
        'amount': widget.request['amount'],
        if (_ref.text.trim().isNotEmpty) 'transaction_ref': _ref.text.trim(),
        if (_bank.text.trim().isNotEmpty) 'bank_name': _bank.text.trim(),
        if (_remarks.text.trim().isNotEmpty) 'remarks': _remarks.text.trim(),
      });
      if (mounted) Navigator.of(context).pop(true);
    } catch (e) {
      if (mounted) {
        setState(() {
          _saving = false;
          _error = friendlyErrorMessage(e);
        });
      }
    }
  }

  @override
  Widget build(BuildContext context) => AppSheetFrame(
        title: 'Collect shifting charge',
        subtitle: '${widget.request['request_number']} · ${widget.request['flat']}',
        child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          Text('${context.tr('Amount')}: ${shiftingAmount(widget.request['amount'])}',
              style: Theme.of(context).textTheme.titleLarge),
          const SizedBox(height: 14),
          FormFieldBox(
            label: 'Payment date',
            child: FormDateField(
              value: _date,
              hint: context.tr('Select date'),
              format: (d) => DateFormat('d MMM yyyy').format(d),
              onTap: () async {
                final picked = await showDatePicker(
                    context: context, initialDate: _date, firstDate: DateTime(2000), lastDate: DateTime.now());
                if (picked != null) setState(() => _date = picked);
              },
            ),
          ),
          const SizedBox(height: 12),
          FormFieldBox(
            label: 'Payment mode',
            child: DropdownButtonFormField<String>(
              key: const ValueKey('shifting-mode'),
              value: _mode,
              items: [
                for (final m in shiftingPaymentModes.entries) DropdownMenuItem(value: m.key, child: Text(context.tr(m.value)))
              ],
              onChanged: (v) => setState(() => _mode = v ?? 'cash'),
            ),
          ),
          if (_mode != 'cash') ...[
            const SizedBox(height: 12),
            FormFieldBox(
              label: 'Reference or cheque number',
              required: true,
              child: TextField(key: const ValueKey('shifting-ref'), controller: _ref, maxLength: 100),
            ),
            FormFieldBox(label: 'Bank name', child: TextField(controller: _bank, maxLength: 100)),
          ],
          const SizedBox(height: 12),
          FormFieldBox(label: 'Remarks', child: TextField(controller: _remarks, maxLength: 1000)),
          if (_error != null) ...[const SizedBox(height: 8), AppErrorBanner(message: _error!)],
          const SizedBox(height: 18),
          AppPrimaryButton(
              key: const ValueKey('shifting-collect-save'),
              label: 'Issue receipt',
              isLoading: _saving,
              onPressed: _save),
        ]),
      );
}
