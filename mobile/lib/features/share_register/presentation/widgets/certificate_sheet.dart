import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:ar_society_app/features/auth/presentation/providers/auth_provider.dart';
import 'package:ar_society_app/features/maintenance_billing/presentation/widgets/billing_sheet_frame.dart';
import 'package:ar_society_app/features/share_register/data/share_register_api.dart';
import 'package:ar_society_app/features/share_register/presentation/providers/share_register_providers.dart';
import 'package:ar_society_app/features/society_structure/data/models/structure_models.dart';
import 'package:ar_society_app/features/society_structure/presentation/providers/structure_providers.dart';
import 'package:ar_society_app/features/vendor/presentation/widgets/procurement_widgets.dart' show DateField;
import 'package:ar_society_app/shared/widgets/app_form.dart';
import 'package:ar_society_app/shared/widgets/app_widgets.dart';
import 'package:ar_society_app/core/api/api_client.dart';
import 'package:ar_society_app/core/theme/app_theme.dart';

/// Issue a share certificate to a member's flat, or — when [replacing] is given — transfer that certificate to a new
/// holder: the old one is closed and this new one issued in its place. Closes with `true` when saved.
class CertificateSheet extends ConsumerStatefulWidget {
  final ShareCertificate? replacing;
  const CertificateSheet({super.key, this.replacing});

  @override
  ConsumerState<CertificateSheet> createState() => _CertificateSheetState();
}

class _CertificateSheetState extends ConsumerState<CertificateSheet> {
  final _form = GlobalKey<FormState>();
  late final ShareCertificate? old = widget.replacing;
  final _holder = TextEditingController();
  final _number = TextEditingController();
  late final _shares = TextEditingController(text: old?.shareCount.toString() ?? '5');
  late final _face = TextEditingController(text: old == null ? '50' : old!.faceValue.toStringAsFixed(2));
  late final _from = TextEditingController(text: old?.distinctiveFrom?.toString());
  late final _to = TextEditingController(text: old?.distinctiveTo?.toString());
  final _remarks = TextEditingController();
  FlatModel? _flat;
  DateTime? _issued = DateTime.now();
  bool _saving = false;

  @override
  void dispose() {
    for (final c in [_holder, _number, _shares, _face, _from, _to, _remarks]) {
      c.dispose();
    }
    super.dispose();
  }

  String? _t(TextEditingController c) => c.text.trim().isEmpty ? null : c.text.trim();

  String? _whole(String? v, String what) {
    final n = int.tryParse((v ?? '').trim());
    return n == null || n <= 0 ? 'Enter $what' : null;
  }

  Future<void> _save() async {
    if (!_form.currentState!.validate()) return;
    setState(() => _saving = true);
    final body = <String, dynamic>{
      'holder_name': _holder.text.trim(),
      'certificate_number': _number.text.trim(),
      'share_count': int.parse(_shares.text.trim()),
      'face_value': _face.text.trim(),
      if (_t(_from) != null) 'distinctive_from': int.parse(_from.text.trim()),
      if (_t(_to) != null) 'distinctive_to': int.parse(_to.text.trim()),
      'issue_date': apiDate(_issued!),
      if (_t(_remarks) != null) 'remarks': _t(_remarks),
    };
    try {
      final api = ref.read(shareRegisterApiProvider);
      if (old != null) {
        await api.transfer(old!.id, body);
      } else {
        final societyId = ref.read(currentUserProvider)?.societyId;
        await api.issue({...body, 'flat_id': _flat!.id, if (societyId != null) 'society_id': societyId});
      }
      ref.invalidate(shareLedgerProvider);
      ref.invalidate(shareCertificatesProvider);
      if (mounted) {
        AppToast.success(context, old == null ? 'Certificate issued' : 'Certificate transferred');
        Navigator.pop(context, true);
      }
    } catch (err) {
      if (mounted) {
        setState(() => _saving = false);
        showErrorToast(context, err);
      }
    }
  }

  Widget _field(TextEditingController c, String label,
          {int max = 100, String? Function(String?)? validator, TextInputType? keyboard,
          List<TextInputFormatter>? formatters, String? helper, bool required = false}) =>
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
              validator: validator,
            )),
      );

  @override
  Widget build(BuildContext context) {
    final digits = [FilteringTextInputFormatter.digitsOnly];
    Widget pair(Widget a, Widget b) => Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Expanded(child: a),
          const SizedBox(width: 12),
          Expanded(child: b),
        ]);
    final flats = ref.watch(flatsBySocietyProvider);
    return BillingSheetFrame(
      title: old == null ? 'Issue a share certificate' : 'Transfer certificate ${old!.certificateNumber}',
      subtitle: old == null ? null : 'From ${old!.holderName}, flat ${old!.flatLabel}. The old certificate is closed.',
      child: Form(
        key: _form,
        child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          if (old == null)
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
          _field(_holder, old == null ? 'Holder name' : 'New holder name',
              max: 255, required: true,
              helper: 'As printed on the certificate (joint holders: write both names)',
              validator: (v) => (v ?? '').trim().isEmpty ? 'Enter the holder\'s name' : null),
          pair(
            _field(_number, 'Certificate no.', max: 30, required: true,
                validator: (v) => (v ?? '').trim().isEmpty ? 'Enter the number' : null),
            _field(_shares, 'Shares', max: 6, keyboard: TextInputType.number, formatters: digits, required: true,
                validator: (v) => _whole(v, 'the number of shares')),
          ),
          pair(
            _field(_face, 'Face value (₹ per share)', max: 10,
                keyboard: const TextInputType.numberWithOptions(decimal: true),
                formatters: [FilteringTextInputFormatter.allow(RegExp(r'[0-9.]'))],
                required: true,
                validator: (v) {
                  final n = double.tryParse((v ?? '').trim());
                  return n == null || n <= 0 ? 'Enter the face value' : null;
                }),
            Padding(
              padding: const EdgeInsets.only(bottom: 12),
              child: FormFieldBox(
                  label: 'Issue date',
                  required: true,
                  child: DateField(
                      label: '', value: _issued, required: true, lastDate: DateTime.now(),
                      onChanged: (d) => setState(() => _issued = d))),
            ),
          ),
          pair(
            _field(_from, 'Share numbers from', max: 9, keyboard: TextInputType.number, formatters: digits,
                validator: (v) {
                  final hasFrom = (v ?? '').trim().isNotEmpty;
                  if (hasFrom != _to.text.trim().isNotEmpty) return 'Give both ends, or neither';
                  return null;
                }),
            _field(_to, 'to', max: 9, keyboard: TextInputType.number, formatters: digits,
                validator: (v) {
                  final a = int.tryParse(_from.text.trim());
                  final b = int.tryParse((v ?? '').trim());
                  final n = int.tryParse(_shares.text.trim());
                  if (a == null || b == null || n == null) return null;
                  if (b < a) return 'Must not be below the first number';
                  return b - a + 1 == n ? null : '$a to $b is ${b - a + 1} shares, not $n';
                }),
          ),
          _field(_remarks, 'Remarks', max: 1000),
          const SizedBox(height: 4),
          AppPrimaryButton(
            label: old == null ? 'Issue certificate' : 'Transfer',
            isLoading: _saving,
            onPressed: _saving ? null : _save,
          ),
        ]),
      ),
    );
  }
}
