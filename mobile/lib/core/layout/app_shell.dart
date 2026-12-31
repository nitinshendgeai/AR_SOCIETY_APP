import 'package:ar_society_app/core/utils/open_link.dart';
import 'package:flutter/material.dart';
import 'package:ar_society_app/core/theme/app_look.dart';
import 'package:ar_society_app/core/l10n/app_locale.dart';
import 'package:ar_society_app/core/l10n/language_picker.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:ar_society_app/core/layout/phone_bottom_bar.dart';
import 'package:ar_society_app/shared/widgets/connection_banner.dart';
import 'package:ar_society_app/core/layout/sign_out.dart';
import 'package:ar_society_app/core/navigation/app_menu.dart';
import 'package:ar_society_app/features/notices/presentation/widgets/emergency_banner.dart';
import 'package:ar_society_app/core/router/app_router.dart';
import 'package:ar_society_app/core/theme/app_theme.dart';
import 'package:ar_society_app/shared/widgets/dux_logo.dart';
import 'package:ar_society_app/features/auth/domain/entities/user_entity.dart';
import 'package:ar_society_app/features/auth/presentation/providers/auth_provider.dart';
import 'package:ar_society_app/features/users/presentation/providers/user_providers.dart';
import 'package:ar_society_app/features/auth/presentation/widgets/society_switcher.dart';
import 'package:ar_society_app/features/visitor/presentation/providers/visitor_providers.dart' show pendingVisitorApprovalsProvider;

/// Width from which the app switches to the desktop ERP layout: persistent
/// sidebar, top bar, centered content column. Below it (phones, small
/// tablets) screens keep their own drawer/app bar navigation.
const double kDesktopBreakpoint = 1024;

/// Widest the page content grows on large monitors; wider reads poorly.
const double kContentMaxWidth = 1600;

bool isDesktopLayout(BuildContext context) =>
    MediaQuery.sizeOf(context).width >= kDesktopBreakpoint;

final sidebarCollapsedProvider = StateProvider<bool>((_) => false);

/// Groups the person opened or closed by hand, valid only for the page they did it on: moving to another page
/// opens the group that page belongs to again (see [sidebarGroupExpanded]).
final sidebarGroupToggleProvider = StateProvider<({String location, Map<String, bool> groups})>(
    (_) => (location: '', groups: const {}));

/// Whether the sidebar group [label] is open: the group holding the current page always starts open (on a page that
/// is in no group, such as the dashboard, the first group does, so the sidebar is never a bare list of headings), and
/// a click on its header overrides that for as long as the person stays on the page.
bool sidebarGroupExpanded(
  String label, {
  required bool holdsActive,
  required String location,
  required ({String location, Map<String, bool> groups}) toggled,
}) =>
    (toggled.location == location ? toggled.groups[label] : null) ?? holdsActive;

/// Wraps every signed-in page. On desktop widths it adds the persistent
/// navigation sidebar and top bar around [child]; on narrow screens it
/// passes [child] through untouched.
class AppShell extends ConsumerWidget {
  final String location;
  final Widget child;
  const AppShell({super.key, required this.location, required this.child});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    if (!isDesktopLayout(context)) return _PhoneFrame(location: location, child: child);
    final user = ref.watch(currentUserProvider);
    final granted = ref.watch(myFormCodesProvider).valueOrNull?.toSet() ?? const <String>{};
    final categories = visibleMenuCategories(granted, user: user);
    final active = _activeItem(categories, location);

