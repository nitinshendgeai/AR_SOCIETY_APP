import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:ar_society_app/core/api/api_client.dart';
import 'package:ar_society_app/core/layout/app_shell.dart' show isDesktopLayout;
import 'package:ar_society_app/core/layout/app_sheet.dart';
import 'package:ar_society_app/core/motion/loading.dart';
import 'package:ar_society_app/core/theme/app_theme.dart';
import 'package:ar_society_app/features/auth/presentation/providers/auth_provider.dart';
import 'package:ar_society_app/features/cheque_register/data/cheque_api.dart';
import 'package:ar_society_app/features/cheque_register/presentation/providers/cheque_providers.dart';
import 'package:ar_society_app/features/cheque_register/presentation/widgets/cheque_action_sheet.dart';
import 'package:ar_society_app/features/cheque_register/presentation/widgets/cheque_book_sheet.dart';
import 'package:ar_society_app/features/cheque_register/presentation/widgets/cheque_form_sheet.dart';
import 'package:ar_society_app/features/maintenance_billing/data/maintenance_billing_api.dart' show formatBillDate;
import 'package:ar_society_app/features/share_register/data/share_register_api.dart' show rupees;
import 'package:ar_society_app/shared/utils/file_saver.dart';
import 'package:ar_society_app/shared/widgets/app_data_table.dart' show HeaderActionButton, StatusPill;
import 'package:ar_society_app/shared/widgets/app_form.dart';
import 'package:ar_society_app/shared/widgets/app_widgets.dart';

Color chequeColor(Cheque c) {
  if (c.status == 'bounced' || c.stale || c.status == 'stopped') return AppTheme.error;
  if (c.readyToDeposit || c.postDated) return AppTheme.warning;
  if (c.status == 'cleared') return AppTheme.success;
  if (c.isOpen) return AppTheme.primary;
  return AppTheme.textSecondary;
}

String chequeText(Cheque c) {
  if (c.stale) return 'Stale · ${c.ageDays} days old';
  if (c.postDated) return 'Post-dated';
  if (c.readyToDeposit) return 'Ready to deposit';
  return c.statusLabel;
}

/// Cheques the society has issued and received, and its cheque books.
class ChequeRegisterScreen extends ConsumerStatefulWidget {
  const ChequeRegisterScreen({super.key});

  @override
  ConsumerState<ChequeRegisterScreen> createState() => _ChequeRegisterScreenState();
}

class _ChequeRegisterScreenState extends ConsumerState<ChequeRegisterScreen> {
  String _view = 'issued'; // issued, received or books
  String _filter = 'open';
  String _search = '';

  String get _society => ref.read(currentUserProvider)!.societyId!;

  void _reload() {
    ref.invalidate(chequeRegisterProvider);
    ref.invalidate(chequeBooksProvider);
  }

  Future<void> _new() async {
    if (_view == 'books') {
      final b = await showAppSheet<ChequeBook>(context: context, builder: (_) => const ChequeBookSheet());
      if (b != null) _reload();
    } else {
      final c = await showAppSheet<Cheque>(context: context, builder: (_) => ChequeFormSheet(direction: _view));
      if (c != null) _reload();
    }
  }

  Future<void> _open(Cheque c) async {
    final acts = chequeActions(c);
    final pick = await showModalBottomSheet<String>(
      context: context,
      showDragHandle: true,
      builder: (_) => SafeArea(
        child: Column(mainAxisSize: MainAxisSize.min, children: [
          ListTile(
            title: Text('${c.bankName} · ${c.chequeNumber}', style: const TextStyle(fontWeight: FontWeight.w700)),
            subtitle: Text([
              '${c.partyName} · ${rupees(c.amount)} · dated ${formatBillDate(c.chequeDate)}',
              if (c.statusNote != null) c.statusNote!,
              if (c.bounceCharge != null) 'Bank charge ${rupees(c.bounceCharge!)}',
              if (c.bankClearedOn != null) 'The bank statement shows it cleared on ${formatBillDate(c.bankClearedOn!)}',
              if (c.receiptReversed == false) 'Its receipt has not been reversed yet',
            ].join('\n')),
            isThreeLine: true,
          ),
          for (final a in acts) ListTile(title: Text(a.$2), onTap: () => Navigator.pop(context, a.$1)),
          if (c.isOpen && c.status != 'deposited') ListTile(title: const Text('Change details'), onTap: () => Navigator.pop(context, 'edit')),
        ]),
      ),
    );
    if (pick == null || !mounted) return;
    if (pick == 'edit') {
      await showAppSheet<Cheque>(context: context, builder: (_) => ChequeFormSheet(direction: c.direction, cheque: c));
    } else {
      final label = acts.firstWhere((a) => a.$1 == pick).$2;
      await showAppSheet<Cheque>(context: context, builder: (_) => ChequeActionSheet(cheque: c, action: pick, label: label));
    }
    _reload();
  }

