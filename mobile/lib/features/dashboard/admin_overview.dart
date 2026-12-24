import 'package:flutter/material.dart';
import 'package:ar_society_app/core/layout/app_shell.dart';
import 'package:ar_society_app/core/motion/motion.dart';
import 'package:ar_society_app/core/motion/loading.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:intl/intl.dart';
import 'package:ar_society_app/core/api/api_client.dart';
import 'package:ar_society_app/core/l10n/app_locale.dart';
import 'package:ar_society_app/core/layout/app_sheet.dart';
import 'package:ar_society_app/core/router/app_router.dart';
import 'package:ar_society_app/core/theme/app_theme.dart';
import 'package:ar_society_app/features/accounts_agent/presentation/providers/accounts_agent_providers.dart';
import 'package:ar_society_app/features/dashboard/society_map.dart';
import 'package:ar_society_app/shared/widgets/app_widgets.dart';
import 'package:ar_society_app/shared/widgets/app_form.dart';

// ── Data ─────────────────────────────────────────────────────────────────────

double _num(Object? v) => double.tryParse('${v ?? 0}') ?? 0;

final _rupees = NumberFormat.currency(locale: 'en_IN', symbol: '₹', decimalDigits: 0);
String _inr(double v) => _rupees.format(v);

class CollectionTrendPoint {
  final String name;
  final double billed;
  final double collected;
  CollectionTrendPoint(Map<String, dynamic> j)
      : name = j['name'] as String? ?? '',
        billed = _num(j['billed']),
        collected = _num(j['collected']);
}

class CollectionBlock {
  final String cycleName;
  final double billed, collected, outstanding;
  final int percent, bills, paidBills, overdueBills;
  /// Bills made for the cycle but not yet sent to residents; they are not counted in the figures above.
  final int draftBills;
  final List<CollectionTrendPoint> trend;
  CollectionBlock(Map<String, dynamic> j)
      : cycleName = j['cycle_name'] as String? ?? '',
        billed = _num(j['billed']),
        collected = _num(j['collected']),
        outstanding = _num(j['outstanding']),
        percent = (j['percent'] as num?)?.toInt() ?? 0,
        bills = (j['bills'] as num?)?.toInt() ?? 0,
        paidBills = (j['paid_bills'] as num?)?.toInt() ?? 0,
        overdueBills = (j['overdue_bills'] as num?)?.toInt() ?? 0,
        draftBills = (j['draft_bills'] as num?)?.toInt() ?? 0,
        trend = [for (final p in (j['trend'] as List? ?? const [])) CollectionTrendPoint(p as Map<String, dynamic>)];
}

class MoneyBlock {
  final double cash, bank, membersDues, fyIncome, fyExpense;
  /// The Members' Dues balance is a credit (the society holds more advance than it is owed).
  final bool membersDuesInAdvance;
  final String fy;
  MoneyBlock(Map<String, dynamic> j)
      : cash = _num(j['cash']),
        bank = _num(j['bank']),
        membersDues = _num(j['members_dues']),
        membersDuesInAdvance = j['members_dues_type'] == 'Cr',
        fyIncome = _num(j['fy_income']),
        fyExpense = _num(j['fy_expense']),
        fy = j['fy'] as String? ?? '';
}

class AttentionItem {
  final String key;
  final int count;
  final String severity; // high | medium | info
  final double amount;
  /// For the defaulters row: how many months past the due date the dues have to be to count.
  final int months;
  AttentionItem(Map<String, dynamic> j)
      : key = j['key'] as String,
        count = (j['count'] as num?)?.toInt() ?? 0,
        severity = j['severity'] as String? ?? 'info',
        amount = _num(j['amount']),
        months = (j['months'] as num?)?.toInt() ?? 3;
}

/// One billing cycle in the dashboard's selector.
class CycleChoice {
  final String id, name;
  final String? start, end;
  /// The cycle that is on today (what the dashboard opens on).
  final bool isCurrent;
  CycleChoice.fromJson(Map<String, dynamic> j)
      : id = '${j['id']}',
        name = '${j['name'] ?? ''}',
        start = j['cycle_start'] as String?,
        end = j['cycle_end'] as String?,
        isCurrent = j['is_current'] == true;
}

class DashboardOverview {
  /// The society's billing cycles, newest first, and the one the collection card and the map are showing.
  final List<CycleChoice> cycles;
  final String? selectedCycleId;
  final CollectionBlock? collection;
  /// How the latest cycle's bills stand, per status and per wing; shown as charts only, never as a list of flats
  /// (null when there is no cycle yet).
  final FlatMapBlock? map;
  final MoneyBlock? money;
  final int flats, occupied, vacant, residents, visitorsToday, visitorsInside;
  final bool hasOccupancy, hasToday, hasStaff;
  /// Active staff, from the server (null when the Staff service is off or the figure failed).
  final int? activeStaff;
  final List<AttentionItem> attention;

  /// Blocks the server could not work out (`collection`, `money`, `occupancy`, `today`, `staff`, `attention`). Their
  /// absence or emptiness is a failure to load, not a real "nothing here" - the screen says so and offers a retry.
  final Set<String> errors;
  bool failed(String block) => errors.contains(block);

  DashboardOverview.fromJson(Map<String, dynamic> j)
      : cycles = [for (final c in (j['cycles'] as List? ?? const [])) CycleChoice.fromJson(c as Map<String, dynamic>)],
        selectedCycleId = j['selected_cycle_id'] as String?,
        collection = j['collection'] == null ? null : CollectionBlock(j['collection'] as Map<String, dynamic>),
        map = j['map'] == null ? null : FlatMapBlock.fromJson(j['map'] as Map<String, dynamic>),
        money = j['money'] == null ? null : MoneyBlock(j['money'] as Map<String, dynamic>),
        hasOccupancy = j['occupancy'] != null,
        flats = ((j['occupancy'] as Map?)?['flats'] as num?)?.toInt() ?? 0,
        occupied = ((j['occupancy'] as Map?)?['occupied'] as num?)?.toInt() ?? 0,
        vacant = ((j['occupancy'] as Map?)?['vacant'] as num?)?.toInt() ?? 0,
        residents = ((j['occupancy'] as Map?)?['residents'] as num?)?.toInt() ?? 0,
        hasStaff = j['staff'] != null,
        activeStaff = ((j['staff'] as Map?)?['active'] as num?)?.toInt(),
        hasToday = j['today'] != null,
        visitorsToday = ((j['today'] as Map?)?['visitors_today'] as num?)?.toInt() ?? 0,
        visitorsInside = ((j['today'] as Map?)?['visitors_inside'] as num?)?.toInt() ?? 0,
        attention = [for (final a in (j['attention'] as List? ?? const [])) AttentionItem(a as Map<String, dynamic>)],
        errors = {for (final e in (j['errors'] as List? ?? const [])) '$e'};
}

/// The billing cycle the admin picked for this society's overview; null means the current one. Lasts for the visit
/// (leaving the dashboard forgets it), so the dashboard always opens on the current cycle.
final dashboardCycleProvider = StateProvider.autoDispose.family<String?, String>((ref, societyId) => null);

