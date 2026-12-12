import 'package:flutter/material.dart';
import 'package:ar_society_app/core/motion/loading.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:ar_society_app/core/api/api_client.dart';
import 'package:ar_society_app/core/layout/app_shell.dart' show isDesktopLayout;
import 'package:ar_society_app/shared/widgets/app_data_table.dart' show HeaderActionButton;
import 'package:ar_society_app/core/theme/app_theme.dart';
import 'package:ar_society_app/features/auth/presentation/providers/auth_provider.dart';
import 'package:ar_society_app/features/staff/data/daily_checklist_api.dart';
import 'package:ar_society_app/features/staff/presentation/screens/daily_checklist_report_screen.dart';
import 'package:ar_society_app/features/staff/domain/entities/staff_entities.dart';
import 'package:ar_society_app/features/staff/presentation/providers/staff_providers.dart';
import 'package:ar_society_app/features/staff/presentation/widgets/duty_sheet_actions.dart';
import 'package:ar_society_app/features/staff/presentation/widgets/standard_checklists_sheet.dart';
import 'package:ar_society_app/features/staff/presentation/widgets/staff_widgets.dart' show EmptyState;
import 'package:ar_society_app/shared/widgets/app_form.dart';

const kStaffDepartments = [
  ('security',     'Security'),
  ('housekeeping', 'Housekeeping'),
  ('technical',    'Technical'),
  ('gym',          'Gym'),
  ('maintenance',  'Maintenance'),
  ('electrical',   'Electrical'),
  ('plumbing',     'Plumbing'),
  ('gardening',    'Gardening'),
  ('amenities',    'Amenities'),
  ('admin',        'Administration'),
];

String departmentLabel(String value) =>
    kStaffDepartments.firstWhere((d) => d.$1 == value, orElse: () => (value, value)).$2;

/// Admin/Committee screen to define reusable, department-scoped duty
/// checklists (e.g. "Security Gate Round", "Room Turnover"). Assigning a
/// duty from one of these templates snapshots its items onto that duty —
/// see duty_assign_screen.dart and StaffService.assign_duty() on the
/// backend.
class ChecklistTemplatesScreen extends ConsumerStatefulWidget {
  const ChecklistTemplatesScreen({super.key});

  @override
  ConsumerState<ChecklistTemplatesScreen> createState() => _ChecklistTemplatesScreenState();
}

class _ChecklistTemplatesScreenState extends ConsumerState<ChecklistTemplatesScreen> {
  String? _departmentFilter;

