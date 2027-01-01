import 'package:flutter/material.dart';
import 'package:ar_society_app/core/config/edition.dart';
import 'package:ar_society_app/core/router/app_router.dart';
import 'package:ar_society_app/features/auth/domain/entities/user_entity.dart';

class AppMenuItem {
  final String formCode;
  final String label;
  final IconData icon;
  final String? route;

  const AppMenuItem(this.formCode, this.label, this.icon, this.route);
}

class AppMenuCategory {
  final String label;
  final IconData icon;
  final List<AppMenuItem> items;

  const AppMenuCategory(this.label, this.icon, this.items);
}

/// Every navigable drawer item, grouped under a parent header, tagged with
/// the form code that gates it (see backend/app/core/rbac_seed.py
/// FORM_DEFINITIONS and the Forms Matrix screen). Which of these a given
/// user sees is entirely server-driven — fetched via GET /roles/forms/mine
/// into myFormCodesProvider — rather than guessed from role-name checks
/// here, so an Admin can regrant/revoke individual screens per role at
/// runtime without an app update. The backend remains the authority
/// regardless: every endpoint still rejects unauthorized reads/writes with
/// a 403 no matter what the drawer shows. Categories with zero granted
/// items are dropped entirely rather than shown empty.
const appMenuCategories = [
  AppMenuCategory('Platform', Icons.public_rounded, [
    AppMenuItem('platform_admin', 'Platform Console', Icons.dashboard_rounded, AppRoutes.platformHome),
  ]),
  AppMenuCategory('People & Residents', Icons.people_alt_rounded, [
    AppMenuItem('residents', 'Residents', Icons.people_outline_rounded, AppRoutes.residentsList),
    AppMenuItem('tenants', 'Tenants', Icons.groups_2_outlined, AppRoutes.tenantsList),
    AppMenuItem('share_register', 'Share Register', Icons.card_membership_rounded, AppRoutes.shareRegister),
    AppMenuItem('transfers', 'Transfers & NOC', Icons.swap_horiz_rounded, AppRoutes.transfers),
    AppMenuItem('agm_manager', 'AGM & Notices', Icons.gavel_rounded, AppRoutes.agm),
    AppMenuItem('pending_resident_changes', 'Pending Resident Changes', Icons.fact_check_outlined, AppRoutes.pendingResidentChanges),
    AppMenuItem('staff', 'Staff', Icons.badge_rounded, AppRoutes.staffHome),
    AppMenuItem('payroll', 'Payroll', Icons.payments_rounded, AppRoutes.payroll),
  ]),
  // Wings and flats are everyday records (who lives where, what is vacant), not
  // just first-time setup, so they sit in the menu rather than only behind the
  // Setup Wizard. They share the wizard's access.
  AppMenuCategory('Property & Parking', Icons.home_work_rounded, [
    AppMenuItem('setup_wizard', 'Wings', Icons.domain_rounded, AppRoutes.wingsList),
    AppMenuItem('setup_wizard', 'Flats', Icons.door_front_door_rounded, AppRoutes.flatsList),
    AppMenuItem('shops', 'Shops', Icons.storefront_rounded, AppRoutes.shops),
    AppMenuItem('parking_management', 'Parking Management', Icons.local_parking_rounded, AppRoutes.parkingManagement),
    AppMenuItem('assets', 'Assets', Icons.inventory_2_rounded, AppRoutes.assets),
    AppMenuItem('structural_audit', 'Structural Audit', Icons.foundation_rounded, AppRoutes.structuralAudit),
  ]),
  AppMenuCategory('Community & Services', Icons.diversity_3_rounded, [
    AppMenuItem('visitors', 'Visitors', Icons.meeting_room_rounded, AppRoutes.visitorsMy),
    AppMenuItem('parcels', 'Parcels', Icons.local_shipping_rounded, AppRoutes.parcels),
    AppMenuItem('domestic_help', 'Domestic help', Icons.cleaning_services_rounded, AppRoutes.domesticHelp),
    AppMenuItem('complaints', 'Complaints', Icons.report_problem_rounded, AppRoutes.complaints),
    AppMenuItem('notices', 'Notices', Icons.campaign_rounded, AppRoutes.notices),
    AppMenuItem('amenities', 'Amenities', Icons.pool_rounded, AppRoutes.amenities),
    AppMenuItem('meetings', 'Managing Committee', Icons.workspace_premium_rounded, AppRoutes.committee),
    AppMenuItem('meetings', 'Meetings', Icons.groups_rounded, AppRoutes.meetings),
    AppMenuItem('polls', 'Polls', Icons.how_to_vote_rounded, AppRoutes.polls),
    AppMenuItem('documents', 'Documents', Icons.folder_open_rounded, AppRoutes.documents),
    AppMenuItem('certificates', 'Certificates & NOC', Icons.verified_outlined, AppRoutes.certificates),
  ]),
  AppMenuCategory('Operations', Icons.build_rounded, [
    AppMenuItem('manager_checklist', "Manager's Checklist", Icons.fact_check_rounded, AppRoutes.managerChecklist),
    AppMenuItem('checklist_templates', 'Checklist Templates', Icons.checklist_rtl_rounded, AppRoutes.checklistTemplates),
    AppMenuItem('inventory', 'Stores', Icons.warehouse_rounded, AppRoutes.stores),
    AppMenuItem('lights_check', 'Lights check', Icons.lightbulb_rounded, AppRoutes.lightsCheck),
    AppMenuItem('gym_desk', 'Gym attendance', Icons.fitness_center_rounded, AppRoutes.gym),
    AppMenuItem('vendors', 'Vendors & Work', Icons.handyman_rounded, AppRoutes.vendorsWork),
    AppMenuItem('vendor_master', 'Vendor Master', Icons.contact_page_rounded, AppRoutes.vendorMaster),
  ]),
  // Day-to-day billing and collection. The books, registers and reports are under Accounts.
  AppMenuCategory('Finance & Maintenance', Icons.payments_rounded, [
    AppMenuItem('maintenance_billing', 'Maintenance Billing', Icons.request_quote_rounded, AppRoutes.maintenanceBilling),
    AppMenuItem('maintenance_elements', 'Maintenance Elements', Icons.tune_rounded, AppRoutes.maintenanceElements),
    AppMenuItem('online_payments', 'Online Payments', Icons.currency_rupee_rounded, AppRoutes.onlinePayments),
    AppMenuItem('defaulters', 'Defaulters', Icons.warning_amber_rounded, AppRoutes.defaulters),
    AppMenuItem('defaulters', 'Advance Report', Icons.savings_rounded, AppRoutes.advanceReport),
    AppMenuItem('vendor_bills', 'Vendor Bills', Icons.request_page_rounded, AppRoutes.vendorBills),
    AppMenuItem('special_levy', 'Special Levy', Icons.price_change_rounded, AppRoutes.specialLevy),
    AppMenuItem('dues_recovery', 'Dues Recovery', Icons.mark_email_unread_rounded, AppRoutes.duesRecovery),
    AppMenuItem('fd_register', 'FD Register', Icons.lock_clock_rounded, AppRoutes.fdRegister),
    AppMenuItem('cheque_register', 'Cheque Register', Icons.local_atm_rounded, AppRoutes.chequeRegister),
    AppMenuItem('shifting', 'Shifting Charges', Icons.fire_truck_rounded, AppRoutes.shifting),
  ]),
  // The Accounts page lists every form, report and register (with a search box); the books and reports people open
  // most are also here so they are one click away and the menu search finds them. The keyboard Gateway of Accounts
  // is reached from the Accounts page and with Alt+G, not from here.
  AppMenuCategory('Accounts & Financial Reports', Icons.menu_book_rounded, [
    AppMenuItem('accounts', 'Accounts', Icons.account_balance_wallet_rounded, AppRoutes.accounts),
    AppMenuItem('accounts', 'Day Book', Icons.receipt_long_rounded, AppRoutes.accountsDayBook),
    AppMenuItem('accounts', 'Cash & Bank Book', Icons.menu_book_rounded, AppRoutes.accountsCashBook),
    AppMenuItem('accounts', "Members' Ledger", Icons.groups_2_rounded, AppRoutes.accountsMembers),
    AppMenuItem('accounts', 'Financial Statements', Icons.summarize_rounded, AppRoutes.accountsStatements),
    AppMenuItem('accounts', 'Registers', Icons.library_books_rounded, AppRoutes.accountsRegisters),
    AppMenuItem('accounts', 'Chart of Accounts', Icons.account_tree_rounded, AppRoutes.accountsChart),
    AppMenuItem('accounts', 'Approvals', Icons.approval_rounded, AppRoutes.accountsApprovals),
  ]),
  AppMenuCategory('Administration & Settings', Icons.admin_panel_settings_rounded, [
    AppMenuItem('users_roles', 'Users & Roles', Icons.people_rounded, AppRoutes.usersList),
    AppMenuItem('permission_matrix', 'Permission Matrix', Icons.rule_rounded, AppRoutes.permissionMatrix),
    AppMenuItem('forms_matrix', 'Forms Matrix', Icons.dashboard_customize_rounded, AppRoutes.formsMatrix),
    AppMenuItem('society_settings', 'Society Settings', Icons.apartment_rounded, AppRoutes.societySettings),
    AppMenuItem('automation', 'Automatic tasks', Icons.autorenew_rounded, AppRoutes.automation),
    AppMenuItem('setup_wizard', 'Setup Wizard', Icons.checklist_rounded, AppRoutes.structureWizard),
  ]),
  // The resident's own screens (granted to the Resident role only).
  AppMenuCategory(residentPaymentsLabel, Icons.receipt_long_rounded, [
    AppMenuItem('my_bills', 'My Bills', Icons.description_rounded, AppRoutes.myBills),
    AppMenuItem('my_shifting', 'Shifting', Icons.moving_rounded, AppRoutes.shiftingMine),
  ]),
  AppMenuCategory('Profile & Help', Icons.person_rounded, [
    AppMenuItem('edit_my_info', 'Edit My Info', Icons.edit_note_rounded, AppRoutes.editMyProfile),
  ]),
];

