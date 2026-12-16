import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:ar_society_app/features/auth/presentation/providers/auth_provider.dart';
import 'package:ar_society_app/features/levy/data/levy_api.dart';
import 'package:ar_society_app/features/levy/presentation/providers/levy_providers.dart';
import 'package:ar_society_app/features/levy/presentation/widgets/breakdown_card.dart';
import 'package:ar_society_app/features/maintenance_billing/presentation/widgets/billing_sheet_frame.dart';
import 'package:ar_society_app/features/maintenance_billing/presentation/widgets/credit_ledger_field.dart';
import 'package:ar_society_app/features/structural_audit/presentation/providers/structural_audit_providers.dart';
import 'package:ar_society_app/features/vendor/presentation/widgets/procurement_widgets.dart' show DateField;
import 'package:ar_society_app/shared/widgets/app_form.dart';
import 'package:ar_society_app/shared/widgets/app_widgets.dart';

/// Work out a special levy, with the result shown live as the figures are typed. With [plan] it edits that draft.
/// Pops with the saved [LevyPlan].
class PlanFormSheet extends ConsumerStatefulWidget {
  final LevyPlan? plan;
  const PlanFormSheet({super.key, this.plan});

  @override
  ConsumerState<PlanFormSheet> createState() => _PlanFormSheetState();
}

class _PlanFormSheetState extends ConsumerState<PlanFormSheet> {
  final _form = GlobalKey<FormState>();
  static String _s(double? v) => v == null || v == 0 ? '' : (v % 1 == 0 ? v.toStringAsFixed(0) : v.toString());
  late final _title = TextEditingController(text: widget.plan?.title ?? '');
  late final _purpose = TextEditingController(text: widget.plan?.purpose ?? '');
  late final _works = TextEditingController(text: _s(widget.plan?.worksCost));
  late final _other = TextEditingController(text: _s(widget.plan?.otherCost));
  late final _contingency = TextEditingController(text: _s(widget.plan?.contingencyPct));
  late final _professional = TextEditingController(text: _s(widget.plan?.professionalPct));
  late final _fund = TextEditingController(text: _s(widget.plan?.fundAvailable));
  late String _basis = widget.plan?.basis ?? 'equal';
  late int _count = widget.plan?.instalmentCount ?? 1;
  late DateTime? _firstDue = widget.plan?.firstDueOn ?? DateTime.now().add(const Duration(days: 30));
  late String? _audit = widget.plan?.auditId;
  late String? _ledger = widget.plan?.creditLedgerId;
  LevyPlan? _preview;
  Object? _previewError;
  Timer? _timer;
  bool _saving = false;

  List<TextEditingController> get _all => [_title, _purpose, _works, _other, _contingency, _professional, _fund];

  @override
  void initState() {
    super.initState();
    for (final c in [_works, _other, _contingency, _professional, _fund]) {
      c.addListener(_schedule);
    }
    if (widget.plan != null) _schedule();
  }

  @override
  void dispose() {
    _timer?.cancel();
    for (final c in _all) {
      c.dispose();
    }
    super.dispose();
  }

  void _schedule() {
    _timer?.cancel();
    _timer = Timer(const Duration(milliseconds: 500), _refresh);
  }

  Map<String, dynamic>? get _body {
    final works = double.tryParse(_works.text.trim());
    if (works == null || works <= 0 || _firstDue == null) return null;
    return planBody(
        title: _title.text.trim().isEmpty ? 'Levy' : _title.text.trim(),
        worksCost: _works.text.trim(),
        otherCost: _other.text.trim(),
        contingencyPct: _contingency.text.trim(),
        professionalPct: _professional.text.trim(),
        fundAvailable: _fund.text.trim(),
        basis: _basis,
        instalmentCount: _count,
        firstDueOn: _firstDue!);
  }

  Future<void> _refresh() async {
    final body = _body;
    if (body == null) {
      if (mounted) setState(() => _preview = null);
      return;
    }
    try {
      final society = ref.read(currentUserProvider)?.societyId;
      final p = await ref.read(levyApiProvider).preview({...body, 'society_id': society});
      if (mounted) {
        setState(() {
          _preview = p;
          _previewError = null;
        });
      }
    } catch (e) {
      if (mounted) setState(() => _previewError = e);
    }
  }

  String? _money(String? v, {bool required = false, double max = 1e10}) {
    final t = (v ?? '').trim();
    if (t.isEmpty) return required ? 'Enter an amount' : null;
    final n = double.tryParse(t);
    if (n == null || n < 0 || n > max || (required && n == 0)) return 'Enter a valid amount';
    return null;
  }

