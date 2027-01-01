import 'dart:async';
import 'package:ar_society_app/core/motion/loading.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:ar_society_app/core/layout/app_sheet.dart';
import 'package:ar_society_app/core/router/app_router.dart';
import 'package:ar_society_app/core/theme/app_theme.dart';
import 'package:ar_society_app/features/auth/presentation/providers/auth_provider.dart';
import 'package:ar_society_app/features/resident_master/data/models/resident_master_models.dart';
import 'package:ar_society_app/features/resident_master/presentation/providers/resident_master_providers.dart';
import 'package:ar_society_app/features/resident_master/presentation/widgets/people_filters.dart';
import 'package:ar_society_app/features/resident_master/presentation/widgets/resident_report_sheet.dart';
import 'package:ar_society_app/features/resident_master/presentation/widgets/resident_master_widgets.dart';
import 'package:ar_society_app/features/society_structure/data/models/structure_models.dart';
import 'package:ar_society_app/features/society_structure/presentation/providers/structure_providers.dart';
import 'package:ar_society_app/shared/widgets/app_data_table.dart';
import 'package:ar_society_app/shared/widgets/app_widgets.dart';
import 'package:ar_society_app/core/layout/app_shell.dart' show isDesktopLayout;
import 'package:ar_society_app/shared/widgets/app_form.dart';

/// Resident Master list — the canonical, searchable roster of every
/// resident (owner / co-owner / family / dependent) across the society.
class ResidentListScreen extends ConsumerStatefulWidget {
  final FlatModel? filterFlat;
  const ResidentListScreen({super.key, this.filterFlat});

  @override
  ConsumerState<ResidentListScreen> createState() => _ResidentListScreenState();
}

class _ResidentListScreenState extends ConsumerState<ResidentListScreen> {
  final _searchCtrl = TextEditingController();
  Timer? _debounce;
  String? _typeFilter;
  bool? _activeFilter = true;
  String? _wingId;
  String? _flatId; // chosen in the filter; a list opened from one flat (filterFlat) is already that flat's
  bool? _movedIn;
  // The society-wide list opens on one person per flat; a single flat's list opens on everyone in it.
  late bool _primaryOnly = widget.filterFlat == null;
  String _appliedSearch = ''; // the search the list was last loaded with (the box itself is debounced)

