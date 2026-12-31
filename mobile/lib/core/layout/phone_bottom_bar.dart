import 'package:ar_society_app/core/utils/open_link.dart';
import 'package:flutter/material.dart';
import 'package:ar_society_app/core/theme/app_look.dart';
import 'package:ar_society_app/shared/widgets/premium.dart';
import 'package:ar_society_app/core/l10n/app_locale.dart';
import 'package:ar_society_app/core/l10n/language_picker.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:ar_society_app/core/layout/sign_out.dart';
import 'package:ar_society_app/core/navigation/app_menu.dart';
import 'package:ar_society_app/core/router/app_router.dart';
import 'package:ar_society_app/core/theme/app_theme.dart';
import 'package:ar_society_app/features/auth/domain/entities/user_entity.dart';
import 'package:ar_society_app/shared/widgets/app_widgets.dart' show AppFilterPill;
import 'package:ar_society_app/shared/widgets/dux_logo.dart';
import 'package:ar_society_app/features/auth/presentation/widgets/society_switcher.dart';
import 'package:ar_society_app/features/visitor/presentation/providers/visitor_providers.dart'
    show pendingVisitorApprovalsProvider;

/// Which tab a page belongs to: the tab whose route is the longest prefix of the
/// page's address, or none.
int? activePhoneTab(List<PhoneTab> tabs, String location) {
  int? best;
  var bestLength = 0;
  for (var i = 0; i < tabs.length; i++) {
    for (final r in [tabs[i].route, ...tabs[i].alsoRoutes]) {
      final match = location == r || location.startsWith('$r/');
      if (match && r.length > bestLength) {
        best = i;
        bestLength = r.length;
      }
    }
  }
  return best;
}

/// The bar is for the pages people move between (the tabs and the menu's own
/// pages). A page opened from one of those (a record, a form) has its own back
/// arrow and the bar steps aside.
bool showsPhoneBar(List<PhoneTab> tabs, List<AppMenuCategory> menu, String location) {
  if (tabs.any((t) => t.route == location)) return true;
  return menu.any((c) => c.items.any((i) => i.route == location));
}

/// Home, up to three screens for the person's role, and More (the full menu).
class PhoneBottomBar extends ConsumerWidget {
  final String location;
  final UserEntity user;
  final List<PhoneTab> tabs;
  final List<AppMenuCategory> menu;
  const PhoneBottomBar({super.key, required this.location, required this.user, required this.tabs, required this.menu});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final active = activePhoneTab(tabs, location);
    final waiting = user.isResident && user.hasService('visitors') ? ref.watch(pendingVisitorApprovalsProvider).valueOrNull?.length ?? 0 : 0;

    Widget icon(PhoneTab t, {required bool selected}) {
      final base = Icon(t.icon);
      final badge = t.label == 'Visitors' ? waiting : 0;
      return badge > 0 ? Badge(label: Text('$badge'), child: base) : base;
    }

    // The labels stay on one line however large the phone's text is set ("Complaints" broke into "Complain / ts" and
    // made the bar taller), so the bar's own text is capped at 1.15x; the rest of the app still follows the setting.
    final scaler = MediaQuery.textScalerOf(context).clamp(maxScaleFactor: 1.15);
    final labelStyle = Theme.of(context).textTheme.labelSmall!;
    return MediaQuery(
      data: MediaQuery.of(context).copyWith(textScaler: scaler),
      child: DecoratedBox(
      decoration: BoxDecoration(
        color: AppTheme.cardBg,
        boxShadow: AppTheme.barShadow,
      ),
      child: NavigationBar(
      height: 68,
      backgroundColor: Colors.transparent,
      elevation: 0,
      indicatorColor: AppTheme.primary.withOpacity(0.14),
      indicatorShape: const StadiumBorder(),
      labelTextStyle: WidgetStateProperty.resolveWith((states) => states.contains(WidgetState.selected)
          ? labelStyle.copyWith(color: AppTheme.primaryText)
          : labelStyle.copyWith(fontWeight: FontWeight.w500, color: AppTheme.textSecondary)),
      labelBehavior: NavigationDestinationLabelBehavior.alwaysShow,
      // A page that is none of the tabs (reached through More) lights More.
      selectedIndex: active ?? tabs.length,
      onDestinationSelected: (i) {
        if (i == tabs.length) {
          _showMore(context, ref, menu, user, location);
        } else {
          context.go(tabs[i].route);
        }
      },
      destinations: [
        for (var i = 0; i < tabs.length; i++)
          NavigationDestination(
            icon: icon(tabs[i], selected: false),
            selectedIcon: icon(tabs[i], selected: true),
            label: context.tr(tabs[i].label),
          ),
        NavigationDestination(icon: const Icon(Icons.menu_rounded), label: context.tr('More')),
      ],
      ),
      ),
    );
  }
}

