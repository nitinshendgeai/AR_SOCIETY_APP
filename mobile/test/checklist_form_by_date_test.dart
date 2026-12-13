import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:ar_society_app/features/staff/data/checklist_forms_api.dart';
import 'package:ar_society_app/features/staff/presentation/screens/checklist_form_screen.dart';

class _Api extends ChecklistFormsApi {
  final days = <DateTime?>[];
  final bool empty;
  _Api({this.empty = false}) : super(dio: Dio());

  @override
  Future<List<FormTarget>> areas(String societyId, String templateId) async => const [];

  @override
  Future<List<FormSubmissionInfo>> history(String societyId, String templateId,
      {bool issuesOnly = false, DateTime? day}) async {
    days.add(day);
    if (empty) return const [];
    if (day == null) {
      return [const FormSubmissionInfo(target: 'Lobby', submittedBy: 'Eli', issueCount: 0)];
    }
    return [
      const FormSubmissionInfo(target: 'Terrace', submittedBy: 'Eli', issueCount: 1, lines: [
        (title: 'Lights', result: 'ok', note: null),
        (title: 'Water tank', result: 'issue', note: 'Leaking'),
      ]),
    ];
  }
}

void main() {
  testWidgets('entries can be looked up by date and are only read', (tester) async {
    final api = _Api();
    await tester.pumpWidget(ProviderScope(
      overrides: [checklistFormsApiProvider.overrideWithValue(api)],
      child: const MaterialApp(
        home: ChecklistFormScreen(
          societyId: 's1',
          form: ChecklistFormInfo(templateId: 't1', name: 'Common area', scope: 'common', department: 'electrical'),
        ),
      ),
    ));
    await tester.pumpAndSettle();
    // Today is chosen already: its entries show without picking anything, and today's date is on the button.
    expect(api.days.whereType<DateTime>().length, 1);
    final n = DateTime.now();
    expect(find.textContaining('Today · ${n.year}'), findsOneWidget);
    expect(find.text('Terrace'), findsOneWidget);
    expect(find.text('Read only. Entries made on this day cannot be changed.'), findsNothing);
    await tester.tap(find.text('Terrace'));
    await tester.pumpAndSettle();
    expect(find.text('Water tank'), findsOneWidget);
    expect(find.text('Leaking'), findsOneWidget);
    expect(find.byType(Checkbox), findsNothing);
    // Another date can still be picked; it is read only.
    await tester.tap(find.byKey(const Key('form-history-day')));
    await tester.pumpAndSettle();
    await tester.tap(find.byIcon(Icons.chevron_left));
    await tester.pumpAndSettle();
    await tester.tap(find.text('15'));
    await tester.tap(find.widgetWithText(TextButton, 'OK'));
    await tester.pumpAndSettle();
    expect(find.text('Read only. Entries made on this day cannot be changed.'), findsOneWidget);
    await tester.tap(find.byKey(const Key('form-history-clear')));
    await tester.pumpAndSettle();
    expect(find.text('Read only. Entries made on this day cannot be changed.'), findsNothing);
  });

  testWidgets('the date option is there even before any entry was made', (tester) async {
    await tester.pumpWidget(ProviderScope(
      overrides: [checklistFormsApiProvider.overrideWithValue(_Api(empty: true))],
      child: const MaterialApp(
        home: ChecklistFormScreen(
          societyId: 's1',
          form: ChecklistFormInfo(templateId: 't1', name: 'Common area', scope: 'common', department: 'electrical'),
        ),
      ),
    ));
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('form-history-day')), findsOneWidget);
  });
}
