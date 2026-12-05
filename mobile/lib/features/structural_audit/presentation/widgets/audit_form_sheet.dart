import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:ar_society_app/features/auth/presentation/providers/auth_provider.dart';
import 'package:ar_society_app/features/maintenance_billing/presentation/widgets/billing_sheet_frame.dart';
import 'package:ar_society_app/features/structural_audit/data/structural_audit_api.dart';
import 'package:ar_society_app/features/structural_audit/presentation/providers/structural_audit_providers.dart';
import 'package:ar_society_app/features/vendor/presentation/widgets/procurement_widgets.dart' show DateField;
import 'package:ar_society_app/shared/widgets/app_form.dart';
import 'package:ar_society_app/shared/widgets/app_widgets.dart';

/// Plan an audit, or record one that has been done. With [audit] it edits that audit (a planned one can be completed here).
/// Pops with the saved [Audit].
class AuditFormSheet extends ConsumerStatefulWidget {
  final Audit? audit;
  const AuditFormSheet({super.key, this.audit});

  @override
  ConsumerState<AuditFormSheet> createState() => _AuditFormSheetState();
}

class _AuditFormSheetState extends ConsumerState<AuditFormSheet> {
  final _form = GlobalKey<FormState>();
  late final _scope = TextEditingController(text: widget.audit?.scope ?? 'Whole society');
  late final _auditor = TextEditingController(text: widget.audit?.auditorName ?? '');
  late final _registration = TextEditingController(text: widget.audit?.auditorRegistration ?? '');
  late final _reference = TextEditingController(text: widget.audit?.reportReference ?? '');
  late final _summary = TextEditingController(text: widget.audit?.summary ?? '');
  late final _fee = TextEditingController(text: widget.audit?.fee == null ? '' : widget.audit!.fee!.toStringAsFixed(0));
  late bool _done = widget.audit?.completed ?? false;
  late DateTime? _scheduled = widget.audit?.scheduledFor ?? (widget.audit == null ? DateTime.now().add(const Duration(days: 30)) : null);
  late DateTime? _on = widget.audit?.auditedOn ?? DateTime.now();
  late DateTime? _presented = widget.audit?.presentedOn;
  late String? _category = widget.audit?.category;
  late int _cycle = widget.audit?.cycleYears ?? 3;
  bool _saving = false;

  @override
  void dispose() {
    for (final c in [_scope, _auditor, _registration, _reference, _summary, _fee]) {
      c.dispose();
    }
    super.dispose();
  }

  String? _t(TextEditingController c) => c.text.trim().isEmpty ? null : c.text.trim();

  Future<void> _save() async {
    if (!_form.currentState!.validate()) return;
    setState(() => _saving = true);
    final body = auditBody(
      scope: _scope.text.trim(),
      scheduledFor: _done ? null : _scheduled,
      auditedOn: _done ? _on : null,
      auditorName: _t(_auditor),
      auditorRegistration: _t(_registration),
      reportReference: _done ? _t(_reference) : null,
      category: _done ? _category : null,
      cycleYears: _cycle,
      summary: _done ? _t(_summary) : null,
      fee: _t(_fee),
      presentedOn: _done ? _presented : null,
    );
    try {
      final api = ref.read(structuralAuditApiProvider);
      final saved = widget.audit == null
          ? await api.create({...body, 'society_id': ref.read(currentUserProvider)?.societyId})
          : await api.update(widget.audit!.id, body);
      ref.invalidate(structuralAuditsProvider);
      ref.invalidate(structuralAuditSummaryProvider);
      if (mounted) {
        AppToast.success(context, _done ? 'Audit report recorded' : 'Audit planned');
        Navigator.pop(context, saved);
      }
    } catch (e) {
      if (mounted) {
        setState(() => _saving = false);
        showErrorToast(context, e);
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    final editingDone = widget.audit?.completed ?? false;
    return BillingSheetFrame(
      title: widget.audit == null ? 'Structural audit' : 'Edit audit',
      subtitle: 'Plan an audit, or record the auditor\'s report once it is done. Repairs the report calls for are added afterwards.',
      child: Form(
        key: _form,
        child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          FormFieldBox(
              label: 'What is audited',
              required: true,
              child: TextFormField(
                  controller: _scope, maxLength: 120, validator: (v) => (v ?? '').trim().isEmpty ? 'Say what is audited' : null)),
          const SizedBox(height: 4),
          if (!editingDone)
            SwitchListTile(
              contentPadding: EdgeInsets.zero,
              title: const Text('The audit has been done'),
              value: _done,
              onChanged: (v) => setState(() => _done = v),
            ),
          if (!_done)
            FormFieldBox(
                label: 'Planned for',
                required: true,
                child: DateField(label: '', value: _scheduled, required: true, onChanged: (d) => setState(() => _scheduled = d)))
          else
            FormFieldBox(
                label: 'Audited on',
                required: true,
                child: DateField(label: '', value: _on, required: true, lastDate: DateTime.now(), onChanged: (d) => setState(() => _on = d))),
          const SizedBox(height: 12),
          FormFieldBox(
              label: 'Auditor',
              required: _done,
              child: TextFormField(
                  controller: _auditor,
                  maxLength: 200,
                  validator: (v) => _done && (v ?? '').trim().isEmpty ? 'Give the auditor\'s name' : null)),
          FormFieldBox(label: 'Auditor\'s registration no.', child: TextFormField(controller: _registration, maxLength: 80)),
          if (_done) ...[
            const SizedBox(height: 4),
            FormFieldBox(
                label: 'Category in the report',
                required: true,
                child: DropdownButtonFormField<String>(
                  initialValue: _category,
                  isExpanded: true,
                  decoration: const InputDecoration(),
                  items: [for (final c in kCategories) DropdownMenuItem(value: c.$1, child: Text(c.$2, overflow: TextOverflow.ellipsis))],
                  onChanged: (v) => setState(() => _category = v),
                  validator: (v) => v == null ? 'Choose the category' : null,
                )),
            const SizedBox(height: 12),
            FormFieldBox(label: 'Report reference', child: TextFormField(controller: _reference, maxLength: 120)),
            FormFieldBox(label: 'Summary of findings', child: TextFormField(controller: _summary, maxLines: 4, maxLength: 4000)),
            FormFieldBox(
                label: 'Presented to the general body on',
                child: DateField(label: '', value: _presented, lastDate: DateTime.now(), onChanged: (d) => setState(() => _presented = d))),
            const SizedBox(height: 12),
          ],
          Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Expanded(
              child: FormFieldBox(
                  label: 'Audit fee (₹)',
                  child: TextFormField(
                    controller: _fee,
                    keyboardType: const TextInputType.numberWithOptions(decimal: true),
                    inputFormatters: [FilteringTextInputFormatter.allow(RegExp(r'[0-9.]')), LengthLimitingTextInputFormatter(12)],
                  )),
            ),
            const SizedBox(width: 12),
            Expanded(
              child: FormFieldBox(
                  label: 'Repeat every',
                  child: DropdownButtonFormField<int>(
                    initialValue: _cycle,
                    decoration: const InputDecoration(),
                    items: [for (var y = 1; y <= 10; y++) DropdownMenuItem(value: y, child: Text('$y year${y == 1 ? '' : 's'}'))],
                    onChanged: (v) => setState(() => _cycle = v ?? _cycle),
                  )),
            ),
          ]),
          const SizedBox(height: 12),
          AppPrimaryButton(label: _done ? 'Save report' : 'Save plan', isLoading: _saving, onPressed: _saving ? null : _save),
        ]),
      ),
    );
  }
}