    return Scaffold(
      backgroundColor: AppTheme.surface,
      body: Row(children: [
        _Sidebar(
          categories: categories,
          activeRoute: active?.$2.route,
          homeRoute: user == null ? AppRoutes.home : userRoleHome(user),
          location: location,
        ),
        const VerticalDivider(width: 1),
        Expanded(
          child: Column(children: [
            _TopBar(user: user, crumbs: [for (final c in _breadcrumbs(active, location)) context.tr(c)]),
            const EmergencyBanner(),
            const ConnectionBanner(),
            Expanded(
              child: Align(
                alignment: Alignment.topCenter,
                child: ConstrainedBox(
                  constraints: const BoxConstraints(maxWidth: kContentMaxWidth),
                  child: child,
                ),
              ),
            ),
          ]),
        ),
      ]),
    );
  }

  /// The menu entry whose route is the longest prefix of the current path,
  /// so nested pages (e.g. a bill opened from Maintenance Billing) keep
  /// their section highlighted.
  static (AppMenuCategory, AppMenuItem)? _activeItem(List<AppMenuCategory> categories, String location) {
    (AppMenuCategory, AppMenuItem)? best;
    var bestLength = 0;
    for (final c in categories) {
      for (final item in c.items) {
        final route = item.route;
        if (route == null) continue;
        final matches = location == route || location.startsWith('$route/');
        if (matches && route.length > bestLength) {
          best = (c, item);
          bestLength = route.length;
        }
      }
    }
    if (best != null) return best;
    // Pages reached from a list (a complaint, a staff member's profile…)
    // keep their section highlighted: fall back to the entry sharing the
    // first path segment.
    final segment = _firstSegment(location);
    // Wings and flats are managed from the Setup Wizard, which has no
    // path segment in common with them.
    final alias = _sectionAliases[segment];
    if (alias != null) {
      for (final c in categories) {
        for (final item in c.items) {
          if (item.route == alias) return (c, item);
        }
      }
    }
    for (final c in categories) {
      for (final item in c.items) {
        if (item.route != null && _firstSegment(item.route!) == segment) return (c, item);
      }
    }
    return null;
  }

  // Only reached by someone who can open a wings/flats page without the menu
  // entry for it (no longer the normal case: Wings and Flats have their own).
  static const _sectionAliases = {
    'wings': AppRoutes.structureWizard,
    'flats': AppRoutes.structureWizard,
  };

  static String _firstSegment(String path) => path.split('/').firstWhere((p) => p.isNotEmpty, orElse: () => '');

  /// The crumbs the top bar shows for [location], as a test can reach them.
  @visibleForTesting
  static List<String> breadcrumbsFor(List<AppMenuCategory> categories, String location) =>
      _breadcrumbs(_activeItem(categories, location), location);

  static List<String> _breadcrumbs((AppMenuCategory, AppMenuItem)? active, String location) {
    if (location == AppRoutes.helpAssistant) return const ['Help'];
    final sub = subPageLabel(location);
    // The Accounts Agent opens from the dashboard rather than the menu, so no menu entry matches its pages.
    if (active == null && _firstSegment(location) == 'accounts-agent') return ['Accounts Agent', if (sub != null) sub];
    if (active == null) return const ['Dashboard'];
    return [active.$1.label, active.$2.label, if (sub != null && sub != active.$2.label) sub];
  }
}

/// On a phone every page brings its own app bar, and reaches the menu only through the dashboard's
/// drawer. A page opened by a link, or after a refresh, has nothing behind it, so no back arrow and
/// no way to the menu. For those pages (and only those) a slim bar above the page leads home.
///
/// Whether a page has something behind it is read after the frame is built: during the build the
/// navigator still holds the previous page, so asking then would show the bar on pages that do
/// have their own back arrow.
class _PhoneFrame extends ConsumerStatefulWidget {
  final String location;
  final Widget child;
  const _PhoneFrame({required this.location, required this.child});

  @override
  ConsumerState<_PhoneFrame> createState() => _PhoneFrameState();
}

class _PhoneFrameState extends ConsumerState<_PhoneFrame> {
  bool _canGoBack = true; // until known, add nothing: pages opened from the menu already have a back arrow

