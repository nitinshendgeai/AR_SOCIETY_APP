import 'package:ar_society_app/features/auth/domain/entities/user_entity.dart';

/// Which build of the app this is, chosen at compile time with `--dart-define=APP_EDITION=field`.
///
/// * **full** (the default; the web app and any build without the flag): every screen, as before.
/// * **field**: the Android app for the people who work on the ground and for residents (residents and tenants,
///   security, technical staff and gym trainers), and for the people who approve things (admin, committee, manager),
///   who get the Approvals page; the committee officers (Chairman, Secretary, Treasurer) also get the society's
///   reports. A committee member who also holds the Resident role has the resident's screens too. Accounts, finance,
///   administration and data entry stay on the web app: they are not in this build's menu and their addresses bounce
///   to the person's own home.
///
/// Like the menu and route guards, this is a convenience: the backend still refuses every request a role may not make.
class AppEdition {
  static const String _compiled = String.fromEnvironment('APP_EDITION');

  static bool get isField => _compiled == 'field';

  /// Roles that belong in the field build (the exact names the backend seeds, see docs/USERS_AND_ROLES.md).
  static const fieldRoles = <String>{
    'Resident',
    'Tenant',
    'Security Staff',
    'Security Supervisor',
    'Technical Staff',
    'Technical Supervisor',
    'Gym Trainer',
  };

  /// The menu entries (by form code) the field build keeps. Everything else lives on the web app.
  static const fieldFormCodes = <String>{
    'visitors',
    'parcels',
    'domestic_help',
    'complaints',
    'notices',
    'amenities',
    'meetings',
    'polls',
    'documents',
    'certificates',
    'my_bills',
    'edit_my_info',
    'lights_check',          // the electrician's and plumber's monthly check of the common lights
    'gym_desk',              // the Gym Trainer's attendance book
    'staff',                 // the Staff Portal: attendance, duties, checklists for security / technical / gym staff
  };

  /// The committee officers who get the society's reports in the field build (and nothing else of the web app).
  static const officerRoles = <String>{'Committee Chairman', 'Committee Secretary', 'Committee Treasurer'};

  static bool isOfficer(UserEntity user) => user.roles.any(officerRoles.contains);

  /// The report screens (and the pages opened from them) an officer may open in the field build, as address prefixes.
  /// Reports only: no vouchers, approvals, chart of accounts or other entry screens. The server still decides what each
  /// request may do; this only decides what the app shows.
  static const officerReportPaths = <String>[
    '/accounts/statements',     // Financial Statements
    '/accounts/day-book',
    '/accounts/members',        // Members' Ledger
    '/accounts/ledger',         // a ledger's statement, opened from the books
    '/accounts/expenses',       // spend by maintenance element, and its monthly view
    '/accounts/registers',      // Registers (and the Maintenance & Financial Report), Cash & Bank Book
    '/accounts/depreciation',
    '/billing/defaulters',
    '/billing/advance-report',
  ];

  /// Whether [path] (an address, with or without a query) is one of the [officerReportPaths].
  static bool isOfficerReportPath(String path) {
    final q = path.indexOf('?');
    var p = q < 0 ? path : path.substring(0, q);
    if (p.length > 1 && p.endsWith('/')) p = p.substring(0, p.length - 1);
    return officerReportPaths.any((prefix) => p == prefix || p.startsWith('$prefix/'));
  }

  /// The people who decide requests on the phone (the server decides which kinds each of them may decide).
  static bool isApprover(UserEntity user) => !user.isPlatformAdmin && (user.isAdminOrCommittee || user.isManager);

  /// The only web screens an approver may open in the field build, besides the officers' reports.
  static const approverPaths = <String>{'/approvals', '/residents/edit-requests', '/staff/approvals', '/staff/leave-approvals'};

  static bool isApproverPath(String path) {
    final p = path.split('?').first;
    return approverPaths.any((a) => p == a || p.startsWith('$a/'));
  }

  /// Whether [user] may use the field build: an approver, or someone with a field role.
  static bool allowsUser(UserEntity user) {
    if (user.isPlatformAdmin) return false;
    return isApprover(user) || user.roles.any(fieldRoles.contains);
  }

  static const webOnlyMessage =
      'This app is for residents, staff and committee members. Please use the web app for your role.';
}