/// Screens that only make sense for a person with a flat (their bills, their own resident record).
const flatOnlyFormCodes = {'my_bills', 'my_shifting', 'edit_my_info'};

const _approvalsCategory = AppMenuCategory('Approvals', Icons.task_alt_rounded, [
  AppMenuItem('approvals', 'Approvals', Icons.task_alt_rounded, AppRoutes.approvals),
]);

/// The resident's own group; for a resident it comes first, before the shared community screens.
const residentPaymentsLabel = 'Payments';

/// The menu entries [grantedFormCodes] allow, grouped by category, with
/// routes resolved for [user]: people who run the society (admin,
/// committee, manager, security) land on the society-wide Visitors and
/// Complaints lists, everyone else on their own; admin, committee and
/// managers get the staff register rather than the Staff Portal.
///
/// In the field (APK) edition only the screens in [AppEdition.fieldFormCodes] are kept; [fieldEdition] overrides
/// the compiled-in edition (for tests).
List<AppMenuCategory> visibleMenuCategories(Set<String> grantedFormCodes, {UserEntity? user, bool? fieldEdition}) {
  final field = fieldEdition ?? AppEdition.isField;
  final allowed = field ? grantedFormCodes.intersection(AppEdition.fieldFormCodes) : grantedFormCodes;
  // In the field build a committee officer (Chairman, Secretary, Treasurer) also keeps the report screens they are granted.
  final officerReports = field && user != null && AppEdition.isOfficer(user);
  // Approvers in the phone build: their Approvals page, the resident change queue and, without a flat of their own,
  // only the screens they approve on. The staff register stays on the web.
  final approver = field && user != null && AppEdition.isApprover(user);
  var codes = allowed;
  if (approver) {
    if (!officerReports && !user.hasFlat) {
      codes = allowed.intersection(const {'amenities', 'certificates', 'domestic_help'});
    } else if (!officerReports) {
      codes = allowed.difference(const {'staff'});
    }
    if (grantedFormCodes.contains('pending_resident_changes')) codes = {...codes, 'pending_resident_changes'};
  }
  final visible = appMenuCategories
      // The society screens need a society; a platform admin has none, so they see only the console.
      .where((category) => user?.isPlatformAdmin != true || category.label == 'Platform')
      .map((category) => AppMenuCategory(
            category.label,
            category.icon,
            category.items
                .where((item) =>
                    codes.contains(item.formCode) ||
                    (officerReports &&
                        grantedFormCodes.contains(item.formCode) &&
                        item.route != null &&
                        AppEdition.isOfficerReportPath(item.route!)))
                // A flat's own screens are for people who live in a flat, whatever the grants say.
                .where((item) => user == null || user.hasFlat || !flatOnlyFormCodes.contains(item.formCode))
                .map((item) => _resolveFor(item, user))
                .toList(),
          ))
      .where((category) => category.items.isNotEmpty)
      .toList();
  if (approver) visible.insert(0, _approvalsCategory);
  if (user?.hasFlat != true) return visible;
  // A resident's money comes first: their bills, then the community screens, then their profile.
  final payments = visible.where((c) => c.label == residentPaymentsLabel).toList();
  return [...payments, ...visible.where((c) => c.label != residentPaymentsLabel)];
}