  Future<void> _save() async {
    if (!_form.currentState!.validate()) return;
    setState(() => _saving = true);
    try {
      final body = planBody(
        title: _title.text.trim(),
        purpose: _purpose.text.trim().isEmpty ? null : _purpose.text.trim(),
        auditId: _audit,
        worksCost: _works.text.trim(),
        otherCost: _other.text.trim(),
        contingencyPct: _contingency.text.trim(),
        professionalPct: _professional.text.trim(),
        fundAvailable: _fund.text.trim(),
        basis: _basis,
        instalmentCount: _count,
        firstDueOn: _firstDue!,
        creditLedgerId: _ledger,
      );
      final api = ref.read(levyApiProvider);
      final saved = widget.plan == null
          ? await api.create({...body, 'society_id': ref.read(currentUserProvider)?.societyId})
          : await api.update(widget.plan!.id, body);
      ref.invalidate(levyPlansProvider);
      if (mounted) Navigator.pop(context, saved);
    } catch (e) {
      if (mounted) {
        setState(() => _saving = false);
        showErrorToast(context, e);
      }
    }
  }

  Widget _amount(TextEditingController c, String label, {bool required = false, double max = 1e10, String? helper}) => FormFieldBox(
      label: label,
      required: required,
      child: TextFormField(
        controller: c,
        keyboardType: const TextInputType.numberWithOptions(decimal: true),
        inputFormatters: [FilteringTextInputFormatter.allow(RegExp(r'[0-9.]')), LengthLimitingTextInputFormatter(13)],
        decoration: InputDecoration(helperText: helper),
        validator: (v) => _money(v, required: required, max: max),
      ));

  @override
  Widget build(BuildContext context) {
    final societyId = ref.watch(currentUserProvider)?.societyId;
    final audits = societyId == null ? null : ref.watch(structuralAuditsProvider(societyId)).valueOrNull?.where((a) => a.completed).toList();
    return BillingSheetFrame(
      title: widget.plan == null ? 'New special levy' : 'Edit levy',
      subtitle: 'Work out what the society must raise and each flat\'s share. Nothing is charged until the levy is approved on a general body resolution.',
      child: Form(
        key: _form,
        child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          FormFieldBox(
              label: 'Title',
              required: true,
              child: TextFormField(
                  controller: _title, maxLength: 200, validator: (v) => (v ?? '').trim().isEmpty ? 'Give the levy a title' : null)),
          FormFieldBox(label: 'Purpose', child: TextFormField(controller: _purpose, maxLines: 2, maxLength: 2000)),
          if (societyId != null) ...[
            CreditLedgerField(
              societyId: societyId,
              value: _ledger,
              helper: 'Needed before the levy can be posted to bills',
              onChanged: (v) => setState(() => _ledger = v),
            ),
            const SizedBox(height: 12),
          ],
          if (audits != null && audits.isNotEmpty) ...[
            FormFieldBox(
                label: 'Structural audit it follows from',
                child: DropdownButtonFormField<String?>(
                  initialValue: _audit,
                  isExpanded: true,
                  decoration: const InputDecoration(),
                  items: [
                    const DropdownMenuItem<String?>(value: null, child: Text('None')),
                    for (final a in audits) DropdownMenuItem<String?>(value: a.id, child: Text('${a.scope} (${a.category ?? ''})')),
                  ],
                  onChanged: (v) => setState(() => _audit = v),
                )),
            const SizedBox(height: 12),
          ],
          Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Expanded(child: _amount(_works, 'Cost of works (₹)', required: true)),
            const SizedBox(width: 12),
            Expanded(child: _amount(_other, 'Other costs (₹)')),
          ]),
          const SizedBox(height: 12),
          Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Expanded(child: _amount(_contingency, 'Contingency (%)', max: 100)),
            const SizedBox(width: 12),
            Expanded(child: _amount(_professional, 'Professional fees (%)', max: 100)),
          ]),
          const SizedBox(height: 12),
          _amount(_fund, 'Already set aside for this (₹)', helper: 'Sinking or repair fund the society will use first'),
          const SizedBox(height: 12),
          FormFieldBox(
              label: 'Shared',
              child: DropdownButtonFormField<String>(
                initialValue: _basis,
                decoration: const InputDecoration(),
                items: [for (final b in kLevyBases) DropdownMenuItem(value: b.$1, child: Text(b.$2))],
                onChanged: (v) {
                  setState(() => _basis = v ?? _basis);
                  _schedule();
                },
              )),
          const SizedBox(height: 12),
          Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Expanded(
              child: FormFieldBox(
                  label: 'Instalments',
                  child: DropdownButtonFormField<int>(
                    initialValue: _count,
                    decoration: const InputDecoration(),
                    items: [for (var n = 1; n <= 24; n++) DropdownMenuItem(value: n, child: Text(n == 1 ? 'One payment' : '$n monthly'))],
                    onChanged: (v) {
                      setState(() => _count = v ?? _count);
                      _schedule();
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
                      value: _firstDue,
                      required: true,
                      onChanged: (d) {
                        setState(() => _firstDue = d);
                        _schedule();
                      })),
            ),
          ]),
          const SizedBox(height: 16),
          if (_preview != null)
            BreakdownCard(b: _preview!.breakdown)
          else if (_previewError == null)
            const Text('Enter the cost of the works to see the levy worked out.', style: TextStyle(fontSize: 12)),
          const SizedBox(height: 16),
          AppPrimaryButton(label: 'Save levy', isLoading: _saving, onPressed: _saving ? null : _save),
        ]),
      ),
    );
  }
}
