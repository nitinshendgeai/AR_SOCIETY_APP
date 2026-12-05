import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:ar_society_app/core/api/api_client.dart';
import 'package:ar_society_app/core/layout/app_shell.dart' show isDesktopLayout;
import 'package:ar_society_app/core/layout/app_sheet.dart';
import 'package:ar_society_app/core/motion/loading.dart';
import 'package:ar_society_app/core/theme/app_theme.dart';
import 'package:ar_society_app/features/auth/presentation/providers/auth_provider.dart';
import 'package:ar_society_app/features/maintenance_billing/data/maintenance_billing_api.dart' show formatBillDate;
import 'package:ar_society_app/features/share_register/data/share_register_api.dart';
import 'package:ar_society_app/features/share_register/presentation/providers/share_register_providers.dart';
import 'package:ar_society_app/features/share_register/presentation/widgets/certificate_sheet.dart';
import 'package:ar_society_app/features/share_register/presentation/widgets/nominee_sheet.dart';
import 'package:ar_society_app/features/vendor/presentation/widgets/procurement_widgets.dart' show DateField;
import 'package:ar_society_app/shared/widgets/app_data_table.dart' show HeaderActionButton, StatusPill;
import 'package:ar_society_app/shared/widgets/app_form.dart';
import 'package:ar_society_app/shared/widgets/app_widgets.dart';

/// The society's share register: the share ledger (shares and capital in force, flat by flat), the certificates
/// issued, cancelled or transferred, and the nominees members have named.
class ShareRegisterScreen extends ConsumerStatefulWidget {
  const ShareRegisterScreen({super.key});

  @override
  ConsumerState<ShareRegisterScreen> createState() => _ShareRegisterScreenState();
}

class _ShareRegisterScreenState extends ConsumerState<ShareRegisterScreen> with SingleTickerProviderStateMixin {
  late final TabController _tabs = TabController(length: 3, vsync: this)..addListener(_onTab);
  String _q = '';
  String? _status = 'issued';

  void _onTab() {
    if (!_tabs.indexIsChanging) setState(() {});
  }

  @override
  void dispose() {
    _tabs.removeListener(_onTab);
    _tabs.dispose();
    super.dispose();
  }

  bool get _onNominees => _tabs.index == 2;

  Future<void> _add() => showAppSheet(
      context: context, builder: (_) => _onNominees ? const NomineeSheet() : const CertificateSheet());

  @override
  Widget build(BuildContext context) {
    final societyId = ref.watch(currentUserProvider)?.societyId;
    if (societyId == null) return const Scaffold(body: Center(child: Text('No society context')));
    final desktop = isDesktopLayout(context);
    final addLabel = _onNominees ? 'Add nominee' : 'Issue certificate';

    return AppPage(
      title: 'Share Register',
      actions: [
        if (desktop) HeaderActionButton(icon: Icons.add_rounded, label: addLabel, onPressed: _add),
      ],
      bottom: TabBar(controller: _tabs, tabs: const [Tab(text: 'Ledger'), Tab(text: 'Certificates'), Tab(text: 'Nominees')]),
      floatingActionButton: desktop
          ? null
          : FloatingActionButton.extended(onPressed: _add, icon: const Icon(Icons.add_rounded), label: Text(addLabel)),
      body: TabBarView(controller: _tabs, children: [
        _LedgerTab(societyId: societyId, desktop: desktop),
        _CertificatesTab(
          societyId: societyId,
          desktop: desktop,
          q: _q,
          status: _status,
          onQuery: (v) => setState(() => _q = v),
          onStatus: (v) => setState(() => _status = v),
        ),
        _NomineesTab(societyId: societyId, desktop: desktop),
      ]),
    );
  }
}

EdgeInsets _pad(bool desktop) => EdgeInsets.fromLTRB(desktop ? 24 : 16, 12, desktop ? 24 : 16, 96);

Widget _error(Object e) => ListView(children: [
      Padding(padding: const EdgeInsets.all(24), child: Text(friendlyErrorMessage(e), style: TextStyle(color: AppTheme.error))),
    ]);

Widget _fact(IconData icon, String text, {bool muted = false}) => Row(mainAxisSize: MainAxisSize.min, children: [
      Icon(icon, size: 14, color: muted ? AppTheme.textTertiary : AppTheme.textSecondary),
      const SizedBox(width: 4),
      Flexible(child: Text(text, style: TextStyle(fontSize: 12, color: muted ? AppTheme.textTertiary : AppTheme.textSecondary))),
    ]);

