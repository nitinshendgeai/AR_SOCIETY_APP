import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:ar_society_app/core/api/api_client.dart';
import 'package:ar_society_app/core/theme/app_theme.dart';
import 'package:ar_society_app/features/auth/presentation/providers/auth_provider.dart';
import 'package:ar_society_app/features/fd_register/data/fd_api.dart';
import 'package:ar_society_app/features/fd_register/presentation/providers/fd_providers.dart';
import 'package:ar_society_app/features/maintenance_billing/presentation/widgets/billing_sheet_frame.dart';
import 'package:ar_society_app/features/share_register/data/share_register_api.dart' show rupees;

/// Interest on the deposits in a financial year: what was earned (for the accounts), what the bank has paid, and the tax
/// it deducted.
class FdStatementSheet extends ConsumerStatefulWidget {
  const FdStatementSheet({super.key});

  @override
  ConsumerState<FdStatementSheet> createState() => _FdStatementSheetState();
}

class _FdStatementSheetState extends ConsumerState<FdStatementSheet> {
  late int _year = _currentFyStart();
  Future<FyStatement>? _future;

  static int _currentFyStart() {
    final n = DateTime.now();
    return n.month >= 4 ? n.year : n.year - 1;
  }

  String get _fy => '$_year-${((_year + 1) % 100).toString().padLeft(2, '0')}';

  @override
  void initState() {
    super.initState();
    _load();
  }

  void _load() {
    final society = ref.read(currentUserProvider)!.societyId!;
    _future = ref.read(fdApiProvider).statement(society, fy: _fy);
  }

  @override
  Widget build(BuildContext context) => BillingSheetFrame(
        title: 'Interest statement',
        subtitle: 'Financial year $_fy',
        child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          Row(mainAxisAlignment: MainAxisAlignment.center, children: [
            IconButton(onPressed: () => setState(() { _year--; _load(); }), icon: const Icon(Icons.chevron_left_rounded)),
            Text(_fy, style: const TextStyle(fontWeight: FontWeight.w800, fontSize: 16)),
            IconButton(onPressed: () => setState(() { _year++; _load(); }), icon: const Icon(Icons.chevron_right_rounded)),
          ]),
          FutureBuilder<FyStatement>(
            future: _future,
            builder: (context, snap) {
              if (snap.hasError) return Text(friendlyErrorMessage(snap.error!), style: TextStyle(color: AppTheme.error));
              final s = snap.data;
              if (s == null) return const Padding(padding: EdgeInsets.all(24), child: Center(child: CircularProgressIndicator()));
              if (s.rows.isEmpty) return Padding(padding: const EdgeInsets.all(16), child: Text('No interest on any deposit in $_fy.', textAlign: TextAlign.center));
              return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
                Card(
                  child: Padding(
                    padding: const EdgeInsets.symmetric(vertical: 12, horizontal: 8),
                    child: Row(children: [
                      for (final (label, v) in [('Earned', s.accrued), ('Received', s.received), ('Tax deducted', s.tds)])
                        Expanded(
                            child: Column(children: [
                          Text(rupees(v), style: const TextStyle(fontWeight: FontWeight.w800)),
                          Text(label, style: TextStyle(fontSize: 11, color: AppTheme.textSecondary)),
                        ])),
                    ]),
                  ),
                ),
                const SizedBox(height: 8),
                for (final r in s.rows)
                  ListTile(
                    dense: true,
                    contentPadding: EdgeInsets.zero,
                    title: Text('${r.bankName} · ${r.fdNumber}', style: const TextStyle(fontWeight: FontWeight.w700)),
                    subtitle: Text('Earned ${rupees(r.accrued)} · received ${rupees(r.received)} · tax ${rupees(r.tds)}', style: const TextStyle(fontSize: 12)),
                    trailing: r.notYetReceived > 0.5 ? Text('${rupees(r.notYetReceived)} due', style: TextStyle(color: AppTheme.warning, fontWeight: FontWeight.w700)) : null,
                  ),
                const SizedBox(height: 8),
                Text('Earned is worked out day by day towards the maturity value. Interest earned but not yet received is income the books should show as accrued.',
                    style: TextStyle(fontSize: 11, color: AppTheme.textSecondary)),
              ]);
            },
          ),
        ]),
      );
}
