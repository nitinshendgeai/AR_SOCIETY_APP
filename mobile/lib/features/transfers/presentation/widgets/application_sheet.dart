import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:ar_society_app/core/api/api_client.dart';
import 'package:ar_society_app/core/theme/app_theme.dart';
import 'package:ar_society_app/features/auth/presentation/providers/auth_provider.dart';
import 'package:ar_society_app/features/maintenance_billing/presentation/widgets/billing_sheet_frame.dart';
import 'package:ar_society_app/features/share_register/data/share_register_api.dart' show apiDate, rupees;
import 'package:ar_society_app/features/society_structure/data/models/structure_models.dart';
import 'package:ar_society_app/features/society_structure/presentation/providers/structure_providers.dart';
import 'package:ar_society_app/features/transfers/data/transfers_api.dart';
import 'package:ar_society_app/features/transfers/presentation/providers/transfers_providers.dart';
import 'package:ar_society_app/features/vendor/presentation/widgets/procurement_widgets.dart' show DateField;
import 'package:ar_society_app/shared/widgets/app_form.dart';
import 'package:ar_society_app/shared/widgets/app_widgets.dart';

/// File a transfer application for a flat, with the fees it will carry shown as the type and price are entered.
/// Closes with the new application's id when saved.
class ApplicationSheet extends ConsumerStatefulWidget {
  const ApplicationSheet({super.key});

  @override
  ConsumerState<ApplicationSheet> createState() => _ApplicationSheetState();
}

class _ApplicationSheetState extends ConsumerState<ApplicationSheet> {
  final _form = GlobalKey<FormState>();
  final _from = TextEditingController();
  final _to = TextEditingController();
  final _phone = TextEditingController();
  final _email = TextEditingController();
  final _heir = TextEditingController();
  final _price = TextEditingController();
  FlatModel? _flat;
  String _type = 'sale';
  DateTime? _agreement;
  FeeBreakdown? _fees;
  bool _saving = false;
  int _calcSeq = 0;

  @override
  void initState() {
    super.initState();
    _recalc();
  }

  @override
  void dispose() {
    for (final c in [_from, _to, _phone, _email, _heir, _price]) {
      c.dispose();
    }
    super.dispose();
  }

  String? _t(TextEditingController c) => c.text.trim().isEmpty ? null : c.text.trim();

  Future<void> _recalc() async {
    final seq = ++_calcSeq;
    try {
      final f = await ref.read(transfersApiProvider).calculate(
          type: _type,
          consideration: double.tryParse(_price.text.trim()),
          societyId: ref.read(currentUserProvider)?.societyId);
      if (mounted && seq == _calcSeq) setState(() => _fees = f);
    } catch (_) {
      if (mounted && seq == _calcSeq) setState(() => _fees = null);   // the preview is a courtesy; filing still works
    }
  }

  Future<void> _save() async {
    if (!_form.currentState!.validate()) return;
    setState(() => _saving = true);
    try {
      final app = await ref.read(transfersApiProvider).create({
        'society_id': ref.read(currentUserProvider)?.societyId,
        'flat_id': _flat!.id,
        'transfer_type': _type,
        'transferor_name': _from.text.trim(),
        'transferee_name': _to.text.trim(),
        if (_t(_phone) != null) 'transferee_phone': _t(_phone),
        if (_t(_email) != null) 'transferee_email': _t(_email),
        if (_type == 'inheritance' && _t(_heir) != null) 'heir_relationship': _t(_heir),
        if (_t(_price) != null) 'consideration': _t(_price),
        if (_agreement != null) 'agreement_date': apiDate(_agreement!),
      });
      ref.invalidate(transfersProvider);
      if (mounted) {
        AppToast.success(context, 'Application ${app.number} filed');
        Navigator.pop(context, app.id);
      }
    } catch (e) {
      if (mounted) {
        setState(() => _saving = false);
        showErrorToast(context, e);
      }
    }
  }

  Widget _field(TextEditingController c, String label,
          {int max = 255, bool required = false, String? helper, TextInputType? keyboard,
          List<TextInputFormatter>? formatters, String? Function(String?)? validator, VoidCallback? onChanged}) =>
      Padding(
        padding: const EdgeInsets.only(bottom: 12),
        child: FormFieldBox(
            label: label,
            required: required,
            child: TextFormField(
              controller: c,
              keyboardType: keyboard,
              inputFormatters: [LengthLimitingTextInputFormatter(max), ...?formatters],
              decoration: InputDecoration(helperText: helper, counterText: ''),
              onChanged: onChanged == null ? null : (_) => onChanged(),
              validator: validator ?? (required ? (v) => (v ?? '').trim().isEmpty ? 'This is required' : null : null),
            )),
      );