// ── Ledger ───────────────────────────────────────────────────────────────────

class _LedgerTab extends ConsumerWidget {
  final String societyId;
  final bool desktop;
  const _LedgerTab({required this.societyId, required this.desktop});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final async = ref.watch(shareLedgerProvider(societyId));
    return RefreshIndicator(
      onRefresh: () async => ref.invalidate(shareLedgerProvider(societyId)),
      child: async.when(
        loading: () => const SkeletonList(),
        error: (e, _) => _error(e),
        data: (l) => ListView(padding: _pad(desktop), children: [
          KpiGrid(cards: [
            KpiCard(icon: Icons.pie_chart_outline_rounded, label: 'Shares in force', value: '${l.totalShares}', color: AppTheme.primary),
            KpiCard(icon: Icons.account_balance_rounded, label: 'Share capital', value: rupees(l.totalCapital), color: AppTheme.success),
            KpiCard(icon: Icons.home_rounded, label: 'Flats with shares', value: '${l.flatsWithShares}', color: AppTheme.primary),
            KpiCard(
                icon: Icons.warning_amber_rounded,
                label: 'Flats without shares',
                value: '${l.flatsWithoutShares.length}',
                color: l.flatsWithoutShares.isEmpty ? AppTheme.success : AppTheme.warning),
          ]),
          const SizedBox(height: 16),
          if (l.lines.isEmpty)
            const AppEmptyState(
                icon: Icons.card_membership_outlined,
                title: 'No share certificates yet',
                subtitle: 'Issue a certificate to a member\'s flat and the ledger fills in.')
          else
            for (final line in l.lines)
              Card(
                margin: const EdgeInsets.only(bottom: 8),
                child: Padding(
                  padding: const EdgeInsets.all(14),
                  child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
                    Expanded(
                      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                        Text('${line.flatLabel} · ${line.holderName}',
                            style: const TextStyle(fontSize: 15, fontWeight: FontWeight.w700), overflow: TextOverflow.ellipsis),
                        const SizedBox(height: 6),
                        Wrap(spacing: 14, runSpacing: 4, children: [
                          _fact(Icons.confirmation_number_outlined, 'Certificate ${line.certificateNumber}'),
                          if (line.distinctive.isNotEmpty) _fact(Icons.numbers_rounded, 'Shares ${line.distinctive}'),
                        ]),
                      ]),
                    ),
                    Column(crossAxisAlignment: CrossAxisAlignment.end, children: [
                      Text(rupees(line.amount), style: const TextStyle(fontSize: 15, fontWeight: FontWeight.w700)),
                      Text('${line.shareCount} shares', style: TextStyle(fontSize: 12, color: AppTheme.textSecondary)),
                    ]),
                  ]),
                ),
              ),
          if (l.flatsWithoutShares.isNotEmpty) ...[
            const SizedBox(height: 12),
            Text('Flats with no share certificate', style: TextStyle(fontSize: 13, fontWeight: FontWeight.w700, color: AppTheme.primary)),
            const SizedBox(height: 8),
            Wrap(spacing: 8, runSpacing: 8, children: [for (final f in l.flatsWithoutShares) Chip(label: Text(f))]),
          ],
        ]),
      ),
    );
  }
}

// ── Certificates ─────────────────────────────────────────────────────────────

class _CertificatesTab extends ConsumerWidget {
  final String societyId;
  final bool desktop;
  final String q;
  final String? status;
  final ValueChanged<String> onQuery;
  final ValueChanged<String?> onStatus;
  const _CertificatesTab({
    required this.societyId,
    required this.desktop,
    required this.q,
    required this.status,
    required this.onQuery,
    required this.onStatus,
  });