void _showMore(BuildContext context, WidgetRef ref, List<AppMenuCategory> menu, UserEntity user, String location) {
  // Opens on the group of the page the person is on, else the first. Held outside the sheet's builder, which
  // runs again whenever the sheet is dragged.
  final current = menu.indexWhere((c) => c.items.any((i) => i.route == location));
  final selected = ValueNotifier<int>(current < 0 ? 0 : current);
  final query = ValueNotifier<String>('');
  showModalBottomSheet<void>(
    context: context,
    isScrollControlled: true,
    showDragHandle: true,
    backgroundColor: AppTheme.cardBg,
    builder: (ctx) => DraggableScrollableSheet(
      expand: false,
      initialChildSize: 0.85,
      maxChildSize: 0.92,
      minChildSize: 0.4,
      builder: (ctx, controller) {
        Widget heading(String label) => Padding(
              padding: const EdgeInsets.fromLTRB(16, 14, 16, 4),
              child: Text(ctx.tr(label), style: Theme.of(ctx).textTheme.labelSmall),
            );
        final society = user.societies.where((c) => c.current).map((c) => c.societyName).firstOrNull;
        return ListenableBuilder(
          listenable: Listenable.merge([selected, query]),
          builder: (ctx, _) {
            final group = selected.value;
            final results = searchMenu(menu, query.value, translate: ctx.tr);
            final searching = query.value.trim().isNotEmpty;
            return ListView(
          controller: controller,
          padding: const EdgeInsets.fromLTRB(8, 0, 8, 24),
          children: [
            // Who is signed in, and where, first; then the menu, one group at a time; the account actions come last.
            Padding(
              padding: const EdgeInsets.fromLTRB(16, 0, 16, 8),
              child: Row(children: [
                const DuxWordmark(fontSize: 17),
                const SizedBox(width: 14),
                Expanded(
                  child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                    Text(user.fullName,
                        maxLines: 1,
                        overflow: TextOverflow.ellipsis,
                        style: Theme.of(ctx).textTheme.bodyMedium!.copyWith(fontWeight: FontWeight.w700)),
                    Text([user.roles.firstOrNull ?? user.primaryRole, if (society != null) society].join(' · '),
                        maxLines: 1,
                        overflow: TextOverflow.ellipsis,
                        style: Theme.of(ctx).textTheme.bodySmall),
                  ]),
                ),
              ]),
            ),
            const Divider(height: 8),
            // The groups as bubbles: pick one and only its screens are listed, instead of one long list of everything.
            if (menu.isNotEmpty) ...[
              Padding(
                padding: const EdgeInsets.fromLTRB(16, 12, 16, 4),
                child: TextField(
                  key: const ValueKey('more-search'),
                  onChanged: (v) => query.value = v,
                  textInputAction: TextInputAction.search,
                  decoration: InputDecoration(
                    hintText: ctx.tr('Search screens'),
                    prefixIcon: const Icon(Icons.search_rounded),
                    isDense: true,
                  ),
                ),
              ),
              if (searching && results.isEmpty)
                Padding(
                  padding: const EdgeInsets.all(24),
                  child: Center(
                    child: Text(ctx.tr('No screen matches'), style: TextStyle(color: AppTheme.textSecondary)),
                  ),
                ),
              if (searching)
                for (final (category, item) in results)
                  ListTile(
                    leading: AccentBadge(icon: item.icon, accent: accentFor(item.label), size: 38),
                    trailing: Icon(Icons.chevron_right_rounded, color: AppTheme.textTertiary),
                    title: Text(ctx.tr(item.label)),
                    subtitle: Text(ctx.tr(category.label)),
                    onTap: () {
                      Navigator.of(ctx).pop();
                      context.go(item.route!);
                    },
                  ),
              if (!searching) Padding(
                padding: const EdgeInsets.fromLTRB(16, 12, 16, 4),
                child: Wrap(spacing: 8, runSpacing: 8, children: [
                  for (var i = 0; i < menu.length; i++)
                    AppFilterPill(label: ctx.tr(menu[i].label), selected: i == group, onTap: () => selected.value = i),
                ]),
              ),
              if (!searching) for (final item in menu[group].items)
                ListTile(
                  leading: AccentBadge(icon: item.icon, accent: accentFor(item.label), size: 38),
                  trailing: item.route == null ? null : Icon(Icons.chevron_right_rounded, color: AppTheme.textTertiary),
                  title: Text(ctx.tr(item.label), style: const TextStyle(fontWeight: FontWeight.w600)),
                  onTap: item.route == null
                      ? null
                      : () {
                          Navigator.of(ctx).pop();
                          context.go(item.route!);
                        },
                ),
            ],
            const Divider(height: 24),
            heading('Account'),
            // Phones have no account menu, so the language is chosen here.
            Consumer(
              builder: (ctx, sheetRef, _) => ListTile(
                leading: AccentBadge(icon: Icons.translate_rounded, accent: kAccents[1], size: 38),
                title: Text(ctx.tr('Language')),
                trailing: Text(kLanguageNames[sheetRef.watch(localeProvider).languageCode] ?? 'English',
                    style: TextStyle(color: AppTheme.textSecondary)),
                onTap: () {
                  Navigator.of(ctx).pop();
                  showLanguagePicker(context, ref);
                },
              ),
            ),
            Consumer(
              builder: (ctx, sheetRef, _) => ListTile(
                leading: AccentBadge(icon: Icons.auto_awesome_outlined, accent: accentFor('Appearance'), size: 38),
                title: Text(ctx.tr('Appearance')),
                trailing: Text(ctx.tr(sheetRef.watch(appLookProvider) == AppLook.deck ? 'Command deck' : 'Light'),
                    style: TextStyle(color: AppTheme.textSecondary)),
                onTap: () {
                  Navigator.of(ctx).pop();
                  showLookPicker(context, ref);
                },
              ),
            ),
            if (user.societies.length > 1)
              ListTile(
                leading: AccentBadge(icon: Icons.swap_horiz_rounded, accent: kAccents[2], size: 38),
                title: Text(ctx.tr('Switch society')),
                subtitle: Text(user.societies.firstWhere((c) => c.current, orElse: () => user.societies.first).societyName),
                onTap: () {
                  Navigator.of(ctx).pop();
                  showSocietySwitcher(context, ref);
                },
              ),
            ListTile(
              leading: AccentBadge(icon: Icons.help_outline_rounded, accent: accentFor('Help'), size: 38),
              title: Text(ctx.tr('Help')),
              subtitle: Text(ctx.tr('Ask the help assistant')),
              onTap: () {
                Navigator.of(ctx).pop();
                context.go(AppRoutes.helpAssistant);
              },
            ),
            ListTile(
              leading: AccentBadge(icon: Icons.devices_rounded, accent: kAccents[6], size: 38),
              title: Text(ctx.tr('Signed-in devices')),
              onTap: () {
                Navigator.of(ctx).pop();
                context.go(AppRoutes.activeDevices);
              },
            ),
            ListTile(
              leading: AccentBadge(icon: Icons.privacy_tip_outlined, accent: kAccents[1], size: 38),
              title: Text(ctx.tr('Privacy Policy')),
              onTap: () {
                Navigator.of(ctx).pop();
                openLink(context, privacyPolicyUrl);
              },
            ),
            ListTile(
              leading: AccentBadge(icon: Icons.person_remove_outlined, accent: kAccents[2], size: 38),
              title: Text(ctx.tr('Delete my account')),
              onTap: () {
                Navigator.of(ctx).pop();
                openLink(context, deleteAccountUrl);
              },
            ),
            ListTile(
              // Not a service: an error-toned tile, the size and corner of the accent tiles above.
              leading: Container(
                width: 38,
                height: 38,
                decoration: BoxDecoration(color: AppTheme.errorSoft, borderRadius: BorderRadius.circular(38 * 0.32)),
                child: Icon(Icons.logout_rounded, color: AppTheme.error, size: 19),
              ),
              title: Text(ctx.tr('Sign out'), style: TextStyle(color: AppTheme.error)),
              onTap: () {
                Navigator.of(ctx).pop();
                confirmSignOut(context, ref);
              },
            ),
          ],
          );
          },
        );
      },
    ),
  );
}