AppMenuItem _resolveFor(AppMenuItem item, UserEntity? user) {
  final societyId = user?.societyId;
  if (user == null || societyId == null) return item;
  final societyWide = user.isAdminOrCommittee || user.isManager || user.isSecurity;
  if (!societyWide) return item;
  // The Staff Portal is a staff member's own workspace (attendance,
  // duties…); people who manage staff but aren't staff themselves get the
  // staff register instead.
  final managesStaff = user.isAdminOrCommittee || user.isManager;
  final route = switch (item.route) {
    AppRoutes.visitorsMy => AppRoutes.visitorsSociety.replaceFirst(':societyId', societyId),
    AppRoutes.complaints => AppRoutes.complaintsSociety.replaceFirst(':societyId', societyId),
    AppRoutes.staffHome when managesStaff => AppRoutes.staffList,
    _ => item.route,
  };
  return route == item.route ? item : AppMenuItem(item.formCode, item.label, item.icon, route);
}

/// The menu entries whose name, or whose group's name, contains [query] (ignoring case and extra spaces), in menu order.
/// [translate] also lets a person search in the language they read the menu in (Marathi, Hindi) as well as English.
/// An empty query matches nothing: the caller shows the grouped menu instead.
List<(AppMenuCategory, AppMenuItem)> searchMenu(
  List<AppMenuCategory> menu,
  String query, {
  String Function(String)? translate,
}) {
  final q = query.trim().toLowerCase();
  if (q.isEmpty) return const [];
  bool hit(String label) =>
      label.toLowerCase().contains(q) || (translate != null && translate(label).toLowerCase().contains(q));
  return [
    for (final c in menu)
      for (final i in c.items)
        if (i.route != null && (hit(i.label) || hit(c.label))) (c, i),
  ];
}

