import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:intl/intl.dart';

import 'package:ar_society_app/core/api/api_client.dart';
import 'package:ar_society_app/core/l10n/app_locale.dart';
import 'package:ar_society_app/core/layout/app_sheet.dart';
import 'package:ar_society_app/core/motion/loading.dart';
import 'package:ar_society_app/core/theme/app_theme.dart';
import 'package:ar_society_app/features/parking/data/parking_rent_api.dart';
import 'package:ar_society_app/features/parking/presentation/screens/vehicle_report_tab.dart' show ReportDownloadSheet;
import 'package:ar_society_app/features/society_structure/presentation/providers/structure_providers.dart';
import 'package:ar_society_app/shared/widgets/app_form.dart';
import 'package:ar_society_app/shared/widgets/app_widgets.dart';
import 'package:ar_society_app/shared/widgets/confirm_remove.dart';

final _day = DateFormat('dd MMM yyyy');
final _iso = DateFormat('yyyy-MM-dd');
String _shown(String iso) => _day.format(DateTime.parse(iso));
String _rupees(double v) => NumberFormat.currency(locale: 'en_IN', symbol: '₹', decimalDigits: v == v.roundToDouble() ? 0 : 2).format(v);
String _message(Object e) => e is DioException ? parseApiError(e) : e.toString();

const _statusLabels = {'active': 'Running', 'upcoming': 'Upcoming', 'ended': 'Ended'};

Future<void> showParkingRentForm(BuildContext context, String societyId, {ParkingRent? rent}) =>
    showAppSheet<void>(context: context, builder: (_) => ParkingRentForm(societyId: societyId, rent: rent));

/// The register of parking that owners have rented to other residents.
class ParkingRentTab extends ConsumerStatefulWidget {
  final String societyId;
  const ParkingRentTab({super.key, required this.societyId});

  @override
  ConsumerState<ParkingRentTab> createState() => _ParkingRentTabState();
}

class _ParkingRentTabState extends ConsumerState<ParkingRentTab> {
  String? _status = 'active';

  Future<void> _remove(ParkingRent r) async {
    final yes = await confirmRemove(context,
        title: context.tr('Remove this entry?'),
        message: '${r.ownerWing} ${r.ownerFlat} → ${r.renterWing} ${r.renterFlat}');
    if (!yes) return;
    try {
      await ref.read(parkingRentApiProvider).remove(r.id);
      ref.invalidate(parkingRentsProvider(widget.societyId));
    } catch (e) {
      if (mounted) AppToast.error(context, _message(e));
    }
  }

  void _download() => showAppSheet<void>(
        context: context,
        builder: (_) => ReportDownloadSheet(
          title: context.tr('Print or download the register'),
          subtitle: context.tr('The entries chosen on the screen.'),
          fileStem: 'Rented-Parking',
          load: (format) => ref.read(parkingRentApiProvider).file(widget.societyId, format, status: _status),
        ),
      );

  @override
  Widget build(BuildContext context) {
    final async = ref.watch(parkingRentsProvider(widget.societyId));
    return async.when(
      loading: () => const AppLoader(),
      error: (e, _) => Center(
        child: Column(mainAxisSize: MainAxisSize.min, children: [
          Padding(padding: const EdgeInsets.all(16), child: Text(_message(e), textAlign: TextAlign.center)),
          OutlinedButton(
              onPressed: () => ref.invalidate(parkingRentsProvider(widget.societyId)),
              child: Text(context.tr('Try again'))),
        ]),
      ),
      data: (all) {
        final rows = [for (final r in all) if (_status == null || r.status == _status) r];
        return RefreshIndicator(
          onRefresh: () async => ref.invalidate(parkingRentsProvider(widget.societyId)),
          child: ListView(
            physics: const AlwaysScrollableScrollPhysics(),
            padding: const EdgeInsets.fromLTRB(16, 16, 16, 96),
            children: [
              Wrap(spacing: 8, runSpacing: 8, crossAxisAlignment: WrapCrossAlignment.center, children: [
                for (final status in <String?>[..._statusLabels.keys, null])
                  ChoiceChip(
                    label: Text(context.tr(status == null ? 'All' : _statusLabels[status]!)),
                    selected: _status == status,
                    onSelected: (_) => setState(() => _status = status),
                  ),
                OutlinedButton.icon(
                  key: const Key('rent-download'),
                  onPressed: _download,
                  icon: const Icon(Icons.download_rounded, size: 18),
                  label: Text(context.tr('Print or download')),
                ),
              ]),
              const SizedBox(height: 8),
              Text(context.tr('A record only. It does not change any bill or account.'),
                  style: TextStyle(fontSize: 12, color: AppTheme.textSecondary)),
              const SizedBox(height: 12),
              if (rows.isEmpty)
                Padding(
                  padding: const EdgeInsets.symmetric(vertical: 32),
                  child: Text(context.tr('No rented parking recorded'), textAlign: TextAlign.center),
                ),
              for (final r in rows) _card(r),
            ],
          ),
        );
      },
    );
  }

