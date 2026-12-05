import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:ar_society_app/core/api/api_client.dart';
import 'package:ar_society_app/core/theme/app_theme.dart';
import 'package:ar_society_app/features/auth/presentation/providers/auth_provider.dart';
import 'package:ar_society_app/features/maintenance_billing/data/maintenance_billing_api.dart' show formatBillDate;
import 'package:ar_society_app/features/maintenance_billing/presentation/widgets/billing_sheet_frame.dart';
import 'package:ar_society_app/features/share_register/data/share_register_api.dart' show rupees;
import 'package:ar_society_app/features/share_register/presentation/providers/share_register_providers.dart';
import 'package:ar_society_app/features/transfers/data/transfers_api.dart';
import 'package:ar_society_app/features/transfers/presentation/providers/transfers_providers.dart';
import 'package:ar_society_app/features/transfers/presentation/widgets/application_sheet.dart' show FeeCard;
import 'package:ar_society_app/features/vendor/presentation/widgets/procurement_widgets.dart' show DateField;
import 'package:ar_society_app/shared/widgets/app_data_table.dart' show StatusPill;
import 'package:ar_society_app/shared/widgets/app_widgets.dart';

Color statusColor(String status) => switch (status) {
      'completed' => AppTheme.success,
      'approved' => AppTheme.primary,
      'rejected' => AppTheme.error,
      'withdrawn' => AppTheme.textTertiary,
      _ => AppTheme.warning,
    };

/// One transfer, with the next step the committee can take: tick off documents, receive the fees, approve, issue the
/// NOC, complete (optionally moving the share certificate), or reject / withdraw.
class TransferDetailSheet extends ConsumerStatefulWidget {
  final String applicationId;
  const TransferDetailSheet({super.key, required this.applicationId});

  @override
  ConsumerState<TransferDetailSheet> createState() => _TransferDetailSheetState();
}

class _TransferDetailSheetState extends ConsumerState<TransferDetailSheet> {
  TransferApplication? _app;
  Object? _error;
  bool _busy = false;

  @override
  void initState() {
    super.initState();
    _run(() => ref.read(transfersApiProvider).get(widget.applicationId), quiet: true);
  }

  /// Runs a step; the server's answer replaces what is shown, so the screen never disagrees with the record.
  Future<void> _run(Future<TransferApplication> Function() step, {String? done, bool quiet = false}) async {
    setState(() => _busy = true);
    try {
      final a = await step();
      ref.invalidate(transfersProvider);
      if (!mounted) return;
      setState(() {
        _app = a;
        _error = null;
        _busy = false;
      });
      if (done != null) AppToast.success(context, done);
    } catch (e) {
      if (!mounted) return;
      setState(() {
        _busy = false;
        if (quiet) _error = e;
      });
      if (!quiet) showErrorToast(context, e);
    }
  }

  TransfersApi get _api => ref.read(transfersApiProvider);

  // ── dialogs ────────────────────────────────────────────────────────────────

