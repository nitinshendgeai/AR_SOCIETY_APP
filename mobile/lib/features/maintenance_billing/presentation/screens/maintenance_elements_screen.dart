import 'package:flutter/material.dart';
import 'package:ar_society_app/core/motion/loading.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:ar_society_app/core/router/app_router.dart';
import 'package:ar_society_app/core/api/api_client.dart';
import 'package:ar_society_app/core/l10n/app_locale.dart';
import 'package:ar_society_app/core/theme/app_theme.dart';
import 'package:ar_society_app/features/auth/presentation/providers/auth_provider.dart';
import 'package:ar_society_app/features/maintenance_billing/data/maintenance_billing_api.dart';
import 'package:ar_society_app/features/maintenance_billing/presentation/providers/maintenance_billing_providers.dart';
import 'package:ar_society_app/features/maintenance_billing/presentation/widgets/category_field.dart';
import 'package:ar_society_app/features/maintenance_billing/presentation/widgets/billing_sheet_frame.dart';
import 'package:ar_society_app/features/maintenance_billing/presentation/widgets/credit_ledger_field.dart';
import 'package:ar_society_app/features/maintenance_billing/presentation/widgets/head_sync_sheet.dart';
import 'package:ar_society_app/features/maintenance_billing/presentation/widgets/sheet_import_sheet.dart';
import 'package:ar_society_app/shared/widgets/app_widgets.dart';
import 'package:ar_society_app/core/layout/app_sheet.dart';
import 'package:ar_society_app/shared/widgets/app_data_table.dart';
import 'package:ar_society_app/core/layout/app_shell.dart' show isDesktopLayout;
import 'package:ar_society_app/shared/widgets/app_form.dart';