  Widget _card(ParkingRent r) {
    Widget side(String label, String flat, String? name) => Expanded(
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Text(context.tr(label), style: TextStyle(fontSize: 11.5, color: AppTheme.textSecondary)),
            Text(flat, style: const TextStyle(fontWeight: FontWeight.w700, fontSize: 15)),
            if (name != null) Text(name, style: const TextStyle(fontSize: 12.5)),
          ]),
        );
    return Card(
      margin: const EdgeInsets.only(bottom: 10),
      child: Padding(
        padding: const EdgeInsets.fromLTRB(14, 12, 6, 6),
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
            side('Parking owner', '${r.ownerWing} - ${r.ownerFlat}', r.ownerName),
            const Icon(Icons.arrow_forward_rounded, size: 18),
            const SizedBox(width: 10),
            side('Rented to', '${r.renterWing} - ${r.renterFlat}', r.renterName),
          ]),
          const SizedBox(height: 8),
          Text(
            [
              '${_rupees(r.monthlyRent)} ${context.tr('per month')}',
              '${_shown(r.startDate)} – ${r.endDate == null ? context.tr('no end date') : _shown(r.endDate!)}',
              if (r.parkingNumber != null) '${context.tr('Parking')} ${r.parkingNumber}',
              context.tr(_statusLabels[r.status] ?? r.status),
            ].join('  ·  '),
            style: const TextStyle(fontSize: 13),
          ),
          if (r.notes != null) Text(r.notes!, style: TextStyle(fontSize: 12, color: AppTheme.textSecondary)),
          Row(mainAxisAlignment: MainAxisAlignment.end, children: [
            TextButton(
                onPressed: () => showParkingRentForm(context, widget.societyId, rent: r),
                child: Text(context.tr('Edit'))),
            TextButton(
              onPressed: () => _remove(r),
              style: TextButton.styleFrom(foregroundColor: AppTheme.error),
              child: Text(context.tr('Remove')),
            ),
          ]),
        ]),
      ),
    );
  }
}

class ParkingRentForm extends ConsumerStatefulWidget {
  final String societyId;
  final ParkingRent? rent;
  const ParkingRentForm({super.key, required this.societyId, this.rent});

  @override
  ConsumerState<ParkingRentForm> createState() => _ParkingRentFormState();
}

class _ParkingRentFormState extends ConsumerState<ParkingRentForm> {
  late String? _owner = widget.rent?.ownerFlatId;
  late String? _renter = widget.rent?.renterFlatId;
  late DateTime? _from = widget.rent == null ? null : DateTime.parse(widget.rent!.startDate);
  late DateTime? _to = widget.rent?.endDate == null ? null : DateTime.parse(widget.rent!.endDate!);
  late final _ownerName = TextEditingController(text: widget.rent?.ownerName ?? '');
  late final _renterName = TextEditingController(text: widget.rent?.renterName ?? '');
  late final _number = TextEditingController(text: widget.rent?.parkingNumber ?? '');
  late final _rent = TextEditingController(
      text: widget.rent == null ? '' : widget.rent!.monthlyRent.toStringAsFixed(2).replaceAll('.00', ''));
  late final _notes = TextEditingController(text: widget.rent?.notes ?? '');
  bool _busy = false;

  @override
  void dispose() {
    for (final c in [_ownerName, _renterName, _number, _rent, _notes]) {
      c.dispose();
    }
    super.dispose();
  }