final dashboardOverviewProvider = FutureProvider.autoDispose.family<DashboardOverview, String>((ref, societyId) async {
  final cycleId = ref.watch(dashboardCycleProvider(societyId));
  final r = await ApiClient.instance.get('/dashboard/society/$societyId',
      queryParameters: cycleId == null ? null : {'cycle_id': cycleId});
  return DashboardOverview.fromJson(r.data as Map<String, dynamic>);
});

// ── What each "needs attention" key says and where it goes ───────────────────

class _Attn {
  final IconData icon;
  final String Function(AttentionItem) text;
  final void Function(BuildContext, String societyId) open;
  const _Attn(this.icon, this.text, this.open);
}

String _n(int n, String one, [String? many]) => '$n ${n == 1 ? one : (many ?? '${one}s')}';

final Map<String, _Attn> _attn = {
  'overdue_bills': _Attn(Icons.warning_amber_rounded,
      (a) => '${_n(a.count, 'flat has', 'flats have')} maintenance dues outstanding over ${a.months} months (${_inr(a.amount)})',
      (c, _) => c.go(AppRoutes.defaulters)),
  'vendor_bills_overdue': _Attn(Icons.storefront_rounded,
      (a) => '${_n(a.count, 'vendor bill')} overdue (${_inr(a.amount)})', (c, _) => c.go(AppRoutes.vendorBills)),
  'recurring_due': _Attn(Icons.event_repeat_rounded,
      (a) => '${_n(a.count, 'monthly expense')} to record', (c, _) => c.push(AppRoutes.accountsRecurring)),
  'agreements_expired': _Attn(Icons.event_busy_rounded,
      (a) => '${_n(a.count, 'tenant agreement has', 'tenant agreements have')} expired', (c, _) => c.go(AppRoutes.tenantsList)),
  'agreements_expiring': _Attn(Icons.event_available_rounded,
      (a) => '${_n(a.count, 'agreement expires', 'agreements expire')} within 30 days', (c, _) => c.go(AppRoutes.tenantsList)),
  'resident_changes': _Attn(Icons.fact_check_outlined,
      (a) => '${_n(a.count, 'resident profile change')} to review', (c, _) => c.go(AppRoutes.pendingResidentChanges)),
  'password_resets': _Attn(Icons.lock_reset_rounded,
      (a) => '${_n(a.count, 'password reset request')}', (c, _) => c.push(AppRoutes.passwordResetRequests)),
  'complaints_old': _Attn(Icons.report_problem_rounded,
      (a) => '${_n(a.count, 'complaint')} open for over a week',
      (c, s) => c.go(AppRoutes.complaintsSociety.replaceFirst(':societyId', s))),
  'complaints_open': _Attn(Icons.report_gmailerrorred_rounded,
      (a) => '${_n(a.count, 'open complaint')}',
      (c, s) => c.go(AppRoutes.complaintsSociety.replaceFirst(':societyId', s))),
  'amenity_requests': _Attn(Icons.pool_rounded,
      (a) => '${_n(a.count, 'amenity booking request')}', (c, _) => c.go(AppRoutes.amenities)),
  'punch_approvals': _Attn(Icons.approval_rounded,
      (a) => '${_n(a.count, 'staff punch')} waiting for approval', (c, s) => c.push(AppRoutes.staffApprovals, extra: s)),
  'leave_requests': _Attn(Icons.beach_access_rounded,
      (a) => '${_n(a.count, 'staff leave request')}', (c, s) => c.push(AppRoutes.staffApprovals, extra: s)),
  'low_stock': _Attn(Icons.inventory_2_outlined,
      (a) => '${_n(a.count, 'store item')} low in stock', (c, _) => c.go(AppRoutes.stores)),
};

Color _severityColor(String s) => switch (s) {
      'high' => AppTheme.error,
      'medium' => AppTheme.warning,
      _ => AppTheme.primary,
    };

// ── Section ──────────────────────────────────────────────────────────────────

/// The admin's overview: collection, money, what is waiting on them, and the
/// society today. One request; each block shows only what the server could work out.
class AdminOverview extends ConsumerWidget {
  final String societyId;
  /// The dashboard's shortcuts, placed beside "Society today" on a computer (a phone's dashboard lists its own).
  final List<OverviewAction> actions;
  const AdminOverview({super.key, required this.societyId, this.actions = const []});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final async = ref.watch(dashboardOverviewProvider(societyId));
    return async.when(
      // Picking another cycle keeps the last figures on screen (with a thin progress bar) instead of blanking the page.
      skipLoadingOnReload: true,
      loading: () => const _Frame(child: SizedBox(height: 160, child: const AppLoader())),
      error: (e, _) => _Frame(
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          const Text('The overview could not be loaded.', style: TextStyle(fontWeight: FontWeight.w600)),
          const SizedBox(height: 4),
          Text('Check your connection and try again.',
              style: TextStyle(fontSize: 12.5, color: AppTheme.textSecondary)),
          const SizedBox(height: 10),
          OutlinedButton.icon(
              onPressed: () => ref.invalidate(dashboardOverviewProvider(societyId)),
              icon: const Icon(Icons.refresh_rounded, size: 18),
              label: const Text('Try again')),
        ]),
      ),
      data: (o) => _Body(
          o: o,
          societyId: societyId,
          actions: actions,
          // On a computer the picker sits in the page header (OverviewCycleButton).
          selector: o.cycles.isEmpty || isDesktopLayout(context)
              ? null
              : _CycleSelector(
                  cycles: o.cycles,
                  selectedId: o.selectedCycleId,
                  loading: async.isLoading,
                  onPick: (c) => ref.read(dashboardCycleProvider(societyId).notifier).state = c.isCurrent ? null : c.id),
          onRetry: () => ref.invalidate(dashboardOverviewProvider(societyId))),
    );
  }
}

String _day(String? iso) {
  final d = iso == null ? null : DateTime.tryParse(iso);
  return d == null ? '' : DateFormat('d MMM yyyy').format(d);
}

/// "Billing cycle" picker at the top of the overview: shows the cycle the collection card and its charts are about
/// and opens a list of the society's cycles. Everything else on the page (money, needs attention, today) is as of today.
class _CycleSelector extends StatelessWidget {
  final List<CycleChoice> cycles;
  final String? selectedId;
  final bool loading;
  final void Function(CycleChoice) onPick;
  const _CycleSelector({required this.cycles, required this.selectedId, required this.loading, required this.onPick});

  CycleChoice get _shown => cycles.firstWhere((c) => c.id == selectedId, orElse: () => cycles.first);

  Future<void> _open(BuildContext context) => showAppSheet<void>(
        context: context,
        builder: (sheet) => AppSheetFrame(
          title: sheet.tr('Billing cycle'),
          subtitle: sheet.tr('Collection and the charts follow the cycle you pick. Money, needs attention and today stay as of today.'),
          scrollBody: false,
          child: ListView(shrinkWrap: true, children: [
            for (final c in cycles)
              ListTile(
                selected: c.id == _shown.id,
                title: Text(c.name),
                subtitle: Text('${_day(c.start)} – ${_day(c.end)}'),
                trailing: c.isCurrent ? Text(sheet.tr('Current'), style: TextStyle(color: AppTheme.primary, fontWeight: FontWeight.w600)) : null,
                onTap: () {
                  Navigator.of(sheet).pop();
                  onPick(c);
                },
              ),
          ]),
        ),
      );