  Future<void> _cancel(BuildContext context, WidgetRef ref, ShareCertificate c) async {
    final reason = TextEditingController();
    DateTime? on = DateTime.now();
    final form = GlobalKey<FormState>();
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => StatefulBuilder(
        builder: (ctx, setLocal) => AlertDialog(
          title: Text('Cancel certificate ${c.certificateNumber}?'),
          content: Form(
            key: form,
            child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.stretch, children: [
              Text('${c.holderName}, flat ${c.flatLabel}. It stays in the register as cancelled.',
                  style: TextStyle(color: AppTheme.textSecondary)),
              const SizedBox(height: 12),
              TextFormField(
                controller: reason,
                maxLength: 500,
                decoration: const InputDecoration(labelText: 'Reason *', hintText: 'e.g. Lost, surrendered, member ceased'),
                validator: (v) => (v ?? '').trim().isEmpty ? 'Give a reason' : null,
              ),
              DateField(label: 'Cancelled on', value: on, required: true, lastDate: DateTime.now(), onChanged: (d) => setLocal(() => on = d)),
            ]),
          ),
          actions: [
            TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Keep it')),
            FilledButton(
                style: FilledButton.styleFrom(backgroundColor: AppTheme.error),
                onPressed: () {
                  if (form.currentState!.validate()) Navigator.pop(ctx, true);
                },
                child: const Text('Cancel certificate')),
          ],
        ),
      ),
    );
    final text = reason.text.trim();
    reason.dispose();
    if (ok != true || on == null || !context.mounted) return;
    try {
      await ref.read(shareRegisterApiProvider).cancel(c.id, on: on!, reason: text);
      ref.invalidate(shareLedgerProvider);
      ref.invalidate(shareCertificatesProvider);
      if (context.mounted) AppToast.success(context, 'Certificate cancelled');
    } catch (err) {
      if (context.mounted) showErrorToast(context, err);
    }
  }

  Color _color(ShareCertificate c) =>
      c.status == 'issued' ? AppTheme.success : (c.status == 'cancelled' ? AppTheme.error : AppTheme.warning);

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final async = ref.watch(shareCertificatesProvider(societyId));
    return RefreshIndicator(
      onRefresh: () async => ref.invalidate(shareCertificatesProvider(societyId)),
      child: async.when(
        loading: () => const SkeletonList(),
        error: (e, _) => _error(e),
        data: (all) {
          final needle = q.trim().toLowerCase();
          final shown = all.where((c) {
            if (status != null && c.status != status) return false;
            if (needle.isEmpty) return true;
            return [c.holderName, c.certificateNumber, c.flatLabel].any((v) => v.toLowerCase().contains(needle));
          }).toList();
          return ListView(padding: _pad(desktop), children: [
            TextField(
              onChanged: onQuery,
              decoration: const InputDecoration(
                  prefixIcon: Icon(Icons.search_rounded), hintText: 'Search holder, certificate no., flat…', isDense: true),
            ),
            const SizedBox(height: 10),
            SingleChildScrollView(
              scrollDirection: Axis.horizontal,
              child: Row(children: [
                Padding(
                  padding: const EdgeInsets.only(right: 8),
                  child: FilterChip(label: const Text('All'), selected: status == null, onSelected: (_) => onStatus(null)),
                ),
                for (final s in kCertificateStatuses)
                  Padding(
                    padding: const EdgeInsets.only(right: 8),
                    child: FilterChip(
                        label: Text(s.$2), selected: status == s.$1, onSelected: (_) => onStatus(status == s.$1 ? null : s.$1)),
                  ),
              ]),
            ),
            const SizedBox(height: 12),
            if (shown.isEmpty)
              AppEmptyState(
                  icon: Icons.card_membership_outlined,
                  title: all.isEmpty ? 'No certificates yet' : 'No certificate matches',
                  subtitle: all.isEmpty ? 'Issue the first share certificate with the button below.' : 'Try another search or filter.')
            else
              for (final c in shown)
                Card(
                  margin: const EdgeInsets.only(bottom: 8),
                  child: Padding(
                    padding: const EdgeInsets.all(14),
                    child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                      Row(children: [
                        Expanded(
                          child: Text('Certificate ${c.certificateNumber} · ${c.flatLabel}',
                              style: const TextStyle(fontSize: 15, fontWeight: FontWeight.w700), overflow: TextOverflow.ellipsis),
                        ),
                        StatusPill(c.statusLabel, _color(c)),
                        if (c.inForce)
                          PopupMenuButton<String>(
                            onSelected: (v) {
                              if (v == 'transfer') {
                                showAppSheet(context: context, builder: (_) => CertificateSheet(replacing: c));
                              } else {
                                _cancel(context, ref, c);
                              }
                            },
                            itemBuilder: (_) => const [
                              PopupMenuItem(value: 'transfer', child: Text('Transfer to a new holder')),
                              PopupMenuItem(value: 'cancel', child: Text('Cancel certificate')),
                            ],
                          ),
                      ]),
                      const SizedBox(height: 4),
                      Text(c.holderName, style: TextStyle(fontSize: 13, color: AppTheme.textSecondary)),
                      const SizedBox(height: 6),
                      Wrap(spacing: 14, runSpacing: 4, children: [
                        _fact(Icons.pie_chart_outline_rounded, '${c.shareCount} shares of ${rupees(c.faceValue)} = ${rupees(c.amount)}'),
                        if (c.distinctive.isNotEmpty) _fact(Icons.numbers_rounded, 'Shares ${c.distinctive}'),
                        _fact(Icons.event_available_rounded, 'Issued ${formatBillDate(c.issueDate)}'),
                        if (c.endedOn != null)
                          _fact(Icons.event_busy_rounded,
                              '${c.statusLabel} ${formatBillDate(c.endedOn!)}${(c.endedReason ?? '').isEmpty ? '' : ' — ${c.endedReason}'}',
                              muted: true),
                      ]),
                    ]),
                  ),
                ),
          ]);
        },
      ),
    );
  }
}