  Future<void> _save() async {
    final rent = double.tryParse(_rent.text.trim().replaceAll(',', ''));
    final problem = _owner == null || _renter == null
        ? 'Choose both flats'
        : _owner == _renter
            ? 'The two flats must be different'
            : rent == null || rent < 0
                ? 'Enter the rent per month'
                : _from == null
                    ? 'Choose the start date'
                    : _to != null && _to!.isBefore(_from!)
                        ? 'The end date is before the start date'
                        : null;
    if (problem != null) {
      AppToast.warning(context, context.tr(problem));
      return;
    }
    setState(() => _busy = true);
    try {
      await ref.read(parkingRentApiProvider).save(widget.societyId, {
        'owner_flat_id': _owner,
        'renter_flat_id': _renter,
        'owner_name': _ownerName.text.trim(),
        'renter_name': _renterName.text.trim(),
        'parking_number': _number.text.trim(),
        'monthly_rent': rent!.toStringAsFixed(2),
        'start_date': _iso.format(_from!),
        'end_date': _to == null ? null : _iso.format(_to!),
        'notes': _notes.text.trim(),
      }, id: widget.rent?.id);
      ref.invalidate(parkingRentsProvider(widget.societyId));
      if (mounted) {
        AppToast.success(context, context.tr('Saved'));
        Navigator.of(context).pop();
      }
    } catch (e) {
      if (mounted) {
        setState(() => _busy = false);
        AppToast.error(context, _message(e));
      }
    }
  }

  Widget _dateField(String key, String label, DateTime? value, ValueChanged<DateTime?> set, {bool optional = false}) =>
      FormFieldBox(
        label: context.tr(label),
        child: InkWell(
          key: Key(key),
          onTap: () async {
            final picked = await showDatePicker(
                context: context,
                initialDate: value ?? _from ?? DateTime.now(),
                firstDate: DateTime(2000),
                lastDate: DateTime(2100));
            if (picked != null) set(picked);
          },
          child: InputDecorator(
            decoration: InputDecoration(
              suffixIcon: optional && value != null
                  ? IconButton(icon: const Icon(Icons.close_rounded, size: 18), onPressed: () => set(null))
                  : const Icon(Icons.calendar_today_rounded, size: 18),
            ),
            child: Text(value == null ? context.tr(optional ? 'no end date' : 'Choose') : _day.format(value)),
          ),
        ),
      );

  @override
  Widget build(BuildContext context) {
    final flats = ref.watch(flatsBySocietyProvider).valueOrNull;
    final title = context.tr(widget.rent == null ? 'Add rented parking' : 'Edit rented parking');
    if (flats == null) return AppSheetFrame(title: title, child: const AppLoader());

    Widget flatField(String key, String label, String? value, ValueChanged<String?> set) => FormFieldBox(
          label: context.tr(label),
          child: DropdownButtonFormField<String>(
            key: Key(key),
            isExpanded: true,
            value: flats.any((f) => f.id == value) ? value : null,
            decoration: const InputDecoration(),
            items: [
              for (final f in flats) DropdownMenuItem(value: f.id, child: Text('${f.wingName ?? ''} — ${f.flatNumber}')),
            ],
            onChanged: set,
          ),
        );
    Widget text(String key, String label, TextEditingController c, {String? hint, TextInputType? keyboard}) => FormFieldBox(
          label: context.tr(label),
          child: TextField(
            key: Key(key),
            controller: c,
            keyboardType: keyboard,
            decoration: InputDecoration(hintText: hint == null ? null : context.tr(hint)),
          ),
        );
    const gap = SizedBox(height: 12);

    return AppSheetFrame(
      title: title,
      child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        flatField('rent-owner', 'Parking owner: wing and flat', _owner, (v) => setState(() {
              _owner = v;
              _ownerName.clear();
            })),
        gap,
        text('rent-owner-name', 'Owner name', _ownerName, hint: 'Blank: the resident on record'),
        gap,
        flatField('rent-renter', 'Rented to: wing and flat', _renter, (v) => setState(() {
              _renter = v;
              _renterName.clear();
            })),
        gap,
        text('rent-renter-name', 'Renter name', _renterName, hint: 'Blank: the resident on record'),
        gap,
        text('rent-number', 'Parking number (optional)', _number),
        gap,
        text('rent-amount', 'Rent per month (₹)', _rent, keyboard: const TextInputType.numberWithOptions(decimal: true)),
        gap,
        _dateField('rent-from', 'From', _from, (d) => setState(() => _from = d)),
        gap,
        _dateField('rent-to', 'To', _to, (d) => setState(() => _to = d), optional: true),
        gap,
        text('rent-notes', 'Notes (optional)', _notes),
        const SizedBox(height: 16),
        FilledButton(
          key: const Key('rent-save'),
          onPressed: _busy ? null : _save,
          child: Text(context.tr('Save')),
        ),
      ]),
    );
  }
}