  @override
  Widget build(BuildContext context) {
    final c = _shown;
    return Semantics(
      button: true,
      label: '${context.tr('Billing cycle')}: ${c.name}',
      child: Material(
        color: AppTheme.cardBg,
        borderRadius: BorderRadius.circular(AppTheme.radiusL),
        child: InkWell(
          borderRadius: BorderRadius.circular(AppTheme.radiusL),
          onTap: () => _open(context),
          child: ConstrainedBox(
            constraints: const BoxConstraints(minHeight: 48),
            child: Padding(
              padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 10),
              child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, mainAxisSize: MainAxisSize.min, children: [
                Row(children: [
                  Icon(Icons.event_repeat_rounded, size: 20, color: AppTheme.primary),
                  const SizedBox(width: 10),
                  Expanded(
                    child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                      Text(context.tr('Billing cycle'), style: TextStyle(fontSize: 12, color: AppTheme.textSecondary)),
                      Text(c.isCurrent ? '${c.name} · ${context.tr('Current')}' : c.name,
                          style: TextStyle(fontSize: 15, fontWeight: FontWeight.w700, color: AppTheme.textPrimary)),
                    ]),
                  ),
                  Icon(Icons.expand_more_rounded, color: AppTheme.textSecondary),
                ]),
                if (loading) ...[
                  const SizedBox(height: 8),
                  const LinearProgressIndicator(minHeight: 2),
                ],
              ]),
            ),
          ),
        ),
      ),
    );
  }
}

class _Body extends StatelessWidget {
  final DashboardOverview o;
  final String societyId;
  final VoidCallback onRetry;

  /// The billing cycle picker; null when the society has no cycle yet.
  final Widget? selector;
  final List<OverviewAction> actions;
  const _Body(
      {required this.o, required this.societyId, required this.onRetry, this.selector, this.actions = const []});

  @override
  Widget build(BuildContext context) {
    // A block the server failed to compute is reported as such - never drawn as "no billing cycle yet" or "all clear".
    final Widget collection = o.failed('collection')
        ? _SectionError(title: 'Maintenance collection', onRetry: onRetry)
        : (o.collection != null && o.map != null)
            ? _Hero(c: o.collection!, map: o.map!)
            : _CollectionCard(c: o.collection);
    final desktop = isDesktopLayout(context);
    final Widget attention = o.failed('attention')
        ? _SectionError(title: 'Needs attention', onRetry: onRetry)
        : desktop
            ? _AttentionPanel(items: o.attention, societyId: societyId)
            : _AttentionCard(items: o.attention, societyId: societyId);
    if (desktop) return _desktopBody(context, attention);
    final List<Widget> money = o.failed('money')
        ? [_SectionError(title: 'Money', onRetry: onRetry)]
        : o.money != null
            ? [const _Label('Money'), const SizedBox(height: 10), _MoneyRow(m: o.money!)]
            : const [];
    return LayoutBuilder(builder: (context, box) {
      // The collection card with charts is tall, so on a phone layout it never shares a row.
      final wide = box.maxWidth >= 860 && collection is! _Hero;
      return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        if (selector != null) ...[selector!, const SizedBox(height: 14)],
        if (wide)
          Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Expanded(flex: 5, child: collection),
            const SizedBox(width: 16),
            Expanded(flex: 4, child: attention),
          ])
        else ...[
          collection,
          const SizedBox(height: 16),
          attention,
        ],
        if (money.isNotEmpty) ...[const SizedBox(height: 20), ...money],
        const SizedBox(height: 20),
        const AccountsAgentTile(),
        const SizedBox(height: 20),
        const _Label('Society today'),
        const SizedBox(height: 10),
        _Glance(o: o, societyId: societyId, onRetry: onRetry),
      ]);
    });
  }

  /// A computer: money in a top row, the collection chart beside what needs attention, then today and the shortcuts.
  Widget _desktopBody(BuildContext context, Widget attention) {
    final Widget collection = o.failed('collection')
        ? _SectionError(title: 'Maintenance collection', onRetry: onRetry)
        : o.collection == null || o.collection!.bills == 0
            ? _CollectionCard(c: o.collection)
            : _CollectionPanel(c: o.collection!);
    final today = _Frame(
      title: context.tr('Society today'),
      child: _Glance(o: o, societyId: societyId, onRetry: onRetry, framed: false),
    );
    return LayoutBuilder(builder: (context, box) {
      final wide = box.maxWidth >= 860;
      Widget row(Widget main, Widget side) => wide
          ? Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Expanded(flex: 2, child: main),
              const SizedBox(width: 16),
              Expanded(flex: 1, child: side),
            ])
          : Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [main, const SizedBox(height: 16), side]);
      return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        if (o.failed('money')) ...[
          _SectionError(title: 'Money', onRetry: onRetry),
          const SizedBox(height: 16),
        ] else if (o.money != null) ...[
          _KpiStrip(m: o.money!),
          const SizedBox(height: 16),
        ],
        row(collection, attention),
        const SizedBox(height: 16),
        if (actions.isEmpty) today else row(today, _ActionsPanel(actions: actions)),
      ]);
    });
  }
}

class _Label extends StatelessWidget {
  final String text;
  const _Label(this.text);
  @override
  Widget build(BuildContext context) => Text(text,
      style: TextStyle(fontSize: 13, fontWeight: FontWeight.w600, color: AppTheme.textSecondary));
}

/// A section the server could not load: says so plainly (a screen reader announces it) and offers a retry.
class _SectionError extends StatelessWidget {
  final String title;
  final VoidCallback onRetry;
  const _SectionError({required this.title, required this.onRetry});

  @override
  Widget build(BuildContext context) => Semantics(
        liveRegion: true,
        child: _Frame(
          title: title,
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            const Text('This could not be loaded just now.', style: TextStyle(fontWeight: FontWeight.w600)),
            const SizedBox(height: 4),
            Text('The figures are not shown rather than shown wrong. Try again in a moment.',
                style: TextStyle(fontSize: 12.5, color: AppTheme.textSecondary)),
            const SizedBox(height: 10),
            OutlinedButton.icon(
                onPressed: onRetry, icon: const Icon(Icons.refresh_rounded, size: 18), label: const Text('Try again')),
          ]),
        ),
      );
}

class _Frame extends StatelessWidget {
  final Widget child;
  final String? title;
  final Widget? trailing;
  const _Frame({required this.child, this.title, this.trailing});

  @override
  Widget build(BuildContext context) {
    return DecoratedBox(
      decoration: BoxDecoration(
        color: AppTheme.cardBg,
        borderRadius: BorderRadius.circular(AppTheme.radiusL),
        boxShadow: AppTheme.cardShadow,
      ),
      child: Padding(
        padding: const EdgeInsets.all(18),
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          if (title != null) ...[
            Row(children: [
              Expanded(
                  child: Text(title!,
                      style: TextStyle(fontSize: 15, fontWeight: FontWeight.w700, color: AppTheme.textPrimary))),
              if (trailing != null) trailing!,
            ]),
            const SizedBox(height: 14),
          ],
          child,
        ]),
      ),
    );
  }
}