  @override
  Widget build(BuildContext context) {
    final societyId = ref.watch(currentUserProvider)?.societyId;
    if (societyId == null) {
      return const Scaffold(body: Center(child: Text('No society context')));
    }
    final templatesAsync = ref.watch(checklistTemplatesProvider(societyId));
    final desktop = isDesktopLayout(context);

    return AppPage(
      title: 'Checklist Templates',
      actions: [
          IconButton(
            key: const Key('standard-checklists'),
            icon: const Icon(Icons.library_add_outlined),
            tooltip: 'Add standard checklists (plumber, electrician)',
            onPressed: () => showStandardChecklistsSheet(context, societyId),
          ),
          IconButton(
            icon: const Icon(Icons.refresh_rounded),
            onPressed: () => ref.read(checklistTemplatesProvider(societyId).notifier).refresh(),
          ),
          if (desktop)
            HeaderActionButton(
              icon: Icons.add_rounded,
              label: 'New Template',
              onPressed: () => _openEditor(context, societyId: societyId),
            ),
        ],
      floatingActionButton: desktop
          ? null
          : FloatingActionButton.extended(
              onPressed: () => _openEditor(context, societyId: societyId),
              icon: const Icon(Icons.add_rounded),
              label: const Text('New Template'),
            ),
      body: Column(
        children: [
          SizedBox(
            height: 48,
            child: ListView(
              scrollDirection: Axis.horizontal,
              padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 6),
              children: [
                _FilterChip(label: 'All', selected: _departmentFilter == null,
                    onTap: () => setState(() => _departmentFilter = null)),
                for (final d in kStaffDepartments)
                  Padding(
                    padding: const EdgeInsets.only(left: 8),
                    child: _FilterChip(
                      label: d.$2, selected: _departmentFilter == d.$1,
                      onTap: () => setState(() => _departmentFilter = d.$1),
                    ),
                  ),
              ],
            ),
          ),
          Expanded(
            child: templatesAsync.when(
              loading: () => const AppLoader(),
              error: (e, _) => Center(
                  child: Text(friendlyErrorMessage(e), style: TextStyle(color: AppTheme.error))),
              data: (templates) {
                final filtered = _departmentFilter == null
                    ? templates
                    : templates.where((t) => t.department == _departmentFilter).toList();
                if (filtered.isEmpty) {
                  return Column(mainAxisAlignment: MainAxisAlignment.center, children: [
                    const EmptyState(
                      icon: Icons.checklist_rtl_rounded,
                      title: 'No checklist templates yet',
                      subtitle: 'Tap "New Template" to create one, or start from a ready-made round',
                    ),
                    const SizedBox(height: 12),
                    OutlinedButton.icon(
                      key: const Key('standard-checklists-empty'),
                      onPressed: () => showStandardChecklistsSheet(context, societyId),
                      icon: const Icon(Icons.library_add_outlined),
                      label: const Text('Add plumber / electrician checklists'),
                    ),
                  ]);
                }
                return ListView.builder(
                  padding: const EdgeInsets.fromLTRB(16, 8, 16, 88),
                  itemCount: filtered.length,
                  itemBuilder: (_, i) => _TemplateCard(
                    template: filtered[i],
                    onEdit: () => _openEditor(context, societyId: societyId, existing: filtered[i]),
                    onDelete: () => _confirmDelete(context, societyId: societyId, template: filtered[i]),
                    onPrint: (floors) => deliverSheet(
                      context,
                      ref.read(staffRepositoryProvider).templateSheetPdf(filtered[i].id, floors: floors),
                      'checklist-${filtered[i].name.toLowerCase().replaceAll(RegExp(r'[^a-z0-9]+'), '-')}'
                      '${floors ? '-floors' : ''}.pdf',
                    ),
                  ),
                );
              },
            ),
          ),
        ],
      ),
    );
  }

  Future<void> _confirmDelete(BuildContext context,
      {required String societyId, required ChecklistTemplateEntity template}) async {
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('Delete Template?'),
        content: Text('Permanently delete "${template.name}"? Duties already using it keep their checklist.'),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancel')),
          ElevatedButton(
            style: ElevatedButton.styleFrom(backgroundColor: AppTheme.error),
            onPressed: () => Navigator.pop(ctx, true),
            child: const Text('Delete'),
          ),
        ],
      ),
    );
    if (ok == true) {
      try {
        await ref.read(checklistTemplatesProvider(societyId).notifier).delete(template.id);
      } catch (e) {
        if (context.mounted) {
          ScaffoldMessenger.of(context).showSnackBar(
              SnackBar(content: Text(friendlyErrorMessage(e)), backgroundColor: AppTheme.error));
        }
      }
    }
  }

  void _openEditor(BuildContext context,
      {required String societyId, ChecklistTemplateEntity? existing}) {
    Navigator.push(context, MaterialPageRoute(
      builder: (_) => _TemplateEditorScreen(societyId: societyId, existing: existing),
    ));
  }
}

class _FilterChip extends StatelessWidget {
  final String label;
  final bool selected;
  final VoidCallback onTap;
  const _FilterChip({required this.label, required this.selected, required this.onTap});

  @override
  Widget build(BuildContext context) {
    return ChoiceChip(
      label: Text(label, style: const TextStyle(fontSize: 12)),
      selected: selected,
      onSelected: (_) => onTap(),
      selectedColor: AppTheme.primary.withOpacity(0.15),
      labelStyle: TextStyle(color: selected ? AppTheme.primary : AppTheme.textSecondary),
    );
  }
}

class _TemplateCard extends StatelessWidget {
  final ChecklistTemplateEntity template;
  final VoidCallback onEdit;
  final VoidCallback onDelete;
  final void Function(bool floors) onPrint;
  const _TemplateCard({
    required this.template, required this.onEdit, required this.onDelete, required this.onPrint,
  });

  @override
  Widget build(BuildContext context) {
    return Card(
      margin: const EdgeInsets.only(bottom: 12),
      child: ExpansionTile(
        title: Text(template.name, style: const TextStyle(fontWeight: FontWeight.w600)),
        subtitle: Text('${departmentLabel(template.department)} · ${checklistScopeLabel(template.scope)} · ${template.items.length} item(s)'),
        trailing: Row(mainAxisSize: MainAxisSize.min, children: [
          PopupMenuButton<bool>(
            icon: const Icon(Icons.print_outlined),
            tooltip: 'Print blank sheet',
            onSelected: onPrint,
            itemBuilder: (_) => const [
              PopupMenuItem(value: false, child: Text('Blank checklist sheet')),
              PopupMenuItem(value: true, child: Text('Blank floor-wise sheet (every floor a row)')),
            ],
          ),
          if (template.isDaily)
            IconButton(
              key: Key('who-ticked-${template.id}'),
              icon: const Icon(Icons.fact_check_outlined),
              tooltip: 'Who ticked it',
              onPressed: () => Navigator.of(context).push(MaterialPageRoute(
                  builder: (_) => DailyChecklistReportScreen(templateId: template.id, name: template.name))),
            ),
          IconButton(icon: const Icon(Icons.edit_outlined), onPressed: onEdit),
          IconButton(icon: Icon(Icons.delete_outline, color: AppTheme.error), onPressed: onDelete),
        ]),
        children: [
          for (final item in template.items)
            ListTile(
              dense: true,
              leading: Icon(item.isRequired ? Icons.check_box_outlined : Icons.check_box_outline_blank,
                  size: 18, color: AppTheme.textSecondary),
              title: Text(item.title, style: const TextStyle(fontSize: 13)),
              subtitle: item.description != null ? Text(item.description!) : null,
            ),
        ],
      ),
    );
  }
}