/// One tab of the phone's bottom bar.
class PhoneTab {
  final String label;
  final IconData icon;
  final String route;

  /// Other pages that belong under this tab (a hub's screens), so the tab stays lit while the person is on one.
  final List<String> alsoRoutes;
  const PhoneTab(this.label, this.icon, this.route, {this.alsoRoutes = const []});
}

/// The three groups the society's managers move between on a phone. Each is a page listing the screens of one or more
/// menu groups, limited to what the person is granted; a hub with nothing granted is not offered at all.
enum MenuHub {
  operations('operations', 'Operations', Icons.build_circle_rounded,
      ['Community & Services', 'Operations', 'Property & Parking']),
  finance('finance', 'Finance', Icons.account_balance_wallet_rounded,
      ['Finance & Maintenance', 'Accounts & Financial Reports']),
  people('people', 'People', Icons.people_alt_rounded, ['People & Residents']);

  final String slug;
  final String label;
  final IconData icon;

  /// Menu group names (see [appMenuCategories]) shown on this hub, in this order.
  final List<String> groups;
  const MenuHub(this.slug, this.label, this.icon, this.groups);

  String get route => '/hub/$slug';

  static MenuHub? fromSlug(String slug) {
    for (final h in values) {
      if (h.slug == slug) return h;
    }
    return null;
  }