/// Admin/Committee master of maintenance elements — the kinds of charge
/// the society levies and how each is calculated by default. Starts with
/// the standard bye-law set; every element can be edited or switched off,
/// and custom ones added. Charge heads are created from these.
class MaintenanceElementsScreen extends ConsumerWidget {
  const MaintenanceElementsScreen({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final societyId = ref.watch(currentUserProvider)?.societyId;
    if (societyId == null) {
      return const Scaffold(body: Center(child: Text('No society context')));
    }
    final key = (societyId: societyId, includeInactive: true);
    final elementsAsync = ref.watch(maintenanceElementsProvider(key));

    void openSheet([MaintenanceElement? existing]) => showAppSheet(
          context: context,
          builder: (_) => _ElementSheet(societyId: societyId, existing: existing),
        );

    Future<void> applyLinks() async {
      final ok = await showDialog<bool>(
            context: context,
            builder: (ctx) => AlertDialog(
              title: const Text('Apply standard links?'),
              content: const Text(
                  'Links every standard expense ledger that has no link yet to the element it pays for (security, '
                  'housekeeping, lift, electricity, water, tax, insurance, lease rent, and the office and '
                  'administrative costs to Service Charges). Links you have already set are not changed.'),
              actions: [
                TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancel')),
                ElevatedButton(onPressed: () => Navigator.pop(ctx, true), child: const Text('Apply')),
              ],
            ),
          ) ==
          true;
      if (!ok || !context.mounted) return;
      try {
        final r = await ref.read(maintenanceBillingApiProvider).applyStandardLinks(societyId);
        ref.invalidate(maintenanceElementsProvider((societyId: societyId, includeInactive: true)));
        ref.invalidate(maintenanceElementsProvider((societyId: societyId, includeInactive: false)));
        if (context.mounted) {
          AppToast.success(
              context,
              r.linked.isEmpty
                  ? 'Nothing to link — ${r.alreadyLinked} standard ledgers are already linked'
                  : '${r.linked.length} ledgers linked to their elements');
        }
      } catch (e) {
        if (context.mounted) showErrorToast(context, e);
      }
    }

    final desktop = isDesktopLayout(context);
    return AppPage(
      title: 'Maintenance Elements',
      actions: [
        AppBarTextAction(
          onPressed: () => showSheetImportSheet(context, societyId),
          icon: Icons.upload_file_rounded,
          label: 'Import sheet',
        ),
        AppBarTextAction(
          onPressed: () => showHeadSyncSheet(context, societyId),
          icon: Icons.sync_rounded,
          label: 'Update charge heads',
        ),
        AppBarTextAction(
          onPressed: applyLinks,
          icon: Icons.link_rounded,
          label: 'Apply standard links',
        ),
        AppBarTextAction(
          onPressed: () => context.push(AppRoutes.accountsExpenseNew),
          icon: Icons.shopping_bag_outlined,
          label: 'Add expense',
        ),
        AppBarTextAction(
          onPressed: () => context.push(AppRoutes.accountsExpenses),
          icon: Icons.pie_chart_outline_rounded,
          label: 'Spend by element',
        ),
        if (desktop) HeaderActionButton(icon: Icons.add_rounded, label: 'Add Element', onPressed: openSheet),
      ],
      floatingActionButton: desktop
          ? null
          : FloatingActionButton.extended(
              onPressed: openSheet,
              icon: const Icon(Icons.add_rounded),
              label: const Text('Add Element'),
            ),
      body: RefreshIndicator(
        onRefresh: () async => ref.invalidate(maintenanceElementsProvider(key)),
        child: elementsAsync.when(
          loading: () => const AppLoader(),
          error: (e, _) => AppErrorState(message: friendlyErrorMessage(e), onRetry: () => ref.invalidate(maintenanceElementsProvider(key))),
          data: (elements) {
            final active = elements.where((e) => e.isActive).toList();
            final inactive = elements.where((e) => !e.isActive).toList();
            return ListView(
              padding: const EdgeInsets.fromLTRB(16, 16, 16, 96),
              children: [
                Text(
                  'The kinds of charge your society can bill, and how each is worked out by default. '
                  'Charge heads are created from these — edit a default here and new charge heads '
                  'pick it up; existing ones keep their own settings.',
                  style: TextStyle(fontSize: 12, color: AppTheme.textSecondary),
                ),
                const SizedBox(height: 12),
                if (desktop)
                  AppDataTable<MaintenanceElement>(
                    rows: elements,
                    pageSize: 50,
                    onRowTap: openSheet,
                    columns: [
                      AppDataColumn(
                        label: 'Element',
                        flex: 3,
                        sortKey: (e) => e.name.toLowerCase(),
                        cell: (e) => Row(children: [
                          Flexible(
                            child: Text(e.name,
                                overflow: TextOverflow.ellipsis,
                                style: const TextStyle(fontSize: 13.5, fontWeight: FontWeight.w600)),
                          ),
                          if (!e.isSystem) _Tag('Custom', AppTheme.primary),
                        ]),
                      ),
                      AppDataColumn.text('Default calculation', (e) => e.rateLabel, flex: 4),
                      AppDataColumn(
                        label: 'Billing',
                        flex: 4,
                        sortKey: (e) => e.billingStatus,
                        cell: (e) => _BillingMark(element: e),
                      ),
                      AppDataColumn.text('Bye-law', (e) => e.byeLawRef ?? '—', flex: 2),
                      AppDataColumn(
                        label: 'Type',
                        sortKey: (e) => e.isServiceCharge ? 0 : 1,
                        cell: (e) => e.isServiceCharge
                            ? StatusPill('Service', AppTheme.success)
                            : Text('—', style: TextStyle(color: AppTheme.textSecondary)),
                      ),
                      AppDataColumn(
                        label: 'Status',
                        width: 120,
                        sortKey: (e) => e.isActive ? 0 : 1,
                        cell: (e) => e.isActive
                            ? StatusPill('Active', AppTheme.success)
                            : StatusPill('Switched off', AppTheme.textSecondary),
                      ),
                    ],
                  )
                else ...[
                  for (final e in active) _ElementTile(element: e, onTap: () => openSheet(e)),
                  if (inactive.isNotEmpty) ...[
                    Padding(
                      padding: EdgeInsets.fromLTRB(4, 16, 0, 8),
                      child: Text('Switched off',
                          style: TextStyle(fontSize: 13, fontWeight: FontWeight.w700, color: AppTheme.textSecondary)),
                    ),
                    for (final e in inactive) _ElementTile(element: e, onTap: () => openSheet(e)),
                  ],
                ],
              ],
            );
          },
        ),
      ),
    );
  }
}

class _ElementTile extends StatelessWidget {
  final MaintenanceElement element;
  final VoidCallback onTap;
  const _ElementTile({required this.element, required this.onTap});

  @override
  Widget build(BuildContext context) {
    final e = element;
    return Opacity(
      opacity: e.isActive ? 1 : 0.55,
      child: Card(
        margin: const EdgeInsets.only(bottom: 10),
        child: ListTile(
          onTap: onTap,
          title: Row(children: [
            Expanded(child: Text(e.name, style: const TextStyle(fontWeight: FontWeight.w600))),
            if (!e.isSystem) _Tag('Custom', AppTheme.primary),
            if (e.isServiceCharge) _Tag('Service', AppTheme.success),
          ]),
          subtitle: Text(
            [e.rateLabel, if (e.byeLawRef != null) e.byeLawRef!].join('\n'),
            style: const TextStyle(fontSize: 12),
          ),
          isThreeLine: e.byeLawRef != null,
          trailing: _BillingMark(element: e, compact: true),
        ),
      ),
    );
  }
}

/// Marks whether this element's charge head bills what the element says. Hover (or long-press) for the reason.
class _BillingMark extends StatelessWidget {
  final MaintenanceElement element;
  final bool compact;
  const _BillingMark({required this.element, this.compact = false});