  @override
  Widget build(BuildContext context) {
    final flats = ref.watch(flatsBySocietyProvider);
    final fees = _fees;
    return BillingSheetFrame(
      title: 'New transfer application',
      subtitle: 'A flat can have one transfer in progress at a time.',
      child: Form(
        key: _form,
        child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          flats.when(
            loading: () => const LinearProgressIndicator(),
            error: (e, _) => Text(friendlyErrorMessage(e), style: TextStyle(color: AppTheme.error)),
            data: (list) => Padding(
              padding: const EdgeInsets.only(bottom: 12),
              child: FormFieldBox(
                  label: 'Flat',
                  required: true,
                  child: DropdownButtonFormField<FlatModel>(
                    initialValue: _flat,
                    isExpanded: true,
                    decoration: const InputDecoration(),
                    items: [
                      for (final f in list.where((f) => f.isActive))
                        DropdownMenuItem(value: f, child: Text('${f.wingName ?? ''} / ${f.flatNumber}')),
                    ],
                    onChanged: (f) => setState(() => _flat = f),
                    validator: (v) => v == null ? 'Choose the flat' : null,
                  )),
            ),
          ),
          Padding(
            padding: const EdgeInsets.only(bottom: 12),
            child: FormFieldBox(
                label: 'Type of transfer',
                required: true,
                child: DropdownButtonFormField<String>(
                  initialValue: _type,
                  decoration: const InputDecoration(),
                  items: [for (final t in kTransferTypes) DropdownMenuItem(value: t.$1, child: Text(t.$2))],
                  onChanged: (v) {
                    setState(() => _type = v ?? 'sale');
                    _recalc();
                  },
                )),
          ),
          _field(_from, 'Transferor (current member)', required: true),
          _field(_to, 'Transferee (new member)', required: true),
          _field(_phone, 'Transferee phone', max: 20, keyboard: TextInputType.phone,
              validator: (v) => (v ?? '').trim().isEmpty || RegExp(r'^\+?\d{7,15}$').hasMatch(v!.replaceAll(RegExp(r'[\s\-()]'), ''))
                  ? null
                  : 'Enter a valid phone number'),
          _field(_email, 'Transferee email', keyboard: TextInputType.emailAddress),
          if (_type == 'inheritance') _field(_heir, 'Relation to the deceased member', max: 60),
          _field(_price, _type == 'sale' ? 'Sale price (₹)' : 'Consideration (₹)',
              max: 14,
              required: _type == 'sale',
              keyboard: const TextInputType.numberWithOptions(decimal: true),
              formatters: [FilteringTextInputFormatter.allow(RegExp(r'[0-9.]'))],
              onChanged: _recalc,
              validator: (v) {
                final t = (v ?? '').trim();
                if (t.isEmpty) return _type == 'sale' ? 'A sale needs the sale price' : null;
                final n = double.tryParse(t);
                return n == null || n < 0 ? 'Enter a valid amount' : null;
              }),
          Padding(
            padding: const EdgeInsets.only(bottom: 12),
            child: FormFieldBox(
                label: 'Agreement date',
                child: DateField(label: '', value: _agreement, lastDate: DateTime.now(), onChanged: (d) => setState(() => _agreement = d))),
          ),
          if (fees != null) _FeeCard(fees: fees),
          const SizedBox(height: 8),
          AppPrimaryButton(label: 'File application', isLoading: _saving, onPressed: _saving ? null : _save),
        ]),
      ),
    );
  }
}

/// The fees a transfer carries, line by line.
class _FeeCard extends StatelessWidget {
  final FeeBreakdown fees;
  const _FeeCard({required this.fees});

  @override
  Widget build(BuildContext context) {
    Widget line(String label, double v, {bool bold = false}) => Padding(
          padding: const EdgeInsets.symmetric(vertical: 2),
          child: Row(children: [
            Expanded(child: Text(label, style: TextStyle(fontWeight: bold ? FontWeight.w700 : FontWeight.w400))),
            Text(rupees(v), style: TextStyle(fontWeight: bold ? FontWeight.w700 : FontWeight.w500)),
          ]),
        );
    return Card(
      margin: EdgeInsets.zero,
      child: Padding(
        padding: const EdgeInsets.all(12),
        child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          Text('Fees for this transfer', style: TextStyle(fontSize: 13, fontWeight: FontWeight.w700, color: AppTheme.primary)),
          const SizedBox(height: 6),
          line('Transfer fee', fees.transferFee),
          line('Premium', fees.premium),
          line('Entrance fee', fees.entranceFee),
          line('Share certificate fee', fees.shareFee),
          const Divider(height: 14),
          line('Total', fees.total, bold: true),
          for (final n in fees.notes)
            Padding(padding: const EdgeInsets.only(top: 4), child: Text(n, style: TextStyle(fontSize: 12, color: AppTheme.textSecondary))),
        ]),
      ),
    );
  }
}

class FeeCard extends StatelessWidget {
  final FeeBreakdown fees;
  const FeeCard({super.key, required this.fees});

  @override
  Widget build(BuildContext context) => _FeeCard(fees: fees);
}
