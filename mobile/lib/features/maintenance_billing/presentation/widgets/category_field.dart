import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:ar_society_app/core/l10n/app_locale.dart';
import 'package:ar_society_app/core/layout/app_sheet.dart';
import 'package:ar_society_app/core/theme/app_theme.dart';
import 'package:ar_society_app/features/maintenance_billing/data/maintenance_billing_api.dart';
import 'package:ar_society_app/features/maintenance_billing/presentation/providers/maintenance_billing_providers.dart';
import 'package:ar_society_app/shared/widgets/app_form.dart';
import 'package:ar_society_app/shared/widgets/app_widgets.dart';

const _add = '+add';
const _own = 'own:';

/// An element's category or a charge head's type: the built-in ones, then the society's own, then "Add category".
class CategoryField extends ConsumerStatefulWidget {
  final String societyId;
  final String category;
  final String? categoryId;
  final void Function(String category, String? categoryId) onChanged;
  final String label;
  const CategoryField(
      {super.key,
      required this.societyId,
      required this.category,
      this.categoryId,
      required this.onChanged,
      this.label = 'Category (for reports)'});

  @override
  ConsumerState<CategoryField> createState() => _CategoryFieldState();
}

class _CategoryFieldState extends ConsumerState<CategoryField> {
  int _asked = 0;       // bumped when "Add category" is picked, so the dropdown goes back to the real choice

  String get societyId => widget.societyId;
  String? get categoryId => widget.categoryId;
  String get category => widget.category;

  Future<void> _create() async {
    final made = await showAppSheet<MaintenanceCategory>(
        context: context, builder: (_) => _NewCategorySheet(societyId: societyId));
    if (made == null) return;
    ref.invalidate(maintenanceCategoriesProvider(societyId));
    widget.onChanged(made.behavesLike, made.id);
  }

  @override
  Widget build(BuildContext context) {
    final all = ref.watch(maintenanceCategoriesProvider(societyId)).valueOrNull ?? const <MaintenanceCategory>[];
    final offered = [for (final c in all) if (c.isActive || c.id == categoryId) c];
    // Until the list has loaded (or if it cannot be), an element in an own category shows what it behaves like.
    final value = categoryId != null && offered.any((c) => c.id == categoryId) ? '$_own$categoryId' : category;
    return Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
      FormFieldBox(
        label: widget.label,
        child: DropdownButtonFormField<String>(
          // Rebuilt when the choice or the list changes, so a category just added shows as chosen.
          key: ValueKey('category-$value-${offered.length}-$_asked'),
          initialValue: value,
          isExpanded: true,
          decoration: const InputDecoration(),
          items: [
            for (final t in kChargeTypes) DropdownMenuItem(value: t.$1, child: Text(t.$2)),
            for (final c in offered) DropdownMenuItem(value: '$_own${c.id}', child: Text(c.name)),
            DropdownMenuItem(value: _add, child: Text(context.tr('+ Add category'))),
          ],
          onChanged: (v) {
            if (v == null) return;
            if (v == _add) {
              setState(() => _asked++);
              _create();
            } else if (v.startsWith(_own)) {
              final c = offered.firstWhere((c) => '$_own${c.id}' == v);
              widget.onChanged(c.behavesLike, c.id);
            } else {
              widget.onChanged(v, null);
            }
          },
        ),
      ),
      if (all.isNotEmpty)
        TextButton(
          onPressed: () => showAppSheet<void>(context: context, builder: (_) => _ManageCategoriesSheet(societyId)),
          child: Text(context.tr('Manage my categories')),
        ),
    ]);
  }
}

class _NewCategorySheet extends ConsumerStatefulWidget {
  final String societyId;
  const _NewCategorySheet({required this.societyId});

  @override
  ConsumerState<_NewCategorySheet> createState() => _NewCategorySheetState();
}

class _NewCategorySheetState extends ConsumerState<_NewCategorySheet> {
  final _name = TextEditingController();
  String _like = 'maintenance';
  bool _saving = false;

  @override
  void dispose() {
    _name.dispose();
    super.dispose();
  }

  Future<void> _save() async {
    if (_name.text.trim().isEmpty) {
      AppToast.error(context, context.tr('Enter a name'));
      return;
    }
    setState(() => _saving = true);
    try {
      final made = await ref.read(maintenanceBillingApiProvider).createCategory(widget.societyId, _name.text.trim(), _like);
      if (mounted) Navigator.pop(context, made);
    } catch (e) {
      if (mounted) {
        setState(() => _saving = false);
        showErrorToast(context, e);
      }
    }
  }

  @override
  Widget build(BuildContext context) => AppSheetFrame(
        title: context.tr('Add category'),
        child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          FormFieldBox(
              label: 'Name',
              required: true,
              child: TextField(key: const Key('category-name'), controller: _name, autofocus: true, maxLength: 100)),
          const SizedBox(height: 10),
          FormFieldBox(
            label: 'Behaves like',
            child: DropdownButtonFormField<String>(
              initialValue: _like,
              isExpanded: true,
              items: [for (final t in kChargeTypes) DropdownMenuItem(value: t.$1, child: Text(t.$2))],
              onChanged: (v) => setState(() => _like = v ?? _like),
            ),
          ),
          const SizedBox(height: 6),
          Text(context.tr('Bills and accounts treat it the same way. This cannot be changed later.'),
              style: TextStyle(fontSize: 12, color: AppTheme.textSecondary)),
          const SizedBox(height: 16),
          FilledButton(onPressed: _saving ? null : _save, child: Text(context.tr('Add category'))),
        ]),
      );
}

/// Rename the society's own categories, or switch off ones no longer wanted.
class _ManageCategoriesSheet extends ConsumerWidget {
  final String societyId;
  const _ManageCategoriesSheet(this.societyId);

  Future<void> _change(BuildContext context, WidgetRef ref, String id, Map<String, dynamic> changes) async {
    try {
      await ref.read(maintenanceBillingApiProvider).updateCategory(id, changes);
      ref.invalidate(maintenanceCategoriesProvider(societyId));
    } catch (e) {
      if (context.mounted) showErrorToast(context, e);
    }
  }

  Future<void> _rename(BuildContext context, WidgetRef ref, MaintenanceCategory c) async {
    var name = c.name;
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: Text(ctx.tr('Rename category')),
        content: TextFormField(initialValue: c.name, autofocus: true, maxLength: 100, onChanged: (v) => name = v),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx, false), child: Text(ctx.tr('Cancel'))),
          FilledButton(onPressed: () => Navigator.pop(ctx, true), child: Text(ctx.tr('Save'))),
        ],
      ),
    );
    if (ok == true && context.mounted && name.trim().isNotEmpty) await _change(context, ref, c.id, {'name': name.trim()});
  }

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final all = ref.watch(maintenanceCategoriesProvider(societyId)).valueOrNull ?? const <MaintenanceCategory>[];
    return AppSheetFrame(
      title: context.tr('My categories'),
      scrollBody: false,
      child: ListView(shrinkWrap: true, children: [
        for (final c in all)
          ListTile(
            title: Text(c.name),
            subtitle: Text('${context.tr('Behaves like')} ${chargeTypeLabel(c.behavesLike)}'),
            onTap: () => _rename(context, ref, c),
            trailing: Switch(value: c.isActive, onChanged: (v) => _change(context, ref, c.id, {'is_active': v})),
          ),
      ]),
    );
  }
}
