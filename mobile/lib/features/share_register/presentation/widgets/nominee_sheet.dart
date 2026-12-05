import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:ar_society_app/core/api/api_client.dart';
import 'package:ar_society_app/core/theme/app_theme.dart';
import 'package:ar_society_app/features/auth/presentation/providers/auth_provider.dart';
import 'package:ar_society_app/features/maintenance_billing/presentation/widgets/billing_sheet_frame.dart';
import 'package:ar_society_app/features/share_register/data/share_register_api.dart';
import 'package:ar_society_app/features/share_register/presentation/providers/share_register_providers.dart';
import 'package:ar_society_app/features/society_structure/data/models/structure_models.dart';
import 'package:ar_society_app/features/society_structure/presentation/providers/structure_providers.dart';
import 'package:ar_society_app/features/vendor/presentation/widgets/procurement_widgets.dart' show DateField;
import 'package:ar_society_app/shared/widgets/app_form.dart';
import 'package:ar_society_app/shared/widgets/app_widgets.dart';

/// Record a nominee for a member's flat, or change one. A flat's nominations may not add up to more than 100%, and a
/// nominee under 18 needs a guardian (the server checks both). Closes with `true` when saved or removed.
class NomineeSheet extends ConsumerStatefulWidget {
  final ShareNominee? existing;
  final String? flatId; // preselect the flat when adding from a flat's row
  const NomineeSheet({super.key, this.existing, this.flatId});

  @override
  ConsumerState<NomineeSheet> createState() => _NomineeSheetState();
}

class _NomineeSheetState extends ConsumerState<NomineeSheet> {
  final _form = GlobalKey<FormState>();
  late final ShareNominee? e = widget.existing;
  late final _member = TextEditingController(text: e?.memberName);
  late final _name = TextEditingController(text: e?.nomineeName);
  late final _relation = TextEditingController(text: e?.relationship);
  late final _percent = TextEditingController(
      text: e == null ? '' : (e!.sharePercent % 1 == 0 ? e!.sharePercent.toStringAsFixed(0) : e!.sharePercent.toString()));
  late final _guardian = TextEditingController(text: e?.guardianName);
  late final _phone = TextEditingController(text: e?.phone);
  late final _address = TextEditingController(text: e?.address);
  FlatModel? _flat;
  late DateTime? _dob = e?.dateOfBirth;
  late DateTime? _nominated = e?.nominationDate ?? DateTime.now();
  bool _saving = false;

  @override
  void dispose() {
    for (final c in [_member, _name, _relation, _percent, _guardian, _phone, _address]) {
      c.dispose();
    }
    super.dispose();
  }

  String? _t(TextEditingController c) => c.text.trim().isEmpty ? null : c.text.trim();

  bool get _minor {
    if (_dob == null) return false;
    final now = DateTime.now();
    var age = now.year - _dob!.year;
    if (now.month < _dob!.month || (now.month == _dob!.month && now.day < _dob!.day)) age--;
    return age < 18;
  }

  String? _phoneCheck(String? v) {
    final d = (v ?? '').trim().replaceAll(RegExp(r'[\s\-()]'), '');
    if (d.isEmpty) return null;
    return RegExp(r'^\+?\d{7,15}$').hasMatch(d) ? null : 'Enter a valid phone number';
  }

  Future<void> _save() async {
    if (!_form.currentState!.validate()) return;
    setState(() => _saving = true);
    try {
      final api = ref.read(shareRegisterApiProvider);
      if (e == null) {
        final societyId = ref.read(currentUserProvider)?.societyId;
        final body = <String, dynamic>{
          if (societyId != null) 'society_id': societyId,
          'flat_id': _flat!.id,
          'member_name': _member.text.trim(),
          'nominee_name': _name.text.trim(),
          'relationship_to_member': _t(_relation),
          'share_percent': _percent.text.trim(),
          'date_of_birth': _dob == null ? null : apiDate(_dob!),
          'guardian_name': _t(_guardian),
          'phone': _t(_phone),
          'address': _t(_address),
          'nomination_date': apiDate(_nominated!),
        };
        body.removeWhere((_, v) => v == null);
        await api.addNominee(body);
      } else {
        // Null clears an optional field on the server.
        await api.updateNominee(e!.id, {
          'nominee_name': _name.text.trim(),
          'relationship_to_member': _t(_relation),
          'share_percent': _percent.text.trim(),
          'date_of_birth': _dob == null ? null : apiDate(_dob!),
          'guardian_name': _t(_guardian),
          'phone': _t(_phone),
          'address': _t(_address),
        });
      }
      ref.invalidate(shareNomineesProvider);
      if (mounted) {
        AppToast.success(context, e == null ? 'Nominee added' : 'Saved');
        Navigator.pop(context, true);
      }
    } catch (err) {
      if (mounted) {
        setState(() => _saving = false);
        showErrorToast(context, err);
      }
    }
  }