  static const _primary = 'primary'; // the pill for primary contacts; every other value is a resident type
  static const _typeOptions = [
    (_primary, 'Primary owner'),
    (null, 'All'),
    ('owner', 'Owner'),
    ('co_owner', 'Co-Owner'),
    ('family', 'Family'),
    ('dependent', 'Dependent'),
  ];

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addPostFrameCallback((_) => _load());
  }

  @override
  void dispose() {
    _debounce?.cancel();
    _searchCtrl.dispose();
    super.dispose();
  }

  /// The counts under the filters in force: this list's own count follows all of them (type included); the tenants'
  /// count follows those the two lists share.
  PeopleCountQuery _countQuery({required bool withType}) => (
        wingId: widget.filterFlat == null ? _wingId : null,
        flatId: widget.filterFlat?.id ?? _flatId,
        isActive: _activeFilter,
        movedIn: _movedIn,
        isPrimary: withType && _primaryOnly ? true : null,
        search: _appliedSearch.isEmpty ? null : _appliedSearch,
        residentType: withType ? _typeFilter : null,
        agreement: null,
        police: null,
        kycVerified: null,
      );

  void _load() {
    _appliedSearch = _searchCtrl.text.trim();
    if (mounted) setState(() {});
    ref.read(residentListProvider.notifier).load(
          residentType: _typeFilter,
          isActive: _activeFilter,
          search: _searchCtrl.text.trim().isEmpty ? null : _searchCtrl.text.trim(),
          flatId: widget.filterFlat?.id ?? _flatId,
          wingId: widget.filterFlat == null ? _wingId : null,
          movedIn: _movedIn,
          isPrimary: _primaryOnly ? true : null,
        );
  }

  void _onSearchChanged(String _) {
    _debounce?.cancel();
    _debounce = Timer(const Duration(milliseconds: 400), _load);
  }

  void _addResident() => context.push(
        AppRoutes.residentForm,
        extra: {if (widget.filterFlat != null) 'flat': widget.filterFlat},
      );

  /// Desktop: the roster as a sortable table, filters in its toolbar.
  Widget _table(ResidentListState state, Map<String, FlatModel> flatsById) {
    return RefreshIndicator(
      onRefresh: () async => _load(),
      child: ListView(padding: const EdgeInsets.fromLTRB(24, 8, 24, 32), children: [
        AppDataTable<ResidentModel>(
          toolbar: _filters(),
          pageSize: 50,
          rows: state is ResidentListLoaded ? state.residents : const [],
          loading: state is ResidentListLoading || state is ResidentListInitial,
          error: state is ResidentListError ? state.message : null,
          onRetry: _load,
          onRowTap: (r) => context.push(AppRoutes.residentDetail, extra: r),
          empty: const RmEmptyState(
            icon: Icons.people_outline_rounded,
            title: 'No residents found',
            subtitle: 'Try adjusting your search or filters.',
          ),
          columns: [
            AppDataColumn(
              label: 'Name',
              flex: 3,
              sortKey: (r) => r.fullName.toLowerCase(),
              cell: (r) => Row(children: [
                Flexible(child: TwoLineCell(r.fullName, r.email)),
                if (r.isPrimary) ...[const SizedBox(width: 8), const PrimaryChip()],
              ]),
            ),
            AppDataColumn.text('Flat', (r) => flatsById[r.flatId]?.displayName ?? '—', flex: 1),
            AppDataColumn(
              label: 'Type',
              flex: 1,
              sortKey: (r) => r.residentType.label,
              cell: (r) => ResidentTypeBadge(type: r.residentType),
            ),
            AppDataColumn.text('Phone', (r) => r.phone ?? '—', flex: 2),
            AppDataColumn.text('Move-in', (r) => r.moveInDate ?? '—', flex: 1),
            AppDataColumn(
              label: 'Status',
              flex: 1,
              sortKey: (r) => r.isActive ? 0 : 1,
              cell: (r) => ActiveBadge(isActive: r.isActive),
            ),
          ],
        ),
        if (state is ResidentListLoaded && state.hasMore)
          LoadMoreButton(
            buttonKey: const ValueKey('residents-load-more'),
            shown: state.residents.length,
            loading: state.loadingMore,
            onPressed: () => ref.read(residentListProvider.notifier).loadMore(),
          ),
      ]),
    );
  }

  Widget _filters() => Column(children: [
      TextField(
        controller: _searchCtrl,
        onChanged: _onSearchChanged,
        decoration: InputDecoration(
          hintText: 'Search name, phone, email…',
          prefixIcon: const Icon(Icons.search_rounded, size: 20),
          suffixIcon: _searchCtrl.text.isNotEmpty
              ? IconButton(
                  icon: const Icon(Icons.clear, size: 18),
                  onPressed: () {
                    _searchCtrl.clear();
                    _load();
                    setState(() {});
                  })
              : null,
          contentPadding: const EdgeInsets.symmetric(vertical: 10),
          filled: true,
          fillColor: AppTheme.cardBg,
        ),
      ),
      const SizedBox(height: 10),
      if (widget.filterFlat == null) ...[
        WingFlatFilter(
          wingId: _wingId,
          flatId: _flatId,
          onChanged: (wing, flat) {
            setState(() {
              _wingId = wing;
              _flatId = flat;
            });
            _load();
          },
        ),
        const SizedBox(height: 10),
      ],
      FilterChoiceRow<bool>(
        label: 'Move-in',
        keyPrefix: 'filter-moved-in',
        options: movedInOptions,
        value: _movedIn,
        onChanged: (v) {
          setState(() => _movedIn = v);
          _load();
        },
      ),
      const SizedBox(height: 10),
      Row(children: [
        Expanded(
          child: SizedBox(
            height: 40,
            child: ListView.separated(
              scrollDirection: Axis.horizontal,
              itemCount: _typeOptions.length,
              separatorBuilder: (_, __) => const SizedBox(width: 8),
              itemBuilder: (_, i) {
                final (value, label) = _typeOptions[i];
                final selected = value == (_primaryOnly ? _primary : _typeFilter);
                return AppFilterPill(
                  label: label,
                  selected: selected,
                  onTap: () {
                    setState(() {
                      _primaryOnly = value == _primary;
                      _typeFilter = _primaryOnly ? null : value;
                    });
                    _load();
                  },
                );
              },
            ),
          ),
        ),
        const SizedBox(width: 8),
        GestureDetector(
          onTap: () {
            setState(() => _activeFilter = _activeFilter == true ? false : true);
            _load();
          },
          child: Container(
            padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 7),
            decoration: BoxDecoration(
              color: AppTheme.cardBg,
              borderRadius: BorderRadius.circular(AppTheme.radiusXl),
              boxShadow: AppTheme.cardShadow,
            ),
            child: Row(mainAxisSize: MainAxisSize.min, children: [
              Icon(_activeFilter == true ? Icons.check_circle_rounded : Icons.block_rounded,
                  size: 14,
                  color: _activeFilter == true ? AppTheme.success : AppTheme.textSecondary),
              const SizedBox(width: 4),
              Text(_activeFilter == true ? 'Active' : 'Inactive',
                  style: TextStyle(fontSize: 12, fontWeight: FontWeight.w600, color: AppTheme.textSecondary)),
            ]),
          ),
        ),
      ]),
      const SizedBox(height: 10),
      PeopleCountStrip(
        residents: _countQuery(withType: true),
        tenants: _countQuery(withType: false),
        residentsList: true,
      ),
    ]);

  /// The report for exactly what the list is showing: every filter in force, not just the page loaded.
  Future<void> _openReport() => showAppSheet<void>(
        context: context,
        builder: (_) => ResidentReportSheet(
          load: (format, columns) => ref.read(residentReportApiProvider).file(
                format: format,
                columns: columns,
                isActive: _activeFilter,
                search: _searchCtrl.text.trim(),
                flatId: widget.filterFlat?.id ?? _flatId,
                wingId: widget.filterFlat == null ? _wingId : null,
                movedIn: _movedIn,
                isPrimary: _primaryOnly ? true : null,
              ),
        ),
      );

  @override
  Widget build(BuildContext context) {
    final state = ref.watch(residentListProvider);
    final desktop = isDesktopLayout(context);
    final user = ref.watch(currentUserProvider);
    final flatsAsync = ref.watch(flatsBySocietyProvider);
    final flatsById = <String, FlatModel>{
      for (final f in flatsAsync.valueOrNull ?? <FlatModel>[]) f.id: f,
    };

    return AppPage(
      title: widget.filterFlat != null ? 'Residents — ${widget.filterFlat!.displayName}' : 'Residents',
      actions: [
          if (widget.filterFlat == null && (user?.isAdminOrCommittee ?? false))
            IconButton(
              icon: const Icon(Icons.upload_file_rounded),
              tooltip: 'Import Residents',
              onPressed: () async {
                final imported = await context.push<bool>(AppRoutes.residentImport);
                if (imported == true) _load();
              },
            ),
          if (widget.filterFlat == null && (user?.isAdminOrCommittee ?? false))
            PopupMenuButton<String>(
              key: const ValueKey('residents-more-imports'),
              tooltip: 'Import family members or vehicles',
              icon: const Icon(Icons.group_add_rounded),
              onSelected: (route) async {
                final imported = await context.push<bool>(route);
                if (imported == true) _load();
              },
              itemBuilder: (_) => const [
                PopupMenuItem(value: AppRoutes.familyImport, child: Text('Import family members')),
                PopupMenuItem(value: AppRoutes.vehiclesImport, child: Text('Import vehicles')),
              ],
            ),
          if (widget.filterFlat == null && (user?.isAdminOrCommittee ?? false))
            IconButton(
              key: const ValueKey('residents-login-report'),
              icon: const Icon(Icons.link_off_rounded),
              tooltip: 'Residents without a login',
              onPressed: () => context.push(AppRoutes.residentLoginStatus),
            ),
          if (user?.isAdminOrCommittee == true || user?.isManager == true)
            IconButton(
              key: const ValueKey('residents-print'),
              icon: const Icon(Icons.print_rounded),
              tooltip: 'Print or download',
              onPressed: _openReport,
            ),
          IconButton(icon: const Icon(Icons.refresh_rounded), tooltip: 'Refresh', onPressed: _load),
          if (desktop && (user?.isAdminOrCommittee ?? false))
            HeaderActionButton(icon: Icons.person_add_rounded, label: 'Add Resident', onPressed: _addResident),
        ],
      floatingActionButton: !desktop && (user?.isAdminOrCommittee ?? false)
          ? FloatingActionButton.extended(
              onPressed: _addResident,
              backgroundColor: AppTheme.primary,
              foregroundColor: AppTheme.onPrimary,
              icon: const Icon(Icons.person_add_rounded),
              label: const Text('Add Resident'),
            )
          : null,
      body: desktop ? _table(state, flatsById) : ResponsiveBody(child: Column(children: [
        Padding(
          padding: const EdgeInsets.fromLTRB(16, 12, 16, 0),
          child: _filters(),
        ),
        const SizedBox(height: 8),
        Expanded(
          child: switch (state) {
            ResidentListLoading() || ResidentListInitial() =>
              const SkeletonList(),
            ResidentListError(:final message) => Center(
                child: Column(
                  mainAxisSize: MainAxisSize.min,
                  children: [
                    Padding(
                      padding: const EdgeInsets.symmetric(horizontal: 32),
                      child: Text(message, textAlign: TextAlign.center, style: TextStyle(color: AppTheme.error)),
                    ),
                    const SizedBox(height: 12),
                    ElevatedButton(onPressed: _load, child: const Text('Retry')),
                  ],
                ),
              ),
            ResidentListLoaded(:final residents, :final hasMore, :final loadingMore) => residents.isEmpty
                ? const RmEmptyState(
                    icon: Icons.people_outline_rounded,
                    title: 'No residents found',
                    subtitle: 'Try adjusting your search or filters.',
                  )
                : RefreshIndicator(
                    onRefresh: () async => _load(),
                    child: ListView.separated(
                      padding: const EdgeInsets.fromLTRB(16, 0, 16, 96),
                      itemCount: residents.length + (hasMore ? 1 : 0),
                      separatorBuilder: (_, __) => const SizedBox(height: 10),
                      itemBuilder: (_, i) => i == residents.length
                          ? LoadMoreButton(
                              buttonKey: const ValueKey('residents-load-more'),
                              shown: residents.length,
                              loading: loadingMore,
                              onPressed: () => ref.read(residentListProvider.notifier).loadMore(),
                            )
                          : _ResidentCard(resident: residents[i], flat: flatsById[residents[i].flatId]),
                    ),
                  ),
          },
        ),
      ])),
    );
  }
}

