import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:ar_society_app/features/auth/presentation/providers/auth_provider.dart';
import 'package:ar_society_app/features/maintenance_billing/presentation/widgets/billing_sheet_frame.dart';
import 'package:ar_society_app/features/transfers/data/transfers_api.dart';
import 'package:ar_society_app/features/transfers/presentation/providers/transfers_providers.dart';
import 'package:ar_society_app/shared/widgets/app_form.dart';
import 'package:ar_society_app/shared/widgets/app_widgets.dart';

/// The society's transfer charges. A blank rate means that charge does not apply.
class TransferSettingsSheet extends ConsumerStatefulWidget {
  final TransferSettings current;
  const TransferSettingsSheet({super.key, required this.current});

  @override
  ConsumerState<TransferSettingsSheet> createState() => _TransferSettingsSheetState();
}

class _TransferSettingsSheetState extends ConsumerState<TransferSettingsSheet> {
  final _form = GlobalKey<FormState>();
  static String _s(double? v) => v == null ? '' : (v % 1 == 0 ? v.toStringAsFixed(0) : v.toString());
  late final _fee = TextEditingController(text: _s(widget.current.transferFee));
  late final _entrance = TextEditingController(text: _s(widget.current.entranceFee));
  late final _share = TextEditingController(text: _s(widget.current.shareFee));
  late final _percent = TextEditingController(text: _s(widget.current.premiumPercent));
  late final _cap = TextEditingController(text: _s(widget.current.premiumCap));
  late final _min = TextEditingController(text: _s(widget.current.premiumMinimum));
  bool _saving = false;

  @override
  void dispose() {
    for (final c in [_fee, _entrance, _share, _percent, _cap, _min]) {
      c.dispose();
    }
    super.dispose();
  }

  String? _amount(String? v, {double max = 1e11}) {
    final t = (v ?? '').trim();
    if (t.isEmpty) return null;
    final n = double.tryParse(t);
    return n == null || n < 0 || n > max ? 'Enter a valid amount' : null;
  }

  Future<void> _save() async {
    if (!_form.currentState!.validate()) return;
    final cap = double.tryParse(_cap.text.trim());
    final min = double.tryParse(_min.text.trim());
    if (cap != null && min != null && min > cap) {
      AppToast.error(context, 'The minimum premium cannot be above the cap');
      return;
    }
    setState(() => _saving = true);
    String? v(TextEditingController c) => c.text.trim().isEmpty ? null : c.text.trim();
    try {
      await ref.read(transfersApiProvider).saveSettings({
        'society_id': ref.read(currentUserProvider)?.societyId,
        'transfer_fee': v(_fee),
        'entrance_fee': v(_entrance),
        'share_fee': v(_share),
        'premium_percent': v(_percent),
        'premium_cap': v(_cap),
        'premium_minimum': v(_min),
      });
      ref.invalidate(transferSettingsProvider);
      if (mounted) {
        AppToast.success(context, 'Transfer charges saved');
        Navigator.pop(context, true);
      }
    } catch (e) {
      if (mounted) {
        setState(() => _saving = false);
        showErrorToast(context, e);
      }
    }
  }

  Widget _field(TextEditingController c, String label, {String? helper, double max = 1e11}) => Padding(
        padding: const EdgeInsets.only(bottom: 12),
        child: FormFieldBox(
            label: label,
            child: TextFormField(
              controller: c,
              keyboardType: const TextInputType.numberWithOptions(decimal: true),
              inputFormatters: [FilteringTextInputFormatter.allow(RegExp(r'[0-9.]')), LengthLimitingTextInputFormatter(14)],
              decoration: InputDecoration(helperText: helper),
              validator: (v) => _amount(v, max: max),
            )),
      );

  @override
  Widget build(BuildContext context) => BillingSheetFrame(
        title: 'Transfer charges',
        subtitle: 'Leave a charge blank if the society does not levy it. Filed applications keep the charges they were filed with.',
        child: Form(
          key: _form,
          child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
            _field(_fee, 'Transfer fee (₹)'),
            _field(_entrance, 'Entrance fee (₹)', helper: 'For admitting the new member'),
            _field(_share, 'Share certificate fee (₹)'),
            _field(_percent, 'Premium (% of the sale price)', helper: 'Sale and "other" transfers only', max: 100),
            _field(_cap, 'Premium cap (₹)', helper: 'The premium never exceeds this'),
            _field(_min, 'Minimum premium (₹)', helper: 'At least this when a premium applies'),
            AppPrimaryButton(label: 'Save charges', isLoading: _saving, onPressed: _saving ? null : _save),
          ]),
        ),
      );
}