  Future<void> _remove() async {
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: Text('Remove ${e!.nomineeName}?'),
        content: const Text('The nomination is taken off the register.'),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Keep it')),
          FilledButton(
              style: FilledButton.styleFrom(backgroundColor: AppTheme.error),
              onPressed: () => Navigator.pop(ctx, true),
              child: const Text('Remove')),
        ],
      ),
    );
    if (ok != true) return;
    setState(() => _saving = true);
    try {
      await ref.read(shareRegisterApiProvider).removeNominee(e!.id);
      ref.invalidate(shareNomineesProvider);
      if (mounted) {
        AppToast.success(context, 'Nominee removed');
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
          List<TextInputFormatter>? formatters, String? helper, bool required = false, bool enabled = true}) =>
      Padding(
        padding: const EdgeInsets.only(bottom: 12),
        child: FormFieldBox(
            label: label,
            required: required,
            child: TextFormField(
              controller: c,
              enabled: enabled,
              keyboardType: keyboard,
              inputFormatters: [LengthLimitingTextInputFormatter(max), ...?formatters],
              decoration: InputDecoration(helperText: helper, counterText: ''),
              validator: validator,
            )),
      );

  @override
  Widget build(BuildContext context) {
    Widget pair(Widget a, Widget b) => Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Expanded(child: a),
          const SizedBox(width: 12),
          Expanded(child: b),
        ]);
    final flats = ref.watch(flatsBySocietyProvider);
    return BillingSheetFrame(
      title: e == null ? 'Add a nominee' : 'Nominee ${e!.nomineeName}',
      subtitle: e == null ? null : 'Flat ${e!.flatLabel} · member ${e!.memberName}',
      child: Form(
        key: _form,
        child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          if (e == null) ...[
            flats.when(
              loading: () => const LinearProgressIndicator(),
              error: (err, _) => Text(friendlyErrorMessage(err), style: TextStyle(color: AppTheme.error)),
              data: (list) {
                _flat ??= list.where((f) => f.id == widget.flatId).firstOrNull;
                return Padding(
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
                );
              },
            ),
            _field(_member, 'Member (who nominates)', max: 255, required: true,
                validator: (v) => (v ?? '').trim().isEmpty ? 'Enter the member\'s name' : null),
          ],
          _field(_name, 'Nominee name', max: 255, required: true,
              validator: (v) => (v ?? '').trim().isEmpty ? 'Enter the nominee\'s name' : null),
          pair(
            _field(_relation, 'Relationship', max: 60, helper: 'e.g. Spouse, Son'),
            _field(_percent, 'Share (%)', max: 6, required: true,
                keyboard: const TextInputType.numberWithOptions(decimal: true),
                formatters: [FilteringTextInputFormatter.allow(RegExp(r'[0-9.]'))],
                validator: (v) {
                  final n = double.tryParse((v ?? '').trim());
                  return n == null || n <= 0 || n > 100 ? 'Enter 1 to 100' : null;
                }),
          ),
          Padding(
            padding: const EdgeInsets.only(bottom: 12),
            child: FormFieldBox(
                label: 'Date of birth',
                child: DateField(
                    label: '', value: _dob, lastDate: DateTime.now(), onChanged: (d) => setState(() => _dob = d))),
          ),
          if (_minor)
            _field(_guardian, 'Guardian name', max: 255, required: true, helper: 'The nominee is under 18',
                validator: (v) => (v ?? '').trim().isEmpty ? 'A guardian is needed for a minor' : null),
          pair(
            _field(_phone, 'Phone', max: 20, keyboard: TextInputType.phone, validator: _phoneCheck),
            e == null
                ? Padding(
                    padding: const EdgeInsets.only(bottom: 12),
                    child: FormFieldBox(
                        label: 'Nominated on',
                        required: true,
                        child: DateField(
                            label: '', value: _nominated, required: true, lastDate: DateTime.now(),
                            onChanged: (d) => setState(() => _nominated = d))),
                  )
                : const SizedBox.shrink(),
          ),
          _field(_address, 'Address', max: 500),
          const SizedBox(height: 4),
          AppPrimaryButton(
            label: e == null ? 'Add nominee' : 'Save',
            isLoading: _saving,
            onPressed: _saving ? null : _save,
          ),
          if (e != null) ...[
            const SizedBox(height: 8),
            TextButton.icon(
              onPressed: _saving ? null : _remove,
              icon: Icon(Icons.delete_outline_rounded, size: 18, color: AppTheme.error),
              label: Text('Remove this nominee', style: TextStyle(color: AppTheme.error)),
            ),
          ],
        ]),
      ),
    );
  }
}