class _ResidentCard extends StatelessWidget {
  final ResidentModel resident;
  final FlatModel? flat;
  const _ResidentCard({required this.resident, this.flat});

  @override
  Widget build(BuildContext context) {
    return Container(
      decoration: BoxDecoration(
        color: AppTheme.cardBg,
        borderRadius: BorderRadius.circular(AppTheme.radiusM),
        boxShadow: AppTheme.cardShadow,
      ),
      child: InkWell(
        borderRadius: BorderRadius.circular(AppTheme.radiusM),
        onTap: () => context.push(AppRoutes.residentDetail, extra: resident),
        child: Padding(
          padding: const EdgeInsets.all(14),
          child: Row(children: [
            Container(
              width: 44,
              height: 44,
              decoration: BoxDecoration(
                color: AppTheme.primary.withOpacity(0.1),
                borderRadius: BorderRadius.circular(AppTheme.radiusM),
              ),
              child: Icon(Icons.person_rounded, color: AppTheme.primary, size: 22),
            ),
            const SizedBox(width: 14),
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Row(children: [
                    Expanded(
                      child: Text(resident.fullName,
                          overflow: TextOverflow.ellipsis,
                          style: TextStyle(fontSize: 15, fontWeight: FontWeight.w600, color: AppTheme.textPrimary)),
                    ),
                    if (resident.isPrimary) ...[const PrimaryChip(), const SizedBox(width: 6)],
                    ResidentTypeBadge(type: resident.residentType),
                  ]),
                  const SizedBox(height: 4),
                  Row(children: [
                    Icon(Icons.door_front_door_outlined, size: 13, color: AppTheme.textSecondary),
                    const SizedBox(width: 4),
                    Text(flat?.displayName ?? '—',
                        style: TextStyle(fontSize: 12, color: AppTheme.textSecondary)),
                    if (resident.phone != null) ...[
                      const SizedBox(width: 10),
                      Icon(Icons.phone_rounded, size: 13, color: AppTheme.textSecondary),
                      const SizedBox(width: 4),
                      Text(resident.phone!, style: TextStyle(fontSize: 12, color: AppTheme.textSecondary)),
                    ],
                  ]),
                  if (!resident.isActive) ...[
                    const SizedBox(height: 4),
                    const ActiveBadge(isActive: false),
                  ],
                ],
              ),
            ),
          ]),
        ),
      ),
    );
  }
}
