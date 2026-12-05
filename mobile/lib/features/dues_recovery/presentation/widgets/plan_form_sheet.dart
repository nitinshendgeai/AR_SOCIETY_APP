import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:ar_society_app/core/api/api_client.dart';
import 'package:ar_society_app/core/theme/app_theme.dart';
import 'package:ar_society_app/features/dues_recovery/data/dues_recovery_api.dart';
import 'package:ar_society_app/features/dues_recovery/presentation/providers/dues_recovery_providers.dart';
import 'package:ar_society_app/features/maintenance_billing/data/maintenance_billing_api.dart' show formatBillDate;
import 'package:ar_society_app/features/maintenance_billing/presentation/widgets/billing_sheet_frame.dart';
import 'package:ar_society_app/features/share_register/data/share_register_api.dart' show rupees;
import 'package:ar_society_app/features/vendor/presentation/widgets/procurement_widgets.dart' show DateField;
import 'package:ar_society_app/shared/widgets/app_form.dart';
import 'package:ar_society_app/shared/widgets/app_widgets.dart';

/// Agree an instalment plan for a flat's dues, with the schedule shown before it is saved. Pops with the [DuesPlan].
class PlanFormSheet extends ConsumerStatefulWidget {
  final String flatId, flatLabel;
  const PlanFormSheet({super.key, required this.flatId, required this.flatLabel});

  @override
  ConsumerState<PlanFormSheet> createState() => _PlanFormSheetState();
}

class _PlanFormSheetState extends ConsumerState<PlanFormSheet> {
  final _form = GlobalKey<FormState>();
  final _reference = TextEditingController();
  final _notes = TextEditingController();
  int _count = 6;
  int _grace = 7;
  bool _waive = false;
  DateTime? _first = DateTime.now().add(const Duration(days: 15));
  PlanPreview? _preview;
  Object? _error;
  bool _saving = false;

  @override
  void initState() {
    super.initState();
    _refresh();
  }

  @override
  void dispose() {
    _reference.dispose();
    _notes.dispose();
    super.dispose();
  }

  Map<String, dynamic> _body() => planBody(
      flatId: widget.flatId,
      count: _count,
      firstDueOn: _first!,
      reference: _reference.text.trim().isEmpty ? 'preview' : _reference.text.trim(),
      graceDays: _grace,
      waiveInterest: _waive,
      notes: _notes.text.trim());

  Future<void> _refresh() async {
    if (_first == null) return;
    try {
      final p = await ref.read(duesRecoveryApiProvider).previewPlan(_body());
      if (mounted) {
        setState(() {
          _preview = p;
          _error = null;
        });
      }
    } catch (e) {
      if (mounted) setState(() => _error = e);
    }
  }

  Future<void> _save() async {
    if (!_form.currentState!.validate() || _first == null) return;
    setState(() => _saving = true);
    try {
      final plan = await ref.read(duesRecoveryApiProvider).createPlan(_body());
      if (mounted) Navigator.pop(context, plan);
    } catch (e) {
      if (mounted) {
        setState(() => _saving = false);
        showErrorToast(context, e);
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    final p = _preview;
    return BillingSheetFrame(
      title: 'Instalment plan · ${widget.flatLabel}',
      subtitle: 'Covers the dues outstanding today. Payments are read from those bills, so nothing is entered twice.',
      child: Form(
        key: _form,
        child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Expanded(
              child: FormFieldBox(
                  label: 'Instalments',
                  child: DropdownButtonFormField<int>(
                    initialValue: _count,
                    decoration: const InputDecoration(),
                    items: [for (var n = 2; n <= 24; n++) DropdownMenuItem(value: n, child: Text('$n monthly'))],
                    onChanged: (v) {
                      setState(() => _count = v ?? _count);
                      _refresh();
                    },
                  )),
            ),
            const SizedBox(width: 12),
            Expanded(
              child: FormFieldBox(
                  label: 'First due on',
                  required: true,
                  child: DateField(
                      label: '',
                      value: _first,
                      required: true,
                      onChanged: (d) {
                        setState(() => _first = d);
                        _refresh();
                      })),
            ),
          ]),
          const SizedBox(height: 12),
          FormFieldBox(
              label: 'Committee decision',
              required: true,
              child: TextFormField(
                  controller: _reference,
                  maxLength: 200,
                  decoration: const InputDecoration(hintText: 'e.g. Committee meeting 5, item 3'),
                  validator: (v) => (v ?? '').trim().isEmpty ? 'Give the decision this plan was agreed under' : null)),
          FormFieldBox(
              label: 'Days of grace before an instalment counts as late',
              child: DropdownButtonFormField<int>(
                initialValue: _grace,
                decoration: const InputDecoration(),
                items: [for (final n in const [0, 3, 7, 10, 15, 30]) DropdownMenuItem(value: n, child: Text('$n days'))],
                onChanged: (v) => setState(() => _grace = v ?? _grace),
              )),
          SwitchListTile(
              contentPadding: EdgeInsets.zero,
              title: const Text('Waive interest while the plan runs'),
              subtitle: const Text('Ends if the plan is broken or cancelled'),
              value: _waive,
              onChanged: (v) => setState(() => _waive = v)),
          FormFieldBox(label: 'Notes', child: TextFormField(controller: _notes, maxLines: 2, maxLength: 1000)),
          const SizedBox(height: 8),
          if (p != null) ...[
            Text('${rupees(p.total)} over ${p.instalments.length} instalments', style: const TextStyle(fontWeight: FontWeight.w800)),
            const SizedBox(height: 6),
            for (final i in p.instalments)
              Padding(
                padding: const EdgeInsets.symmetric(vertical: 2),
                child: Row(children: [
                  Expanded(child: Text('${i.no}. ${formatBillDate(i.dueOn)}', style: const TextStyle(fontSize: 13))),
                  Text(rupees(i.amount), style: const TextStyle(fontSize: 13, fontWeight: FontWeight.w600)),
                ]),
              ),
          ] else if (_error != null)
            Text(friendlyErrorMessage(_error!), style: TextStyle(color: AppTheme.error)),
          const SizedBox(height: 16),
          AppPrimaryButton(label: 'Agree plan', isLoading: _saving, onPressed: _saving ? null : _save),
        ]),
      ),
    );
  }
}
