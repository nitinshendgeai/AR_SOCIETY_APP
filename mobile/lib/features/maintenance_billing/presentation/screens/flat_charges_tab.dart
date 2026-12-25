import 'package:flutter/material.dart';
import 'package:ar_society_app/core/motion/loading.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:ar_society_app/core/api/api_client.dart';
import 'package:ar_society_app/core/l10n/app_locale.dart';
import 'package:ar_society_app/core/layout/app_sheet.dart';
import 'package:ar_society_app/core/theme/app_theme.dart';
import 'package:ar_society_app/features/maintenance_billing/data/maintenance_billing_api.dart';
import 'package:ar_society_app/features/maintenance_billing/presentation/providers/maintenance_billing_providers.dart';
import 'package:ar_society_app/features/maintenance_billing/presentation/screens/interest_waivers_section.dart';
import 'package:ar_society_app/features/maintenance_billing/presentation/widgets/billing_sheet_frame.dart';
import 'package:ar_society_app/features/maintenance_billing/presentation/widgets/credit_ledger_field.dart';
import 'package:ar_society_app/features/society_structure/data/models/structure_models.dart';
import 'package:ar_society_app/features/society_structure/presentation/providers/structure_providers.dart';
import 'package:ar_society_app/shared/widgets/app_data_table.dart';
import 'package:ar_society_app/shared/widgets/app_widgets.dart';
import 'package:ar_society_app/shared/widgets/app_form.dart';

/// Opens the form to add a fine or an additional charge on one flat.
void showFlatChargeSheet(BuildContext context, String societyId) => showAppSheet(
      context: context,
      builder: (_) => _FlatChargeSheet(societyId: societyId),
    );

/// Opens the form to add the same additional charge to many flats at once (all rented flats, or any flats chosen from the full list).
void showBulkFlatChargeSheet(BuildContext context, String societyId) => showAppSheet(
      context: context,
      builder: (_) => _BulkFlatChargeSheet(societyId: societyId),
    );

/// Fines and additional charges on individual flats. Each goes on the flat's
/// next maintenance bill (a recurring one on every bill until it ends), and
/// the flat's members are told when one is added. One that is still waiting
/// can be cancelled; one already on a bill goes when that bill is cancelled.
class FlatChargesTab extends ConsumerWidget {
  final String societyId;
  const FlatChargesTab({super.key, required this.societyId});

