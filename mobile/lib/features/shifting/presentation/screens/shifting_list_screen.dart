import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import 'package:ar_society_app/core/l10n/app_locale.dart';
import 'package:ar_society_app/core/layout/app_shell.dart' show isDesktopLayout;
import 'package:ar_society_app/core/motion/loading.dart';
import 'package:ar_society_app/core/router/app_router.dart';
import 'package:ar_society_app/core/api/api_client.dart' show friendlyErrorMessage;
import 'package:ar_society_app/features/auth/presentation/providers/auth_provider.dart';
import 'package:ar_society_app/features/shifting/data/shifting_api.dart';
import 'package:ar_society_app/features/shifting/presentation/widgets/shifting_widgets.dart';
import 'package:ar_society_app/shared/widgets/app_data_table.dart';
import 'package:ar_society_app/shared/widgets/app_form.dart' show AppPage;
import 'package:ar_society_app/shared/widgets/app_widgets.dart';

const _tabs = <(String, String)>[
  ('waiting', 'Waiting approval'),
  ('collect', 'To collect'),
  ('done', 'Payment received'),
  ('all', 'All'),
];

bool _inTab(String tab, Json r) => switch (tab) {
      'waiting' => r['status'] == 'submitted',
      'collect' => r['status'] == 'approved',
      'done' => r['status'] == 'paid' || r['status'] == 'collected_on_bill',
      _ => true,
    };

/// Shifting requests. [mine] is the resident's view of their own flats; otherwise the office's view of the society.
class ShiftingListScreen extends ConsumerStatefulWidget {
  final bool mine;
  final String? initialTab;
  const ShiftingListScreen({super.key, this.mine = false, this.initialTab});

  @override
  ConsumerState<ShiftingListScreen> createState() => _ShiftingListScreenState();
}

class _ShiftingListScreenState extends ConsumerState<ShiftingListScreen> {
  late String _tab = _tabs.any((t) => t.$1 == widget.initialTab) ? widget.initialTab! : 'all';
  String? _type;
  String _search = '';

