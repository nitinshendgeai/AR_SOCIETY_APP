import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:ar_society_app/core/theme/app_theme.dart';
import 'package:ar_society_app/features/accounts/presentation/widgets/accounts_catalogue.dart';
import 'package:ar_society_app/features/auth/domain/entities/user_entity.dart';
import 'package:ar_society_app/features/auth/presentation/providers/auth_provider.dart';
import 'package:ar_society_app/features/duplicates/data/duplicates_api.dart';
import 'package:ar_society_app/features/duplicates/presentation/duplicate_check_screen.dart';
import 'package:ar_society_app/features/duplicates/presentation/duplicate_tag.dart';

Map<String, dynamic> _group(String level) => {
      'key': 'g0',
      'level': level,
      'why': 'Same flat, amount and reference (UTR1).',
      'entries': [
        {'type': 'payment', 'id': 'p1', 'number': 'R-1', 'label': 'Receipt R-1 · Flat 101', 'date': '2026-12-01', 'amount': '2500.00', 'reference': 'UTR1', 'detail': 'cheque'},
        {'type': 'payment', 'id': 'p2', 'number': 'R-2', 'label': 'Receipt R-2 · Flat 101', 'date': '2026-12-01', 'amount': '2500.00', 'reference': 'UTR1', 'detail': 'cheque'},
      ],
    };

UserEntity _user(String role) =>
    UserEntity(id: 'u', email: 'a@t.com', fullName: 'Asha', roles: [role], societyId: 's1', termsAccepted: true);

Widget _screen(String role, List<Map<String, dynamic>> groups) => ProviderScope(
      overrides: [
        currentUserProvider.overrideWithValue(_user(role)),
        duplicateGroupsProvider('s1').overrideWith((ref) async => [for (final g in groups) DuplicateGroup.fromJson(g)]),
      ],
      child: MaterialApp(theme: AppTheme.lightTheme, home: const DuplicateCheckScreen()),
    );

void main() {
  void phone(WidgetTester t) {
    t.view.physicalSize = const Size(420, 1600);
    t.view.devicePixelRatio = 1.0;
    addTearDown(t.view.resetPhysicalSize);
    addTearDown(t.view.resetDevicePixelRatio);
  }

  test('flags read as {type: {id: level}} and ignore levels they do not know', () {
    final f = DuplicateFlags.fromJson({
      'payment': {'p1': 'confirmed', 'p2': 'possible', 'p3': 'strange'},
      'voucher': {'v1': 'marked'},
    });
    expect(f.of('payment', 'p1'), DuplicateLevel.confirmed);
    expect(f.of('payment', 'p2'), DuplicateLevel.possible);
    expect(f.of('payment', 'p3'), isNull);
    expect(f.of('voucher', 'v1'), DuplicateLevel.marked);
    expect(f.of('vendor_invoice', 'x'), isNull);
    expect(DuplicateFlags.none.of('payment', 'p1'), isNull);
  });

  testWidgets('the tag says it in words, not only in colour', (t) async {
    await t.pumpWidget(MaterialApp(
        theme: AppTheme.lightTheme,
        home: Scaffold(body: Column(children: [for (final l in DuplicateLevel.values) DuplicateTag(l)]))));
    expect(find.text('Duplicate'), findsOneWidget);
    expect(find.text('Possible duplicate'), findsOneWidget);
    expect(find.text('Marked duplicate'), findsOneWidget);
  });

  testWidgets('the Society Admin sees each group, ticks entries and gets Reverse and Not a duplicate', (t) async {
    phone(t);
    await t.pumpWidget(_screen('Society Admin', [_group('confirmed')]));
    await t.pumpAndSettle();
    expect(find.text('Receipt R-1 · Flat 101'), findsOneWidget);
    expect(find.text('Receipt R-2 · Flat 101'), findsOneWidget);
    expect(find.text('Reverse (1)'), findsNothing); // nothing ticked yet
    await t.tap(find.byType(Checkbox).last);
    await t.pumpAndSettle();
    expect(find.text('Reverse (1)'), findsOneWidget);
    expect(find.text('Not a duplicate'), findsOneWidget);
  });

  testWidgets('nobody else can tick or reverse', (t) async {
    phone(t);
    await t.pumpWidget(_screen('Manager', [_group('possible')]));
    await t.pumpAndSettle();
    await t.tap(find.byType(Checkbox).first, warnIfMissed: false);
    await t.pumpAndSettle();
    expect(find.textContaining('Reverse ('), findsNothing);
  });

  testWidgets('an empty list says nothing was found', (t) async {
    phone(t);
    await t.pumpWidget(_screen('Society Admin', const []));
    await t.pumpAndSettle();
    expect(find.text('No duplicates found'), findsOneWidget);
  });

  test('Duplicate Check is on the Accounts page for the Society Admin only', () {
    expect(accountsCatalogue(fy: '2026-27').any((e) => e.title == 'Duplicate Check'), isFalse);
    expect(accountsCatalogue(fy: '2026-27', duplicateCheck: true).any((e) => e.title == 'Duplicate Check'), isTrue);
  });
}
