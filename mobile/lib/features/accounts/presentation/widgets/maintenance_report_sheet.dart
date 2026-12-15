import 'dart:typed_data';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:intl/intl.dart';
import 'package:share_plus/share_plus.dart';
import 'package:ar_society_app/core/api/api_client.dart' show friendlyErrorMessage;
import 'package:ar_society_app/core/l10n/app_locale.dart';
import 'package:ar_society_app/features/accounts/data/accounts_api.dart' show financialYearStart;
import 'package:ar_society_app/features/accounts/presentation/providers/accounts_providers.dart' show registersApiProvider;
import 'package:ar_society_app/features/auth/presentation/providers/auth_provider.dart' show currentUserProvider;
import 'package:ar_society_app/shared/utils/file_saver.dart';
import 'package:ar_society_app/shared/widgets/app_form.dart' show AppSheetFrame;
import 'package:ar_society_app/shared/widgets/app_widgets.dart';

const _xlsxMime = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet';

/// Download or share the Maintenance & Financial Report as an Excel workbook for a chosen period
/// (default: this financial year up to today).
class MaintenanceReportSheet extends ConsumerStatefulWidget {
  const MaintenanceReportSheet({super.key});

  @override
  ConsumerState<MaintenanceReportSheet> createState() => _MaintenanceReportSheetState();
}

class _MaintenanceReportSheetState extends ConsumerState<MaintenanceReportSheet> {
  late DateTimeRange _range;
  String? _busy;

  @override
  void initState() {
    super.initState();
    final today = DateTime.now();
    _range = DateTimeRange(start: financialYearStart(today), end: today);
  }

  Future<void> _pick() async {
    final today = DateTime.now();
    final picked = await showDateRangePicker(
      context: context,
      firstDate: DateTime(2000),
      lastDate: DateTime(today.year + 1, 12, 31),
      initialDateRange: _range,
    );
    if (picked != null) setState(() => _range = picked);
  }

  Future<void> _run(String tag, {required bool share}) async {
    final societyId = ref.read(currentUserProvider)?.societyId ?? '';
    setState(() => _busy = tag);
    try {
      final Uint8List bytes = await ref
          .read(registersApiProvider)
          .maintenanceFinancialReportXlsx(societyId, from: _range.start, to: _range.end);
      final name = 'Maintenance-Financial-Report-${DateFormat('yyyy-MM-dd').format(_range.end)}.xlsx';
      if (share) {
        await Share.shareXFiles([XFile.fromData(bytes, name: name, mimeType: _xlsxMime)],
            fileNameOverrides: [name], subject: 'Maintenance & Financial Report');
      } else if (await saveFileBytes(bytes, name, mimeType: _xlsxMime) && mounted) {
        AppToast.success(context, '$name downloaded');
      }
      if (mounted) Navigator.of(context).pop();
    } catch (e) {
      if (mounted) {
        setState(() => _busy = null);
        AppToast.error(context, friendlyErrorMessage(e));
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    final fmt = DateFormat('dd MMM yyyy');
    Widget action(String tag, IconData icon, String label, {required bool share}) => OutlinedButton.icon(
          key: Key('mfr-$tag'),
          onPressed: _busy != null ? null : () => _run(tag, share: share),
          icon: _busy == tag
              ? const SizedBox(width: 16, height: 16, child: CircularProgressIndicator(strokeWidth: 2))
              : Icon(icon, size: 18),
          label: Text(context.tr(label)),
        );
    return AppSheetFrame(
      title: context.tr('Maintenance & Financial Report'),
      subtitle: context.tr('Executive summary, expense details, maintenance by flat and other receipts, as Excel.'),
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        OutlinedButton.icon(
          key: const Key('mfr-period'),
          onPressed: _busy != null ? null : _pick,
          icon: const Icon(Icons.date_range_rounded, size: 18),
          label: Text('${fmt.format(_range.start)}  –  ${fmt.format(_range.end)}'),
        ),
        const SizedBox(height: 12),
        Wrap(spacing: 8, runSpacing: 8, children: [
          action('download', Icons.table_chart_outlined, 'Download Excel', share: false),
          action('share', Icons.ios_share_rounded, 'Share Excel', share: true),
        ]),
      ]),
    );
  }
}