  (String, Color) get _look => switch (element.billingStatus) {
        'differs' => ('Differs from billing', AppTheme.warning),
        'actual_expenses' => ('Actual expenses', AppTheme.primary),
        'parking_form' => ('Parking form', AppTheme.primary),
        'no_default' => ('Own amount', AppTheme.textSecondary),
        'no_head' => ('No charge head', AppTheme.textSecondary),
        _ => ('Matches billing', AppTheme.success),
      };

  @override
  Widget build(BuildContext context) {
    final (label, color) = _look;
    final differs = element.billingStatus == 'differs';
    final pill = StatusPill(label, color);
    return Tooltip(
      message: element.billingNote,
      child: compact || !differs
          ? pill
          : Column(crossAxisAlignment: CrossAxisAlignment.start, mainAxisSize: MainAxisSize.min, children: [
              pill,
              const SizedBox(height: 2),
              Text(element.billingNote,
                  maxLines: 2, overflow: TextOverflow.ellipsis,
                  style: TextStyle(fontSize: 11, color: AppTheme.textSecondary)),
            ]),
    );
  }
}

class _Tag extends StatelessWidget {
  final String label;
  final Color color;
  const _Tag(this.label, this.color);

  @override
  Widget build(BuildContext context) => Container(
        margin: const EdgeInsets.only(left: 6),
        padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 2),
        decoration: BoxDecoration(color: color.withOpacity(0.12), borderRadius: BorderRadius.circular(AppTheme.radiusS)),
        child: Text(label, style: TextStyle(fontSize: 10, fontWeight: FontWeight.w600, color: color)),
      );
}

class _ElementSheet extends ConsumerStatefulWidget {
  final String societyId;
  final MaintenanceElement? existing;
  const _ElementSheet({required this.societyId, this.existing});

  @override
  ConsumerState<_ElementSheet> createState() => _ElementSheetState();
}

class _ElementSheetState extends ConsumerState<_ElementSheet> {
  final _formKey = GlobalKey<FormState>();
  late final _nameCtrl = TextEditingController(text: widget.existing?.name ?? '');
  late final _amountCtrl = TextEditingController(text: widget.existing?.defaultAmount ?? '');
  late final _refCtrl = TextEditingController(text: widget.existing?.byeLawRef ?? '');
  late final _descCtrl = TextEditingController(text: widget.existing?.description ?? '');
  late String _category = widget.existing?.category ?? 'other';
  late String? _categoryId = widget.existing?.categoryId;
  late String _basis = widget.existing?.defaultBasis ?? 'fixed';
  late bool _service = widget.existing?.isServiceCharge ?? false;
  late bool _gst = widget.existing?.gstApplicable ?? true;
  late bool _active = widget.existing?.isActive ?? true;
  late bool? _isFund = widget.existing?.isFundContribution;
  late String? _ledger = widget.existing?.creditLedgerId;
  bool _saving = false;

  bool get _editing => widget.existing != null;

  @override
  void dispose() {
    for (final c in [_nameCtrl, _amountCtrl, _refCtrl, _descCtrl]) {
      c.dispose();
    }
    super.dispose();
  }

  String? _optional(String v) => v.trim().isEmpty ? null : v.trim();