  Future<void> _cancel(BuildContext context, WidgetRef ref, FlatCharge c) async {
    final reason = TextEditingController();
    final formKey = GlobalKey<FormState>();
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: Text('Cancel ${c.isFine ? 'fine' : 'charge'}?'),
        content: Form(
          key: formKey,
          child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.start, children: [
            Text('"${c.title}" (${formatRupees(c.amount)}) on ${c.flatLabel} won\'t be billed.'),
            const SizedBox(height: 12),
            FormFieldBox(label: 'Reason', required: true, child: TextFormField(
              controller: reason,
              maxLength: 1000,
              maxLines: 2,
              decoration: const InputDecoration(),
              validator: (v) => (v ?? '').trim().isEmpty ? 'Enter the reason' : null,
            )),
          ]),
        ),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Keep')),
          TextButton(
            onPressed: () {
              if (formKey.currentState!.validate()) Navigator.pop(ctx, true);
            },
            style: TextButton.styleFrom(foregroundColor: AppTheme.error),
            child: const Text('Cancel it'),
          ),
        ],
      ),
    );
    final text = reason.text.trim();
    reason.dispose();
    if (ok != true) return;
    try {
      await ref.read(maintenanceBillingApiProvider).cancelFlatCharge(c.id, text);
      ref.invalidate(flatChargesProvider(societyId));
      if (context.mounted) AppToast.success(context, 'Cancelled');
    } catch (e) {
      if (context.mounted) showErrorToast(context, e);
    }
  }

  Future<void> _chooseLedger(BuildContext context, WidgetRef ref, FlatCharge c) async {
    final formKey = GlobalKey<FormState>();
    String? ledger;
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: Text(context.tr('Choose ledger')),
        content: SizedBox(
          width: 400,
          child: Form(
            key: formKey,
            child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.start, children: [
              Text('${c.title} · ${formatRupees(c.amount)} · ${c.flatLabel}'),
              const SizedBox(height: 12),
              CreditLedgerField(societyId: societyId, value: null, required: true, onChanged: (v) => ledger = v),
            ]),
          ),
        ),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx, false), child: Text(context.tr('Cancel'))),
          TextButton(
            onPressed: () {
              if (formKey.currentState!.validate()) Navigator.pop(ctx, true);
            },
            child: Text(context.tr('Save')),
          ),
        ],
      ),
    );
    if (ok != true || ledger == null) return;
    try {
      await ref.read(maintenanceBillingApiProvider).setFlatChargeLedger(c.id, ledger!);
      ref.invalidate(flatChargesProvider(societyId));
      if (context.mounted) AppToast.success(context, 'Saved');
    } catch (e) {
      if (context.mounted) showErrorToast(context, e);
    }
  }

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final async = ref.watch(flatChargesProvider(societyId));
    return RefreshIndicator(
      onRefresh: () async {
        ref.invalidate(flatChargesProvider(societyId));
        ref.invalidate(interestWaiversProvider(societyId));
      },
      child: async.when(
        loading: () => const AppLoader(),
        error: (e, _) => ListView(children: [
          Padding(
            padding: const EdgeInsets.all(24),
            child: Text(friendlyErrorMessage(e), style: TextStyle(color: AppTheme.error)),
          ),
        ]),
        data: (all) {
          final charges = all.where((c) => c.status != 'cancelled').toList();
          return ResponsiveBody(
            maxWidth: 800,
            child: ListView(
              padding: const EdgeInsets.fromLTRB(16, 16, 16, 96),
              children: [
                Text(
                  'A fine or an extra charge on one flat goes on its next maintenance bill, with the reason. '
                  'Use it for things like parking violations, damage to common property or a member\'s own '
                  'additional charges.',
                  style: TextStyle(fontSize: 12, color: AppTheme.textSecondary),
                ),
                const SizedBox(height: 8),
                Align(
                  alignment: Alignment.centerLeft,
                  child: OutlinedButton.icon(
                    key: const ValueKey('bulk-flat-charge'),
                    onPressed: () => showBulkFlatChargeSheet(context, societyId),
                    icon: const Icon(Icons.playlist_add_rounded, size: 18),
                    label: const Text('Add to many flats'),
                  ),
                ),
                const SizedBox(height: 12),
                if (charges.isEmpty)
                  const Padding(
                    padding: EdgeInsets.symmetric(vertical: 40),
                    child: Center(child: Text('No fines or additional charges yet')),
                  ),
                for (final c in charges)
                  Card(
                    margin: const EdgeInsets.only(bottom: 8),
                    child: ListTile(
                      leading: Icon(c.isFine ? Icons.gavel_rounded : Icons.add_card_rounded,
                          color: c.isFine ? AppTheme.error : AppTheme.primary),
                      title: Text('${c.title} · ${formatRupees(c.amount)}',
                          style: const TextStyle(fontWeight: FontWeight.w600)),
                      subtitle: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                        Text('${c.flatLabel} · from ${formatBillDate(c.effectiveDate)}'
                            '${c.recurring ? (c.endDate != null ? ' to ${formatBillDate(c.endDate!)}' : ' · every month') : ''}'),
                        if (c.creditLedgerName != null) Text(context.trf('Credit to: {ledger}', {'ledger': c.creditLedgerName!})),
                        if (c.reason != null && c.reason!.isNotEmpty)
                          Text(c.reason!, maxLines: 2, overflow: TextOverflow.ellipsis),
                        const SizedBox(height: 4),
                        StatusPill(c.statusLabel, c.status == 'billed' ? AppTheme.success : AppTheme.warning),
                        if (c.needsLedger) ...[
                          const SizedBox(height: 6),
                          Text(context.tr('Say whether this is a fund or income before billing'),
                              style: TextStyle(color: AppTheme.error)),
                          TextButton.icon(
                            key: ValueKey('choose-ledger-${c.id}'),
                            onPressed: () => _chooseLedger(context, ref, c),
                            icon: const Icon(Icons.account_balance_outlined, size: 18),
                            label: Text(context.tr('Choose ledger')),
                          ),
                        ],
                      ]),
                      isThreeLine: true,
                      trailing: c.canCancel
                          ? IconButton(
                              tooltip: 'Cancel',
                              icon: const Icon(Icons.close_rounded),
                              onPressed: () => _cancel(context, ref, c),
                            )
                          : null,
                    ),
                  ),
                InterestWaiversSection(societyId: societyId),
              ],
            ),
          );
        },
      ),
    );
  }
}