  void _check() {
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!mounted) return;
      final can = GoRouter.of(context).canPop();
      if (can != _canGoBack) setState(() => _canGoBack = can);
    });
  }

  @override
  void didUpdateWidget(covariant _PhoneFrame old) {
    super.didUpdateWidget(old);
    _check();
  }

  @override
  void initState() {
    super.initState();
    _check();
  }

  @override
  Widget build(BuildContext context) {
    final user = ref.watch(currentUserProvider);
    final home = user == null ? AppRoutes.home : userRoleHome(user);
    final onHome = widget.location == home || widget.location == AppRoutes.home;
    if (user == null) return widget.child;

    // Home, the screens this role reaches for most, and More. Shown on the pages
    // people move between, not on the records and forms opened from them.
    final granted = ref.watch(myFormCodesProvider).valueOrNull?.toSet() ?? const <String>{};
    final menu = visibleMenuCategories(granted, user: user);
    final tabs = phoneTabsFor(user, granted);
    final bar = !user.isPlatformAdmin && showsPhoneBar(tabs, menu, widget.location)
        ? PhoneBottomBar(location: widget.location, user: user, tabs: tabs, menu: menu)
        : null;

    // An emergency alert in force shows above every page.
    if (bar != null || onHome || _canGoBack) {
      final page = bar == null ? widget.child : MediaQuery.removePadding(context: context, removeBottom: true, child: widget.child);
      return Column(children: [const EmergencyBanner(), const ConnectionBanner(), Expanded(child: page), if (bar != null) bar]);
    }

    return Column(children: [
      const EmergencyBanner(),
      const ConnectionBanner(),
      Material(
        color: AppTheme.surface,
        child: SafeArea(
          bottom: false,
          child: InkWell(
            onTap: () => context.go(home),
            child: Container(
              height: 40,
              alignment: Alignment.centerLeft,
              padding: const EdgeInsets.symmetric(horizontal: 12),
              decoration: BoxDecoration(border: Border(bottom: BorderSide(color: AppTheme.border))),
              child: Row(mainAxisSize: MainAxisSize.min, children: [
                Icon(Icons.arrow_back_rounded, size: 18, color: AppTheme.primary),
                const SizedBox(width: 6),
                Text(context.tr('Dashboard'),
                    style: TextStyle(fontSize: 13, fontWeight: FontWeight.w600, color: AppTheme.primaryText)),
              ]),
            ),
          ),
        ),
      ),
      // The page below sits under this bar, so it must not add the status-bar inset again.
      Expanded(child: MediaQuery.removePadding(context: context, removeTop: true, child: widget.child)),
    ]);
  }
}

class _Sidebar extends ConsumerWidget {
  final List<AppMenuCategory> categories;
  final String? activeRoute;
  final String homeRoute;
  final String location;
  const _Sidebar({
    required this.categories,
    required this.activeRoute,
    required this.homeRoute,
    required this.location,
  });

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final collapsed = ref.watch(sidebarCollapsedProvider);
    final onHome = activeRoute == null && location == homeRoute;
    final toggled = ref.watch(sidebarGroupToggleProvider);
    final inAGroup = categories.any((c) => c.items.any((i) => i.route != null && i.route == activeRoute));
    bool expanded(AppMenuCategory c) => sidebarGroupExpanded(
          c.label,
          holdsActive: c.items.any((i) => i.route != null && i.route == activeRoute) ||
              (!inAGroup && categories.isNotEmpty && identical(c, categories.first)),
          location: location,
          toggled: toggled,
        );
    // Residents: how many visitors are waiting at the gate for their approval.
    final me = ref.watch(currentUserProvider);
    final waitingVisitors = me?.isResident == true && me!.hasService('visitors')
        ? ref.watch(pendingVisitorApprovalsProvider).valueOrNull?.length ?? 0
        : 0;