// ── Collection ───────────────────────────────────────────────────────────────

class _CollectionCard extends StatelessWidget {
  final CollectionBlock? c;
  const _CollectionCard({required this.c});

  @override
  Widget build(BuildContext context) {
    if (c == null) {
      return _Frame(
        title: 'Maintenance collection',
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Text('No billing cycle yet.',
              style: TextStyle(fontSize: 14, fontWeight: FontWeight.w600, color: AppTheme.textPrimary)),
          const SizedBox(height: 4),
          Text('Create the first cycle to see what has been billed and collected.',
              style: TextStyle(fontSize: 12.5, color: AppTheme.textSecondary, height: 1.4)),
          const SizedBox(height: 12),
          OutlinedButton(onPressed: () => context.go(AppRoutes.maintenanceBilling), child: const Text('Open billing')),
        ]),
      );
    }
    final cl = c!;
    if (cl.bills == 0) return _NotBilled(c: cl);
    final fraction = cl.billed <= 0 ? 0.0 : (cl.collected / cl.billed).clamp(0.0, 1.0);
    return _Frame(
      title: 'Maintenance collection',
      trailing: TextButton(onPressed: () => context.go(AppRoutes.maintenanceBilling), child: const Text('Billing')),
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Text(cl.cycleName, style: TextStyle(fontSize: 12.5, color: AppTheme.textSecondary)),
        const SizedBox(height: 6),
        Row(crossAxisAlignment: CrossAxisAlignment.end, children: [
          Expanded(
            // Wraps to a second line on a very narrow screen instead of cutting the amount.
            child: Wrap(crossAxisAlignment: WrapCrossAlignment.end, spacing: 8, children: [
              Text(_inr(cl.collected),
                  style: TextStyle(fontSize: 26, fontWeight: FontWeight.w800, color: AppTheme.textPrimary)),
              Padding(
                padding: const EdgeInsets.only(bottom: 4),
                child: Text('of ${_inr(cl.billed)} billed',
                    style: TextStyle(fontSize: 13, color: AppTheme.textSecondary)),
              ),
            ]),
          ),
          const SizedBox(width: 8),
          Text('${cl.percent}%',
              style: TextStyle(fontSize: 18, fontWeight: FontWeight.w700, color: _pctColor(cl.percent))),
        ]),
        const SizedBox(height: 10),
        ClipRRect(
          borderRadius: BorderRadius.circular(6),
          child: LinearProgressIndicator(
              value: fraction, minHeight: 8, backgroundColor: AppTheme.border, color: _pctColor(cl.percent)),
        ),
        const SizedBox(height: 12),
        Wrap(spacing: 18, runSpacing: 6, children: [
          _Fact('Outstanding', _inr(cl.outstanding), cl.outstanding > 0 ? AppTheme.error : AppTheme.textPrimary),
          _Fact('Bills paid', '${cl.paidBills} of ${cl.bills}', AppTheme.textPrimary),
          if (cl.overdueBills > 0) _Fact('Overdue', '${cl.overdueBills}', AppTheme.error),
        ]),
        if (cl.draftBills > 0) ...[
          const SizedBox(height: 10),
          Row(children: [
            Icon(Icons.schedule_send_rounded, size: 16, color: AppTheme.textSecondary),
            const SizedBox(width: 6),
            Expanded(
                child: Text('${_n(cl.draftBills, 'bill is', 'bills are')} generated but not issued yet, so not counted here.',
                    style: TextStyle(fontSize: 12, color: AppTheme.textSecondary, height: 1.3))),
          ]),
        ],
        if (cl.trend.length > 1) ...[
          const SizedBox(height: 18),
          Text('Last cycles', style: TextStyle(fontSize: 12, fontWeight: FontWeight.w600, color: AppTheme.textSecondary)),
          const SizedBox(height: 8),
          _TrendBars(points: cl.trend),
        ],
      ]),
    );
  }

  static Color _pctColor(int p) => p >= 80 ? AppTheme.success : p >= 50 ? AppTheme.warning : AppTheme.error;
}

class _Fact extends StatelessWidget {
  final String label, value;
  final Color color;
  const _Fact(this.label, this.value, this.color);
  @override
  Widget build(BuildContext context) => Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Text(label, style: TextStyle(fontSize: 11.5, color: AppTheme.textSecondary)),
        Text(value, style: TextStyle(fontSize: 14, fontWeight: FontWeight.w700, color: color)),
      ]);
}

/// "October 2026" and "October 2026 Maintenance" -> "Oct 26", so six labels fit across a phone. Other names stay as they are.
String _shortCycle(String name) {
  final m = RegExp(r'^([A-Za-z]{3})[A-Za-z]*\s+(\d{2})(\d{2})(\s+Maintenance)?$', caseSensitive: false).firstMatch(name.trim());
  return m == null ? name : '${m.group(1)} ${m.group(3)}';
}

/// Billed (light) and collected (solid) for each recent cycle.
class _TrendBars extends StatelessWidget {
  final List<CollectionTrendPoint> points;
  const _TrendBars({required this.points});

  @override
  Widget build(BuildContext context) {
    final maxV = points.fold<double>(0, (m, p) => p.billed > m ? p.billed : m);
    const chartHeight = 84.0;
    return Column(children: [
      SizedBox(
        height: chartHeight,
        child: Row(crossAxisAlignment: CrossAxisAlignment.end, children: [
          for (final p in points)
            Expanded(
              child: Tooltip(
                message: '${p.name}\nBilled ${_inr(p.billed)}\nCollected ${_inr(p.collected)}',
                child: Row(mainAxisAlignment: MainAxisAlignment.center, crossAxisAlignment: CrossAxisAlignment.end, children: [
                  _Bar(height: maxV <= 0 ? 0 : chartHeight * p.billed / maxV, color: AppTheme.primary.withOpacity(0.25)),
                  const SizedBox(width: 3),
                  _Bar(height: maxV <= 0 ? 0 : chartHeight * p.collected / maxV, color: AppTheme.primary),
                ]),
              ),
            ),
        ]),
      ),
      const SizedBox(height: 6),
      Row(children: [
        for (final p in points)
          Expanded(
            child: Text(_shortCycle(p.name),
                maxLines: 1,
                overflow: TextOverflow.ellipsis,
                textAlign: TextAlign.center,
                style: TextStyle(fontSize: 10, color: AppTheme.textSecondary)),
          ),
      ]),
      const SizedBox(height: 8),
      Row(mainAxisAlignment: MainAxisAlignment.center, children: [
        _Key(color: AppTheme.primary.withOpacity(0.25), label: 'Billed'),
        const SizedBox(width: 14),
        _Key(color: AppTheme.primary, label: 'Collected'),
      ]),
    ]);
  }
}

