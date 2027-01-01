import 'package:file_picker/file_picker.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:intl/intl.dart';

import 'package:ar_society_app/core/l10n/app_locale.dart';
import 'package:ar_society_app/core/router/app_router.dart';
import 'package:ar_society_app/core/api/api_client.dart' show friendlyErrorMessage;
import 'package:ar_society_app/features/accounts/data/accounts_api.dart' show voucherDocumentMime;
import 'package:ar_society_app/features/shifting/data/shifting_api.dart';
import 'package:ar_society_app/features/shifting/presentation/widgets/shifting_widgets.dart';
import 'package:ar_society_app/features/auth/presentation/providers/auth_provider.dart';
import 'package:ar_society_app/shared/widgets/app_form.dart';
import 'package:ar_society_app/shared/widgets/app_widgets.dart';

/// A new shifting request. The amount comes from the society's settings and is shown, never typed.
class ShiftingFormScreen extends ConsumerStatefulWidget {
  const ShiftingFormScreen({super.key});

  @override
  ConsumerState<ShiftingFormScreen> createState() => _ShiftingFormScreenState();
}

class _ShiftingFormScreenState extends ConsumerState<ShiftingFormScreen> {
  final _form = GlobalKey<FormState>();
  final _tenantName = TextEditingController();
  final _contact = TextEditingController();
  final _remarks = TextEditingController();
  final _files = <PlatformFile>[];
  String? _flatId, _tenantId, _error, _openId; // _openId: the request already open for this flat
  String _type = 'inward';
  DateTime? _date;
  Json? _people;
  bool _saving = false;

  @override
  void dispose() {
    _tenantName.dispose();
    _contact.dispose();
    _remarks.dispose();
    super.dispose();
  }

  Future<void> _chooseFlat(String? id) async {
    setState(() {
      _flatId = id;
      _tenantId = null;
      _people = null;
    });
    if (id == null) return;
    try {
      final people = await ref.read(shiftingApiProvider).people(id);
      if (mounted && _flatId == id) setState(() => _people = people);
    } catch (e) {
      if (mounted) showErrorToast(context, e); // the tenant can still be typed
    }
  }

  Future<void> _pickDate() async {
    final now = DateTime.now();
    final picked = await showDatePicker(
        context: context,
        initialDate: _date ?? now,
        firstDate: DateTime(now.year - 1, now.month, now.day),
        lastDate: DateTime(now.year + 1, now.month, now.day));
    if (picked != null) setState(() => _date = picked);
  }

  Future<void> _attach() async {
    final picked = await FilePicker.platform.pickFiles(
        type: FileType.custom, allowedExtensions: const ['pdf', 'jpg', 'jpeg', 'png', 'webp', 'heic'], withData: true);
    final file = picked?.files.single;
    if (file == null || !mounted) return;
    if (file.bytes == null || voucherDocumentMime(file.name) == null) {
      showErrorToast(context, Exception('Pick a PDF or a picture (JPG, PNG, WEBP or HEIC)'));
      return;
    }
    setState(() => _files.add(file));
  }

  Future<void> _save() async {
    if (!(_form.currentState?.validate() ?? false)) return;
    if (_flatId == null || _date == null) {
      setState(() => _error = context.tr('Choose the flat and the shifting date'));
      return;
    }
    setState(() {
      _saving = true;
      _error = null;
      _openId = null;
    });
    final api = ref.read(shiftingApiProvider);
    try {
      final made = await api.create({
        'society_id': ref.read(currentUserProvider)?.societyId,
        'flat_id': _flatId,
        'shifting_type': _type,
        'expected_date': DateFormat('yyyy-MM-dd').format(_date!),
        if (_tenantId != null) 'tenant_id': _tenantId,
        'tenant_name': _tenantName.text.trim(),
        'contact_number': _contact.text.trim(),
        if (_remarks.text.trim().isNotEmpty) 'remarks': _remarks.text.trim(),
      });
      // The request is made; a file that does not go up can be added from its page.
      var failed = 0;
      for (final f in _files) {
        try {
          await api.addDocument('${made['id']}', f.bytes!, f.name, voucherDocumentMime(f.name)!);
        } catch (_) {
          failed++;
        }
      }
      if (!mounted) return;
      if (failed > 0) {
        AppToast.warning(context, 'Request saved, but a document could not be attached');
      } else {
        AppToast.success(context, 'Request saved');
      }
      context.pushReplacement(AppRoutes.shiftingRequestPath('${made['id']}'));
    } catch (e) {
      // e.g. an open request already exists for this flat and type: the server's words say which
      if (mounted) setState(() => _error = friendlyErrorMessage(e));
      await _findOpen(api);
    } finally {
      if (mounted) setState(() => _saving = false);
    }
  }