  Future<void> _pdf() async {
    try {
      final bytes = await ref.read(chequeApiProvider).pdf(_society, _view);
      final saved = await saveFileBytes(bytes, 'cheque-register.pdf', mimeType: 'application/pdf');
      if (mounted && saved) AppToast.success(context, 'Saved cheque-register.pdf');
    } catch (e) {
      if (mounted) showErrorToast(context, e);
    }
  }

  Future<void> _closeBook(ChequeBook b) async {
    try {
      await ref.read(chequeApiProvider).closeBook(b.id);
      _reload();
    } catch (e) {
      if (mounted) showErrorToast(context, e);
    }
  }

  @override
  Widget build(BuildContext context) {
    final societyId = ref.watch(currentUserProvider)?.societyId;
    if (societyId == null) return const Scaffold(body: Center(child: Text('No society context')));
    final desktop = isDesktopLayout(context);
    final addLabel = _view == 'books' ? 'New book' : 'Add cheque';
    return AppPage(
      title: 'Cheque Register',
      actions: [if (desktop) HeaderActionButton(icon: Icons.add_rounded, label: addLabel, onPressed: _new)],
      floatingActionButton:
          desktop ? null : FloatingActionButton.extended(onPressed: _new, icon: const Icon(Icons.add_rounded), label: Text(addLabel)),
      body: RefreshIndicator(
        onRefresh: () async => _reload(),
        child: ListView(
          padding: EdgeInsets.fromLTRB(desktop ? 24 : 16, 12, desktop ? 24 : 16, 96),
          children: [
            SegmentedButton<String>(
              segments: const [
                ButtonSegment(value: 'issued', label: Text('Issued')),
                ButtonSegment(value: 'received', label: Text('Received')),
                ButtonSegment(value: 'books', label: Text('Books')),
              ],
              selected: {_view},
              onSelectionChanged: (s) => setState(() {
                _view = s.first;
                _filter = 'open';
              }),
            ),
            const SizedBox(height: 12),
            if (_view == 'books') _books(societyId) else _register(societyId),
          ],
        ),
      ),
    );
  }

  Widget _error(Object e) => Padding(padding: const EdgeInsets.all(24), child: Text(friendlyErrorMessage(e), style: TextStyle(color: AppTheme.error)));