  /// The groups of [visible] that belong on this hub, in the hub's order, each with only the screens the person has.
  List<AppMenuCategory> categoriesIn(List<AppMenuCategory> visible) => [
        for (final name in groups)
          for (final c in visible)
            if (c.label == name && c.items.any((i) => i.route != null)) c,
      ];
}

/// Short names for the bottom bar, where the menu's name is too long for it.
const _tabLabels = {'my_bills': 'Bills', 'maintenance_billing': 'Billing', 'gym_desk': 'Gym', 'vendor_bills': 'Vendor Bill'};

/// The screens each kind of person reaches for most, in order. The bar takes the
/// first three they are allowed to open; "Home" and "More" are always there.
List<String> _tabPreference(UserEntity user) {
  if (user.isAdminOrCommittee || user.isManager) {
    return const ['visitors', 'complaints', 'maintenance_billing', 'notices'];
  }
  if (user.isSecurity) return const ['visitors', 'notices', 'complaints'];
  if (user.hasFlat) return const ['my_bills', 'visitors', 'notices', 'complaints'];
  if (userRoleHome(user) == AppRoutes.officeHome) return const ['accounts', 'vendor_bills', 'notices', 'documents'];
  // Field staff: the Gym Trainer's attendance book comes first (only he is granted it).
  return const ['gym_desk', 'notices', 'complaints', 'visitors'];
}

/// Home plus up to three screens for [user], limited to what [grantedFormCodes]
/// allow. Routes are resolved the way the menu does (society-wide lists for the
/// people who run the society).
List<PhoneTab> phoneTabsFor(UserEntity user, Set<String> grantedFormCodes, {bool? fieldEdition}) {
  final field = fieldEdition ?? AppEdition.isField;
  final approver = field && AppEdition.isApprover(user);
  final menu = visibleMenuCategories(grantedFormCodes, user: user, fieldEdition: field);
  final byCode = <String, AppMenuItem>{};
  for (final c in menu) {
    for (final i in c.items) {
      if (i.route != null) byCode.putIfAbsent(i.formCode, () => i);
    }
  }
  const approvals = PhoneTab('Approvals', Icons.task_alt_rounded, AppRoutes.approvals,
      alsoRoutes: [AppRoutes.pendingResidentChanges, AppRoutes.staffApprovals, AppRoutes.leaveApprovals]);
  final home = userRoleHome(user, fieldEdition: field);
  final tabs = <PhoneTab>[if (home != AppRoutes.approvals) PhoneTab('Home', Icons.home_rounded, home), approvals];
  if (!approver) tabs.removeLast();
  // An approver who lives here: Approvals beside their own bills and visitors.
  if (approver && user.hasFlat) {
    for (final code in const ['my_bills', 'visitors']) {
      final item = byCode[code];
      if (item != null) tabs.add(PhoneTab(_tabLabels[code] ?? item.label, item.icon, item.route!));
    }
    return tabs;
  }
  // Without a flat, only a committee officer has more to reach than Approvals: the reports.
  if (approver && !AppEdition.isOfficer(user)) return tabs;
  // The people who run the society get Operations, Finance and People: one page each, holding everything they are
  // granted in that area, instead of three single screens.
  if (user.isAdminOrCommittee || user.isManager) {
    for (final hub in MenuHub.values) {
      final groups = hub.categoriesIn(menu);
      if (groups.isEmpty) continue;
      tabs.add(PhoneTab(hub.label, hub.icon, hub.route, alsoRoutes: [
        for (final c in groups)
          for (final i in c.items)
            if (i.route != null) i.route!,
      ]));
    }
    return tabs;
  }
  for (final code in _tabPreference(user)) {
    final item = byCode[code];
    if (item == null) continue;
    tabs.add(PhoneTab(_tabLabels[code] ?? item.label, item.icon, item.route!));
    if (tabs.length == 4) break;
  }
  return tabs;
}

