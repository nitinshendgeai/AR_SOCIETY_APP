import 'package:file_picker/file_picker.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:ar_society_app/core/api/api_client.dart';
import 'package:ar_society_app/core/layout/app_sheet.dart';
import 'package:ar_society_app/core/theme/app_theme.dart';
import 'package:ar_society_app/features/maintenance_billing/data/maintenance_billing_api.dart';
import 'package:ar_society_app/features/maintenance_billing/presentation/providers/maintenance_billing_providers.dart';
import 'package:ar_society_app/shared/widgets/app_form.dart';
import 'package:ar_society_app/shared/widgets/app_widgets.dart';

/// Open "Import sheet": pick the society's approved maintenance sheet (CSV or Excel), see how each row was read and what
/// it would do to the charge heads, then apply. Future bills only.
Future<void> showSheetImportSheet(BuildContext context, String societyId) =>
    showAppSheet(context: context, builder: (_) => SheetImportSheet(societyId: societyId));

class SheetImportSheet extends ConsumerStatefulWidget {
  final String societyId;
  const SheetImportSheet({super.key, required this.societyId});

  @override
  ConsumerState<SheetImportSheet> createState() => _SheetImportSheetState();
}

class _SheetImportSheetState extends ConsumerState<SheetImportSheet> {
  PlatformFile? _file;
  SheetImportResult? _preview;
  String? _error;
  bool _busy = false;

  Future<void> _pick() async {
    final result = await FilePicker.platform
        .pickFiles(type: FileType.custom, allowedExtensions: ['xlsx', 'csv'], withData: true);
    final picked = result?.files.single;
    if (picked == null) return;
    setState(() {
      _busy = true;
      _error = null;
      _preview = null;
      _file = picked;
    });
    try {
      final bytes = picked.bytes;
      if (bytes == null) throw 'the file could not be read';
      final r = await ref.read(maintenanceBillingApiProvider).importSheet(widget.societyId, bytes, picked.name);
      if (mounted) setState(() => _preview = r);
    } catch (e) {
      if (mounted) setState(() => _error = friendlyErrorMessage(e));
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _apply() async {
    final file = _file;
    final bytes = file?.bytes;
    if (file == null || bytes == null) return;
    setState(() => _busy = true);
    try {
      final r = await ref.read(maintenanceBillingApiProvider).importSheet(widget.societyId, bytes, file.name, apply: true);
      ref.invalidate(chargeHeadsProvider(widget.societyId));
      ref.invalidate(maintenanceElementsProvider((societyId: widget.societyId, includeInactive: true)));
      ref.invalidate(maintenanceElementsProvider((societyId: widget.societyId, includeInactive: false)));
      if (!mounted) return;
      AppToast.success(context, '${r.changed} charge head(s) set from the sheet');
      Navigator.pop(context);
    } catch (e) {
      if (mounted) showErrorToast(context, e);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  String _basisText(SheetImportRow r) {
    final amount = double.tryParse(r.amount ?? '');
    if (amount == null) return '';
    final money = '₹${amount.toStringAsFixed(2)}';
    return r.basis == 'fixed' ? '$money per flat per month' : '$money a year, split equally';
  }

  Widget _row(SheetImportRow r) {
    final skipped = r.action == 'skip';
    final color = skipped ? AppTheme.warning : AppTheme.textSecondary;
    final verb = switch (r.action) {
      'create' => 'New charge head',
      'update' => 'Updates the charge head',
      'unchanged' => 'Already set',
      _ => 'Not imported',
    };
    return ListTile(
      key: ValueKey('sheet-row-${r.line}'),
      contentPadding: EdgeInsets.zero,
      leading: Icon(skipped ? Icons.warning_amber_rounded : Icons.check_circle_outline_rounded,
          color: skipped ? AppTheme.warning : AppTheme.success),
      title: Text(skipped || r.elementName == null || r.elementName == r.label ? r.label : '${r.label}  →  ${r.elementName}',
          style: const TextStyle(fontWeight: FontWeight.w600)),
      subtitle: Text(
        [
          if (!skipped) '$verb · ${_basisText(r)} · ₹${r.perFlatMonth} per flat a month',
          if (r.action == 'update' && r.current != null) 'Now: ${r.current}',
          if (skipped) verb,
          if (r.note != null) r.note!,
        ].join('\n'),
        style: TextStyle(color: color, fontSize: 12),
      ),
      isThreeLine: true,
    );
  }

  @override
  Widget build(BuildContext context) {
    final p = _preview;
    return AppSheetFrame(
      title: 'Import maintenance sheet',
      subtitle: 'Upload the approved sheet (Excel or CSV) with a head column and an annual or monthly amount column. '
          'Heads are set from its amounts only; funds bill a fixed amount per flat, every other head its annual budget '
          'split equally. Only future bills change.',
      child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        OutlinedButton.icon(
          onPressed: _busy ? null : _pick,
          icon: const Icon(Icons.upload_file_rounded),
          label: Text(_file == null ? 'Choose file' : 'Choose another file (${_file!.name})'),
        ),
        if (_busy) const Padding(padding: EdgeInsets.all(16), child: Center(child: CircularProgressIndicator())),
        if (_error != null)
          Padding(
            padding: const EdgeInsets.only(top: 12),
            child: Text(_error!, style: TextStyle(color: AppTheme.error)),
          ),
        if (p != null) ...[
          const SizedBox(height: 12),
          Text(
            '${p.flats} active flats · ${p.count('create')} new, ${p.count('update')} updated, '
            '${p.count('unchanged')} already set, ${p.count('skip')} not imported',
            style: const TextStyle(fontWeight: FontWeight.w600),
          ),
          Text('Total ₹${p.totalMonthly} a month · ₹${p.totalPerFlatMonth} per flat. Check it against the sheet\'s TOTAL row.',
              style: TextStyle(fontSize: 12, color: AppTheme.textSecondary)),
          const SizedBox(height: 8),
          for (final r in p.rows) _row(r),
          if (p.ledgerLinks.isNotEmpty) ...[
            const SizedBox(height: 8),
            Text('Expense ledgers that will move to their own element:',
                style: TextStyle(fontSize: 12, color: AppTheme.textSecondary)),
            for (final l in p.ledgerLinks) Text('• ${l.$1} → ${l.$2}', style: const TextStyle(fontSize: 12)),
          ],
          if (p.ledgerLinksNeedAdmin)
            Padding(
              padding: const EdgeInsets.only(top: 8),
              child: Text('Some expense ledgers could be linked to their own element, which an admin or committee member '
                  'does (Apply standard links / Chart of Accounts).',
                  style: TextStyle(fontSize: 12, color: AppTheme.textSecondary)),
            ),
          const SizedBox(height: 16),
          ElevatedButton(
            onPressed: _busy || p.toApply == 0 ? null : _apply,
            child: Text(p.toApply == 0 ? 'Nothing to change' : 'Apply to ${p.toApply} charge head(s)'),
          ),
        ],
      ]),
    );
  }
}
