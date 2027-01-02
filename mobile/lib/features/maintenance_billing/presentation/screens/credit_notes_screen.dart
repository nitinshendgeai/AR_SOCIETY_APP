import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'package:ar_society_app/core/l10n/app_locale.dart';
import 'package:ar_society_app/core/layout/app_shell.dart' show isDesktopLayout;
import 'package:ar_society_app/core/layout/app_sheet.dart';
import 'package:ar_society_app/core/theme/app_theme.dart';
import 'package:ar_society_app/core/api/api_client.dart';
import 'package:ar_society_app/features/auth/presentation/providers/auth_provider.dart';
import 'package:ar_society_app/features/maintenance_billing/data/maintenance_billing_api.dart';
import 'package:ar_society_app/features/maintenance_billing/presentation/providers/maintenance_billing_providers.dart';
import 'package:ar_society_app/features/maintenance_billing/presentation/widgets/billing_sheet_frame.dart';
import 'package:ar_society_app/features/society_structure/data/models/structure_models.dart';
import 'package:ar_society_app/features/society_structure/presentation/providers/structure_providers.dart';
import 'package:ar_society_app/shared/widgets/app_form.dart';
import 'package:ar_society_app/shared/widgets/app_widgets.dart';

/// Credit notes: raised by a manager or admin on the computer, approved (here, also on the phone) by a different admin
/// or committee member, then taken off the flat's bills.
class CreditNotesScreen extends ConsumerWidget {
  const CreditNotesScreen({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final user = ref.watch(currentUserProvider);
    final sid = user?.societyId;
    if (user == null || sid == null) return Scaffold(body: Center(child: Text(context.tr('No society context'))));
    final async = ref.watch(creditNotesProvider(sid));
    return AppPage(
      title: 'Credit notes',
      body: RefreshIndicator(
        onRefresh: () => ref.refresh(creditNotesProvider(sid).future),
        child: ListView(
          physics: const AlwaysScrollableScrollPhysics(),
          padding: const EdgeInsets.all(16),
          children: [
            Text(
              context.tr('Nothing changes until another admin or committee member approves. It then comes off the '
                  'oldest unpaid bill, and the rest off the next bill.'),
              style: TextStyle(color: AppTheme.textSecondary),
            ),
            const SizedBox(height: 12),
            if (isDesktopLayout(context)) ...[
              Align(
                alignment: Alignment.centerLeft,
                child: OutlinedButton.icon(
                  key: const Key('new-credit-note'),
                  onPressed: () => showAppSheet(context: context, builder: (_) => _CreditNoteSheet(societyId: sid)),
                  icon: const Icon(Icons.add_rounded, size: 18),
                  label: Text(context.tr('New credit note')),
                ),
              ),
              const SizedBox(height: 12),
            ],
            ...async.when(
              loading: () => [const LinearProgressIndicator()],
              error: (e, _) => [Text(friendlyErrorMessage(e), style: TextStyle(color: AppTheme.error))],
              data: (list) => list.isEmpty
                  ? [Padding(padding: const EdgeInsets.symmetric(vertical: 24), child: Text(context.tr('No credit notes')))]
                  // what is waiting comes first
                  : [
                      for (final n in [
                        ...list.where((n) => n.status == 'pending'),
                        ...list.where((n) => n.status != 'pending'),
                      ])
                        _CreditNoteCard(note: n, societyId: sid, canDecide: user.isAdminOrCommittee),
                    ],
            ),
          ],
        ),
      ),
    );
  }
}

class _CreditNoteCard extends ConsumerWidget {
  final CreditNote note;
  final String societyId;
  final bool canDecide;
  const _CreditNoteCard({required this.note, required this.societyId, required this.canDecide});

  Future<void> _run(BuildContext context, WidgetRef ref, Future<void> Function() action, String done) async {
    try {
      await action();
      ref.invalidate(creditNotesProvider(societyId));
      if (context.mounted) AppToast.success(context, context.tr(done));
    } catch (e) {
      if (context.mounted) showErrorToast(context, e);
    }
  }