class _TemplateEditorScreen extends ConsumerStatefulWidget {
  final String societyId;
  final ChecklistTemplateEntity? existing;
  const _TemplateEditorScreen({required this.societyId, this.existing});

  @override
  ConsumerState<_TemplateEditorScreen> createState() => _TemplateEditorScreenState();
}

class _ItemDraft {
  final TextEditingController titleCtrl;
  bool isRequired;
  _ItemDraft({String title = '', this.isRequired = true}) : titleCtrl = TextEditingController(text: title);
}

class _TemplateEditorScreenState extends ConsumerState<_TemplateEditorScreen> {
  late final TextEditingController _nameCtrl;
  late final TextEditingController _descCtrl;
  late String _department;
  late String _scope;
  final List<_ItemDraft> _items = [];
  bool _saving = false;
  // A daily checklist: the roles it is for (loaded once the editor opens).
  final Set<String> _roleIds = {};
  List<RoleChoice> _roleChoices = const [];

  @override
  void initState() {
    super.initState();
    final e = widget.existing;
    _nameCtrl = TextEditingController(text: e?.name ?? '');
    _descCtrl = TextEditingController(text: e?.description ?? '');
    _department = e?.department ?? kStaffDepartments.first.$1;
    _scope = e?.scope ?? 'duty';
    if (e != null && e.items.isNotEmpty) {
      _items.addAll(e.items.map((i) => _ItemDraft(title: i.title, isRequired: i.isRequired)));
    } else {
      _items.add(_ItemDraft());
    }
    _loadRoles();
  }

  Future<void> _loadRoles() async {
    try {
      final api = ref.read(dailyChecklistApiProvider);
      final choices = await api.assignableRoles(widget.societyId);
      final chosen = widget.existing != null && _scope == 'daily' ? await api.rolesOf(widget.existing!.id) : <String>{};
      if (!mounted) return;
      setState(() { _roleChoices = choices; _roleIds.addAll(chosen); });
    } catch (_) {/* the picker stays empty; saving a daily checklist then says to choose roles */}
  }

  @override
  void dispose() {
    _nameCtrl.dispose();
    _descCtrl.dispose();
    for (final i in _items) { i.titleCtrl.dispose(); }
    super.dispose();
  }