class _FlatChargeSheet extends ConsumerStatefulWidget {
  final String societyId;
  const _FlatChargeSheet({required this.societyId});

  @override
  ConsumerState<_FlatChargeSheet> createState() => _FlatChargeSheetState();
}

class _FlatChargeSheetState extends ConsumerState<_FlatChargeSheet> {
  final _formKey = GlobalKey<FormState>();
  final _title = TextEditingController();
  final _amount = TextEditingController();
  final _reason = TextEditingController();
  FlatModel? _flat;
  String _kind = 'fine';
  bool _gst = false;
  bool _recurring = false;
  String? _ledger; // what an extra charge is for
  DateTime _from = DateTime.now();
  DateTime? _to;
  bool _saving = false;

  @override
  void dispose() {
    _title.dispose();
    _amount.dispose();
    _reason.dispose();
    super.dispose();
  }

  Future<void> _pick(DateTime initial, ValueChanged<DateTime> done) async {
    final d = await showDatePicker(
      context: context,
      initialDate: initial,
      firstDate: DateTime(2000),
      lastDate: DateTime(2100),
    );
    if (d != null) setState(() => done(d));
  }

  Future<void> _save() async {
    if (!_formKey.currentState!.validate()) return;
    setState(() => _saving = true);
    try {
      await ref.read(maintenanceBillingApiProvider).createFlatCharge(
            societyId: widget.societyId,
            flatId: _flat!.id,
            kind: _kind,
            title: _title.text.trim(),
            reason: _reason.text.trim(),
            amount: (double.parse(_amount.text.trim())).toStringAsFixed(2),
            gstApplicable: _kind == 'extra' && _gst,
            effectiveDate: _from,
            recurring: _recurring,
            endDate: _to,
            creditLedgerId: _kind == 'extra' ? _ledger : null,
          );
      ref.invalidate(flatChargesProvider(widget.societyId));
      if (mounted) {
        AppToast.success(context, _kind == 'fine' ? 'Fine added' : 'Charge added');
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
      title: 'Add Fine / Extra Charge',
      child: Form(
        key: _formKey,
        child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          SegmentedButton<String>(
            segments: const [
              ButtonSegment(value: 'fine', label: Text('Fine'), icon: Icon(Icons.gavel_rounded)),
              ButtonSegment(value: 'extra', label: Text('Extra charge'), icon: Icon(Icons.add_card_rounded)),
            ],
            selected: {_kind},
            onSelectionChanged: (s) => setState(() => _kind = s.first),
          ),
          const SizedBox(height: 14),
          flats.when(
            loading: () => const LinearProgressIndicator(),
            error: (e, _) => Text(friendlyErrorMessage(e), style: TextStyle(color: AppTheme.error)),
            data: (list) => FormFieldBox(label: 'Flat', required: true, child: DropdownButtonFormField<FlatModel>(
              initialValue: _flat,
              isExpanded: true,
              decoration: const InputDecoration(),
              items: [
                for (final f in list.where((f) => f.isActive))
                  DropdownMenuItem(value: f, child: Text('${f.wingName ?? ''} / ${f.flatNumber}')),
              ],
              onChanged: (f) => setState(() => _flat = f),
              validator: (v) => v == null ? 'Choose the flat' : null,
            )),
          ),
          const SizedBox(height: 14),
          FormFieldBox(label: 'What is it for?', required: true, child: TextFormField(
            controller: _title,
            maxLength: 150,
            decoration: InputDecoration(
              hintText: _kind == 'fine' ? 'e.g. Parked in visitor bay' : 'e.g. Club house fee',
              counterText: '',
            ),
            validator: (v) => (v ?? '').trim().isEmpty ? 'Required' : null,
          )),
          if (_kind == 'extra') ...[
            const SizedBox(height: 14),
            CreditLedgerField(
                societyId: widget.societyId, value: _ledger, required: true, onChanged: (v) => setState(() => _ledger = v)),
          ],
          const SizedBox(height: 14),
          FormFieldBox(label: 'Amount (₹)', required: true, child: TextFormField(
            controller: _amount,
            keyboardType: const TextInputType.numberWithOptions(decimal: true),
            inputFormatters: [FilteringTextInputFormatter.allow(RegExp(r'^\d{0,8}(\.\d{0,2})?'))],
            decoration: const InputDecoration(),
            validator: (v) {
              final n = double.tryParse((v ?? '').trim());
              return n == null || n <= 0 ? 'Enter an amount above 0' : null;
            },
          )),
          const SizedBox(height: 14),
          FormFieldBox(label: 'Reason / details', child: TextFormField(
            controller: _reason,
            maxLength: 1000,
            maxLines: 3,
            decoration: const InputDecoration(helperText: 'Shown to the member'),
          )),
          const SizedBox(height: 6),
          InkWell(
            onTap: () => _pick(_from, (d) {
              _from = d;
              if (_to != null && _to!.isBefore(d)) _to = null;
            }),
            child: FormFieldBox(label: 'Applies from', child: InputDecorator(
              decoration: const InputDecoration(
                suffixIcon: Icon(Icons.calendar_today_rounded, size: 18),
              ),
              child: Text(formatBillDate(_from)),
            )),
          ),
          if (_kind == 'extra')
            SwitchListTile(
              contentPadding: EdgeInsets.zero,
              title: const Text('GST applicable'),
              value: _gst,
              onChanged: (v) => setState(() => _gst = v),
            ),
          SwitchListTile(
            contentPadding: EdgeInsets.zero,
            title: const Text('Repeats every bill'),
            subtitle: const Text('For a charge that recurs, until you set an end date or cancel it'),
            value: _recurring,
            onChanged: (v) => setState(() {
              _recurring = v;
              if (!v) _to = null;
            }),
          ),
          if (_recurring)
            InkWell(
              onTap: () => _pick(_to ?? _from, (d) => _to = d.isBefore(_from) ? _from : d),
              child: FormFieldBox(label: 'Ends on (optional)', child: InputDecorator(
                decoration: InputDecoration(
                  suffixIcon: _to == null
                      ? const Icon(Icons.calendar_today_rounded, size: 18)
                      : IconButton(icon: const Icon(Icons.close_rounded, size: 18), onPressed: () => setState(() => _to = null)),
                ),
                child: Text(_to == null ? 'No end date' : formatBillDate(_to!)),
              )),
            ),
          const SizedBox(height: 20),
          ElevatedButton(
            onPressed: _saving ? null : _save,
            child: _saving
                ? const SizedBox(width: 20, height: 20, child: CircularProgressIndicator(strokeWidth: 2))
                : Text(_kind == 'fine' ? 'Add Fine' : 'Add Charge'),
          ),
        ]),
      ),
    );
  }
}


