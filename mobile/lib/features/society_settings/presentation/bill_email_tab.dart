import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:intl/intl.dart';
import 'package:ar_society_app/core/api/api_client.dart';
import 'package:ar_society_app/core/l10n/app_locale.dart';
import 'package:ar_society_app/core/motion/loading.dart';
import 'package:ar_society_app/core/theme/app_theme.dart';
import 'package:ar_society_app/features/auth/presentation/providers/auth_provider.dart';
import 'package:ar_society_app/features/maintenance_billing/data/bill_email_api.dart';
import 'package:ar_society_app/shared/widgets/app_form.dart';
import 'package:ar_society_app/shared/widgets/app_widgets.dart';

/// Society Settings > Bill email: the Gmail account bills are sent from. Only the Society Admin changes it.
class BillEmailTab extends ConsumerWidget {
  final String societyId;
  const BillEmailTab({super.key, required this.societyId});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final canEdit = ref.watch(currentUserProvider)?.roles.contains('Society Admin') ?? false;
    return ref.watch(billEmailSettingsProvider(societyId)).when(
          skipLoadingOnRefresh: true,
          loading: () => const AppLoader(),
          error: (e, _) => AppErrorState(
              message: friendlyErrorMessage(e), onRetry: () => ref.invalidate(billEmailSettingsProvider(societyId))),
          data: (s) => _Form(societyId: societyId, settings: s, canEdit: canEdit),
        );
  }
}

class _Form extends ConsumerStatefulWidget {
  final String societyId;
  final BillEmailSettings settings;
  final bool canEdit;
  const _Form({required this.societyId, required this.settings, required this.canEdit});

  @override
  ConsumerState<_Form> createState() => _BillEmailFormState();
}

class _BillEmailFormState extends ConsumerState<_Form> with AutomaticKeepAliveClientMixin {
  final _key = GlobalKey<FormState>();
  late final _address = TextEditingController(text: widget.settings.gmailAddress);
  late final _sender = TextEditingController(text: widget.settings.senderName);
  late final _replyTo = TextEditingController(text: widget.settings.replyTo);
  final _password = TextEditingController(); // never filled from the server
  late bool _enabled = widget.settings.isEnabled;
  bool _busy = false, _showPassword = false;

  @override
  bool get wantKeepAlive => true;

  @override
  void dispose() {
    for (final c in [_address, _sender, _replyTo, _password]) {
      c.dispose();
    }
    super.dispose();
  }

  bool get _needsPassword =>
      !widget.settings.configured || _address.text.trim().toLowerCase() != widget.settings.gmailAddress;