  Future<void> _save() async {
    final name = _nameCtrl.text.trim();
    final items = _items
        .where((i) => i.titleCtrl.text.trim().isNotEmpty)
        .toList();
    if (name.isEmpty || items.isEmpty) {
      ScaffoldMessenger.of(context).showSnackBar(SnackBar(
        content: Text('Name and at least one checklist item are required'),
        backgroundColor: AppTheme.error,
      ));
      return;
    }

    if (_scope == 'daily' && _roleIds.isEmpty) {
      ScaffoldMessenger.of(context).showSnackBar(SnackBar(
        content: Text('Choose at least one role this daily checklist is for'),
        backgroundColor: AppTheme.error,
      ));
      return;
    }

    setState(() => _saving = true);
    final itemPayload = [
      for (var i = 0; i < items.length; i++)
        {'title': items[i].titleCtrl.text.trim(), 'sequence': i, 'is_required': items[i].isRequired},
    ];
    try {
      final notifier = ref.read(checklistTemplatesProvider(widget.societyId).notifier);
      String templateId;
      if (widget.existing == null) {
        templateId = await notifier.create(
          department: _department, name: name, scope: _scope,
          description: _descCtrl.text.trim().isEmpty ? null : _descCtrl.text.trim(),
          items: itemPayload,
        );
      } else {
        await notifier.updateTemplate(
          widget.existing!.id, name: name, department: _department, scope: _scope,
          description: _descCtrl.text.trim().isEmpty ? null : _descCtrl.text.trim(),
          items: itemPayload,
        );
        templateId = widget.existing!.id;
      }
      if (_scope == 'daily') {
        await ref.read(dailyChecklistApiProvider).setRoles(templateId, _roleIds);
        ref.invalidate(myDailyChecklistsProvider);
      }
      if (mounted) Navigator.pop(context);
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
            SnackBar(content: Text(friendlyErrorMessage(e)), backgroundColor: AppTheme.error));
      }
    } finally {
      if (mounted) setState(() => _saving = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    return AppPage(
      title: widget.existing == null ? 'New Template' : 'Edit Template',
      body: ListView(
        padding: const EdgeInsets.all(20),
        children: [
          if (_scope != 'daily') FormFieldBox(label: 'Department', required: true, child: DropdownButtonFormField<String>(
            value: _department,
            decoration: const InputDecoration(),
            items: [for (final d in kStaffDepartments) DropdownMenuItem(value: d.$1, child: Text(d.$2))],
            onChanged: (v) => setState(() => _department = v ?? _department),
          )),
          if (_scope != 'daily') const SizedBox(height: 14),
          FormFieldBox(label: 'How is it filled in?', required: true, child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              DropdownButtonFormField<String>(
                key: const Key('checklist-scope'),
                value: _scope,
                decoration: const InputDecoration(),
                items: [for (final s in kChecklistScopes) DropdownMenuItem(value: s.$1, child: Text(s.$2))],
                onChanged: (v) => setState(() => _scope = v ?? _scope),
              ),
              const SizedBox(height: 6),
              Text(kChecklistScopes.firstWhere((s) => s.$1 == _scope).$3,
                  style: TextStyle(fontSize: 12, color: AppTheme.textSecondary)),
              if (_scope != 'duty' && _scope != 'daily')
                Padding(
                  padding: const EdgeInsets.only(top: 4),
                  child: Text('Once saved, it appears for the ${departmentLabel(_department)} staff under My Duties > Checklist forms.',
                      style: TextStyle(fontSize: 12, color: AppTheme.textSecondary)),
                ),
            ],
          )),
          if (_scope == 'daily') ...[
            const SizedBox(height: 14),
            FormFieldBox(label: 'Which roles see it?', required: true, child: Wrap(
              key: const Key('checklist-roles'),
              spacing: 8, runSpacing: 4,
              children: [
                for (final r in _roleChoices)
                  FilterChip(
                    label: Text(r.name),
                    selected: _roleIds.contains(r.id),
                    onSelected: (v) => setState(() => v ? _roleIds.add(r.id) : _roleIds.remove(r.id)),
                  ),
              ],
            )),
          ],
          const SizedBox(height: 14),
          FormFieldBox(label: 'Template Name', required: true, child: TextField(
            controller: _nameCtrl,
            inputFormatters: [LengthLimitingTextInputFormatter(255)],
            decoration: const InputDecoration(hintText: 'e.g. Security Gate Round'),
          )),
          const SizedBox(height: 14),
          FormFieldBox(label: 'Description (optional)', child: TextField(
            controller: _descCtrl,
            inputFormatters: [LengthLimitingTextInputFormatter(1000)],
            maxLines: 2,
            decoration: const InputDecoration(),
          )),
          const SizedBox(height: 20),
          const Text('Checklist Items', style: TextStyle(fontWeight: FontWeight.w700, fontSize: 14)),
          const SizedBox(height: 8),
          for (var i = 0; i < _items.length; i++)
            Padding(
              padding: const EdgeInsets.only(bottom: 8),
              child: Row(children: [
                Expanded(
                  child: TextField(
                    controller: _items[i].titleCtrl,
                    inputFormatters: [LengthLimitingTextInputFormatter(255)],
                    decoration: InputDecoration(hintText: 'Item ${i + 1}', isDense: true),
                  ),
                ),
                Checkbox(
                  value: _items[i].isRequired,
                  onChanged: (v) => setState(() => _items[i].isRequired = v ?? true),
                ),
                const Text('Required', style: TextStyle(fontSize: 11)),
                IconButton(
                  icon: Icon(Icons.remove_circle_outline, size: 20, color: AppTheme.error),
                  onPressed: _items.length <= 1 ? null : () => setState(() => _items.removeAt(i)),
                ),
              ]),
            ),
          TextButton.icon(
            onPressed: () => setState(() => _items.add(_ItemDraft())),
            icon: const Icon(Icons.add_rounded),
            label: const Text('Add Item'),
          ),
          const SizedBox(height: 20),
          ElevatedButton(
            onPressed: _saving ? null : _save,
            child: _saving
                ? const SizedBox(width: 20, height: 20, child: CircularProgressIndicator(strokeWidth: 2))
                : const Text('Save Template'),
          ),
        ],
      ),
    );
  }
}
