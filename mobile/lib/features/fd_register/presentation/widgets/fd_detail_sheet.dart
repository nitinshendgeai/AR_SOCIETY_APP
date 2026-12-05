import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:ar_society_app/core/api/api_client.dart';
import 'package:ar_society_app/core/layout/app_sheet.dart';
import 'package:ar_society_app/core/theme/app_theme.dart';
import 'package:ar_society_app/features/fd_register/data/fd_api.dart';
import 'package:ar_society_app/features/fd_register/presentation/providers/fd_providers.dart';
import 'package:ar_society_app/features/fd_register/presentation/screens/fd_register_screen.dart' show fdStatusColor, fdStatusText;
import 'package:ar_society_app/features/fd_register/presentation/widgets/fd_close_sheet.dart';
import 'package:ar_society_app/features/fd_register/presentation/widgets/fd_form_sheet.dart';
import 'package:ar_society_app/features/fd_register/presentation/widgets/fd_interest_sheet.dart';
import 'package:ar_society_app/features/maintenance_billing/data/maintenance_billing_api.dart' show formatBillDate;
import 'package:ar_society_app/features/maintenance_billing/presentation/widgets/billing_sheet_frame.dart';
import 'package:ar_society_app/features/share_register/data/share_register_api.dart' show rupees;
import 'package:ar_society_app/shared/widgets/app_data_table.dart' show StatusPill;
import 'package:ar_society_app/shared/widgets/app_widgets.dart';

/// One fixed deposit: its figures, the interest received, and the steps — record interest, close, renew, edit.
class FdDetailSheet extends ConsumerStatefulWidget {
  final String fdId;
  const FdDetailSheet({super.key, required this.fdId});

  @override
  ConsumerState<FdDetailSheet> createState() => _FdDetailSheetState();
}

class _FdDetailSheetState extends ConsumerState<FdDetailSheet> {
  Fd? _fd;
  Object? _error;
  bool _busy = false;

  @override
  void initState() {
    super.initState();
    _load(widget.fdId);
  }

  void _load(String id) {
    ref.read(fdApiProvider).get(id).then((f) {
      if (mounted) setState(() => _fd = f);
    }).catchError((Object e) {
      if (mounted) setState(() => _error = e);
    });
  }

  Future<void> _run(Future<Fd> Function() action) async {
    setState(() => _busy = true);
    try {
      final f = await action();
      if (mounted) setState(() => _fd = f);
    } catch (e) {
      if (mounted) showErrorToast(context, e);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _interest(Fd f) async {
    final r = await showAppSheet<Fd>(context: context, builder: (_) => FdInterestSheet(fd: f));
    if (r != null) setState(() => _fd = r);
  }

  Future<void> _close(Fd f) async {
    final r = await showAppSheet<Fd>(context: context, builder: (_) => FdCloseSheet(fd: f));
    if (r == null || !mounted) return;
    if (r.id != f.id) {                 // renewed: show the new deposit
      setState(() => _fd = r);
      AppToast.success(context, 'Renewed as ${r.fdNumber}');
    } else {
      setState(() => _fd = r);
    }
  }

  Future<void> _edit(Fd f) async {
    final r = await showAppSheet<Fd>(context: context, builder: (_) => FdFormSheet(fd: f));
    if (r != null) setState(() => _fd = r);
  }

  Future<void> _cancel(Fd f) async {
    final c = TextEditingController();
    final ok = await showDialog<bool>(
      context: context,
      builder: (d) => AlertDialog(
        title: const Text('Remove this entry?'),
        content: Column(mainAxisSize: MainAxisSize.min, children: [
          const Text('Use this only for a deposit entered by mistake. A deposit that has been closed or has had interest recorded cannot be removed.'),
          TextField(controller: c, maxLength: 300, autofocus: true, decoration: const InputDecoration(labelText: 'Reason')),
        ]),
        actions: [
          TextButton(onPressed: () => Navigator.pop(d, false), child: const Text('Back')),
          FilledButton(onPressed: () => Navigator.pop(d, true), child: const Text('Remove')),
        ],
      ),
    );
    final reason = c.text.trim();
    c.dispose();
    if (ok != true || !mounted) return;
    if (reason.isEmpty) {
      AppToast.error(context, 'Give a reason');
      return;
    }
    await _run(() => ref.read(fdApiProvider).cancel(f.id, reason));
    if (mounted && _fd?.status == 'cancelled') Navigator.pop(context);
  }

  Widget _line(String label, String value) => Padding(
        padding: const EdgeInsets.symmetric(vertical: 2),
        child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Expanded(child: Text(label, style: TextStyle(fontSize: 13, color: AppTheme.textSecondary))),
          Flexible(child: Text(value, textAlign: TextAlign.right, style: const TextStyle(fontSize: 13, fontWeight: FontWeight.w600))),
        ]),
      );