class _Bar extends StatelessWidget {
  final double height;
  final Color color;
  final double width;
  const _Bar({required this.height, required this.color, this.width = 12});
  @override
  Widget build(BuildContext context) {
    final target = height < 2 && height > 0 ? 2.0 : height;
    // Bars grow from the baseline when the chart first appears (and ease to a new height if it changes).
    return TweenAnimationBuilder<double>(
      tween: Tween(begin: 0, end: target),
      duration: AppMotion.reduced(context) ? Duration.zero : const Duration(milliseconds: 650),
      curve: Curves.easeOutCubic,
      builder: (context, h, _) => Container(
          width: width,
          height: h,
          decoration: BoxDecoration(color: color, borderRadius: const BorderRadius.vertical(top: Radius.circular(3)))),
    );
  }
}

class _Key extends StatelessWidget {
  final Color color;
  final String label;
  const _Key({required this.color, required this.label});
  @override
  Widget build(BuildContext context) => Row(children: [
        Container(width: 10, height: 10, decoration: BoxDecoration(color: color, borderRadius: BorderRadius.circular(2))),
        const SizedBox(width: 5),
        Text(label, style: TextStyle(fontSize: 11, color: AppTheme.textSecondary)),
      ]);
}

/// A cycle with nothing billed yet: says so, offers Billing, and keeps the history of the cycles that were billed.
class _NotBilled extends StatelessWidget {
  final CollectionBlock c;
  const _NotBilled({required this.c});

  @override
  Widget build(BuildContext context) {
    final drafts = c.draftBills > 0;
    final history = [for (final p in c.trend) if (p.billed > 0 || p.collected > 0) p];
    return _Frame(
      title: 'Maintenance collection',
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Text(c.cycleName, style: TextStyle(fontSize: 12.5, color: AppTheme.textSecondary)),
        const SizedBox(height: 6),
        Text(context.tr(drafts ? 'Bills not issued yet' : 'Bills not generated yet'),
            style: TextStyle(fontSize: 16, fontWeight: FontWeight.w700, color: AppTheme.textPrimary)),
        const SizedBox(height: 4),
        Text(
            context.tr(drafts
                ? 'Issue the bills to see what has been collected.'
                : 'Generate the bills for this cycle to see what has been collected.'),
            style: TextStyle(fontSize: 12.5, color: AppTheme.textSecondary, height: 1.4)),
        const SizedBox(height: 12),
        OutlinedButton(
            onPressed: () => context.go(AppRoutes.maintenanceBilling), child: Text(context.tr('Open billing'))),
        if (history.isNotEmpty) ...[
          const SizedBox(height: 18),
          _TrendBars(points: history),
        ],
      ]),
    );
  }
}

// ── The hero: the collection ring beside the status and per-wing charts (no flats listed) ─

class _Hero extends StatelessWidget {
  final CollectionBlock c;
  final FlatMapBlock map;
  const _Hero({required this.c, required this.map});

  @override
  Widget build(BuildContext context) {
    if (c.bills == 0) return _NotBilled(c: c);
    final ringPanel = Column(crossAxisAlignment: CrossAxisAlignment.center, children: [
      Text(c.cycleName, style: TextStyle(fontSize: 12.5, color: AppTheme.textSecondary)),
      const SizedBox(height: 10),
      CollectionRing(percent: c.percent),
      const SizedBox(height: 12),
      Text(_inr(c.collected), style: TextStyle(fontSize: 22, fontWeight: FontWeight.w800, color: AppTheme.textPrimary)),
      Text('of ${_inr(c.billed)} billed', style: TextStyle(fontSize: 12.5, color: AppTheme.textSecondary)),
      const SizedBox(height: 12),
      Wrap(alignment: WrapAlignment.center, spacing: 18, runSpacing: 6, children: [
        _Fact('Outstanding', _inr(c.outstanding), c.outstanding > 0 ? AppTheme.error : AppTheme.textPrimary),
        _Fact('Bills paid', '${c.paidBills} of ${c.bills}', AppTheme.textPrimary),
        if (c.overdueBills > 0) _Fact('Overdue', '${c.overdueBills}', AppTheme.error),
      ]),
      if (c.draftBills > 0) ...[
        const SizedBox(height: 10),
        Text('${_n(c.draftBills, 'bill is', 'bills are')} made but not issued yet, so not counted here.',
            textAlign: TextAlign.center, style: TextStyle(fontSize: 12, color: AppTheme.textSecondary, height: 1.3)),
      ],
      if (c.trend.length > 1) ...[
        const SizedBox(height: 16),
        _TrendBars(points: c.trend),
      ],
    ]);
    final mapPanel = CollectionBreakdown(map: map);
    return _Frame(
      title: 'Maintenance collection',
      trailing: TextButton(onPressed: () => context.go(AppRoutes.maintenanceBilling), child: const Text('Billing')),
      child: LayoutBuilder(builder: (context, box) {
        if (box.maxWidth >= 720) {
          return Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
            SizedBox(width: 280, child: ringPanel),
            const SizedBox(width: 24),
            Expanded(child: mapPanel),
          ]);
        }
        return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          ringPanel,
          const SizedBox(height: 18),
          const Divider(height: 1),
          const SizedBox(height: 14),
          mapPanel,
        ]);
      }),
    );
  }
}

// ── Needs attention ──────────────────────────────────────────────────────────

class _AttentionCard extends StatelessWidget {
  final List<AttentionItem> items;
  final String societyId;
  const _AttentionCard({required this.items, required this.societyId});

  @override
  Widget build(BuildContext context) {
    final known = [for (final i in items) if (_attn.containsKey(i.key)) i];
    return _Frame(
      title: 'Needs attention',
      trailing: known.isEmpty
          ? null
          : Text('${known.length}',
              style: TextStyle(fontSize: 13, fontWeight: FontWeight.w700, color: AppTheme.textSecondary)),
      child: known.isEmpty
          ? Row(children: [
              Icon(Icons.check_circle_rounded, color: AppTheme.success, size: 22),
              SizedBox(width: 10),
              Expanded(
                  child: Text('All clear. Nothing is waiting on the office right now.',
                      style: TextStyle(fontSize: 13.5, color: AppTheme.textSecondary, height: 1.35))),
            ])
          : Column(children: [
              for (var i = 0; i < known.length; i++) ...[
                if (i > 0) const Divider(height: 1),
                _AttentionRow(item: known[i], societyId: societyId),
              ],
            ]),
    );
  }
}

class _AttentionRow extends StatelessWidget {
  final AttentionItem item;
  final String societyId;
  const _AttentionRow({required this.item, required this.societyId});

  @override
  Widget build(BuildContext context) {
    final a = _attn[item.key]!;
    final color = _severityColor(item.severity);
    return InkWell(
      onTap: () => a.open(context, societyId),
      child: Padding(
        padding: const EdgeInsets.symmetric(vertical: 11),
        child: Row(children: [
          Container(
            width: 32,
            height: 32,
            decoration: BoxDecoration(color: color.withOpacity(0.12), borderRadius: BorderRadius.circular(9)),
            child: Icon(a.icon, color: color, size: 17),
          ),
          const SizedBox(width: 12),
          Expanded(
              child: Text(a.text(item),
                  style: TextStyle(fontSize: 13.5, color: AppTheme.textPrimary, height: 1.3))),
          Icon(Icons.chevron_right_rounded, size: 18, color: AppTheme.textTertiary),
        ]),
      ),
    );
  }
}