class _BulkFlatChargeSheet extends ConsumerStatefulWidget {
  final String societyId;
  const _BulkFlatChargeSheet({required this.societyId});

  @override
  ConsumerState<_BulkFlatChargeSheet> createState() => _BulkFlatChargeSheetState();
}

class _BulkFlatChargeSheetState extends ConsumerState<_BulkFlatChargeSheet> {
  final _formKey = GlobalKey<FormState>();
  final _title = TextEditingController(text: _rentedTitle);
  final _amount = TextEditingController();
  final _reason = TextEditingController();
  bool _rented = true; // every rented (tenant occupied) flat, or the flats chosen below, rented or not
  final Set<String> _flatIds = {};
  bool _gst = false;
  bool _recurring = false;
  String? _ledger; // what an extra charge is for
  DateTime _from = DateTime.now();
  DateTime? _to;
  bool _saving = false;

  @override
  void dispose() {
    _title.dispose();
    _amount.dispose();
    _reason.dispose();
    super.dispose();
  }

  Future<void> _pick(DateTime initial, ValueChanged<DateTime> done) async {
    final d = await showDatePicker(
        context: context, initialDate: initial, firstDate: DateTime(2000), lastDate: DateTime(2100));
    if (d != null) setState(() => done(d));
  }

  static const _rentedTitle = 'Non-occupancy charges';

  /// The suggested title is for let-out flats only: it goes when any flat can be chosen, and comes back with "All
  /// rented flats". A title the person typed is left alone.
  void _setRented(bool rented) => setState(() {
        _rented = rented;
        if (!rented && _title.text == _rentedTitle) {
          _title.clear();
        } else if (rented && _title.text.isEmpty) {
          _title.text = _rentedTitle;
        }
      });

  Future<void> _chooseFlats(List<FlatModel> all) async {
    if (all.isEmpty) {
      AppToast.warning(context, 'The society has no flats yet');
      return;
    }
    final picked = await showAppSheet<Set<String>>(
      context: context,
      builder: (_) => _FlatMultiPicker(flats: all, selected: _flatIds),
    );
    if (picked != null) setState(() => _flatIds..clear()..addAll(picked));
  }

