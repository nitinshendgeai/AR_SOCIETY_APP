import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'package:ar_society_app/core/api/api_client.dart' show friendlyErrorMessage;
import 'package:ar_society_app/core/l10n/app_locale.dart';
import 'package:ar_society_app/features/auth/presentation/providers/auth_provider.dart';
import 'package:ar_society_app/features/shifting/data/shifting_api.dart';
import 'package:ar_society_app/shared/widgets/app_form.dart';
import 'package:ar_society_app/shared/widgets/app_widgets.dart';

/// The amounts for inward and outward shifting. Saving the first time makes the account group and its two ledgers.
class ShiftingSettingsScreen extends ConsumerStatefulWidget {
  const ShiftingSettingsScreen({super.key});

  @override
  ConsumerState<ShiftingSettingsScreen> createState() => _ShiftingSettingsScreenState();
}

class _ShiftingSettingsScreenState extends ConsumerState<ShiftingSettingsScreen> {
  final _form = GlobalKey<FormState>();
  final _inward = TextEditingController(text: '5000');
  final _outward = TextEditingController(text: '5000');
  Json? _settings;
  String? _error, _loadError;
  bool _loading = true, _saving = false, _offerMove = false;

  String get _societyId => ref.read(currentUserProvider)?.societyId ?? '';

  @override
  void initState() {
    super.initState();
    _load();
  }

  @override
  void dispose() {
    _inward.dispose();
    _outward.dispose();
    super.dispose();
  }

  Future<void> _load() async {
    setState(() {
      _loading = true;
      _loadError = null;
    });
    try {
      final s = await ref.read(shiftingApiProvider).settings(_societyId);
      if (!mounted) return;
      if (s['configured'] == true) {
        _inward.text = '${s['inward_amount']}';
        _outward.text = '${s['outward_amount']}';
      }
      setState(() {
        _settings = s;
        _loading = false;
      });
    } catch (e) {
      if (mounted) {
        setState(() {
          _loadError = friendlyErrorMessage(e);
          _loading = false;
        });
      }
    }
  }

  Future<void> _save({bool move = false}) async {
    if (!(_form.currentState?.validate() ?? false)) return;
    setState(() {
      _saving = true;
      _error = null;
    });
    try {
      final s = await ref.read(shiftingApiProvider).saveSettings(_societyId, {
        'inward_amount': _inward.text.trim(),
        'outward_amount': _outward.text.trim(),
        if (move) 'move_existing_ledgers': true,
      });
      if (!mounted) return;
      ref.invalidate(shiftingMeProvider);
      setState(() {
        _settings = s;
        _offerMove = false;
      });
      AppToast.success(context, 'Shifting settings saved');
    } catch (e) {
      if (!mounted) return;
      final message = friendlyErrorMessage(e);
      setState(() {
        _error = message;
        // the server refuses to move a ledger that sits in another group unless asked to
        _offerMove = message.contains('already exists under');
      });
    } finally {
      if (mounted) setState(() => _saving = false);
    }
  }

  String? _amount(String? v) => (num.tryParse((v ?? '').trim()) ?? 0) > 0 ? null : context.tr('Enter an amount');

  @override
  Widget build(BuildContext context) {
    final s = _settings;
    final configured = s?['configured'] == true;
    return AppFormPage(
      title: 'Shifting settings',
      formKey: _form,
      submitLabel: 'Save',
      saving: _saving,
      onSubmit: _loading || _loadError != null ? null : _save,
      children: [
        if (_loadError != null) AppErrorState(message: _loadError!, onRetry: _load, compact: true),
        if (_error != null) AppErrorBanner(message: _error!),
        if (_offerMove)
          OutlinedButton(
              onPressed: _saving ? null : () => _save(move: true),
              child: Text(context.tr('Move it into the shifting group'))),
        FormSection(title: 'Amounts', children: [
          FormFieldBox(
              label: 'Inward amount (₹)',
              required: true,
              child: TextFormField(
                  key: const ValueKey('shifting-inward'),
                  controller: _inward,
                  keyboardType: const TextInputType.numberWithOptions(decimal: true),
                  validator: _amount)),
          FormFieldBox(
              label: 'Outward amount (₹)',
              required: true,
              child: TextFormField(
                  key: const ValueKey('shifting-outward'),
                  controller: _outward,
                  keyboardType: const TextInputType.numberWithOptions(decimal: true),
                  validator: _amount)),
        ]),
        FormSection(title: 'Accounts', columns: 1, children: [
          Text(configured
              ? '${s!['account_group']}: ${(s['inward_ledger'] as Map)['name']}, ${(s['outward_ledger'] as Map)['name']}'
              : context.tr('Saving creates the group "Shifting Charges Received" with its two ledgers')),
          FormSwitchTile(
              title: 'GST on shifting charges',
              subtitle: 'Off until its tax set-up and GST reporting are confirmed',
              value: false),
        ]),
      ],
    );
  }
}