// ── Money ────────────────────────────────────────────────────────────────────

class _MoneyRow extends StatelessWidget {
  final MoneyBlock m;
  const _MoneyRow({required this.m});

  @override
  Widget build(BuildContext context) {
    final surplus = m.fyIncome - m.fyExpense;
    return KpiGrid(cards: [
      KpiCard(
          icon: Icons.account_balance_rounded,
          label: 'Cash and bank',
          value: _inr(m.cash + m.bank),
          note: 'Bank ${_inr(m.bank)}',
          color: AppTheme.primary,
          onTap: () => context.go(AppRoutes.accounts)),
      // The books' Members' Dues balance, as the Accounts page shows it (and opening the same Members' Ledger).
      KpiCard(
          icon: Icons.account_balance_wallet_rounded,
          label: "Members' dues",
          value: _inr(m.membersDues),
          note: m.membersDuesInAdvance && m.membersDues > 0 ? 'Net advance received' : 'Receivable',
          color: m.membersDues > 0 && !m.membersDuesInAdvance ? AppTheme.error : AppTheme.success,
          onTap: () => context.go(AppRoutes.accountsMembers)),
      KpiCard(
          icon: Icons.trending_up_rounded,
          label: 'Income ${m.fy}',
          value: _inr(m.fyIncome),
          color: AppTheme.success,
          onTap: () => context.go(AppRoutes.accounts)),
      KpiCard(
          icon: Icons.trending_down_rounded,
          label: 'Spent ${m.fy}',
          value: _inr(m.fyExpense),
          note: surplus >= 0 ? 'Surplus ${_inr(surplus)}' : 'Deficit ${_inr(-surplus)}',
          color: AppTheme.warning,
          onTap: () => context.go(AppRoutes.accounts)),
    ]);
  }
}

// ── Society today ────────────────────────────────────────────────────────────

class _Glance extends StatelessWidget {
  final DashboardOverview o;
  final String societyId;
  final VoidCallback onRetry;
  final bool framed;
  const _Glance({required this.o, required this.societyId, required this.onRetry, this.framed = true});

  @override
  Widget build(BuildContext context) {
    final fraction = o.flats == 0 ? 0.0 : o.occupied / o.flats;
    final partial = o.failed('occupancy') || o.failed('today') || o.failed('staff');
    final content = Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        if (partial) ...[
          Semantics(
            liveRegion: true,
            child: Row(children: [
              Icon(Icons.error_outline_rounded, size: 18, color: AppTheme.warning),
              const SizedBox(width: 8),
              Expanded(
                  child: Text(
                      o.failed('staff') && !o.failed('occupancy') && !o.failed('today')
                          ? 'The staff figure could not be loaded.'
                          : o.failed('occupancy') && o.failed('today')
                              ? 'Occupancy and visitor figures could not be loaded.'
                              : o.failed('occupancy')
                                  ? 'Occupancy and resident figures could not be loaded.'
                                  : 'Visitor figures could not be loaded.',
                      style: TextStyle(fontSize: 13, color: AppTheme.textSecondary))),
              TextButton(onPressed: onRetry, child: const Text('Try again')),
            ]),
          ),
          const SizedBox(height: 12),
        ],
        if (o.hasOccupancy) ...[
          Row(children: [
            Expanded(
              child: Text('${o.occupied} of ${o.flats} flats occupied',
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                  style: TextStyle(fontSize: 14, fontWeight: FontWeight.w700, color: AppTheme.textPrimary)),
            ),
            const SizedBox(width: 8),
            Text('${o.vacant} vacant', style: TextStyle(fontSize: 12.5, color: AppTheme.textSecondary)),
          ]),
          const SizedBox(height: 8),
          ClipRRect(
            borderRadius: BorderRadius.circular(6),
            child: LinearProgressIndicator(
                value: fraction, minHeight: 8, backgroundColor: AppTheme.border, color: AppTheme.success),
          ),
          const SizedBox(height: 16),
        ],
        Wrap(spacing: 28, runSpacing: 12, children: [
          if (o.hasOccupancy)
            _Stat(Icons.people_rounded, '${o.residents}', 'Residents', () => context.go(AppRoutes.residentsList)),
          if (o.hasToday) ...[
            // The visitor log is where these two numbers come from.
            _Stat(Icons.meeting_room_rounded, '${o.visitorsToday}', 'Visitors today',
                () => context.go(AppRoutes.visitorsSociety.replaceFirst(':societyId', societyId))),
            _Stat(Icons.login_rounded, '${o.visitorsInside}', 'Inside now',
                () => context.go(AppRoutes.visitorsSociety.replaceFirst(':societyId', societyId))),
          ],
          if (o.activeStaff != null)
            _Stat(Icons.badge_rounded, '${o.activeStaff}', 'Active staff', () => context.go(AppRoutes.staffList)),
        ]),
      ]);
    return framed ? _Frame(child: content) : content;
  }
}

class _Stat extends StatelessWidget {
  final IconData icon;
  final String value, label;
  final VoidCallback? onTap;
  const _Stat(this.icon, this.value, this.label, this.onTap);

  @override
  Widget build(BuildContext context) => InkWell(
        onTap: onTap,
        borderRadius: BorderRadius.circular(8),
        child: Row(mainAxisSize: MainAxisSize.min, children: [
          Icon(icon, size: 18, color: AppTheme.textSecondary),
          const SizedBox(width: 8),
          Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Text(value, style: TextStyle(fontSize: 16, fontWeight: FontWeight.w700, color: AppTheme.textPrimary)),
            Text(label, style: TextStyle(fontSize: 11.5, color: AppTheme.textSecondary)),
          ]),
        ]),
      );
}


/// A shortcut to the Accounts Agent with what it needs from the reader: findings waiting for review. If the agent can't be
/// reached the tile still opens it, rather than disappearing. On the dashboards of the admin, the committee and the manager.
class AccountsAgentTile extends ConsumerWidget {
  const AccountsAgentTile();

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final d = ref.watch(agentDashboardProvider).valueOrNull;
    final urgent = d == null ? null : (d.open['CRITICAL'] ?? 0) + (d.open['HIGH'] ?? 0);
    final String note;
    if (d == null) {
      note = 'Audits new entries and explains anything unusual';
    } else if (d.pendingApprovals > 0) {
      note = '${d.pendingApprovals} correction(s) waiting for approval';
    } else if (d.status.state != 'operational') {
      note = d.status.monitoringEnabled ? 'Checking is delayed' : 'Monitoring is off';
    } else {
      note = '${d.transactionsAnalysed} transactions checked';
    }
    return KpiGrid(cards: [
      KpiCard(
          icon: Icons.policy_rounded,
          label: 'Accounts Agent',
          value: urgent == null ? 'Open' : (urgent == 0 ? 'All clear' : '$urgent to review'),
          note: note,
          color: (urgent ?? 0) > 0 ? AppTheme.error : AppTheme.primary,
          onTap: () => context.push(AppRoutes.accountsAgent)),
    ]);
  }
}