// ── Nominees ─────────────────────────────────────────────────────────────────

class _NomineesTab extends ConsumerWidget {
  final String societyId;
  final bool desktop;
  const _NomineesTab({required this.societyId, required this.desktop});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final async = ref.watch(shareNomineesProvider(societyId));
    return RefreshIndicator(
      onRefresh: () async => ref.invalidate(shareNomineesProvider(societyId)),
      child: async.when(
        loading: () => const SkeletonList(),
        error: (e, _) => _error(e),
        data: (reg) {
          final incomplete = reg.rows.where((r) => !r.complete).length;
          return ListView(padding: _pad(desktop), children: [
            KpiGrid(cards: [
              KpiCard(icon: Icons.family_restroom_rounded, label: 'Flats with nominees', value: '${reg.rows.length}', color: AppTheme.primary),
              KpiCard(
                  icon: Icons.pending_actions_rounded,
                  label: 'Not adding up to 100%',
                  value: '$incomplete',
                  color: incomplete == 0 ? AppTheme.success : AppTheme.warning),
              KpiCard(
                  icon: Icons.warning_amber_rounded,
                  label: 'Flats without a nominee',
                  value: '${reg.flatsWithoutNominee.length}',
                  color: reg.flatsWithoutNominee.isEmpty ? AppTheme.success : AppTheme.warning),
            ]),
            const SizedBox(height: 16),
            if (reg.rows.isEmpty)
              const AppEmptyState(
                  icon: Icons.family_restroom_outlined,
                  title: 'No nominees recorded',
                  subtitle: 'Add a nominee for a member\'s flat. A flat\'s nominations should add up to 100%.')
            else
              for (final row in reg.rows)
                Card(
                  margin: const EdgeInsets.only(bottom: 8),
                  child: Padding(
                    padding: const EdgeInsets.all(14),
                    child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                      Row(children: [
                        Expanded(
                          child: Text('${row.flatLabel} · ${row.memberName}',
                              style: const TextStyle(fontSize: 15, fontWeight: FontWeight.w700), overflow: TextOverflow.ellipsis),
                        ),
                        StatusPill(percentLabel(row.totalPercent), row.complete ? AppTheme.success : AppTheme.warning),
                      ]),
                      const SizedBox(height: 6),
                      for (final n in row.nominees)
                        ListTile(
                          dense: true,
                          contentPadding: EdgeInsets.zero,
                          onTap: () => showAppSheet(context: context, builder: (_) => NomineeSheet(existing: n)),
                          title: Text('${n.nomineeName}${(n.relationship ?? '').isEmpty ? '' : ' (${n.relationship})'}'),
                          subtitle: Text([
                            'Nominated ${formatBillDate(n.nominationDate)}',
                            if (n.isMinor) 'Minor, guardian ${n.guardianName ?? '—'}',
                          ].join(' · ')),
                          trailing: Text(percentLabel(n.sharePercent), style: const TextStyle(fontWeight: FontWeight.w700)),
                        ),
                      if (!row.complete)
                        Align(
                          alignment: Alignment.centerLeft,
                          child: TextButton.icon(
                            onPressed: () => showAppSheet(context: context, builder: (_) => NomineeSheet(flatId: row.flatId)),
                            icon: const Icon(Icons.add_rounded, size: 18),
                            label: const Text('Add another nominee'),
                          ),
                        ),
                    ]),
                  ),
                ),
            if (reg.flatsWithoutNominee.isNotEmpty) ...[
              const SizedBox(height: 12),
              Text('Flats with no nominee', style: TextStyle(fontSize: 13, fontWeight: FontWeight.w700, color: AppTheme.primary)),
              const SizedBox(height: 8),
              Wrap(spacing: 8, runSpacing: 8, children: [for (final f in reg.flatsWithoutNominee) Chip(label: Text(f))]),
            ],
          ]);
        },
      ),
    );
  }
}