  Future<String?> _askReason(BuildContext context, String title) async {
    final reason = TextEditingController();
    final formKey = GlobalKey<FormState>();
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: Text('${ctx.tr(title)} · ${note.number}'),
        content: Form(
          key: formKey,
          child: FormFieldBox(label: ctx.tr('Reason'), required: true, child: TextFormField(
            controller: reason,
            maxLength: 1000,
            maxLines: 2,
            validator: (v) => (v ?? '').trim().isEmpty ? ctx.tr('Enter the reason') : null,
          )),
        ),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx, false), child: Text(ctx.tr('Keep'))),
          TextButton(
            onPressed: () {
              if (formKey.currentState!.validate()) Navigator.pop(ctx, true);
            },
            style: TextButton.styleFrom(foregroundColor: AppTheme.error),
            child: Text(ctx.tr(title)),
          ),
        ],
      ),
    );
    final text = reason.text.trim();
    reason.dispose();
    return ok == true ? text : null;
  }

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final api = ref.read(maintenanceBillingApiProvider);
    final (status, color) = switch (note.status) {
      'pending' => ('Waiting for approval', AppTheme.warning),
      'approved' => ('Approved', AppTheme.success),
      'rejected' => ('Rejected', AppTheme.error),
      _ => ('Cancelled', AppTheme.error),
    };
    final muted = TextStyle(fontSize: 12, color: AppTheme.textSecondary);
    return Card(
      key: ValueKey('credit-note-${note.id}'),
      margin: const EdgeInsets.only(bottom: 10),
      child: Padding(
        padding: const EdgeInsets.all(14),
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Row(children: [
            Expanded(child: Text('${note.number} · ${note.flatLabel}', style: const TextStyle(fontWeight: FontWeight.w700))),
            Text(formatRupees(note.amount), style: const TextStyle(fontWeight: FontWeight.w800, fontSize: 16)),
          ]),
          const SizedBox(height: 2),
          Text('${note.head}${note.billReference == null ? '' : ' · ${note.billReference}'}'),
          Text(note.reason, style: muted),
          const SizedBox(height: 6),
          Row(children: [
            Icon(Icons.circle, size: 10, color: color),
            const SizedBox(width: 6),
            Text(context.tr(status), style: const TextStyle(fontWeight: FontWeight.w600)),
          ]),
          if (note.createdBy != null) Text(context.trf('Raised by {name}', {'name': note.createdBy!}), style: muted),
          if (note.status == 'approved' && note.decidedBy != null)
            Text(context.trf('Approved by {name}', {'name': note.decidedBy!}), style: muted),
          for (final a in note.adjustments)
            Text(context.trf('{amount} off bill {bill}', {'amount': formatRupees(a.amount), 'bill': a.invoiceNumber}),
                style: muted),
          if (amountOf(note.remaining) > 0)
            Text(context.trf('{amount} waits for the next bill', {'amount': formatRupees(note.remaining)}), style: muted),
          if (note.closeReason != null) Text(note.closeReason!, style: muted),
          if (canDecide && note.status == 'pending') ...[
            if (note.approveBlocked != null) ...[
              const SizedBox(height: 6),
              Text(note.approveBlocked!, style: muted),
            ],
            const SizedBox(height: 8),
            Wrap(spacing: 8, children: [
              FilledButton(
                onPressed: note.canApprove
                    ? () => _run(context, ref, () => api.approveCreditNote(note.id), 'Credit note approved')
                    : null,
                child: Text(context.tr('Approve')),
              ),
              OutlinedButton(
                onPressed: () async {
                  final reason = await _askReason(context, 'Reject');
                  if (reason != null && context.mounted) {
                    await _run(context, ref, () => api.rejectCreditNote(note.id, reason), 'Rejected');
                  }
                },
                child: Text(context.tr('Reject')),
              ),
            ]),
          ],
          if (canDecide && note.status == 'approved')
            TextButton(
              onPressed: () async {
                final reason = await _askReason(context, 'Cancel credit note');
                if (reason != null && context.mounted) {
                  await _run(context, ref, () => api.cancelCreditNote(note.id, reason), 'Cancelled');
                }
              },
              style: TextButton.styleFrom(foregroundColor: AppTheme.error),
              child: Text(context.tr('Cancel credit note')),
            ),
        ]),
      ),
    );
  }
}

class _CreditNoteSheet extends ConsumerStatefulWidget {
  final String societyId;
  const _CreditNoteSheet({required this.societyId});

  @override
  ConsumerState<_CreditNoteSheet> createState() => _CreditNoteSheetState();
}

class _CreditNoteSheetState extends ConsumerState<_CreditNoteSheet> {
  final _formKey = GlobalKey<FormState>();
  final _amount = TextEditingController();
  final _reason = TextEditingController();
  final _billNo = TextEditingController();
  FlatModel? _flat;
  CreditableCharge? _charge;
  Future<List<CreditableCharge>>? _charges;
  bool _saving = false;

  @override
  void dispose() {
    _amount.dispose();
    _reason.dispose();
    _billNo.dispose();
    super.dispose();
  }

  void _chooseFlat(FlatModel? flat) => setState(() {
        _flat = flat;
        _charge = null;
        _charges = flat == null
            ? null
            : ref.read(maintenanceBillingApiProvider).creditableCharges(widget.societyId, flat.id);
      });