// ── Computer layout ──────────────────────────────────────────────────────────

/// A shortcut offered on the overview.
class OverviewAction {
  final IconData icon;
  final String label;
  final VoidCallback? onTap;
  const OverviewAction(this.icon, this.label, this.onTap);
}

/// The billing cycle picker and the way into Billing, for the page header on a computer.
class OverviewHeaderActions extends ConsumerWidget {
  final String societyId;
  const OverviewHeaderActions({super.key, required this.societyId});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final async = ref.watch(dashboardOverviewProvider(societyId));
    final o = async.valueOrNull;
    return Row(mainAxisSize: MainAxisSize.min, children: [
      if (o != null && o.cycles.isNotEmpty) ...[
        SizedBox(
          width: 320,
          child: _CycleSelector(
              cycles: o.cycles,
              selectedId: o.selectedCycleId,
              loading: async.isLoading,
              onPick: (c) => ref.read(dashboardCycleProvider(societyId).notifier).state = c.isCurrent ? null : c.id),
        ),
        const SizedBox(width: 10),
      ],
      FilledButton(onPressed: () => context.go(AppRoutes.maintenanceBilling), child: Text(context.tr('Open billing'))),
    ]);
  }
}

/// The four money figures as one compact row.
class _KpiStrip extends StatelessWidget {
  final MoneyBlock m;
  const _KpiStrip({required this.m});

  @override
  Widget build(BuildContext context) {
    final surplus = m.fyIncome - m.fyExpense;
    final tiles = [
      _Kpi('Cash and bank', _inr(m.cash + m.bank), 'Bank ${_inr(m.bank)}', AppTheme.primary,
          () => context.go(AppRoutes.accounts)),
      _Kpi(
          "Members' dues",
          _inr(m.membersDues),
          m.membersDuesInAdvance && m.membersDues > 0 ? 'Net advance received' : 'Receivable',
          m.membersDues > 0 && !m.membersDuesInAdvance ? AppTheme.error : AppTheme.success,
          () => context.go(AppRoutes.accountsMembers)),
      _Kpi('Income ${m.fy}', _inr(m.fyIncome), 'This financial year', AppTheme.success,
          () => context.go(AppRoutes.accounts)),
      _Kpi('Spent ${m.fy}', _inr(m.fyExpense),
          surplus >= 0 ? 'Surplus ${_inr(surplus)}' : 'Deficit ${_inr(-surplus)}', AppTheme.warning,
          () => context.go(AppRoutes.accounts)),
    ];
    return IntrinsicHeight(
      child: Row(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        for (var i = 0; i < tiles.length; i++) ...[if (i > 0) const SizedBox(width: 16), Expanded(child: tiles[i])],
      ]),
    );
  }
}

class _Kpi extends StatelessWidget {
  final String label, value, note;
  final Color color;
  final VoidCallback onTap;
  const _Kpi(this.label, this.value, this.note, this.color, this.onTap);

  @override
  Widget build(BuildContext context) => Semantics(
        button: true,
        child: InkWell(
          onTap: onTap,
          borderRadius: BorderRadius.circular(AppTheme.radiusL),
          child: _Frame(
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Row(children: [
                Container(width: 8, height: 8, decoration: BoxDecoration(color: color, borderRadius: BorderRadius.circular(2))),
                const SizedBox(width: 8),
                Expanded(
                    child: Text(label,
                        maxLines: 1,
                        overflow: TextOverflow.ellipsis,
                        style: TextStyle(fontSize: 12.5, color: AppTheme.textSecondary))),
                Icon(Icons.chevron_right_rounded, size: 18, color: AppTheme.textTertiary),
              ]),
              const SizedBox(height: 8),
              FittedBox(
                fit: BoxFit.scaleDown,
                child: Text(value, style: TextStyle(fontSize: 26, fontWeight: FontWeight.w800, color: AppTheme.textPrimary)),
              ),
              const SizedBox(height: 2),
              Text(note,
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                  style: TextStyle(fontSize: 12, color: AppTheme.textSecondary)),
            ]),
          ),
        ),
      );
}

/// The cycle's figures in one row, a progress bar and the recent cycles on a rupee scale.
class _CollectionPanel extends StatelessWidget {
  final CollectionBlock c;
  const _CollectionPanel({required this.c});

  @override
  Widget build(BuildContext context) {
    final fraction = c.billed <= 0 ? 0.0 : (c.collected / c.billed).clamp(0.0, 1.0);
    final color = _CollectionCard._pctColor(c.percent);
    return _Frame(
      title: 'Maintenance collection',
      trailing: Text(c.cycleName, style: TextStyle(fontSize: 12.5, color: AppTheme.textSecondary)),
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Wrap(spacing: 40, runSpacing: 12, children: [
          _Figure('Collected', _inr(c.collected), AppTheme.textPrimary),
          _Figure('Billed', _inr(c.billed), AppTheme.textPrimary),
          _Figure('Outstanding', _inr(c.outstanding), c.outstanding > 0 ? AppTheme.error : AppTheme.textPrimary),
          _Figure('Bills paid', '${c.paidBills} of ${c.bills}', AppTheme.textPrimary),
          if (c.overdueBills > 0) _Figure('Overdue', '${c.overdueBills}', AppTheme.error),
          _Figure('Collection rate', '${c.percent}%', color),
        ]),
        const SizedBox(height: 14),
        ClipRRect(
          borderRadius: BorderRadius.circular(6),
          child: LinearProgressIndicator(value: fraction, minHeight: 8, backgroundColor: AppTheme.border, color: color),
        ),
        if (c.draftBills > 0) ...[
          const SizedBox(height: 10),
          Text('${_n(c.draftBills, 'bill is', 'bills are')} made but not issued yet, so not counted here.',
              style: TextStyle(fontSize: 12, color: AppTheme.textSecondary)),
        ],
        if (c.trend.isNotEmpty) ...[const SizedBox(height: 22), _TrendChart(points: c.trend)],
      ]),
    );
  }
}

class _Figure extends StatelessWidget {
  final String label, value;
  final Color color;
  const _Figure(this.label, this.value, this.color);
  @override
  Widget build(BuildContext context) => Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Text(context.tr(label), style: TextStyle(fontSize: 12, color: AppTheme.textSecondary)),
        const SizedBox(height: 2),
        Text(value, style: TextStyle(fontSize: 20, fontWeight: FontWeight.w800, color: color)),
      ]);
}

/// The smallest "round" step that four of cover [max].
double _axisStep(double max) {
  if (max <= 0) return 1;
  var unit = 1.0;
  while (unit * 10 <= max / 4) {
    unit *= 10;
  }
  for (final m in const [1.0, 1.5, 2.0, 2.5, 3.0, 3.5, 4.0, 5.0]) {
    if (unit * m * 4 >= max) return unit * m;
  }
  return unit * 10;
}

/// "₹3.5L", "₹50K": short enough for an axis.
String _axisLabel(double v) {
  String trim(double x) => x.toStringAsFixed(x == x.roundToDouble() ? 0 : 1);
  if (v >= 100000) return '₹${trim(v / 100000)}L';
  if (v >= 1000) return '₹${trim(v / 1000)}K';
  return v == 0 ? '0' : '₹${trim(v)}';
}