  Widget _register(String societyId) {
    final async = ref.watch(chequeRegisterProvider((societyId, _view, _filter == 'all' ? '' : _filter, _search)));
    return async.when(
      loading: () => const SkeletonList(),
      error: (e, _) => _error(e),
      data: (reg) {
        final received = _view == 'received';
        final filters = <(String, String)>[
          ('open', 'Open'),
          if (received) ('ready', 'Ready to deposit (${reg.readyCount})') else ('stale', 'Stale (${reg.staleCount})'),
          if (received) ('post_dated', 'Post-dated (${reg.postDatedCount})'),
          if (received) ('bounced', 'Bounced') else ('cleared', 'Cleared'),
          ('all', 'All'),
        ];
        return Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          KpiGrid(cards: [
            KpiCard(
                icon: Icons.pending_actions_rounded,
                label: received ? 'Cheques in hand or deposited' : 'Issued, not yet cleared',
                value: rupees(reg.openAmount),
                color: AppTheme.primary,
                note: '${reg.openCount} cheque${reg.openCount == 1 ? '' : 's'}'),
            if (received)
              KpiCard(icon: Icons.event_available_rounded, label: 'Ready to deposit', value: '${reg.readyCount}', color: AppTheme.warning, note: '${reg.postDatedCount} post-dated')
            else
              KpiCard(icon: Icons.hourglass_bottom_rounded, label: 'Stale cheques', value: '${reg.staleCount}', color: reg.staleCount > 0 ? AppTheme.error : AppTheme.success, note: 'Over 3 months old'),
          ]),
          const SizedBox(height: 12),
          Wrap(spacing: 8, runSpacing: 8, children: [
            for (final f in filters) ChoiceChip(label: Text(f.$2), selected: _filter == f.$1, onSelected: (_) => setState(() => _filter = f.$1)),
            OutlinedButton.icon(onPressed: _pdf, icon: const Icon(Icons.picture_as_pdf_rounded, size: 18), label: const Text('Register PDF')),
          ]),
          const SizedBox(height: 8),
          TextField(
            decoration: const InputDecoration(prefixIcon: Icon(Icons.search_rounded), hintText: 'Search party, number or purpose'),
            onSubmitted: (v) => setState(() => _search = v.trim()),
          ),
          const SizedBox(height: 12),
          if (reg.rows.isEmpty)
            AppEmptyState(
                icon: Icons.fact_check_rounded,
                title: 'No cheques here',
                subtitle: received ? 'Record each cheque you receive, including post-dated ones.' : 'Record each cheque you issue, from a cheque book.')
          else
            for (final c in reg.rows)
              Card(
                margin: const EdgeInsets.only(bottom: 8),
                child: InkWell(
                  borderRadius: BorderRadius.circular(12),
                  onTap: () => _open(c),
                  child: Padding(
                    padding: const EdgeInsets.all(14),
                    child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                      Row(children: [
                        Expanded(child: Text(c.partyName, style: const TextStyle(fontSize: 15, fontWeight: FontWeight.w700))),
                        Text(rupees(c.amount), style: const TextStyle(fontWeight: FontWeight.w800)),
                      ]),
                      const SizedBox(height: 4),
                      Text('${c.bankName} · ${c.chequeNumber} · ${formatBillDate(c.chequeDate)}${c.purpose == null ? '' : ' · ${c.purpose}'}',
                          style: TextStyle(fontSize: 12, color: AppTheme.textSecondary)),
                      const SizedBox(height: 8),
                      Align(alignment: Alignment.centerLeft, child: StatusPill(chequeText(c), chequeColor(c))),
                    ]),
                  ),
                ),
              ),
        ]);
      },
    );
  }

  Widget _books(String societyId) {
    final async = ref.watch(chequeBooksProvider(societyId));
    return async.when(
      loading: () => const SkeletonList(),
      error: (e, _) => _error(e),
      data: (books) => books.isEmpty
          ? const AppEmptyState(icon: Icons.menu_book_rounded, title: 'No cheque books yet', subtitle: 'Add each cheque book with its first and last number to track every leaf.')
          : Column(children: [
              for (final b in books)
                Card(
                  margin: const EdgeInsets.only(bottom: 8),
                  child: Padding(
                    padding: const EdgeInsets.all(14),
                    child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                      Row(children: [
                        Expanded(child: Text(b.title, style: const TextStyle(fontSize: 15, fontWeight: FontWeight.w700))),
                        StatusPill(b.isActive ? 'Active' : 'Closed', b.isActive ? AppTheme.success : AppTheme.textSecondary),
                      ]),
                      const SizedBox(height: 4),
                      Text('Leaves ${b.firstNumber} to ${b.lastNumber} · ${b.used} used · ${b.remaining} left${b.nextNumber == null ? '' : ' · next ${b.nextNumber}'}',
                          style: TextStyle(fontSize: 12, color: AppTheme.textSecondary)),
                      if (b.skipped.isNotEmpty) ...[
                        const SizedBox(height: 6),
                        Text('No entry for leaf ${b.skipped.take(8).join(', ')}${b.skipped.length > 8 ? ' and ${b.skipped.length - 8} more' : ''}: lost, or not recorded',
                            style: TextStyle(fontSize: 12, color: AppTheme.warning)),
                      ],
                      if (b.isActive)
                        Align(alignment: Alignment.centerRight, child: TextButton(onPressed: () => _closeBook(b), child: const Text('Close book'))),
                    ]),
                  ),
                ),
            ]),
    );
  }
}