/// The third crumb for a page opened from a menu entry (a register, a report, a voucher form), or null when the page
/// is the entry itself or has no known name. Only pages whose name is known are named; nothing is guessed from the
/// address.
String? subPageLabel(String path) {
  final q = path.indexOf('?');
  var p = q < 0 ? path : path.substring(0, q);
  if (p.length > 1 && p.endsWith('/')) p = p.substring(0, p.length - 1);
  const exact = <String, String>{
    AppRoutes.accountsDayBook: 'Day Book',
    AppRoutes.accountsCashBook: 'Cash & Bank Book',
    AppRoutes.accountsInvoices: 'Invoice Register',
    AppRoutes.accountsBills: 'Bills Register',
    AppRoutes.accountsRecurring: 'Monthly Expenses',
    AppRoutes.accountsPettyCash: 'Petty Cash',
    AppRoutes.accountsRegisterPettyCash: 'Petty Cash Book',
    AppRoutes.accountsRegisterExpenses: 'Expenses Register',
    AppRoutes.accountsTdsLedger: 'TDS Ledger',
    AppRoutes.accountsDeveloperAdvance: 'Developer Maintenance Advance',
    AppRoutes.accountsDepreciation: 'Depreciation',
    AppRoutes.accountsReceivable: 'Outstanding Receivable',
    AppRoutes.accountsPayable: 'Outstanding Payable',
    AppRoutes.accountsMembers: "Members' Ledger",
    AppRoutes.accountsApprovals: 'Approvals',
    AppRoutes.accountsChart: 'Chart of Accounts',
    AppRoutes.shiftingNew: 'New shifting request',
    AppRoutes.shiftingRegister: 'Shifting register',
    AppRoutes.shiftingSettings: 'Shifting settings',
    AppRoutes.accountsExpenses: 'Spend by Maintenance Element',
    AppRoutes.accountsExpensesMonthly: 'Element-wise Expenses',
    AppRoutes.accountsStatements: 'Financial Statements',
    AppRoutes.accountsExpenseNew: 'New Expense',
    AppRoutes.accountsVoucherNew: 'New Voucher',
    // The Accounts Agent has no menu entry of its own (it opens from the dashboard), so each page names itself.
    AppRoutes.accountsAgentFindings: 'Findings',
    AppRoutes.accountsAgentApprovals: 'Approvals',
    AppRoutes.accountsAgentLearning: 'Learning & Settings',
    AppRoutes.accountsAgentCompliance: 'Bye-law Intelligence',
    AppRoutes.accountsAgentLegalLibrary: 'Legal Library',
    AppRoutes.accountsAgentContractReview: 'Contract Review',
    AppRoutes.accountsAgentSocietyRuleNew: 'New Society Rule',
    AppRoutes.accountsAgentLedgerMap: 'Element → Ledger Map',
    AppRoutes.accountsAgentResolutions: 'Resolutions',
    AppRoutes.accountsAgentStatutory: 'Statutory Calendar',
    AppRoutes.accountsAgentRecovery: 'Dues Recovery',
    AppRoutes.accountsAgentAsk: 'Ask the Agent',
    AppRoutes.accountsAgentChat: 'Assistant',
    AppRoutes.accountsAgentEntryDraft: 'Draft an Entry',
    AppRoutes.accountsAgentNotices: 'Notices & Agendas',
  };
  final named = exact[p];
  if (named != null) return named;
  const reports = {
    'trial-balance': 'Trial Balance',
    'income-expenditure': 'Income & Expenditure',
    'balance-sheet': 'Balance Sheet',
    'receipts-payments': 'Receipts & Payments',
    'funds': 'Schedule of Funds',
  };
  final report = RegExp('^${RegExp.escape(AppRoutes.accountsStatements)}/([a-z-]+)\$').firstMatch(p);
  if (report != null) return reports[report.group(1)];
  if (RegExp(r'^/accounts/ledger/[^/]+$').hasMatch(p)) return 'Ledger';
  if (RegExp(r'^/accounts/vouchers/[^/]+/edit$').hasMatch(p)) return 'Edit Voucher';
  if (RegExp(r'^/accounts-agent/findings/[^/]+$').hasMatch(p)) return 'Finding';
  if (RegExp(r'^/accounts-agent/proposals/[^/]+$').hasMatch(p)) return 'Correction Proposal';
  if (RegExp(r'^/accounts-agent/legal-library/rules/[^/]+/revise$').hasMatch(p)) return 'Revise Rule';
  return null;
}