    return AnimatedContainer(
      duration: const Duration(milliseconds: 180),
      curve: Curves.easeOut,
      width: collapsed ? 72 : 256,
      color: AppTheme.cardBg,
      child: Column(children: [
        _Brand(collapsed: collapsed),
        const Divider(height: 1),
        Expanded(
          child: ListView(
            padding: const EdgeInsets.symmetric(vertical: 8),
            children: [
              _NavTile(
                icon: Icons.space_dashboard_rounded,
                label: context.tr('Dashboard'),
                selected: onHome,
                collapsed: collapsed,
                onTap: () => context.go(homeRoute),
              ),
              for (final c in categories) ...[
                if (collapsed)
                  const Padding(
                    padding: EdgeInsets.symmetric(horizontal: 20, vertical: 8),
                    child: Divider(height: 1),
                  )
                else
                  _GroupHeader(
                    label: context.tr(c.label),
                    groupKey: c.label,
                    expanded: expanded(c),
                    onTap: () => ref.read(sidebarGroupToggleProvider.notifier).state = (
                      location: location,
                      groups: {
                        if (toggled.location == location) ...toggled.groups,
                        c.label: !expanded(c),
                      },
                    ),
                  ),
                if (collapsed || expanded(c))
                  for (final item in c.items)
                    _NavTile(
                      icon: item.icon,
                      label: context.tr(item.label),
                      selected: item.route == activeRoute,
                      collapsed: collapsed,
                      badge: item.formCode == 'visitors' ? waitingVisitors : 0,
                      onTap: item.route == null ? null : () => context.go(item.route!),
                    ),
              ],
            ],
          ),
        ),
        const Divider(height: 1),
        _NavTile(
          icon: collapsed ? Icons.keyboard_double_arrow_right_rounded : Icons.keyboard_double_arrow_left_rounded,
          label: context.tr('Collapse'),
          selected: false,
          collapsed: collapsed,
          onTap: () => ref.read(sidebarCollapsedProvider.notifier).state = !collapsed,
        ),
        const SizedBox(height: 8),
      ]),
    );
  }
}

/// The heading of a sidebar group: its name and a chevron, one click opens or closes the group.
class _GroupHeader extends StatelessWidget {
  final String label;
  final String groupKey;
  final bool expanded;
  final VoidCallback onTap;
  const _GroupHeader({required this.label, required this.groupKey, required this.expanded, required this.onTap});

  @override
  Widget build(BuildContext context) => Semantics(
        button: true,
        expanded: expanded,
        label: label,
        excludeSemantics: true,
        child: InkWell(
          key: Key('nav-group-$groupKey'),
          onTap: onTap,
          child: Padding(
            padding: const EdgeInsets.fromLTRB(24, 12, 16, 6),
            child: Row(children: [
              Expanded(
                child: Text(label,
                    style: TextStyle(
                      fontSize: 12.5,
                      fontWeight: FontWeight.w700,
                      letterSpacing: 0.1,
                      color: AppTheme.textSecondary,
                    )),
              ),
              Icon(expanded ? Icons.expand_less_rounded : Icons.expand_more_rounded,
                  size: 18, color: AppTheme.textSecondary),
            ]),
          ),
        ),
      );
}

class _Brand extends ConsumerWidget {
  final bool collapsed;
  const _Brand({required this.collapsed});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    // The society being worked in, under the product name; "Society ERP" when the person has only one society.
    final user = ref.watch(currentUserProvider);
    final societies = user?.societies ?? const [];
    final society = societies.where((s) => s.current).map((s) => s.societyName).firstOrNull;
    // Same height as the top bar, so the two dividers line up across the page.
    return SizedBox(
      height: 56,
      // The text wordmark, not the badge logo: the badge's own lettering can't be read at sidebar size (DD-013). The
      // collapsed rail keeps the whole word at a legible size; it never shrinks to a monogram.
      child: collapsed
          ? const Center(
              child: Padding(
                padding: EdgeInsets.symmetric(horizontal: 8),
                child: DuxWordmark(fontSize: 13, fitWidth: true),
              ),
            )
          : Padding(
              padding: const EdgeInsets.symmetric(horizontal: 18),
              child: Row(children: [
                Expanded(
                  child: Column(
                    mainAxisAlignment: MainAxisAlignment.center,
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      const DuxWordmark(fontSize: 17),
                      Text(society ?? context.tr('Society ERP'),
                          maxLines: 1,
                          overflow: TextOverflow.ellipsis,
                          style: TextStyle(fontSize: 11.5, color: AppTheme.textSecondary, height: 1.2)),
                    ],
                  ),
                ),
              ]),
            ),
    );
  }
}

class _NavTile extends StatefulWidget {
  final IconData icon;
  final String label;
  final bool selected;
  final bool collapsed;
  final VoidCallback? onTap;
  final int badge;
  const _NavTile({
    required this.icon,
    required this.label,
    required this.selected,
    required this.collapsed,
    required this.onTap,
    this.badge = 0,
  });

  @override
  State<_NavTile> createState() => _NavTileState();
}

class _NavTileState extends State<_NavTile> {
  bool _hover = false;