  Future<Map<String, dynamic>> _send({required bool dryRun}) =>
      ref.read(maintenanceBillingApiProvider).createFlatChargesBulk(
            societyId: widget.societyId,
            flatIds: _rented ? null : _flatIds.toList(),
            rented: _rented,
            kind: 'extra',
            title: _title.text.trim(),
            reason: _reason.text.trim(),
            amount: double.parse(_amount.text.trim()).toStringAsFixed(2),
            gstApplicable: _gst,
            effectiveDate: _from,
            recurring: _recurring,
            endDate: _to,
            creditLedgerId: _ledger,
            dryRun: dryRun,
          );

  Future<void> _save() async {
    if (!_formKey.currentState!.validate()) return;
    if (!_rented && _flatIds.isEmpty) {
      AppToast.warning(context, 'Choose at least one flat');
      return;
    }
    setState(() => _saving = true);
    try {
      final plan = await _send(dryRun: true);
      final created = plan['created'] as int, skipped = plan['skipped'] as int;
      if (created == 0) {
        if (mounted) {
          AppToast.warning(context, skipped > 0
              ? 'Every one of those flats already has this charge waiting'
              : 'No flats match: nothing to add');
        }
        return;
      }
      if (!mounted) return;
      final ok = await showDialog<bool>(
        context: context,
        builder: (ctx) => AlertDialog(
          title: const Text('Add this charge?'),
          content: Text(
              '"${_title.text.trim()}" · ${formatRupees(_amount.text.trim())} will be added to '
              '$created flat${created == 1 ? '' : 's'}${skipped > 0 ? ' ($skipped already have it and are skipped)' : ''}. '
              'Each goes on the flat\'s next maintenance bill.'),
          actions: [
            TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Back')),
            FilledButton(onPressed: () => Navigator.pop(ctx, true), child: Text('Add to $created')),
          ],
        ),
      );
      if (ok != true) return;
      final done = await _send(dryRun: false);
      ref.invalidate(flatChargesProvider(widget.societyId));
      if (mounted) {
        AppToast.success(context, 'Added to ${done['created']} flat${done['created'] == 1 ? '' : 's'}');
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
      title: 'Add Charge to Many Flats',
      child: Form(
        key: _formKey,
        child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          SegmentedButton<bool>(
            segments: const [
              ButtonSegment(value: true, label: Text('All rented flats'), icon: Icon(Icons.key_rounded)),
              ButtonSegment(value: false, label: Text('Choose flats'), icon: Icon(Icons.checklist_rounded)),
            ],
            selected: {_rented},
            onSelectionChanged: (s) => _setRented(s.first),
          ),
          const SizedBox(height: 8),
          if (_rented)
            Text('Every flat marked tenant occupied (an active tenant who has moved in).',
                style: TextStyle(fontSize: 12, color: AppTheme.textSecondary))
          else
            flats.when(
              loading: () => const LinearProgressIndicator(),
              error: (e, _) => Text(friendlyErrorMessage(e), style: TextStyle(color: AppTheme.error)),
              data: (list) => Align(
                alignment: Alignment.centerLeft,
                child: OutlinedButton.icon(
                  key: const ValueKey('bulk-choose-flats'),
                  onPressed: () => _chooseFlats(list.where((f) => f.isActive).toList()),
                  icon: const Icon(Icons.checklist_rounded, size: 18),
                  label: Text(_flatIds.isEmpty ? 'Choose from all flats' : '${_flatIds.length} flats chosen'),
                ),
              ),
            ),
          const SizedBox(height: 14),
          FormFieldBox(label: 'What is it for?', required: true, child: TextFormField(
            controller: _title,
            maxLength: 150,
            decoration: const InputDecoration(counterText: ''),
            validator: (v) => (v ?? '').trim().isEmpty ? 'Required' : null,
          )),
          const SizedBox(height: 14),
          CreditLedgerField(
              societyId: widget.societyId, value: _ledger, required: true, onChanged: (v) => setState(() => _ledger = v)),
          const SizedBox(height: 14),
          FormFieldBox(label: 'Amount per flat (₹)', required: true, child: TextFormField(
            controller: _amount,
            keyboardType: const TextInputType.numberWithOptions(decimal: true),
            inputFormatters: [FilteringTextInputFormatter.allow(RegExp(r'^\d{0,8}(\.\d{0,2})?'))],
            decoration: const InputDecoration(),
            validator: (v) {
              final n = double.tryParse((v ?? '').trim());
              return n == null || n <= 0 ? 'Enter an amount above 0' : null;
            },
          )),
          const SizedBox(height: 14),
          FormFieldBox(label: 'Reason / details', child: TextFormField(
            controller: _reason,
            maxLength: 1000,
            maxLines: 2,
            decoration: const InputDecoration(helperText: 'Shown to the member'),
          )),
          const SizedBox(height: 6),
          InkWell(
            onTap: () => _pick(_from, (d) {
              _from = d;
              if (_to != null && _to!.isBefore(d)) _to = null;
            }),
            child: FormFieldBox(label: 'Applies from', child: InputDecorator(
              decoration: const InputDecoration(suffixIcon: Icon(Icons.calendar_today_rounded, size: 18)),
              child: Text(formatBillDate(_from)),
            )),
          ),
          SwitchListTile(
            contentPadding: EdgeInsets.zero,
            title: const Text('GST applicable'),
            value: _gst,
            onChanged: (v) => setState(() => _gst = v),
          ),
          SwitchListTile(
            contentPadding: EdgeInsets.zero,
            title: const Text('Repeats every bill'),
            subtitle: const Text('Until you set an end date or cancel it'),
            value: _recurring,
            onChanged: (v) => setState(() {
              _recurring = v;
              if (!v) _to = null;
            }),
          ),
          if (_recurring)
            InkWell(
              onTap: () => _pick(_to ?? _from, (d) => _to = d.isBefore(_from) ? _from : d),
              child: FormFieldBox(label: 'Ends on (optional)', child: InputDecorator(
                decoration: InputDecoration(
                  suffixIcon: _to == null
                      ? const Icon(Icons.calendar_today_rounded, size: 18)
                      : IconButton(icon: const Icon(Icons.close_rounded, size: 18), onPressed: () => setState(() => _to = null)),
                ),
                child: Text(_to == null ? 'No end date' : formatBillDate(_to!)),
              )),
            ),
          const SizedBox(height: 20),
          ElevatedButton(
            key: const ValueKey('bulk-flat-charge-save'),
            onPressed: _saving ? null : _save,
            child: _saving
                ? const SizedBox(width: 20, height: 20, child: CircularProgressIndicator(strokeWidth: 2))
                : const Text('Review and add'),
          ),
        ]),
      ),
    );
  }
}

