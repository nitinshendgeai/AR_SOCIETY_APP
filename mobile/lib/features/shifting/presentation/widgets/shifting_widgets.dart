import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import 'package:ar_society_app/core/l10n/app_locale.dart';
import 'package:ar_society_app/core/router/app_router.dart';
import 'package:ar_society_app/core/theme/app_theme.dart';
import 'package:ar_society_app/features/auth/presentation/providers/auth_provider.dart';
import 'package:ar_society_app/features/shifting/data/shifting_api.dart';
import 'package:ar_society_app/features/users/presentation/providers/user_providers.dart' show myFormCodesProvider;
import 'package:ar_society_app/shared/widgets/app_data_table.dart';

const shiftingPaymentModes = <String, String>{
  'cash': 'Cash',
  'upi': 'UPI',
  'bank_transfer': 'Bank transfer',
  'cheque': 'Cheque',
  'neft': 'NEFT',
  'rtgs': 'RTGS',
};

/// What a request's status is called and coloured, everywhere it appears.
(String, Color) shiftingStatus(String? status) => switch (status) {
      'submitted' => ('Waiting approval', AppTheme.warning),
      'approved' => ('Approved', AppTheme.primary),
      'paid' => ('Payment received', AppTheme.success),
      'collected_on_bill' => ('Collected on maintenance bill', AppTheme.success),
      'rejected' => ('Rejected', AppTheme.error),
      'withdrawn' => ('Withdrawn', AppTheme.textSecondary),
      _ => (status ?? '', AppTheme.textSecondary),
    };

class ShiftingStatusPill extends StatelessWidget {
  final String? status;
  const ShiftingStatusPill(this.status, {super.key});

  @override
  Widget build(BuildContext context) {
    final (label, color) = shiftingStatus(status);
    return StatusPill(context.tr(label), color);
  }
}

String shiftingAmount(Object? v) => tableMoney(v);

String shiftingDate(Object? v) => tableDate(DateTime.tryParse('${v ?? ''}'));

/// Asks for a line of text. Returns null when the person backs out. With [required] the button stays off until at
/// least three characters are typed, which is what the server asks of a reason.
Future<String?> askShiftingText(BuildContext context,
    {required String title, required String label, required String confirm, bool required = true}) {
  final text = TextEditingController();
  return showDialog<String>(
    context: context,
    builder: (ctx) => AlertDialog(
      title: Text(ctx.tr(title)),
      content: TextField(
        key: const ValueKey('shifting-reason'),
        controller: text,
        autofocus: true,
        maxLines: 3,
        minLines: 1,
        maxLength: 1000,
        decoration: InputDecoration(labelText: ctx.tr(label)),
      ),
      actions: [
        TextButton(onPressed: () => Navigator.pop(ctx), child: Text(ctx.tr('Cancel'))),
        ValueListenableBuilder<TextEditingValue>(
          valueListenable: text,
          builder: (_, v, __) => FilledButton(
            key: const ValueKey('shifting-reason-ok'),
            onPressed: required && v.text.trim().length < 3 ? null : () => Navigator.pop(ctx, v.text.trim()),
            child: Text(ctx.tr(confirm)),
          ),
        ),
      ],
    ),
  );
}

/// "This flat has shifting charges not yet collected", for the flat page and the move-in / move-out sheet. It only
/// warns: nothing waits for it and a failure to load shows nothing.
class ShiftingUnpaidNotice extends ConsumerWidget {
  final String flatId;
  const ShiftingUnpaidNotice({super.key, required this.flatId});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    if (ref.watch(currentUserProvider)?.societyId == null) return const SizedBox.shrink();
    final granted = ref.watch(myFormCodesProvider).valueOrNull;
    if (granted == null || !granted.contains('shifting')) return const SizedBox.shrink();
    final data = ref.watch(shiftingUnpaidProvider(flatId)).valueOrNull;
    final count = data?['count'] as int? ?? 0;
    if (count == 0) return const SizedBox.shrink();
    final first = (data!['requests'] as List).first as Map;
    return Padding(
      padding: const EdgeInsets.only(bottom: 12),
      child: ShiftingNotice(
        context.trf('Shifting charges not yet collected: {n} ({amount})',
            {'n': '$count', 'amount': shiftingAmount(data['amount'])}),
        action: 'Open',
        onAction: () => context.push(AppRoutes.shiftingRequestPath('${first['id']}')),
      ),
    );
  }
}

/// A warning strip: an icon, the words, and one optional action.
class ShiftingNotice extends StatelessWidget {
  final String message;
  final String? action;
  final VoidCallback? onAction;
  const ShiftingNotice(this.message, {super.key, this.action, this.onAction});

  @override
  Widget build(BuildContext context) => Container(
        width: double.infinity,
        padding: const EdgeInsets.all(12),
        decoration: BoxDecoration(
          color: AppTheme.cardBg,
          borderRadius: BorderRadius.circular(AppTheme.radiusS),
          border: Border.all(color: AppTheme.warning),
        ),
        child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Icon(Icons.warning_amber_rounded, size: 20, color: AppTheme.warning),
          const SizedBox(width: 10),
          Expanded(child: Text(message, style: Theme.of(context).textTheme.bodyMedium)),
          if (action != null) TextButton(onPressed: onAction, child: Text(context.tr(action!))),
        ]),
      );
}