  Future<void> _save() async {
    if (!_formKey.currentState!.validate()) return;
    setState(() => _saving = true);
    final fields = <String, dynamic>{
      'name': _nameCtrl.text.trim(),
      'category': _category,
      'category_id': _categoryId,
      'default_basis': _basis,
      'default_amount': _optional(_amountCtrl.text),
      'is_service_charge': _service,
      'gst_applicable': _gst,
      'bye_law_ref': _optional(_refCtrl.text),
      'description': _optional(_descCtrl.text),
      if (_editing) 'is_active': _active,
      // only when changed: an accounting choice only an admin or committee member may make
      if (_isFund != widget.existing?.isFundContribution) 'is_fund_contribution': _isFund,
      if (_ledger != widget.existing?.creditLedgerId) 'credit_ledger_id': _ledger,
    };
    try {
      final api = ref.read(maintenanceBillingApiProvider);
      if (_editing) {
        await api.updateElement(widget.existing!.id, fields);
      } else {
        await api.createElement(widget.societyId, fields);
      }
      ref.invalidate(maintenanceElementsProvider((societyId: widget.societyId, includeInactive: true)));
      ref.invalidate(maintenanceElementsProvider((societyId: widget.societyId, includeInactive: false)));
      if (mounted) {
        AppToast.success(context, _editing ? 'Element updated' : 'Element added');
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
    return BillingSheetFrame(
      title: _editing ? 'Edit Element' : 'Add Element',
      child: Form(
        key: _formKey,
        child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          FormFieldBox(label: 'Name', required: true, child: TextFormField(
            controller: _nameCtrl,
            decoration: const InputDecoration(hintText: 'e.g. Festival Fund'),
            validator: (v) => (v == null || v.trim().isEmpty) ? 'Required' : null,
          )),
          const SizedBox(height: 14),
          CategoryField(
            societyId: widget.societyId,
            category: _category,
            categoryId: _categoryId,
            onChanged: (category, id) => setState(() {
              _category = category;
              _categoryId = id;
            }),
          ),
          const SizedBox(height: 14),
          FormFieldBox(label: 'Default calculation', child: DropdownButtonFormField<String>(
            initialValue: _basis,
            isExpanded: true,
            decoration: const InputDecoration(),
            items: [for (final b in kChargeBases) DropdownMenuItem(value: b.$1, child: Text(b.$2))],
            onChanged: (v) => setState(() => _basis = v ?? _basis),
          )),
          const SizedBox(height: 6),
          Text(chargeBasisHint(_basis), style: TextStyle(fontSize: 12, color: AppTheme.textSecondary)),
          const SizedBox(height: 14),
          FormFieldBox(label: 'Default ${chargeAmountFieldLabel(_basis).toLowerCase()}', child: TextFormField(
            controller: _amountCtrl,
            keyboardType: const TextInputType.numberWithOptions(decimal: true),
            decoration: InputDecoration(
              helperText: 'Optional — leave blank if each society decides it',
            ),
            validator: (v) {
              if (v == null || v.trim().isEmpty) return null;
              final n = double.tryParse(v.trim());
              return (n == null || n < 0) ? 'Enter a valid amount' : null;
            },
          )),
          const SizedBox(height: 4),
          FormFieldBox(
            label: 'Money collected is',
            helper: 'Set by an admin or committee member',
            child: DropdownButtonFormField<bool?>(
              key: const ValueKey('element-fund'),
              initialValue: _isFund,
              isExpanded: true,
              decoration: const InputDecoration(),
              items: [
                DropdownMenuItem<bool?>(value: null, child: Text(context.tr('Not specified'))),
                DropdownMenuItem<bool?>(value: true, child: Text(context.tr('A fund contribution'))),
                DropdownMenuItem<bool?>(value: false, child: Text(context.tr('Operating income'))),
              ],
              onChanged: (v) => setState(() {
                if (v != _isFund) _ledger = null;
                _isFund = v;
              }),
            ),
          ),
          const SizedBox(height: 14),
          CreditLedgerField(
            societyId: widget.societyId,
            value: _ledger,
            kind: _isFund == null ? null : (_isFund! ? 'fund' : 'income'),
            helper: 'Optional for the standard elements',
            onChanged: (v) => setState(() => _ledger = v),
          ),
          const SizedBox(height: 4),
          SwitchListTile(
            contentPadding: EdgeInsets.zero,
            title: const Text('Service charge'),
            subtitle: const Text('Counts towards non-occupancy charges'),
            value: _service,
            onChanged: (v) => setState(() => _service = v),
          ),
          SwitchListTile(
            contentPadding: EdgeInsets.zero,
            title: const Text('GST applicable'),
            value: _gst,
            onChanged: (v) => setState(() => _gst = v),
          ),
          FormFieldBox(label: 'Bye-law reference', child: TextFormField(
            controller: _refCtrl,
            decoration: const InputDecoration(hintText: 'e.g. Bye-law 67(a)(iii)'),
          )),
          const SizedBox(height: 14),
          FormFieldBox(label: 'Description', child: TextFormField(
            controller: _descCtrl,
            maxLines: 3,
            decoration: const InputDecoration(),
          )),
          if (_editing) ...[
            const SizedBox(height: 4),
            SwitchListTile(
              contentPadding: EdgeInsets.zero,
              title: const Text('Active'),
              subtitle: const Text('Switched-off elements can\'t be used for new charge heads'),
              value: _active,
              onChanged: (v) => setState(() => _active = v),
            ),
          ],
          const SizedBox(height: 20),
          ElevatedButton(
            onPressed: _saving ? null : _save,
            child: _saving
                ? const SizedBox(width: 20, height: 20, child: CircularProgressIndicator(strokeWidth: 2))
                : Text(_editing ? 'Save Changes' : 'Add Element'),
          ),
        ]),
      ),
    );
  }
}