  @override
  Widget build(BuildContext context) {
    final w = widget;
    // Selected or under the pointer, the item takes the look's accent: its tint behind, the accent on the icon and
    // the readable accent (primaryText) on the text.
    final lit = w.selected || _hover;
    final color = lit ? AppTheme.primary : AppTheme.textSecondary;
    final tile = Padding(
      padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 1),
      child: Material(
        color: w.selected
            ? AppTheme.primarySoft
            : _hover
                ? AppTheme.hoverFill.withOpacity(AppTheme.isDeck ? 0.75 : 0.7)
                : Colors.transparent,
        borderRadius: BorderRadius.circular(8),
        child: InkWell(
          borderRadius: BorderRadius.circular(8),
          hoverColor: Colors.transparent,
          onHover: (h) {
            if (h != _hover) setState(() => _hover = h);
          },
          onTap: w.onTap,
          child: SizedBox(
            height: 40,
            child: Row(
              mainAxisAlignment: w.collapsed ? MainAxisAlignment.center : MainAxisAlignment.start,
              children: [
                if (!w.collapsed) const SizedBox(width: 12),
                Badge(
                  isLabelVisible: w.badge > 0,
                  label: Text('${w.badge}'),
                  backgroundColor: AppTheme.error,
                  child: Icon(w.icon, size: 20, color: color),
                ),
                if (!w.collapsed) ...[
                  const SizedBox(width: 12),
                  Expanded(
                    child: Text(
                      w.label,
                      overflow: TextOverflow.ellipsis,
                      style: TextStyle(
                        fontSize: 13.5,
                        fontWeight: w.selected ? FontWeight.w600 : FontWeight.w500,
                        color: lit ? AppTheme.primaryText : AppTheme.textPrimary,
                      ),
                    ),
                  ),
                ],
              ],
            ),
          ),
        ),
      ),
    );
    final announced = Semantics(button: true, selected: w.selected, label: w.label, excludeSemantics: true, child: tile);
    return w.collapsed ? Tooltip(message: w.label, waitDuration: const Duration(milliseconds: 300), child: announced) : announced;
  }
}

class _TopBar extends ConsumerWidget {
  final UserEntity? user;
  final List<String> crumbs;
  const _TopBar({required this.user, required this.crumbs});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    return Container(
      height: 56,
      padding: const EdgeInsets.symmetric(horizontal: 24),
      decoration: BoxDecoration(
        color: AppTheme.cardBg,
        border: Border(bottom: BorderSide(color: AppTheme.border)),
      ),
      // Long crumbs give way (ending in "…") rather than pushing the account menu off the bar.
      child: Row(children: [
        Expanded(
          child: Row(children: [
            for (var i = 0; i < crumbs.length; i++) ...[
              if (i > 0)
                Padding(
                  padding: const EdgeInsets.symmetric(horizontal: 8),
                  child: Icon(Icons.chevron_right_rounded, size: 18, color: AppTheme.textTertiary),
                ),
              Flexible(
                child: Text(
                  crumbs[i],
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                  style: TextStyle(
                    fontSize: 13.5,
                    fontWeight: i == crumbs.length - 1 ? FontWeight.w600 : FontWeight.w500,
                    color: i == crumbs.length - 1 ? AppTheme.textPrimary : AppTheme.textSecondary,
                  ),
                ),
              ),
            ],
          ]),
        ),
        const SizedBox(width: 12),
        if (user != null) _UserMenu(user: user!),
      ]),
    );
  }
}

class _UserMenu extends ConsumerWidget {
  final UserEntity user;
  const _UserMenu({required this.user});

