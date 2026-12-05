import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:ar_society_app/core/api/api_client.dart';
import 'package:ar_society_app/features/agm/presentation/providers/agm_providers.dart';
import 'package:ar_society_app/features/maintenance_billing/presentation/widgets/billing_sheet_frame.dart';
import 'package:ar_society_app/features/share_register/data/share_register_api.dart' show apiDate;
import 'package:ar_society_app/features/vendor/presentation/widgets/procurement_widgets.dart' show DateField;
import 'package:ar_society_app/shared/widgets/app_form.dart';
import 'package:ar_society_app/shared/widgets/app_widgets.dart';

/// Record a written proxy: which flat's member appointed whom to attend and vote for them.
class ProxySheet extends ConsumerStatefulWidget {
  final String meetingId;
  const ProxySheet({super.key, required this.meetingId});

  @override
  ConsumerState<ProxySheet> createState() => _ProxySheetState();
}

class _ProxySheetState extends ConsumerState<ProxySheet> {
  final _form = GlobalKey<FormState>();
  final _givenBy = TextEditingController();
  final _holder = TextEditingController();
  String? _flat;
  String? _holderFlat;
  DateTime? _received = DateTime.now();
  bool _saving = false;

  @override
  void dispose() {
    _givenBy.dispose();
    _holder.dispose();
    super.dispose();
  }

  Future<void> _save() async {
    if (!_form.currentState!.validate()) return;
    setState(() => _saving = true);
    try {
      await ref.read(agmApiProvider).addProxy(widget.meetingId, {
        'flat_id': _flat,
        'given_by': _givenBy.text.trim(),
        'holder_name': _holder.text.trim(),
        if (_holderFlat != null) 'holder_flat_id': _holderFlat,
        'received_on': apiDate(_received!),
      });
      ref.invalidate(agmProxiesProvider(widget.meetingId));
      ref.invalidate(agmQuorumProvider(widget.meetingId));
      if (mounted) {
        AppToast.success(context, 'Proxy recorded');
        Navigator.pop(context, true);
      }
    } catch (e) {
      if (mounted) {
        setState(() => _saving = false);
        showErrorToast(context, e);
      }
    }
  }

  Widget _flatDropdown(String label, String? value, ValueChanged<String?> onChanged, List<(String, String)> flats,
          {bool required = false}) =>
      Padding(
        padding: const EdgeInsets.only(bottom: 12),
        child: FormFieldBox(
            label: label,
            required: required,
            child: DropdownButtonFormField<String>(
              initialValue: value,
              isExpanded: true,
              decoration: const InputDecoration(),
              items: [
                if (!required) const DropdownMenuItem<String>(value: null, child: Text('Not a member of the society')),
                for (final f in flats) DropdownMenuItem(value: f.$1, child: Text(f.$2)),
              ],
              onChanged: onChanged,
              validator: required ? (v) => v == null ? 'Choose the flat' : null : null,
            )),
      );

  @override
  Widget build(BuildContext context) {
    final flats = ref.watch(agmFlatsProvider);
    return BillingSheetFrame(
      title: 'Record a proxy',
      subtitle: 'One proxy per flat for this meeting. It can be revoked and replaced.',
      child: Form(
        key: _form,
        child: flats.when(
          loading: () => const LinearProgressIndicator(),
          error: (e, _) => Text(friendlyErrorMessage(e)),
          data: (list) => Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
            _flatDropdown('Flat giving the proxy', _flat, (v) => setState(() => _flat = v), list, required: true),
            Padding(
              padding: const EdgeInsets.only(bottom: 12),
              child: FormFieldBox(
                  label: 'Member who appointed the proxy',
                  required: true,
                  child: TextFormField(
                      controller: _givenBy,
                      maxLength: 200,
                      decoration: const InputDecoration(counterText: ''),
                      validator: (v) => (v ?? '').trim().isEmpty ? 'Enter the member\'s name' : null)),
            ),
            Padding(
              padding: const EdgeInsets.only(bottom: 12),
              child: FormFieldBox(
                  label: 'Proxy holder (attends and votes)',
                  required: true,
                  child: TextFormField(
                      controller: _holder,
                      maxLength: 200,
                      decoration: const InputDecoration(counterText: ''),
                      validator: (v) => (v ?? '').trim().isEmpty ? 'Enter the holder\'s name' : null)),
            ),
            _flatDropdown('Holder\'s flat', _holderFlat, (v) => setState(() => _holderFlat = v), list),
            Padding(
              padding: const EdgeInsets.only(bottom: 12),
              child: FormFieldBox(
                  label: 'Received on',
                  required: true,
                  child: DateField(label: '', value: _received, required: true, lastDate: DateTime.now(), onChanged: (d) => setState(() => _received = d))),
            ),
            AppPrimaryButton(label: 'Record proxy', isLoading: _saving, onPressed: _saving ? null : _save),
          ]),
        ),
      ),
    );
  }
}
