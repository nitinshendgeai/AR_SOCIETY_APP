import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:ar_society_app/features/staff/data/daily_checklist_api.dart';
import 'package:ar_society_app/features/staff/presentation/screens/daily_checklist_report_screen.dart';
import 'package:ar_society_app/features/staff/presentation/widgets/daily_checklist_card.dart';

class _FakeApi extends DailyChecklistApi {
  final List<DailyChecklist> lists;
  final ticks = <String, bool>{};
  final askedDays = <DateTime?>[];
  _FakeApi(this.lists) : super(dio: Dio());
  @override
  Future<List<DailyChecklist>> mine({DateTime? day}) async {
    askedDays.add(day);
    return [
        for (final c in lists)
          DailyChecklist(id: c.id, name: c.name, items: [
            for (final i in c.items) DailyItem(id: i.id, title: i.title, done: ticks[i.id] ?? i.done),
          ]),
    ];
  }
  @override
  Future<List<DailyPersonReport>> report(String templateId, DateTime day) async => [
        DailyPersonReport(name: 'Asha', roles: const ['Accounts Entry'], doneCount: 1, total: 2, items: [
          (title: 'Match bank book', done: true, tickedAt: DateTime.utc(2026, 12, 12, 4, 30)),
          (title: 'Post accruals', done: false, tickedAt: null),
        ]),
        const DailyPersonReport(name: 'Ravi', roles: ['Accounts Entry'], doneCount: 0, total: 2, items: []),
      ];
  @override
  Future<void> tick(String itemId, bool done) async => ticks[itemId] = done;
}

Widget _app(DailyChecklistApi api) => ProviderScope(
      overrides: [dailyChecklistApiProvider.overrideWithValue(api)],
      child: const MaterialApp(home: Scaffold(body: SingleChildScrollView(child: DailyChecklistCard()))),
    );

void main() {
  testWidgets("shows the checklist made for the person's role and saves a tick", (tester) async {
    final api = _FakeApi([
      const DailyChecklist(id: 'c1', name: 'Month-end close', items: [
        DailyItem(id: 'i1', title: 'Match bank book'),
        DailyItem(id: 'i2', title: 'Post accruals'),
      ]),
    ]);
    await tester.pumpWidget(_app(api));
    await tester.pumpAndSettle();
    expect(find.text('Month-end close'), findsOneWidget);
    expect(find.text('0 / 2'), findsOneWidget);
    await tester.tap(find.byKey(const Key('daily-item-i1')));
    await tester.pumpAndSettle();
    expect(api.ticks['i1'], isTrue);
    expect(find.text('1 / 2'), findsOneWidget);
  });

  testWidgets('an earlier day can be opened by date and is read only', (tester) async {
    final api = _FakeApi([
      const DailyChecklist(id: 'c1', name: 'Month-end close', items: [DailyItem(id: 'i1', title: 'Match bank book')]),
    ]);
    await tester.pumpWidget(_app(api));
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('daily-read-only')), findsNothing);
    await tester.tap(find.byKey(const Key('daily-prev-day')));
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('daily-read-only')), findsOneWidget);
    expect(api.askedDays.last, isNotNull);
    expect(tester.widget<CheckboxListTile>(find.byKey(const Key('daily-item-i1'))).onChanged, isNull);
    await tester.tap(find.byKey(const Key('daily-item-i1')), warnIfMissed: false);
    await tester.pumpAndSettle();
    expect(api.ticks, isEmpty);
    await tester.tap(find.byKey(const Key('daily-next-day')));
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('daily-read-only')), findsNothing);
    expect(tester.widget<CheckboxListTile>(find.byKey(const Key('daily-item-i1'))).onChanged, isNotNull);
  });

  testWidgets('draws nothing for a role with no checklist', (tester) async {
    await tester.pumpWidget(_app(_FakeApi(const [])));
    await tester.pumpAndSettle();
    expect(find.byType(CheckboxListTile), findsNothing);
    expect(find.byIcon(Icons.checklist_rounded), findsNothing);
  });

  testWidgets('the manager sees each person with how much they ticked', (tester) async {
    await tester.pumpWidget(ProviderScope(
      overrides: [dailyChecklistApiProvider.overrideWithValue(_FakeApi(const []))],
      child: const MaterialApp(home: DailyChecklistReportScreen(templateId: 't1', name: 'Month-end close')),
    ));
    await tester.pumpAndSettle();
    expect(find.text('Asha'), findsOneWidget);
    expect(find.text('Accounts Entry · 1 of 2 done'), findsNWidgets(1));
    expect(find.text('Accounts Entry · 0 of 2 done'), findsOneWidget);
    await tester.tap(find.text('Asha'));
    await tester.pumpAndSettle();
    expect(find.text('Match bank book'), findsOneWidget);
    expect(find.text('Post accruals'), findsOneWidget);
  });
}