  String get _initials {
    final parts = user.fullName.trim().split(RegExp(r'\s+')).where((p) => p.isNotEmpty).toList();
    if (parts.isEmpty) return '?';
    return (parts.first[0] + (parts.length > 1 ? parts.last[0] : '')).toUpperCase();
  }

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    return PopupMenuButton<String>(
      tooltip: context.tr('Account'),
      offset: const Offset(0, 48),
      onSelected: (v) {
        if (v == 'logout') confirmSignOut(context, ref);
        if (v == 'devices') context.go(AppRoutes.activeDevices);
        if (v == 'privacy') openLink(context, privacyPolicyUrl);
        if (v == 'delete') openLink(context, deleteAccountUrl);
        if (v == 'society') showSocietySwitcher(context, ref);
        if (v == 'language') showLanguagePicker(context, ref);
        if (v == 'look') showLookPicker(context, ref);
        if (v == 'help') context.go(AppRoutes.helpAssistant);
      },
      itemBuilder: (_) => [
        PopupMenuItem<String>(
          enabled: false,
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Text(user.fullName,
                style: TextStyle(fontWeight: FontWeight.w600, color: AppTheme.textPrimary)),
            Text(user.email, style: TextStyle(fontSize: 12, color: AppTheme.textSecondary)),
          ]),
        ),
        const PopupMenuDivider(),
        if (user.societies.length > 1)
          PopupMenuItem<String>(
            value: 'society',
            child: Row(children: [
              Icon(Icons.swap_horiz_rounded, size: 18, color: AppTheme.textSecondary),
              const SizedBox(width: 10),
              Flexible(child: Text(context.tr('Switch society'))),
            ]),
          ),
        PopupMenuItem<String>(
          value: 'language',
          child: Row(children: [
            Icon(Icons.translate_rounded, size: 18, color: AppTheme.textSecondary),
            const SizedBox(width: 10),
            Flexible(child: Text(context.tr('Language'))),
          ]),
        ),
        PopupMenuItem<String>(
          value: 'look',
          child: Row(children: [
            Icon(Icons.auto_awesome_outlined, size: 18, color: AppTheme.textSecondary),
            const SizedBox(width: 10),
            Flexible(child: Text(context.tr('Appearance'))),
          ]),
        ),
        PopupMenuItem<String>(
          value: 'help',
          child: Row(children: [
            Icon(Icons.help_outline_rounded, size: 18, color: AppTheme.textSecondary),
            const SizedBox(width: 10),
            Flexible(child: Text(context.tr('Help'))),
          ]),
        ),
        PopupMenuItem<String>(
          value: 'devices',
          child: Row(children: [
            Icon(Icons.devices_rounded, size: 18, color: AppTheme.textSecondary),
            const SizedBox(width: 10),
            Flexible(child: Text(context.tr('Signed-in devices'))),
          ]),
        ),
        PopupMenuItem<String>(
          value: 'privacy',
          child: Row(children: [
            Icon(Icons.privacy_tip_outlined, size: 18, color: AppTheme.textSecondary),
            const SizedBox(width: 10),
            Flexible(child: Text(context.tr('Privacy Policy'))),
          ]),
        ),
        PopupMenuItem<String>(
          value: 'delete',
          child: Row(children: [
            Icon(Icons.person_remove_outlined, size: 18, color: AppTheme.textSecondary),
            const SizedBox(width: 10),
            Flexible(child: Text(context.tr('Delete my account'))),
          ]),
        ),
        PopupMenuItem<String>(
          value: 'logout',
          child: Row(children: [
            Icon(Icons.logout_rounded, size: 18, color: AppTheme.error),
            const SizedBox(width: 10),
            Flexible(child: Text(context.tr('Sign out'), style: TextStyle(color: AppTheme.error))),
          ]),
        ),
      ],
      child: Row(children: [
        CircleAvatar(
          radius: 16,
          backgroundColor: AppTheme.primarySoft,
          child: Text(_initials,
              style: TextStyle(fontSize: 12.5, fontWeight: FontWeight.w700, color: AppTheme.primaryText)),
        ),
        const SizedBox(width: 10),
        Column(
          mainAxisAlignment: MainAxisAlignment.center,
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(user.fullName, style: const TextStyle(fontSize: 13, fontWeight: FontWeight.w600)),
            // The role's own name, as on the dashboard greeting ("Manager",
            // "Society Admin"); primaryRole only knows the routing groups
            // and showed a Manager as "Resident".
            Text(user.roles.firstOrNull ?? user.primaryRole,
                style: TextStyle(fontSize: 11.5, color: AppTheme.textSecondary)),
          ],
        ),
        const SizedBox(width: 4),
        Icon(Icons.expand_more_rounded, size: 18, color: AppTheme.textSecondary),
      ]),
    );
  }
}
