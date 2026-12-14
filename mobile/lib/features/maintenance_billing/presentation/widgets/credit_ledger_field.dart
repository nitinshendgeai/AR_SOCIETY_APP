import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:ar_society_app/core/api/api_client.dart';
import 'package:ar_society_app/core/l10n/app_locale.dart';
import 'package:ar_society_app/core/theme/app_theme.dart';
import 'package:ar_society_app/features/maintenance_billing/presentation/providers/maintenance_billing_providers.dart';
import 'package:ar_society_app/shared/widgets/app_form.dart';

/// Which ledger money collected is credited to: a fund or an income ledger, each named as such. Used wherever a
/// charge is set up (special levy, additional charge, maintenance element).
class CreditLedgerField extends ConsumerWidget {
  final String societyId;
  final String? value;
  final ValueChanged<String?>? onChanged; // null: shown but not editable
  /// Only 'fund' or only 'income' ledgers; both when null.
  final String? kind;
  final bool required;
  final String? helper;

  const CreditLedgerField({
    super.key,
    required this.societyId,
    required this.value,
    required this.onChanged,
    this.kind,
    this.required = false,
    this.helper,
  });

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    return ref.watch(creditLedgersProvider(societyId)).when(
          loading: () => const LinearProgressIndicator(),
          error: (e, _) => Text(friendlyErrorMessage(e), style: TextStyle(color: AppTheme.error)),
          data: (all) {
            final ledgers = [for (final l in all) if (kind == null || l.kind == kind) l];
            final chosen = ledgers.any((l) => l.id == value) ? value : null;
            return FormFieldBox(
              label: 'Credit to',
              required: required,
              helper: helper,
              child: DropdownButtonFormField<String>(
                key: ValueKey('credit-ledger-$kind-$chosen'),
                initialValue: chosen,
                isExpanded: true,
                decoration: const InputDecoration(),
                hint: Text(context.tr('Choose a fund or income ledger')),
                items: [
                  for (final l in ledgers)
                    DropdownMenuItem(
                      value: l.id,
                      child: Text('${context.tr(l.isFund ? 'Fund' : 'Income')} · ${l.name}', overflow: TextOverflow.ellipsis),
                    ),
                ],
                onChanged: onChanged,
                validator: (v) => required && v == null ? context.tr('Choose what this is for') : null,
              ),
            );
          },
        );
  }
}
