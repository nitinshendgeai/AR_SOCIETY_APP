import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:ar_society_app/features/agm/data/agm_api.dart';
import 'package:ar_society_app/features/agm/presentation/providers/agm_providers.dart';
import 'package:ar_society_app/features/auth/presentation/providers/auth_provider.dart';
import 'package:ar_society_app/features/maintenance_billing/presentation/widgets/billing_sheet_frame.dart';
import 'package:ar_society_app/shared/widgets/app_form.dart';
import 'package:ar_society_app/shared/widgets/app_widgets.dart';

/// The society's meeting rules, taken from its bye-laws: notice days, quorum and proxies.
class RulesSheet extends ConsumerStatefulWidget {
  final AgmRules current;
  const RulesSheet({super.key, required this.current});

  @override
  ConsumerState<RulesSheet> createState() => _RulesSheetState();
}

class _RulesSheetState extends ConsumerState<RulesSheet> {
  final _form = GlobalKey<FormState>();
  late final _general = TextEditingController(text: '${widget.current.noticeDaysGeneral}');
  late final _committee = TextEditingController(text: '${widget.current.noticeDaysCommittee}');
  late final _percent = TextEditingController(
      text: widget.current.quorumPercent % 1 == 0 ? widget.current.quorumPercent.toStringAsFixed(0) : '${widget.current.quorumPercent}');
  late final _minimum = TextEditingController(text: '${widget.current.quorumMinimum}');
  late final _proxies = TextEditingController(text: '${widget.current.maxProxiesPerHolder}');
  late bool _waives = widget.current.adjournedWaivesQuorum;
  bool _saving = false;

  @override
  void dispose() {
    for (final c in [_general, _committee, _percent, _minimum, _proxies]) {
      c.dispose();
    }
    super.dispose();
  }

  String? _whole(String? v, int min, int max, String what) {
    final n = int.tryParse((v ?? '').trim());
    return n == null || n < min || n > max ? 'Enter $what ($min to $max)' : null;
  }

  Future<void> _save() async {
    if (!_form.currentState!.validate()) return;
    setState(() => _saving = true);
    try {
      await ref.read(agmApiProvider).saveRules({
        'society_id': ref.read(currentUserProvider)?.societyId,
        'notice_days_general': int.parse(_general.text.trim()),
        'notice_days_committee': int.parse(_committee.text.trim()),
        'quorum_percent': _percent.text.trim(),
        'quorum_minimum': int.parse(_minimum.text.trim()),
        'adjourned_waives_quorum': _waives,
        'max_proxies_per_holder': int.parse(_proxies.text.trim()),
      });
      ref.invalidate(agmRulesProvider);
      ref.invalidate(agmQuorumProvider);
      if (mounted) {
        AppToast.success(context, 'Meeting rules saved');
        Navigator.pop(context, true);
      }
    } catch (e) {
      if (mounted) {
        setState(() => _saving = false);
        showErrorToast(context, e);
      }
    }
  }

  Widget _field(TextEditingController c, String label, String? Function(String?) validator,
          {String? helper, bool decimal = false}) =>
      Padding(
        padding: const EdgeInsets.only(bottom: 12),
        child: FormFieldBox(
            label: label,
            required: true,
            child: TextFormField(
              controller: c,
              keyboardType: TextInputType.numberWithOptions(decimal: decimal),
              inputFormatters: [FilteringTextInputFormatter.allow(RegExp(decimal ? r'[0-9.]' : r'[0-9]')), LengthLimitingTextInputFormatter(6)],
              decoration: InputDecoration(helperText: helper),
              validator: validator,
            )),
      );

  @override
  Widget build(BuildContext context) => BillingSheetFrame(
        title: 'Meeting rules',
        subtitle: 'Set these from your society\'s bye-laws. They drive the notice check and the quorum.',
        child: Form(
          key: _form,
          child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
            _field(_general, 'Notice for an AGM / SGM (days)', (v) => _whole(v, 1, 90, 'the days')),
            _field(_committee, 'Notice for a committee meeting (days)', (v) => _whole(v, 0, 90, 'the days')),
            _field(_percent, 'Quorum (% of members)', (v) {
              final n = double.tryParse((v ?? '').trim());
              return n == null || n <= 0 || n > 100 ? 'Enter a percentage above 0, up to 100' : null;
            }, helper: 'One flat counts as one member', decimal: true),
            _field(_minimum, 'Quorum never fewer than (members)', (v) => _whole(v, 1, 10000, 'the number')),
            _field(_proxies, 'Proxies one member may hold', (v) => _whole(v, 0, 50, 'the number'), helper: '0 means no limit'),
            SwitchListTile(
              contentPadding: EdgeInsets.zero,
              value: _waives,
              onChanged: (v) => setState(() => _waives = v),
              title: const Text('An adjourned meeting needs no quorum'),
            ),
            const SizedBox(height: 8),
            AppPrimaryButton(label: 'Save rules', isLoading: _saving, onPressed: _saving ? null : _save),
          ]),
        ),
      );
}