  @override
  Widget build(BuildContext context) {
    final societyId = ref.watch(currentUserProvider)?.societyId ?? '';
    final meAsync = ref.watch(shiftingMeProvider);
    final me = meAsync.valueOrNull;
    final async = ref.watch(shiftingRequestsProvider(societyId));
    final desktop = isDesktopLayout(context);
    final flats = (me?['flats'] as List?) ?? const [];
    final configured = me?['configured'] as bool? ?? false;
    // A resident raises one only for a flat they own; the office for any flat.
    final canAdd = configured && (widget.mine ? flats.isNotEmpty : me?['can_create'] == true);

    Future<void> open(String path) async {
      await context.push(path);
      if (mounted) ref.invalidate(shiftingRequestsProvider(societyId));
    }

    final all = async.valueOrNull ?? const <Json>[];
    final rows = all.where((r) {
      if (!_inTab(_tab, r)) return false;
      if (_type != null && r['shifting_type'] != _type) return false;
      final q = _search.trim().toLowerCase();
      return q.isEmpty || '${r['flat']} ${r['request_number']} ${r['tenant_name']}'.toLowerCase().contains(q);
    }).toList();

    final toolbar = Wrap(spacing: 8, runSpacing: 8, crossAxisAlignment: WrapCrossAlignment.center, children: [
      for (final (key, label) in _tabs)
        AppFilterPill(
          key: ValueKey('shifting-tab-$key'),
          label: key == 'waiting' || key == 'collect'
              ? '${context.tr(label)} ${all.where((r) => _inTab(key, r)).length}'
              : context.tr(label),
          selected: _tab == key,
          onTap: () => setState(() => _tab = key),
        ),
      for (final (value, label) in const [('inward', 'Inward'), ('outward', 'Outward')])
        AppFilterPill(
          label: context.tr(label),
          selected: _type == value,
          onTap: () => setState(() => _type = _type == value ? null : value),
        ),
      if (!widget.mine)
        TableSearchField(
            hint: context.tr('Search flat, request or tenant'),
            width: desktop ? 280 : double.infinity,
            onChanged: (v) => setState(() => _search = v)),
    ]);

    final empty = AppEmptyState(
      icon: Icons.local_shipping_outlined,
      title: context.tr('No shifting requests'),
      subtitle: me != null && !configured
          ? context.tr('Ask an administrator to save the shifting amounts')
          : widget.mine && me != null && flats.isEmpty
              ? context.tr("Shifting requests are made by the flat's owner")
              : null,
    );

    String type(Json r) => context.tr(r['shifting_type'] == 'inward' ? 'Inward' : 'Outward');

    return AppPage(
      title: widget.mine ? 'Shifting' : 'Shifting Charges',
      actions: [
        if (!widget.mine && me?['can_view'] == true)
          AppBarTextAction(
              icon: Icons.summarize_outlined,
              label: context.tr('Register'),
              onPressed: () => open(AppRoutes.shiftingRegister)),
        if (!widget.mine && me?['can_configure'] == true)
          AppBarTextAction(
              icon: Icons.settings_outlined,
              label: context.tr('Settings'),
              onPressed: () => open(AppRoutes.shiftingSettings)),
        if (canAdd && desktop)
          HeaderActionButton(
              key: const ValueKey('shifting-new'),
              icon: Icons.add_rounded,
              label: context.tr('New request'),
              onPressed: () => open(AppRoutes.shiftingNew)),
      ],
      floatingActionButton: canAdd && !desktop
          ? FloatingActionButton.extended(
              key: const ValueKey('shifting-new'),
              onPressed: () => open(AppRoutes.shiftingNew),
              icon: const Icon(Icons.add_rounded),
              label: Text(context.tr('New request')))
          : null,
      body: RefreshIndicator(
        onRefresh: () async {
          ref.invalidate(shiftingMeProvider);
          ref.invalidate(shiftingRequestsProvider(societyId));
        },
        child: ListView(
          padding: const EdgeInsets.fromLTRB(16, 12, 16, 96),
          children: [
            if (me != null && !configured) ...[
              ShiftingNotice(
                context.tr('Shifting charges are not set up yet'),
                action: me['can_configure'] == true ? 'Settings' : null,
                onAction: () => open(AppRoutes.shiftingSettings),
              ),
              const SizedBox(height: 12),
            ],
            if (desktop)
              AppDataTable<Json>(
                toolbar: toolbar,
                rows: rows,
                loading: async.isLoading,
                error: async.hasError ? friendlyErrorMessage(async.error!) : null,
                onRetry: () => ref.invalidate(shiftingRequestsProvider(societyId)),
                empty: empty,
                onRowTap: (r) => open(AppRoutes.shiftingRequestPath('${r['id']}')),
                columns: [
                  AppDataColumn.text(context.tr('Request'), (r) => '${r['request_number']}', flex: 2, bold: true),
                  AppDataColumn.text(context.tr('Flat'), (r) => '${r['flat']}'),
                  AppDataColumn.text(context.tr('Type'), type),
                  AppDataColumn.text(context.tr('Tenant'), (r) => '${r['tenant_name']}', flex: 2),
                  AppDataColumn.text(context.tr('Shifting date'), (r) => shiftingDate(r['expected_date']),
                      sortKey: (r) => '${r['expected_date']}'),
                  AppDataColumn.text(context.tr('Amount'), (r) => shiftingAmount(r['amount']),
                      numeric: true, sortKey: (r) => num.tryParse('${r['amount']}')),
                  AppDataColumn(
                      label: context.tr('Status'), flex: 2, cell: (r) => ShiftingStatusPill('${r['status']}')),
                ],
              )
            else ...[
              toolbar,
              const SizedBox(height: 12),
              ...async.when(
                loading: () => [const SizedBox(height: 420, child: SkeletonList(padding: EdgeInsets.zero))],
                error: (e, _) => [
                  AppErrorState(
                      message: friendlyErrorMessage(e),
                      onRetry: () => ref.invalidate(shiftingRequestsProvider(societyId)))
                ],
                data: (_) => rows.isEmpty
                    ? [empty]
                    : [
                        for (final r in rows)
                          Card(
                            margin: const EdgeInsets.only(bottom: 10),
                            child: ListTile(
                              key: ValueKey('shifting-row-${r['id']}'),
                              onTap: () => open(AppRoutes.shiftingRequestPath('${r['id']}')),
                              title: Text('${r['flat']} · ${type(r)} · ${shiftingAmount(r['amount'])}'),
                              subtitle: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                                Text('${r['request_number']} · ${shiftingDate(r['expected_date'])}'),
                                Text('${r['tenant_name']}'),
                                const SizedBox(height: 4),
                                ShiftingStatusPill('${r['status']}'),
                              ]),
                              trailing: const Icon(Icons.chevron_right_rounded),
                            ),
                          ),
                      ],
              ),
            ],
          ],
        ),
      ),
    );
  }
}