  Future<void> _save() async {
    if (!_formKey.currentState!.validate()) return;
    setState(() => _saving = true);
    try {
      await ref.read(maintenanceBillingApiProvider).createCreditNote(
            societyId: widget.societyId,
            flatId: _flat!.id,
            charge: _charge!,
            amount: _amount.text.trim(),
            reason: _reason.text.trim(),
            billReference: _billNo.text.trim(),
          );
      ref.invalidate(creditNotesProvider(widget.societyId));
      if (mounted) {
        AppToast.success(context, context.tr('Sent for approval'));
        Navigator.pop(context);
      }
    } catch (e) {
      if (mounted) showErrorToast(context, e);
    } finally {
      if (mounted) setState(() => _saving = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final flats = ref.watch(flatsBySocietyProvider);
    return BillingSheetFrame(
      title: context.tr('New credit note'),
      child: Form(
        key: _formKey,
        child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          flats.when(
            loading: () => const LinearProgressIndicator(),
            error: (e, _) => Text(friendlyErrorMessage(e), style: TextStyle(color: AppTheme.error)),
            data: (list) => FormFieldBox(label: context.tr('Flat'), required: true, child: DropdownButtonFormField<FlatModel>(
              key: const Key('credit-note-flat'),
              initialValue: _flat,
              isExpanded: true,
              items: [
                for (final f in list.where((f) => f.isActive))
                  DropdownMenuItem(value: f, child: Text('${f.wingName ?? ''} / ${f.flatNumber}')),
              ],
              onChanged: _chooseFlat,
              validator: (v) => v == null ? context.tr('Choose the flat') : null,
            )),
          ),
          if (_charges != null) ...[
            const SizedBox(height: 14),
            FutureBuilder<List<CreditableCharge>>(
              future: _charges,
              builder: (context, snap) {
                if (snap.hasError) {
                  return Text(friendlyErrorMessage(snap.error!), style: TextStyle(color: AppTheme.error));
                }
                if (snap.connectionState != ConnectionState.done) return const LinearProgressIndicator();
                final open = snap.data!.where((c) => amountOf(c.available) > 0).toList();
                if (open.isEmpty) return Text(context.tr('Nothing billed to this flat can be credited'));
                return FormFieldBox(
                  label: context.tr('Charge to reverse'),
                  required: true,
                  child: DropdownButtonFormField<CreditableCharge>(
                    key: ValueKey('credit-note-charge-${_flat!.id}'),
                    initialValue: _charge,
                    isExpanded: true,
                    items: [
                      for (final c in open)
                        DropdownMenuItem(
                          value: c,
                          child: Text('${c.head} · ${context.trf('up to {amount}', {'amount': formatRupees(c.available)})}',
                              overflow: TextOverflow.ellipsis),
                        ),
                    ],
                    onChanged: (c) => setState(() => _charge = c),
                    validator: (v) => v == null ? context.tr('Choose the charge') : null,
                  ),
                );
              },
            ),
          ],
          const SizedBox(height: 14),
          FormFieldBox(label: context.tr('Amount'), required: true, child: TextFormField(
            key: const Key('credit-note-amount'),
            controller: _amount,
            keyboardType: const TextInputType.numberWithOptions(decimal: true),
            inputFormatters: [FilteringTextInputFormatter.allow(RegExp(r'^\d{0,9}(\.\d{0,2})?'))],
            validator: (v) {
              final n = double.tryParse((v ?? '').trim());
              final most = _charge == null ? null : amountOf(_charge!.available);
              if (n == null || n <= 0 || (most != null && n > most)) {
                return context.trf('Enter an amount up to {amount}',
                    {'amount': _charge == null ? '—' : formatRupees(_charge!.available)});
              }
              return null;
            },
          )),
          const SizedBox(height: 14),
          FormFieldBox(label: context.tr('Reason'), required: true, child: TextFormField(
            key: const Key('credit-note-reason'),
            controller: _reason,
            maxLength: 1000,
            maxLines: 3,
            validator: (v) => (v ?? '').trim().isEmpty ? context.tr('Enter the reason') : null,
          )),
          const SizedBox(height: 14),
          FormFieldBox(label: context.tr('Old bill number (optional)'), child: TextFormField(
            controller: _billNo,
            maxLength: 60,
          )),
          const SizedBox(height: 20),
          ElevatedButton(
            onPressed: _saving ? null : _save,
            child: _saving
                ? const SizedBox(width: 20, height: 20, child: CircularProgressIndicator(strokeWidth: 2))
                : Text(context.tr('Send for approval')),
          ),
        ]),
      ),
    );
  }
}