  Future<String?> _askReason(String title, String hint, String confirm, {bool danger = true}) async {
    final c = TextEditingController();
    final form = GlobalKey<FormState>();
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: Text(title),
        content: Form(
          key: form,
          child: TextFormField(
            controller: c,
            maxLength: 500,
            decoration: InputDecoration(labelText: 'Reason *', hintText: hint),
            validator: (v) => (v ?? '').trim().isEmpty ? 'Give a reason' : null,
          ),
        ),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Back')),
          FilledButton(
              style: danger ? FilledButton.styleFrom(backgroundColor: AppTheme.error) : null,
              onPressed: () {
                if (form.currentState!.validate()) Navigator.pop(ctx, true);
              },
              child: Text(confirm)),
        ],
      ),
    );
    final text = c.text.trim();
    c.dispose();
    return ok == true ? text : null;
  }

  Future<void> _receiveFees(TransferApplication a) async {
    final ref0 = TextEditingController();
    DateTime? on = DateTime.now();
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => StatefulBuilder(
        builder: (ctx, setLocal) => AlertDialog(
          title: Text('Fees received: ${rupees(a.fees.total)}'),
          content: Column(mainAxisSize: MainAxisSize.min, children: [
            DateField(label: 'Received on', value: on, required: true, lastDate: DateTime.now(), onChanged: (d) => setLocal(() => on = d)),
            TextField(controller: ref0, maxLength: 120, decoration: const InputDecoration(labelText: 'Receipt / voucher no.')),
          ]),
          actions: [
            TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Back')),
            FilledButton(onPressed: on == null ? null : () => Navigator.pop(ctx, true), child: const Text('Record')),
          ],
        ),
      ),
    );
    final r = ref0.text.trim();
    ref0.dispose();
    if (ok != true || on == null) return;
    await _run(() => _api.feesPaid(a.id, on!, r.isEmpty ? null : r), done: 'Fees recorded');
  }

  Future<void> _approve(TransferApplication a) async {
    final reference = TextEditingController();
    final note = TextEditingController();
    final override = TextEditingController();
    final form = GlobalKey<FormState>();
    DateTime? on = DateTime.now();
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => StatefulBuilder(
        builder: (ctx, setLocal) => AlertDialog(
          title: const Text('Approve this transfer'),
          content: SingleChildScrollView(
            child: Form(
              key: form,
              child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.stretch, children: [
                TextFormField(
                  controller: reference,
                  maxLength: 200,
                  decoration: const InputDecoration(labelText: 'Committee resolution *', hintText: 'e.g. Meeting of 12 Jan, item 4'),
                  validator: (v) => (v ?? '').trim().isEmpty ? 'Name the resolution or meeting' : null,
                ),
                DateField(label: 'Approved on', value: on, required: true, lastDate: DateTime.now(), onChanged: (d) => setLocal(() => on = d)),
                TextField(controller: note, maxLength: 1000, decoration: const InputDecoration(labelText: 'Note')),
                if (a.duesNow > 0) ...[
                  Text('The flat owes ${rupees(a.duesNow)}. Approve anyway only if the committee has decided so.',
                      style: TextStyle(color: AppTheme.warning)),
                  TextFormField(
                    controller: override,
                    maxLength: 500,
                    decoration: const InputDecoration(labelText: 'Reason for approving with dues *'),
                    validator: (v) => (v ?? '').trim().isEmpty ? 'Give the committee\'s reason' : null,
                  ),
                ],
              ]),
            ),
          ),
          actions: [
            TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Back')),
            FilledButton(
                onPressed: () {
                  if (form.currentState!.validate() && on != null) Navigator.pop(ctx, true);
                },
                child: const Text('Approve')),
          ],
        ),
      ),
    );
    final r = reference.text.trim(), n = note.text.trim(), o = override.text.trim();
    for (final c in [reference, note, override]) {
      c.dispose();
    }
    if (ok != true || on == null) return;
    await _run(
        () => _api.approve(a.id, on: on!, reference: r, note: n.isEmpty ? null : n, duesOverrideReason: a.duesNow > 0 && o.isNotEmpty ? o : null),
        done: 'Transfer approved');
  }

  Future<void> _issueNoc(TransferApplication a) async {
    var both = false;
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => StatefulBuilder(
        builder: (ctx, setLocal) => AlertDialog(
          title: const Text('Issue the NOC'),
          content: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.start, children: [
            Text('A No Objection Certificate for ${a.flatLabel} will be issued in the society\'s certificate register.'),
            CheckboxListTile(
              contentPadding: EdgeInsets.zero,
              controlAffinity: ListTileControlAffinity.leading,
              value: both,
              onChanged: (v) => setLocal(() => both = v ?? false),
              title: const Text('Also issue a No Dues certificate'),
            ),
          ]),
          actions: [
            TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Back')),
            FilledButton(onPressed: () => Navigator.pop(ctx, true), child: const Text('Issue')),
          ],
        ),
      ),
    );
    if (ok == true) await _run(() => _api.issueNoc(a.id, alsoNoDues: both), done: 'NOC issued');
  }

  Future<void> _complete(TransferApplication a) async {
    final certs = ref.read(shareCertificatesProvider(ref.read(currentUserProvider)?.societyId ?? ''));
    final live = certs.valueOrNull?.where((c) => c.flatId == a.flatId && c.inForce).toList() ?? const [];
    final holder = TextEditingController(text: a.transferee);
    final number = TextEditingController();
    final form = GlobalKey<FormState>();
    DateTime? on = DateTime.now();
    var move = false;
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => StatefulBuilder(
        builder: (ctx, setLocal) => AlertDialog(
          title: const Text('Complete the transfer'),
          content: SingleChildScrollView(
            child: Form(
              key: form,
              child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.stretch, children: [
                DateField(label: 'Completed on', value: on, required: true, lastDate: DateTime.now(), onChanged: (d) => setLocal(() => on = d)),
                if (live.length == 1) ...[
                  CheckboxListTile(
                    contentPadding: EdgeInsets.zero,
                    controlAffinity: ListTileControlAffinity.leading,
                    value: move,
                    onChanged: (v) => setLocal(() => move = v ?? false),
                    title: Text('Move share certificate ${live.single.certificateNumber} to the new member'),
                    subtitle: const Text('The old certificate is closed and a new one issued, together with this step.'),
                  ),
                  if (move) ...[
                    TextFormField(
                        controller: holder,
                        maxLength: 255,
                        decoration: const InputDecoration(labelText: 'New certificate holder *'),
                        validator: (v) => (v ?? '').trim().isEmpty ? 'Enter the holder\'s name' : null),
                    TextFormField(
                        controller: number,
                        maxLength: 30,
                        decoration: const InputDecoration(labelText: 'New certificate no. *'),
                        validator: (v) => (v ?? '').trim().isEmpty ? 'Enter the number' : null),
                  ],
                ] else
                  Padding(
                    padding: const EdgeInsets.only(top: 8),
                    child: Text(
                        live.isEmpty
                            ? 'This flat has no share certificate in force to move.'
                            : 'This flat has several certificates in force: transfer them from the Share Register.',
                        style: TextStyle(color: AppTheme.textSecondary, fontSize: 12)),
                  ),
                Padding(
                  padding: const EdgeInsets.only(top: 8),
                  child: Text('The change of owner in Residents is made separately, from the flat\'s ownership transfer.',
                      style: TextStyle(color: AppTheme.textSecondary, fontSize: 12)),
                ),
              ]),
            ),
          ),
          actions: [
            TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Back')),
            FilledButton(
                onPressed: () {
                  if (form.currentState!.validate() && on != null) Navigator.pop(ctx, true);
                },
                child: const Text('Complete')),
          ],
        ),
      ),
    );
    final h = holder.text.trim(), n = number.text.trim();
    holder.dispose();
    number.dispose();
    if (ok != true || on == null) return;
    Map<String, dynamic>? cert;
    if (move && live.length == 1) {
      final c = live.single;
      cert = {
        'holder_name': h,
        'certificate_number': n,
        'share_count': c.shareCount,
        'face_value': c.faceValue.toStringAsFixed(2),
        if (c.distinctiveFrom != null) 'distinctive_from': c.distinctiveFrom,
        if (c.distinctiveTo != null) 'distinctive_to': c.distinctiveTo,
        'issue_date': '${on!.year.toString().padLeft(4, '0')}-${on!.month.toString().padLeft(2, '0')}-${on!.day.toString().padLeft(2, '0')}',
      };
    }
    await _run(() => _api.complete(a.id, on: on!, shareCertificate: cert), done: 'Transfer completed');
    ref.invalidate(shareCertificatesProvider);
    ref.invalidate(shareLedgerProvider);
  }

  // ── view ───────────────────────────────────────────────────────────────────

  Widget _heading(String t) => Padding(
        padding: const EdgeInsets.only(top: 16, bottom: 6),
        child: Text(t, style: TextStyle(fontSize: 13, fontWeight: FontWeight.w700, color: AppTheme.primary)),
      );

  Widget _kv(String k, String v) => Padding(
        padding: const EdgeInsets.symmetric(vertical: 2),
        child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
          SizedBox(width: 120, child: Text(k, style: TextStyle(color: AppTheme.textSecondary, fontSize: 13))),
          Expanded(child: Text(v, style: const TextStyle(fontSize: 13, fontWeight: FontWeight.w500))),
        ]),
      );

  @override
  Widget build(BuildContext context) {
    final a = _app;
    if (a == null) {
      return BillingSheetFrame(
        title: 'Transfer',
        child: _error != null
            ? Text(friendlyErrorMessage(_error!), style: TextStyle(color: AppTheme.error))
            : const Padding(padding: EdgeInsets.all(24), child: Center(child: CircularProgressIndicator())),
      );
    }
    return BillingSheetFrame(
      title: a.number,
      subtitle: '${a.typeLabel} · ${a.flatLabel}',
      child: AbsorbPointer(
        absorbing: _busy,
        child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          Align(alignment: Alignment.centerLeft, child: StatusPill(a.statusLabel, statusColor(a.status))),
          _heading('Parties'),
          _kv('From', a.transferor),
          _kv('To', a.transferee),
          if ((a.phone ?? '').isNotEmpty) _kv('Phone', a.phone!),
          if ((a.email ?? '').isNotEmpty) _kv('Email', a.email!),
          if ((a.heirRelationship ?? '').isNotEmpty) _kv('Relation', a.heirRelationship!),
          if (a.consideration != null) _kv('Price', rupees(a.consideration!)),
          _kv('Applied on', formatBillDate(a.appliedOn)),
          _heading('Fees'),
          FeeCard(fees: a.fees),
          if (a.fees.total > 0)
            Padding(
              padding: const EdgeInsets.only(top: 6),
              child: Row(children: [
                Expanded(
                  child: Text(
                      a.feesPaidOn == null
                          ? 'Not yet received'
                          : 'Received ${formatBillDate(a.feesPaidOn!)}${(a.feesReference ?? '').isEmpty ? '' : ' (${a.feesReference})'}',
                      style: TextStyle(color: a.feesPaidOn == null ? AppTheme.warning : AppTheme.success, fontSize: 13)),
                ),
                if (a.isApplied && a.feesPaidOn == null) TextButton(onPressed: () => _receiveFees(a), child: const Text('Record receipt')),
              ]),
            ),
          if (a.duesNow > 0 || a.duesOverrideReason != null) ...[
            _heading('Dues'),
            Text(a.duesNow > 0 ? 'The flat owes ${rupees(a.duesNow)}.' : 'No dues now.',
                style: TextStyle(color: a.duesNow > 0 ? AppTheme.warning : AppTheme.success, fontSize: 13)),
            if (a.duesOverrideReason != null) _kv('Approved with dues', a.duesOverrideReason!),
          ],
          _heading('Documents (${a.checklist.where((c) => c.done).length}/${a.checklist.length})'),
          for (final c in a.checklist)
            CheckboxListTile(
              dense: true,
              contentPadding: EdgeInsets.zero,
              controlAffinity: ListTileControlAffinity.leading,
              value: c.done,
              onChanged: a.open ? (v) => _run(() => _api.setChecklist(a.id, c.id, v ?? false)) : null,
              title: Text(c.label + (c.required ? '' : ' (optional)'), style: const TextStyle(fontSize: 13)),
              subtitle: c.done && c.doneOn != null ? Text('Received ${formatBillDate(c.doneOn!)}', style: const TextStyle(fontSize: 11)) : null,
            ),
          if (a.isApplied && a.blockers.isNotEmpty) ...[
            _heading('Before it can be approved'),
            for (final b in a.blockers) _fact(Icons.error_outline_rounded, b),
          ],
          if (a.approvedOn != null) ...[
            _heading('Decision'),
            _kv('Approved on', formatBillDate(a.approvedOn!)),
            if (a.approvalReference != null) _kv('Resolution', a.approvalReference!),
          ],
          if (a.status == 'rejected' || a.status == 'withdrawn') _kv('Reason', a.decisionNote ?? '—'),
          if (a.nocNumber != null) ...[
            _heading('Certificates'),
            _kv('NOC', a.nocNumber!),
            if (a.noDuesNumber != null) _kv('No Dues', a.noDuesNumber!),
          ],
          if (a.completedOn != null) _kv('Completed on', formatBillDate(a.completedOn!)),
          _heading('Timeline'),
          for (final e in a.events)
            Padding(
              padding: const EdgeInsets.symmetric(vertical: 2),
              child: Text('${formatBillDate(e.on)} · ${e.label}${(e.note ?? '').isEmpty ? '' : ' — ${e.note}'}',
                  style: TextStyle(fontSize: 12, color: AppTheme.textSecondary)),
            ),
          const SizedBox(height: 16),
          if (a.isApplied) ...[
            AppPrimaryButton(label: 'Approve', isLoading: _busy, onPressed: _busy ? null : () => _approve(a)),
            const SizedBox(height: 8),
          ],
          if (a.isApproved) ...[
            if (a.nocNumber == null) ...[
              AppPrimaryButton(label: 'Issue NOC', isLoading: _busy, onPressed: _busy ? null : () => _issueNoc(a)),
              const SizedBox(height: 8),
            ],
            AppPrimaryButton(label: 'Complete transfer', isLoading: _busy, onPressed: _busy ? null : () => _complete(a)),
            const SizedBox(height: 8),
          ],
          if (a.open)
            Row(children: [
              if (a.isApplied)
                Expanded(
                  child: OutlinedButton(
                      onPressed: _busy
                          ? null
                          : () async {
                              final r = await _askReason('Reject this application?', 'Why it is not approved', 'Reject');
                              if (r != null) await _run(() => _api.reject(a.id, r), done: 'Application rejected');
                            },
                      child: const Text('Reject')),
                ),
              if (a.isApplied) const SizedBox(width: 8),
              if (a.nocNumber == null)
                Expanded(
                  child: OutlinedButton(
                      onPressed: _busy
                          ? null
                          : () async {
                              final r = await _askReason('Withdraw this application?', 'e.g. The buyer backed out', 'Withdraw');
                              if (r != null) await _run(() => _api.withdraw(a.id, r), done: 'Application withdrawn');
                            },
                      child: const Text('Withdraw')),
                ),
            ]),
        ]),
      ),
    );
  }

  Widget _fact(IconData icon, String text) => Padding(
        padding: const EdgeInsets.symmetric(vertical: 2),
        child: Row(children: [
          Icon(icon, size: 16, color: AppTheme.warning),
          const SizedBox(width: 6),
          Expanded(child: Text(text, style: const TextStyle(fontSize: 13))),
        ]),
      );
}
