import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:ar_society_app/features/maintenance_billing/presentation/widgets/billing_sheet_frame.dart';
import 'package:ar_society_app/features/share_register/data/share_register_api.dart' show apiDate;
import 'package:ar_society_app/features/structural_audit/data/structural_audit_api.dart';
import 'package:ar_society_app/features/structural_audit/presentation/providers/structural_audit_providers.dart';
import 'package:ar_society_app/features/vendor/presentation/widgets/procurement_widgets.dart' show DateField;
import 'package:ar_society_app/shared/widgets/app_form.dart';
import 'package:ar_society_app/shared/widgets/app_widgets.dart';

List<TextInputFormatter> _moneyFormat() => [FilteringTextInputFormatter.allow(RegExp(r'[0-9.]')), LengthLimitingTextInputFormatter(13)];

String? _optionalMoney(String? v) {
  final t = (v ?? '').trim();
  if (t.isEmpty) return null;
  final n = double.tryParse(t);
  return n == null || n < 0 || n > 1e10 ? 'Enter a valid amount' : null;
}

/// Add a repair the report calls for, or (with [repair]) update where it stands. Pops with the updated [Audit].
class RepairSheet extends ConsumerStatefulWidget {
  final String auditId;
  final Repair? repair;
  const RepairSheet({super.key, required this.auditId, this.repair});

  @override
  ConsumerState<RepairSheet> createState() => _RepairSheetState();
}

class _RepairSheetState extends ConsumerState<RepairSheet> {
  final _form = GlobalKey<FormState>();
  static String _s(double? v) => v == null ? '' : (v % 1 == 0 ? v.toStringAsFixed(0) : v.toString());
  late final _description = TextEditingController(text: widget.repair?.description ?? '');
  late final _location = TextEditingController(text: widget.repair?.location ?? '');
  late final _estimate = TextEditingController(text: _s(widget.repair?.estimatedCost));
  late final _actual = TextEditingController(text: _s(widget.repair?.actualCost));
  late final _note = TextEditingController(text: widget.repair?.note ?? '');
  late String _priority = widget.repair?.priority ?? 'medium';
  late String _status = widget.repair?.status ?? 'open';
  late DateTime? _due = widget.repair?.dueOn;
  late DateTime? _doneOn = widget.repair?.doneOn ?? DateTime.now();
  bool _saving = false;

  bool get _editing => widget.repair != null;

  @override
  void dispose() {
    for (final c in [_description, _location, _estimate, _actual, _note]) {
      c.dispose();
    }
    super.dispose();
  }

  String? _t(TextEditingController c) => c.text.trim().isEmpty ? null : c.text.trim();

  Future<void> _save() async {
    if (!_form.currentState!.validate()) return;
    setState(() => _saving = true);
    try {
      final api = ref.read(structuralAuditApiProvider);
      final audit = _editing
          ? await api.updateRepair(widget.repair!.id, {
              'status': _status,
              'priority': _priority,
              if (_t(_estimate) != null) 'estimated_cost': _t(_estimate),
              if (_status == 'done' && _t(_actual) != null) 'actual_cost': _t(_actual),
              if (_due != null) 'due_on': apiDate(_due!),
              if (_status == 'done' && _doneOn != null) 'done_on': apiDate(_doneOn!),
              if (_t(_note) != null) 'note': _t(_note),
            })
          : await api.addRepair(widget.auditId, {
              'description': _description.text.trim(),
              if (_t(_location) != null) 'location': _t(_location),
              'priority': _priority,
              if (_t(_estimate) != null) 'estimated_cost': _t(_estimate),
              if (_due != null) 'due_on': apiDate(_due!),
            });
      ref.invalidate(structuralAuditsProvider);
      ref.invalidate(structuralAuditSummaryProvider);
      if (mounted) Navigator.pop(context, audit);
    } catch (e) {
      if (mounted) {
        setState(() => _saving = false);
        showErrorToast(context, e);
      }
    }
  }

  @override
  Widget build(BuildContext context) => BillingSheetFrame(
        title: _editing ? 'Update repair' : 'Add a repair',
        subtitle: _editing ? widget.repair!.description : 'A repair or follow-up the auditor\'s report calls for.',
        child: Form(
          key: _form,
          child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
            if (!_editing) ...[
              FormFieldBox(
                  label: 'What needs doing',
                  required: true,
                  child: TextFormField(
                      controller: _description,
                      maxLength: 300,
                      maxLines: 2,
                      validator: (v) => (v ?? '').trim().isEmpty ? 'Describe the repair' : null)),
              FormFieldBox(label: 'Where', child: TextFormField(controller: _location, maxLength: 120)),
            ],
            FormFieldBox(
                label: 'Priority',
                child: DropdownButtonFormField<String>(
                  initialValue: _priority,
                  decoration: const InputDecoration(),
                  items: [for (final p in kPriorities) DropdownMenuItem(value: p.$1, child: Text(p.$2))],
                  onChanged: (v) => setState(() => _priority = v ?? _priority),
                )),
            const SizedBox(height: 12),
            if (_editing) ...[
              FormFieldBox(
                  label: 'Status',
                  child: DropdownButtonFormField<String>(
                    initialValue: _status,
                    decoration: const InputDecoration(),
                    items: [for (final s in kRepairStatuses) DropdownMenuItem(value: s.$1, child: Text(s.$2))],
                    onChanged: (v) => setState(() => _status = v ?? _status),
                  )),
              const SizedBox(height: 12),
            ],
            Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Expanded(
                child: FormFieldBox(
                    label: 'Estimate (₹)',
                    child: TextFormField(
                        controller: _estimate,
                        keyboardType: const TextInputType.numberWithOptions(decimal: true),
                        inputFormatters: _moneyFormat(),
                        validator: _optionalMoney)),
              ),
              if (_editing && _status == 'done') ...[
                const SizedBox(width: 12),
                Expanded(
                  child: FormFieldBox(
                      label: 'Actual cost (₹)',
                      child: TextFormField(
                          controller: _actual,
                          keyboardType: const TextInputType.numberWithOptions(decimal: true),
                          inputFormatters: _moneyFormat(),
                          validator: _optionalMoney)),
                ),
              ],
            ]),
            const SizedBox(height: 12),
            FormFieldBox(label: 'Due by', child: DateField(label: '', value: _due, onChanged: (d) => setState(() => _due = d))),
            if (_editing && _status == 'done') ...[
              const SizedBox(height: 12),
              FormFieldBox(
                  label: 'Done on',
                  child: DateField(label: '', value: _doneOn, required: true, lastDate: DateTime.now(), onChanged: (d) => setState(() => _doneOn = d))),
            ],
            if (_editing) ...[
              const SizedBox(height: 12),
              FormFieldBox(label: 'Note', child: TextFormField(controller: _note, maxLength: 300)),
            ],
            AppPrimaryButton(label: _editing ? 'Save' : 'Add repair', isLoading: _saving, onPressed: _saving ? null : _save),
          ]),
        ),
      );
}
