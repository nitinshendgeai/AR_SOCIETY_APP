import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:ar_society_app/core/api/api_client.dart';
import 'package:ar_society_app/core/l10n/app_locale.dart';
import 'package:ar_society_app/core/theme/app_theme.dart';
import 'package:ar_society_app/features/auth/presentation/providers/auth_provider.dart';
import 'package:ar_society_app/features/maintenance_billing/data/bill_email_api.dart';
import 'package:ar_society_app/features/maintenance_billing/presentation/widgets/bill_email_card.dart' show askReason;
import 'package:ar_society_app/features/resident_master/data/models/resident_master_models.dart';
import 'package:ar_society_app/features/resident_master/presentation/widgets/resident_master_widgets.dart';
import 'package:ar_society_app/shared/widgets/app_form.dart';

/// A resident's two bill email settings. [own] is the resident's My Home; otherwise the office's resident page.
/// Each switch saves at once. The server decides who may; this only offers what is likely to be allowed.
class ResidentBillEmailSection extends ConsumerStatefulWidget {
  final ResidentModel resident;
  final bool own;
  final VoidCallback onChanged;
  const ResidentBillEmailSection({super.key, required this.resident, this.own = false, required this.onChanged});

  @override
  ConsumerState<ResidentBillEmailSection> createState() => _ResidentBillEmailSectionState();
}

class _ResidentBillEmailSectionState extends ConsumerState<ResidentBillEmailSection> {
  bool _busy = false;

  Future<void> _run(Future<String?> Function(BillEmailApi api) action) async {
    setState(() => _busy = true);
    final messenger = ScaffoldMessenger.of(context);
    try {
      final message = await action(ref.read(billEmailApiProvider));
      if (message != null) messenger.showSnackBar(SnackBar(content: Text(message)));
    } catch (e) {
      messenger.showSnackBar(SnackBar(content: Text(friendlyErrorMessage(e))));
    } finally {
      if (mounted) {
        setState(() => _busy = false);
        widget.onChanged();
      }
    }
  }

  Future<void> _setOptOut(bool value) async {
    String? reason;
    if (!widget.own) {
      reason = await askReason(context,
          title: context.tr(value ? 'Stop emailing bills to this resident?' : 'Email bills to this resident again?'),
          action: context.tr('Save'));
      if (reason == null || !mounted) return;
    }
    final blocked = context.tr('Another resident of this flat with the same email has opted out, so it stays blocked.');
    await _run((api) async =>
        await api.setOptOut(widget.resident.id, value, reason: reason) ? blocked : null);
  }

  @override
  Widget build(BuildContext context) {
    final r = widget.resident;
    final optOut = r.billEmailOptOut;
    if (optOut == null) return const SizedBox.shrink(); // not this person's to see

    final roles = ref.watch(currentUserProvider)?.roles ?? const <String>[];
    final committee = roles.any((x) => x == 'Society Admin' || x.startsWith('Committee'));
    final office = committee || roles.contains('Manager');
    final owner = r.residentType == ResidentType.owner || r.residentType == ResidentType.coOwner;
    // The office acts only for someone with no login, and never undoes the resident's own choice.
    final canOptOut = widget.own || (office && r.userId == null && !(optOut && r.billEmailOptOutBy == 'resident'));

    return RmSection(title: context.tr('Bill emails'), children: [
      FormSwitchTile(
        key: const Key('bill-opt-out'),
        title: context.tr(widget.own ? 'Do not email my bills' : 'Do not email bills'),
        subtitle: !widget.own && r.userId != null
            ? context.tr('Only the resident can change this, from My Home')
            : null,
        value: optOut,
        onChanged: canOptOut && !_busy ? _setOptOut : null,
      ),
      if (!widget.own && owner) ...[
        const SizedBox(height: 8),
        FormSwitchTile(
          key: const Key('billing-recipient'),
          title: context.tr('Authorised billing recipient'),
          subtitle: context.tr('Receives the bill when the primary owner cannot'),
          value: r.isBillingRecipient ?? false,
          onChanged: committee && r.isActive && !_busy
              ? (v) => _run((api) async {
                    await api.setBillingRecipient(r.id, v);
                    return null;
                  })
              : null,
        ),
      ],
      if (widget.own && (r.isBillingRecipient ?? false)) ...[
        const SizedBox(height: 8),
        Text(context.tr('You are an authorised billing recipient for this flat.'),
            style: TextStyle(fontSize: 13, color: AppTheme.textSecondary)),
      ],
      if (_busy) const LinearProgressIndicator(),
    ]);
  }
}
