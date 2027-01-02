import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:ar_society_app/core/api/api_client.dart';
import 'package:ar_society_app/features/approvals/data/approvals_api.dart';
import 'package:ar_society_app/features/approvals/presentation/screens/approvals_hub_screen.dart';
import 'package:ar_society_app/features/approvals/presentation/screens/leave_approvals_screen.dart';
import 'package:ar_society_app/features/auth/domain/entities/user_entity.dart';
import 'package:ar_society_app/features/auth/presentation/providers/auth_provider.dart';
import 'package:ar_society_app/features/users/presentation/providers/user_providers.dart' show myFormCodesProvider;

const _forms = [
  'pending_resident_changes', 'certificates', 'amenities', 'domestic_help', 'staff', 'shifting', 'maintenance_billing'
];

class _Api extends ApprovalsApi {
  _Api({this.fails = false});
  final bool fails;
  final decided = <String>[];

  @override
  Future<int> waiting(ApprovalKind kind, String societyId) async {
    if (fails) throw Exception('offline');
    return kind == ApprovalKind.leave ? 2 : 0;
  }

  @override
  Future<List<LeaveRequestItem>> pendingLeaves(String societyId) async => [
        LeaveRequestItem.fromJson({
          'id': 'l1', 'staff_id': 's1', 'leave_type': 'casual', 'from_date': '2027-01-05', 'to_date': '2027-01-06',
          'total_days': 2, 'reason': 'Family work',
        })
      ];

  @override
  Future<Map<String, String>> staffNames(String societyId) async => {'s1': 'Sample Guard'};

  @override
  Future<void> approveLeave(String id) async => decided.add('approve $id');

  @override
  Future<void> rejectLeave(String id, String reason) async => decided.add('reject $id $reason');
}

Future<void> _show(WidgetTester tester, Widget screen, _Api api, String role) async {
  tester.view.physicalSize = const Size(360, 1100); // tall enough for every row
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.reset);
  await tester.pumpWidget(ProviderScope(
    overrides: [
      approvalsApiProvider.overrideWithValue(api),
      currentUserProvider.overrideWithValue(UserEntity(
          id: 'u', email: 'a@b.c', fullName: 'A B', roles: [role], societyId: 'soc', termsAccepted: true)),
      myFormCodesProvider.overrideWith((ref) async => _forms),
    ],
    child: MaterialApp(home: screen),
  ));
  await tester.pumpAndSettle();
}

void main() {
  setUp(ApiClient.initialize);

  testWidgets('the committee sees every kind, with the count waiting', (tester) async {
    await _show(tester, const ApprovalsHubScreen(), _Api(), 'Committee Member');
    for (final kind in ApprovalKind.values) {
      expect(find.byKey(Key('approvals-${kind.name}')), findsOneWidget, reason: kind.name);
    }
    expect(find.text('2 waiting for you'), findsOneWidget);
    expect(tester.takeException(), isNull);
  });

  testWidgets('a manager sees only what a manager may decide', (tester) async {
    await _show(tester, const ApprovalsHubScreen(), _Api(), 'Manager');
    expect(find.byKey(const Key('approvals-amenities')), findsOneWidget);
    expect(find.byKey(const Key('approvals-attendance')), findsOneWidget);
    expect(find.byKey(const Key('approvals-leave')), findsOneWidget);
    for (final kind in ['residentChanges', 'certificates', 'domesticHelp']) {
      expect(find.byKey(Key('approvals-$kind')), findsNothing, reason: kind);
    }
  });

  testWidgets('a failed count is never shown as nothing waiting', (tester) async {
    await _show(tester, const ApprovalsHubScreen(), _Api(fails: true), 'Society Admin');
    expect(find.text('Could not load. Pull down to try again.'), findsOneWidget);
    expect(find.text('Nothing waiting for you'), findsNothing);
  });

  testWidgets('leave is approved only after confirming, and rejected only with a reason', (tester) async {
    final api = _Api();
    await _show(tester, const LeaveApprovalsScreen(), api, 'Manager');
    expect(find.text('Sample Guard'), findsOneWidget);

    await tester.tap(find.text('Approve'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Cancel'));
    await tester.pumpAndSettle();
    expect(api.decided, isEmpty);

    await tester.tap(find.text('Approve'));
    await tester.pumpAndSettle();
    await tester.tap(find.descendant(of: find.byType(AlertDialog), matching: find.text('Approve')));
    await tester.pumpAndSettle(const Duration(seconds: 5));
    expect(api.decided, ['approve l1']);

    await tester.tap(find.text('Reject'));
    await tester.pumpAndSettle();
    await tester.enterText(find.byType(TextFormField), 'Too many away');
    await tester.tap(find.text('Reject').last);
    await tester.pumpAndSettle(const Duration(seconds: 5));
    expect(api.decided, ['approve l1', 'reject l1 Too many away']);
  });
}