  @override
  Widget build(BuildContext context) {
    final f = _fd;
    if (f == null) {
      return BillingSheetFrame(
        title: 'Fixed deposit',
        child: _error != null
            ? Text(friendlyErrorMessage(_error!), style: TextStyle(color: AppTheme.error))
            : const Padding(padding: EdgeInsets.all(24), child: Center(child: CircularProgressIndicator())),
      );
    }
    return BillingSheetFrame(
      title: '${f.bankName} · ${f.fdNumber}',
      subtitle: '${f.branch == null ? '' : '${f.branch} · '}${f.purpose ?? 'Fund not stated'}',
      child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        Align(alignment: Alignment.centerLeft, child: StatusPill(fdStatusText(f), fdStatusColor(f))),
        const SizedBox(height: 12),
        Card(
          child: Padding(
            padding: const EdgeInsets.symmetric(vertical: 12, horizontal: 8),
            child: Row(children: [
              for (final (label, v) in [('Principal', f.principal), ('Earned so far', f.accruedInterest), ('At maturity', f.maturityValue)])
                Expanded(
                    child: Column(children: [
                  Text(rupees(v), style: const TextStyle(fontWeight: FontWeight.w800)),
                  Text(label, style: TextStyle(fontSize: 11, color: AppTheme.textSecondary)),
                ])),
            ]),
          ),
        ),
        const SizedBox(height: 8),
        _line('Rate', '${f.ratePct.toStringAsFixed(2)}% a year'),
        _line('Interest', f.payoutLabel),
        _line('Period', '${formatBillDate(f.startDate)} to ${formatBillDate(f.maturityDate)} (${f.tenureDays} days)'),
        _line('Maturity value', '${rupees(f.maturityValue)}${f.maturityFromBank ? ' (bank\'s figure)' : ' (worked out)'}'),
        _line('Interest to be earned in all', rupees(f.expectedInterest)),
        _line('Interest received', rupees(f.interestReceived)),
        _line('Tax deducted at source', rupees(f.tdsDeducted)),
        if (f.autoRenew) _line('Renewal', 'Renews automatically'),
        if (f.lienNote != null) _line('Lien', f.lienNote!),
        if (f.notes != null) _line('Notes', f.notes!),
        if (!f.isActive) ...[
          _line('Closed on', f.closedOn == null ? '-' : formatBillDate(f.closedOn!)),
          if (f.amountReceived != null) _line('Bank paid', rupees(f.amountReceived!)),
          if (f.closeReason != null) _line('Reason', f.closeReason!),
        ],
        if (f.renewedFromId != null) _line('Renewed from', 'an earlier deposit'),
        if (f.renewedToId != null)
          Padding(
              padding: const EdgeInsets.only(top: 4),
              child: TextButton(onPressed: () => _load(f.renewedToId!), child: const Text('Open the deposit it was renewed into'))),
        const SizedBox(height: 12),
        const Text('Interest received', style: TextStyle(fontSize: 16, fontWeight: FontWeight.w800)),
        const SizedBox(height: 4),
        if (f.interest.isEmpty)
          Text('None recorded.', style: TextStyle(color: AppTheme.textSecondary))
        else
          for (final i in f.interest)
            ListTile(
              dense: true,
              contentPadding: EdgeInsets.zero,
              title: Text('${rupees(i.amount)}${i.tds > 0 ? ' · tax ${rupees(i.tds)}' : ''}'),
              subtitle: Text('${formatBillDate(i.receivedOn)}${i.note == null ? '' : ' · ${i.note}'}', style: const TextStyle(fontSize: 12)),
              trailing: f.isActive
                  ? IconButton(
                      tooltip: 'Take back',
                      icon: const Icon(Icons.delete_outline_rounded),
                      onPressed: _busy ? null : () => _run(() => ref.read(fdApiProvider).removeInterest(f.id, i.id)))
                  : null,
            ),
        if (f.isActive) ...[
          const SizedBox(height: 12),
          AppPrimaryButton(label: 'Record interest received', isLoading: false, onPressed: _busy ? null : () => _interest(f)),
          const SizedBox(height: 8),
          Row(children: [
            Expanded(child: OutlinedButton.icon(onPressed: _busy ? null : () => _close(f), icon: const Icon(Icons.event_available_rounded), label: const Text('Close or renew'))),
            const SizedBox(width: 8),
            Expanded(child: OutlinedButton.icon(onPressed: _busy ? null : () => _edit(f), icon: const Icon(Icons.edit_outlined), label: const Text('Edit'))),
          ]),
          if (f.interest.isEmpty)
            TextButton(onPressed: _busy ? null : () => _cancel(f), child: const Text('Entered by mistake? Remove')),
        ],
      ]),
    );
  }
}
