import 'package:flutter_test/flutter_test.dart';
import 'package:ar_society_app/core/config/edition.dart';
import 'package:ar_society_app/core/navigation/app_menu.dart';
import 'package:ar_society_app/core/navigation/route_access.dart';
import 'package:ar_society_app/core/router/app_router.dart' show AppRoutes, userRoleHome;
import 'package:ar_society_app/features/auth/domain/entities/user_entity.dart';

UserEntity _user(List<String> roles) => UserEntity(
    id: 'u', email: 'a@b.c', fullName: 'A B', roles: roles, societyId: 's1', termsAccepted: true);

// Every form code a society admin is granted, i.e. the full menu.
const _everything = {
  'platform_admin', 'residents', 'tenants', 'pending_resident_changes', 'staff', 'setup_wizard', 'shops', 'share_register', 'transfers', 'agm_manager', 'payroll', 'structural_audit', 'special_levy', 'dues_recovery', 'fd_register', 'cheque_register',
  'parking_management', 'assets', 'visitors', 'parcels', 'domestic_help', 'complaints', 'notices', 'amenities',
  'meetings', 'polls', 'documents', 'certificates', 'manager_checklist', 'checklist_templates', 'inventory', 'vendors',
  'vendor_master', 'maintenance_billing', 'maintenance_elements', 'online_payments', 'defaulters', 'vendor_bills',
  'bank_reconciliation', 'accounts', 'users_roles', 'permission_matrix', 'forms_matrix', 'society_settings',
  'automation', 'my_bills', 'edit_my_info',
};

// Granted forms with no menu entry of their own: Bank Reconciliation is opened from the Accounts page (Books), and its
// form still decides who may open it there.
const _noMenuEntry = {'bank_reconciliation'};

Set<String> _codes(Set<String> granted, UserEntity u, {required bool field}) => {
      for (final c in visibleMenuCategories(granted, user: u, fieldEdition: field))
        for (final i in c.items) i.formCode,
    };