  Future<void> _run(Future<String> Function(BillEmailApi api) action) async {
    setState(() => _busy = true);
    final messenger = ScaffoldMessenger.of(context);
    try {
      final message = await action(ref.read(billEmailApiProvider));
      messenger.showSnackBar(SnackBar(content: Text(message)));
    } catch (e) {
      messenger.showSnackBar(SnackBar(content: Text(friendlyErrorMessage(e))));
    } finally {
      ref.invalidate(billEmailSettingsProvider(widget.societyId));
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _save() async {
    if (!_key.currentState!.validate()) return;
    final saved = context.tr('Settings saved');
    await _run((api) async {
      await api.saveSettings(widget.societyId,
          gmailAddress: _address.text.trim(),
          senderName: _sender.text.trim(),
          replyTo: _replyTo.text.trim(),
          appPassword: _password.text,
          isEnabled: _enabled);
      _password.clear();
      return saved;
    });
  }

  Future<void> _remove() async {
    final removed = context.tr('Account removed');
    final yes = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: Text(context.tr('Remove this Gmail account?')),
        content: Text(context.tr('The saved App Password is deleted and bills can no longer be emailed.')),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx), child: Text(context.tr('Cancel'))),
          TextButton(
              key: const Key('bill-email-remove-confirm'),
              style: TextButton.styleFrom(foregroundColor: AppTheme.error),
              onPressed: () => Navigator.pop(ctx, true),
              child: Text(context.tr('Remove'))),
        ],
      ),
    );
    if (yes != true) return;
    await _run((api) async {
      await api.removeSettings(widget.societyId);
      for (final c in [_address, _sender, _replyTo, _password]) {
        c.clear();
      }
      _enabled = false;
      return removed;
    });
  }

  String? _required(String? v) => (v ?? '').trim().isEmpty ? context.tr('Required') : null;

  Widget _field(String key, TextEditingController c, {String? Function(String?)? validator, String? hint}) =>
      TextFormField(
        key: Key(key),
        controller: c,
        enabled: widget.canEdit && !_busy,
        validator: validator,
        decoration: InputDecoration(hintText: hint),
      );

  @override
  Widget build(BuildContext context) {
    super.build(context);
    final s = widget.settings;
    final edit = widget.canEdit && !_busy;
    return Form(
      key: _key,
      child: SettingsColumn(
        save: widget.canEdit
            ? ElevatedButton(
                key: const Key('bill-email-save'),
                style: ElevatedButton.styleFrom(minimumSize: const Size(48, 48)),
                onPressed: _busy ? null : _save,
                child: Text(context.tr('Save')),
              )
            : null,
        children: [
          if (!widget.canEdit)
            Text(context.tr('Only the Society Admin can change this'),
                style: TextStyle(color: AppTheme.textSecondary)),
          FormSection(
            title: context.tr('Gmail account'),
            description: context.tr('Maintenance bills are emailed from this account.'),
            children: [
              FormFieldBox(
                  label: 'Gmail address',
                  required: true,
                  child: _field('bill-email-address', _address, validator: _required)),
              FormFieldBox(
                  label: 'Name residents see',
                  required: true,
                  child: _field('bill-email-sender', _sender, validator: _required)),
              FormFieldBox(label: 'Reply-to (optional)', child: _field('bill-email-reply', _replyTo)),
              if (widget.canEdit)
                FormFieldBox(
                  label: 'App Password',
                  helper: s.configured
                      ? context.tr('Saved. Type a new one only to replace it.')
                      : context.tr('The 16-letter code Google creates, not your Gmail password.'),
                  child: TextFormField(
                    key: const Key('bill-email-password'),
                    controller: _password,
                    enabled: edit,
                    obscureText: !_showPassword,
                    autocorrect: false,
                    enableSuggestions: false,
                    validator: (v) => _needsPassword ? _required(v) : null,
                    decoration: InputDecoration(
                      suffixIcon: IconButton(
                        tooltip: context.tr(_showPassword ? 'Hide password' : 'Show password'),
                        icon: Icon(_showPassword ? Icons.visibility_off_rounded : Icons.visibility_rounded),
                        onPressed: () => setState(() => _showPassword = !_showPassword),
                      ),
                    ),
                  ),
                ),
            ],
          ),
          if (widget.canEdit)
            ExpansionTile(
              title: Text(context.tr('How to create an App Password')),
              childrenPadding: const EdgeInsets.fromLTRB(16, 0, 16, 12),
              expandedCrossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(context.tr('1. Turn on 2-Step Verification for the Gmail account.')),
                Text(context.tr('2. Open myaccount.google.com/apppasswords.')),
                Text(context.tr('3. Type a name such as DuxOS and press Create.')),
                Text(context.tr('4. Copy the 16-letter code into App Password here.')),
              ],
            ),
          FormSection(
            title: context.tr('Sending'),
            columns: 1,
            children: [
              FormSwitchTile(
                key: const Key('bill-email-enabled'),
                title: context.tr('Send bills from this account'),
                value: _enabled,
                onChanged: edit ? (v) => setState(() => _enabled = v) : null,
              ),
              Text(
                s.lastTestAt == null
                    ? context.tr('Not tested yet')
                    : '${context.tr(s.lastTestOk == true ? 'Last test passed' : 'Last test failed')}: '
                        '${DateFormat('d MMM yyyy, h:mm a').format(s.lastTestAt!)}'
                        '${s.lastTestError == null ? '' : '\n${s.lastTestError}'}',
                style: TextStyle(color: AppTheme.textSecondary),
              ),
              if (widget.canEdit && s.configured) ...[
                Text(context.tr('The test message goes to your own login email.'),
                    style: TextStyle(fontSize: 12, color: AppTheme.textSecondary)),
                Wrap(spacing: 12, runSpacing: 8, children: [
                  OutlinedButton(
                    key: const Key('bill-email-test'),
                    style: OutlinedButton.styleFrom(minimumSize: const Size(48, 48)),
                    onPressed: _busy
                        ? null
                        : () => _run((api) async => (await api.testSettings(widget.societyId)).message),
                    child: Text(context.tr('Test connection')),
                  ),
                  TextButton(
                    key: const Key('bill-email-remove'),
                    style: TextButton.styleFrom(
                        foregroundColor: AppTheme.error, minimumSize: const Size(48, 48)),
                    onPressed: _busy ? null : _remove,
                    child: Text(context.tr('Remove account')),
                  ),
                ]),
              ],
              if (_busy) const LinearProgressIndicator(),
            ],
          ),
        ],
      ),
    );
  }
}