/// Billed and collected for each recent cycle, against a rupee axis.
class _TrendChart extends StatelessWidget {
  final List<CollectionTrendPoint> points;
  const _TrendChart({required this.points});

  @override
  Widget build(BuildContext context) {
    final step = _axisStep(points.fold<double>(0, (m, p) => [m, p.billed, p.collected].reduce((a, b) => a > b ? a : b)));
    final top = step * 4;
    const height = 200.0;
    final axisStyle = TextStyle(fontSize: 11, color: AppTheme.textSecondary);
    return Column(children: [
      SizedBox(
        height: height + 16,
        child: Stack(children: [
          for (var i = 0; i <= 4; i++)
            Positioned(
              left: 0,
              right: 0,
              bottom: height * i / 4,
              child: Row(children: [
                SizedBox(width: 48, height: 14, child: Text(_axisLabel(step * i), style: axisStyle)),
                Expanded(child: Container(height: 1, color: AppTheme.border)),
              ]),
            ),
          Positioned(
            left: 48,
            right: 0,
            bottom: 7,
            height: height,
            child: Row(crossAxisAlignment: CrossAxisAlignment.end, children: [
              for (final p in points)
                Expanded(
                  child: Tooltip(
                    message: '${p.name}\nBilled ${_inr(p.billed)}\nCollected ${_inr(p.collected)}',
                    child: Row(mainAxisAlignment: MainAxisAlignment.center, crossAxisAlignment: CrossAxisAlignment.end, children: [
                      _Bar(height: height * p.billed / top, color: AppTheme.primary.withOpacity(0.25), width: 28),
                      const SizedBox(width: 6),
                      _Bar(height: height * p.collected / top, color: AppTheme.primary, width: 28),
                    ]),
                  ),
                ),
            ]),
          ),
        ]),
      ),
      const SizedBox(height: 4),
      Padding(
        padding: const EdgeInsets.only(left: 48),
        child: Row(children: [
          for (final p in points)
            Expanded(
                child: Text(_shortCycle(p.name),
                    maxLines: 1, overflow: TextOverflow.ellipsis, textAlign: TextAlign.center, style: axisStyle)),
        ]),
      ),
      const SizedBox(height: 8),
      Row(mainAxisAlignment: MainAxisAlignment.end, children: [
        _Key(color: AppTheme.primary.withOpacity(0.25), label: 'Billed'),
        const SizedBox(width: 14),
        _Key(color: AppTheme.primary, label: 'Collected'),
      ]),
    ]);
  }
}

/// What is waiting on the office, the Accounts Agent's work included, as one list with a count on each row.
class _AttentionPanel extends ConsumerWidget {
  final List<AttentionItem> items;
  final String societyId;
  const _AttentionPanel({required this.items, required this.societyId});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final agent = ref.watch(agentDashboardProvider).valueOrNull;
    final urgent = agent == null ? 0 : (agent.open['CRITICAL'] ?? 0) + (agent.open['HIGH'] ?? 0);
    final pending = agent?.pendingApprovals ?? 0;
    void openAgent() => context.push(AppRoutes.accountsAgent);
    final rows = <Widget>[
      for (final i in items)
        if (_attn.containsKey(i.key))
          _CountRow(
              count: i.count,
              text: _attn[i.key]!.text(i),
              color: _severityColor(i.severity),
              onTap: () => _attn[i.key]!.open(context, societyId)),
      if (urgent > 0)
        _CountRow(
            count: urgent,
            text: 'Accounts Agent findings to review',
            color: AppTheme.error,
            onTap: openAgent),
      if (pending > 0)
        _CountRow(count: pending, text: 'corrections waiting for approval', color: AppTheme.primary, onTap: openAgent),
    ];
    return _Frame(
      title: 'Needs attention',
      child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        if (rows.isEmpty)
          Padding(
            padding: const EdgeInsets.only(bottom: 8),
            child: Row(children: [
              Icon(Icons.check_circle_rounded, color: AppTheme.success, size: 22),
              const SizedBox(width: 10),
              Expanded(
                  child: Text('All clear. Nothing is waiting on the office right now.',
                      style: TextStyle(fontSize: 13.5, color: AppTheme.textSecondary, height: 1.35))),
            ]),
          ),
        for (var i = 0; i < rows.length; i++) ...[if (i > 0) const Divider(height: 1), rows[i]],
        // The way into the agent stays when it has nothing to report.
        if (urgent == 0 && pending == 0)
          Align(
            alignment: Alignment.centerLeft,
            child: TextButton.icon(
                onPressed: openAgent,
                icon: const Icon(Icons.policy_rounded, size: 18),
                label: const Text('Accounts Agent')),
          ),
      ]),
    );
  }
}

class _CountRow extends StatelessWidget {
  final int count;
  final String text;
  final Color color;
  final VoidCallback onTap;
  const _CountRow({required this.count, required this.text, required this.color, required this.onTap});

  @override
  Widget build(BuildContext context) {
    // The badge carries the number, so a sentence that starts with it does not say it twice.
    final rest = text.startsWith('$count ') ? text.substring('$count '.length) : text;
    final label = rest.isEmpty ? rest : '${rest[0].toUpperCase()}${rest.substring(1)}';
    return Semantics(
      button: true,
      label: '$count $label',
      excludeSemantics: true,
      onTap: onTap,
      child: InkWell(
        onTap: onTap,
        child: Padding(
          padding: const EdgeInsets.symmetric(vertical: 11),
          child: Row(children: [
            Container(
              constraints: const BoxConstraints(minWidth: 44),
              padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 6),
              alignment: Alignment.center,
              decoration: BoxDecoration(color: color.withOpacity(0.12), borderRadius: BorderRadius.circular(8)),
              // The number is in the text colour: the status colours are for fills, not small text.
              child: Text('$count', style: TextStyle(fontSize: 14, fontWeight: FontWeight.w800, color: AppTheme.textPrimary)),
            ),
            const SizedBox(width: 12),
            Expanded(child: Text(label, style: TextStyle(fontSize: 13.5, color: AppTheme.textPrimary, height: 1.3))),
            Icon(Icons.chevron_right_rounded, size: 18, color: AppTheme.textTertiary),
          ]),
        ),
      ),
    );
  }
}

class _ActionsPanel extends StatelessWidget {
  final List<OverviewAction> actions;
  const _ActionsPanel({required this.actions});

  @override
  Widget build(BuildContext context) => _Frame(
        title: context.tr('Quick Actions'),
        child: LayoutBuilder(
          builder: (context, box) => Wrap(spacing: 8, runSpacing: 8, children: [
            for (final a in actions)
              SizedBox(
                width: (box.maxWidth - 8) / 2,
                child: OutlinedButton.icon(
                    onPressed: a.onTap,
                    icon: Icon(a.icon, size: 18),
                    label: Text(context.tr(a.label), maxLines: 1, overflow: TextOverflow.ellipsis)),
              ),
          ]),
        ),
      );
}