void main() {
  group('who may use the field build', () {
    test('residents, tenants, security, technical and gym staff', () {
      for (final role in ['Resident', 'Tenant', 'Security Staff', 'Security Supervisor', 'Technical Staff', 'Technical Supervisor', 'Gym Trainer']) {
        expect(AppEdition.allowsUser(_user([role])), isTrue, reason: role);
      }
    });

    test('the committee officers (Chairman, Secretary, Treasurer) may sign in, with or without a flat', () {
      for (final role in ['Committee Chairman', 'Committee Secretary', 'Committee Treasurer']) {
        expect(AppEdition.allowsUser(_user([role])), isTrue, reason: role);
        expect(AppEdition.allowsUser(_user([role, 'Resident'])), isTrue, reason: '$role + Resident');
      }
    });

    test('approvers may sign in: admin, manager and every committee member', () {
      for (final role in ['Society Admin', 'Committee Member', 'Manager']) {
        expect(AppEdition.allowsUser(_user([role])), isTrue, reason: role);
        expect(AppEdition.allowsUser(_user([role, 'Resident'])), isTrue, reason: '$role + Resident');
        expect(AppEdition.isApprover(_user([role])), isTrue, reason: role);
      }
    });

    test('the platform admin and office data-entry logins stay on the web app', () {
      for (final role in ['Platform Admin', 'Accounts Entry']) {
        expect(AppEdition.allowsUser(_user([role])), isFalse, reason: role);
      }
      expect(AppEdition.isApprover(_user(['Resident'])), isFalse);
      expect(AppEdition.isApprover(_user(['Security Supervisor'])), isFalse);
    });
  });

  group('the field menu', () {
    final u = _user(['Resident']);

    test('keeps only the field screens', () {
      expect(_codes(_everything, u, field: true), _everything.intersection(AppEdition.fieldFormCodes));
    });

    test('has no accounts, finance, administration or operations screens', () {
      final codes = _codes(_everything, u, field: true);
      for (final web in ['accounts', 'maintenance_billing', 'vendors', 'inventory', 'users_roles', 'society_settings', 'residents', 'platform_admin']) {
        expect(codes.contains(web), isFalse, reason: web);
      }
    });

    test('the full build is unchanged', () {
      expect(_codes(_everything, u, field: false), _everything.difference(_noMenuEntry));
    });
  });

  group('committee officers in the field build', () {
    final officer = _user(['Committee Treasurer']);
    const granted = {'accounts', 'defaulters', 'notices', 'complaints', 'visitors'};

    test('the menu adds the report screens, and only those', () {
      final routes = {
        for (final c in visibleMenuCategories(granted, user: officer, fieldEdition: true))
          for (final i in c.items) i.label: i.route,
      };
      for (final report in ['Day Book', 'Cash & Bank Book', "Members' Ledger", 'Financial Statements', 'Registers', 'Defaulters', 'Advance Report']) {
        expect(routes.containsKey(report), isTrue, reason: report);
      }
      for (final entry in ['Accounts', 'Chart of Accounts']) {
        expect(routes.containsKey(entry), isFalse, reason: entry);
      }
      // "Approvals" here is the requests page, never the accounting voucher approvals.
      expect(routes.values, isNot(contains(AppRoutes.accountsApprovals)));
      expect(routes['Approvals'], AppRoutes.approvals);
    });

    test('a person with no accounts grant gets no report screens', () {
      final codes = _codes({'notices'}, officer, field: true);
      expect(codes.contains('accounts'), isFalse);
    });

    test('other people in the field build still get no report screens', () {
      final resident = _user(['Resident']);
      final codes = _codes(granted, resident, field: true);
      expect(codes.contains('accounts'), isFalse);
      expect(codes.contains('defaulters'), isFalse);
    });

    RouteDenial? deny(String path, {bool officer = true}) => routeDenial(
        path: path, home: '/office', platformAdmin: false, granted: _everything, fieldEdition: true, officerReports: officer);

    test('the guard opens the reports but bounces entry screens', () {
      for (final path in ['/accounts/statements', '/accounts/statements/balance-sheet', '/accounts/day-book', '/accounts/members',
        '/accounts/registers', '/accounts/registers/cash-bank', '/accounts/depreciation', '/accounts/expenses/monthly',
        '/billing/defaulters', '/billing/advance-report']) {
        expect(deny(path), isNull, reason: path);
      }
      for (final path in ['/accounts', '/accounts/vouchers/new', '/accounts/chart', '/accounts/approvals', '/accounts/expense/new',
        '/billing/maintenance', '/users', '/society-settings']) {
        expect(deny(path)?.location, '/office', reason: path);
      }
    });

    test('without the officer flag the guard is as before', () {
      expect(deny('/accounts/day-book', officer: false)?.location, '/office');
    });
  });

  group('the web app and the full build are not touched by the officer rule', () {
    const granted = {'accounts', 'defaulters', 'notices', 'complaints', 'visitors', 'users_roles', 'maintenance_billing'};

    test('the menu is the same for every committee role and admin in the full build', () {
      for (final role in ['Committee Treasurer', 'Committee Chairman', 'Committee Member', 'Society Admin', 'Manager']) {
        expect(_codes(granted, _user([role]), field: false), granted, reason: role);
      }
    });

    test('the route guard in the full build follows the grants only, officer or not', () {
      for (final officer in [true, false]) {
        for (final path in ['/accounts', '/accounts/vouchers/new', '/accounts/approvals', '/users', '/billing/maintenance']) {
          expect(
              routeDenial(path: path, home: '/admin', platformAdmin: false, granted: granted, fieldEdition: false, officerReports: officer),
              isNull,
              reason: path);
        }
        expect(
            routeDenial(path: '/vendors/master', home: '/admin', platformAdmin: false, granted: granted, fieldEdition: false, officerReports: officer)
                ?.location,
            '/admin',
            reason: 'not granted');
      }
    });

    test('admins and officers keep their own dashboards', () {
      expect(userRoleHome(_user(['Society Admin'])), AppRoutes.adminHome);
      expect(userRoleHome(_user(['Committee Treasurer'])), AppRoutes.committeeHome);
      expect(userRoleHome(_user(['Committee Treasurer', 'Resident'])), AppRoutes.committeeHome);
    });

    test('an admin gets no report screens from the officer rule in the field build either', () {
      final admin = _user(['Society Admin']);
      expect(_codes(granted, admin, field: true).contains('accounts'), isFalse);
    });
  });

  group('field route guard', () {
    RouteDenial? deny(String path) =>
        routeDenial(path: path, home: '/resident', platformAdmin: false, granted: _everything, fieldEdition: true);

    test('bounces management screens even when granted', () {
      for (final path in ['/accounts', '/billing/maintenance', '/users', '/vendors/master', '/stores', '/society-settings']) {
        expect(deny(path)?.location, '/resident', reason: path);
      }
    });

    test('leaves the field screens alone', () {
      expect(deny('/staff'), isNull);
      expect(deny('/residents/me'), isNull);
    });

    test('the full build still follows the grants', () {
      expect(
          routeDenial(path: '/accounts', home: '/admin', platformAdmin: false, granted: _everything, fieldEdition: false),
          isNull);
    });
  });

  group('approvers in the field build', () {
    Map<String, String?> menu(List<String> roles) => {
          for (final c in visibleMenuCategories(_everything, user: _user(roles), fieldEdition: true))
            for (final i in c.items) i.label: i.route,
        };
    List<String> tabs(List<String> roles) =>
        [for (final t in phoneTabsFor(_user(roles), _everything, fieldEdition: true)) t.label];

    test('without a flat the menu is the approvals and nothing else', () {
      for (final role in ['Society Admin', 'Manager', 'Committee Member']) {
        expect(menu([role]).keys.toSet(),
            {'Approvals', 'Pending Resident Changes', 'Domestic help', 'Amenities', 'Certificates & NOC'},
            reason: role);
        expect(userRoleHome(_user([role]), fieldEdition: true), AppRoutes.approvals);
        expect(tabs([role]), ['Approvals']);
      }
    });

    test('a committee member who is a resident keeps the flat and gets an Approvals tab', () {
      for (final role in ['Committee Member', 'Committee Treasurer']) {
        final roles = [role, 'Resident'];
        final labels = menu(roles).keys.toSet();
        expect(labels, containsAll(['My Bills', 'Edit My Info', 'Visitors', 'Complaints', 'Approvals']), reason: role);
        expect(labels.contains('Staff'), role == 'Committee Treasurer', reason: 'officers keep what they had');
        expect(userRoleHome(_user(roles), fieldEdition: true), AppRoutes.residentHome);
        expect(tabs(roles), ['Home', 'Approvals', 'Bills', 'Visitors']);
      }
    });

    test('an officer without a flat still reaches the reports', () {
      expect(menu(['Committee Treasurer']).keys, containsAll(['Approvals', 'Day Book', 'Financial Statements']));
      expect(tabs(['Committee Treasurer']).first, 'Approvals');
      expect(tabs(['Committee Treasurer']), contains('Finance'));
    });

    test('the guard opens the approval pages to approvers only', () {
      RouteDenial? deny(String path, bool approver) => routeDenial(
          path: path, home: '/resident', platformAdmin: false, granted: _everything, fieldEdition: true, approver: approver);
      for (final path in [AppRoutes.approvals, AppRoutes.pendingResidentChanges, AppRoutes.staffApprovals, AppRoutes.leaveApprovals]) {
        expect(deny(path, true), isNull, reason: path);
      }
      for (final path in [AppRoutes.approvals, AppRoutes.pendingResidentChanges, AppRoutes.leaveApprovals]) {
        expect(deny(path, false)?.location, '/resident', reason: path);
      }
      expect(deny('/residents', true)?.location, '/resident');
      expect(deny('/accounts/approvals', true)?.location, '/resident');
    });

    test('residents and staff see no change', () {
      expect(menu(['Resident']).containsKey('Approvals'), isFalse);
      expect(tabs(['Resident']), isNot(contains('Approvals')));
      expect(tabs(['Security Supervisor']), isNot(contains('Approvals')));
    });
  });
}