/// A searchable list of flats with a tick on each; returns the ticked flats' ids.
class _FlatMultiPicker extends StatefulWidget {
  final List<FlatModel> flats;
  final Set<String> selected;
  const _FlatMultiPicker({required this.flats, required this.selected});

  @override
  State<_FlatMultiPicker> createState() => _FlatMultiPickerState();
}

class _FlatMultiPickerState extends State<_FlatMultiPicker> {
  late final Set<String> _ticked = {...widget.selected};
  String _query = '';

  String _label(FlatModel f) => '${f.wingName ?? ''} / ${f.flatNumber}';

  @override
  Widget build(BuildContext context) {
    final shown = widget.flats.where((f) => _query.isEmpty || _label(f).toLowerCase().contains(_query)).toList();
    final allShownTicked = shown.isNotEmpty && shown.every((f) => _ticked.contains(f.id));
    return AppSheetFrame(
      title: 'Choose flats',
      subtitle: '${widget.flats.length} flats · ${_ticked.length} chosen',
      scrollBody: false,
      pinned: SheetSearchField(hint: 'Search a flat', onChanged: (v) => setState(() => _query = v.trim().toLowerCase())),
      footer: ElevatedButton(onPressed: () => Navigator.pop(context, _ticked), child: const Text('Done')),
      child: ListView(shrinkWrap: true, children: [
        if (shown.isNotEmpty)
          CheckboxListTile(
            key: const ValueKey('bulk-select-all'),
            dense: true,
            value: allShownTicked,
            title: Text(_query.isEmpty ? 'Select all' : 'Select all ${shown.length} found'),
            onChanged: (v) => setState(() {
              final ids = shown.map((f) => f.id);
              v == true ? _ticked.addAll(ids) : _ticked.removeAll(ids);
            }),
          ),
        for (final f in shown)
          CheckboxListTile(
            dense: true,
            value: _ticked.contains(f.id),
            title: Text(_label(f)),
            subtitle: f.occupancyStatus == 'tenant_occupied' ? const Text('Rented') : null,
            onChanged: (v) => setState(() => v == true ? _ticked.add(f.id) : _ticked.remove(f.id)),
          ),
      ]),
    );
  }
}