  /// After a refusal: is one already open for this flat and direction? Then offer it.
  Future<void> _findOpen(ShiftingApi api) async {
    try {
      final all = await api.requests(ref.read(currentUserProvider)?.societyId ?? '');
      final open = all.where((r) =>
          r['flat_id'] == _flatId &&
          r['shifting_type'] == _type &&
          (r['status'] == 'submitted' || r['status'] == 'approved'));
      if (mounted && open.isNotEmpty) setState(() => _openId = '${open.first['id']}');
    } catch (_) {
      // the refusal is already on screen
    }
  }

  @override
  Widget build(BuildContext context) {
    final me = ref.watch(shiftingMeProvider).valueOrNull;
    final flats = [for (final f in (me?['flats'] as List?) ?? const []) Map<String, dynamic>.from(f as Map)];
    final tenants = [for (final t in (_people?['tenants'] as List?) ?? const []) Map<String, dynamic>.from(t as Map)];
    final amount = me?[_type == 'inward' ? 'inward_amount' : 'outward_amount'];
    final required = context.tr('Required');

    return AppFormPage(
      title: 'New shifting request',
      formKey: _form,
      submitLabel: 'Save request',
      saving: _saving,
      onSubmit: me == null ? null : _save,
      children: [
        if (_error != null) AppErrorBanner(message: _error!),
        if (_openId != null)
          OutlinedButton(
              key: const ValueKey('shifting-open-existing'),
              onPressed: () => context.push(AppRoutes.shiftingRequestPath(_openId!)),
              child: Text(context.tr('Open the existing request'))),
        FormSection(title: 'Shifting', children: [
          FormFieldBox(
            label: 'Flat',
            required: true,
            child: DropdownButtonFormField<String>(
              key: const ValueKey('shifting-flat'),
              value: _flatId,
              isExpanded: true,
              items: [for (final f in flats) DropdownMenuItem(value: '${f['id']}', child: Text('${f['label']}'))],
              onChanged: _chooseFlat,
            ),
          ),
          if (_people?['owner_name'] != null) Text('${context.tr('Owner')}: ${_people!['owner_name']}'),
          Wrap(spacing: 8, children: [
            for (final (value, label) in const [('inward', 'Inward'), ('outward', 'Outward')])
              AppFilterPill(
                  key: ValueKey('shifting-type-$value'),
                  label: context.tr(label),
                  selected: _type == value,
                  onTap: () => setState(() => _type = value)),
          ]),
          FormFieldBox(
            label: 'Shifting date',
            required: true,
            child: FormDateField(
                value: _date,
                hint: context.tr('Select date'),
                format: (d) => DateFormat('d MMM yyyy').format(d),
                onTap: _pickDate),
          ),
          if (amount != null) Text('${context.tr('Amount')}: ${shiftingAmount(amount)}'),
        ]),
        FormSection(title: 'Tenant', children: [
          if (tenants.isNotEmpty)
            FormFieldBox(
              label: "Tenant on the flat's record",
              child: DropdownButtonFormField<String?>(
                value: _tenantId,
                isExpanded: true,
                items: [
                  DropdownMenuItem(value: null, child: Text(context.tr('Someone else'))),
                  for (final t in tenants) DropdownMenuItem(value: '${t['id']}', child: Text('${t['name']}')),
                ],
                onChanged: (id) => setState(() {
                  _tenantId = id;
                  final t = tenants.where((t) => '${t['id']}' == id).firstOrNull;
                  _tenantName.text = t == null ? '' : '${t['name']}';
                  if (t?['phone'] != null) _contact.text = '${t!['phone']}';
                }),
              ),
            ),
          FormFieldBox(
            label: 'Tenant name',
            required: true,
            child: TextFormField(
                key: const ValueKey('shifting-tenant'),
                controller: _tenantName,
                readOnly: _tenantId != null,
                maxLength: 255,
                validator: (v) => (v ?? '').trim().isEmpty ? required : null),
          ),
          FormFieldBox(
            label: 'Contact number',
            required: true,
            child: TextFormField(
                key: const ValueKey('shifting-contact'),
                controller: _contact,
                keyboardType: TextInputType.phone,
                validator: (v) => (v ?? '').trim().isEmpty ? required : null),
          ),
          FormFieldBox(label: 'Remarks', child: TextFormField(controller: _remarks, maxLines: 2, maxLength: 1000)),
        ]),
        FormSection(title: 'Documents', children: [
          for (final f in _files)
            ListTile(
              contentPadding: EdgeInsets.zero,
              leading: const Icon(Icons.attach_file_rounded),
              title: Text(f.name),
              trailing: IconButton(
                  tooltip: context.tr('Remove'),
                  icon: const Icon(Icons.close_rounded),
                  onPressed: () => setState(() => _files.remove(f))),
            ),
          if (_files.length < 5)
            OutlinedButton.icon(
                onPressed: _attach,
                icon: const Icon(Icons.attach_file_rounded),
                label: Text(context.tr('Attach a document'))),
        ]),
      ],
    );
  }
}
