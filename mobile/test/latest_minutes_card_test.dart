import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:ar_society_app/core/theme/app_theme.dart';
import 'package:ar_society_app/features/dashboard/latest_minutes_card.dart';
import 'package:ar_society_app/features/governance/data/governance_api.dart';

SocietyDoc _doc(String id, String title, String category) => SocietyDoc.fromJson({
      'id': id, 'title': title, 'category': category, 'visibility': 'everyone', 'file_name': '$id.pdf',
      'mime_type': 'application/pdf', 'size_bytes': 100, 'created_at': '2026-10-09T04:00:00Z',
    });

Future<void> _show(WidgetTester t, List<SocietyDoc> docs) async {
  await t.pumpWidget(ProviderScope(
    overrides: [documentsProvider('s1').overrideWith((ref) async => docs)],
    child: MaterialApp(theme: AppTheme.lightTheme, home: const Scaffold(body: LatestMinutesCard(societyId: 's1'))),
  ));
  await t.pumpAndSettle();
}

void main() {
  testWidgets('shows the newest minutes file, with Open and Download, and ignores other documents', (t) async {
    await _show(t, [
      _doc('b', 'Bye-laws', 'bylaws'),
      _doc('new', 'Minutes December', 'minutes'),
      _doc('old', 'Minutes November', 'minutes'),
    ]);
    expect(find.text('Minutes December'), findsOneWidget);
    expect(find.text('Minutes November'), findsNothing);
    expect(find.text('Bye-laws'), findsNothing);
    expect(find.text('Open'), findsOneWidget);
    expect(find.text('Download'), findsOneWidget);
  });

  testWidgets('says so when no minutes have been uploaded', (t) async {
    await _show(t, [_doc('b', 'Bye-laws', 'bylaws')]);
    expect(find.text('No minutes have been uploaded yet'), findsOneWidget);
    expect(find.text('Open'), findsNothing);
    expect(find.text('All documents'), findsOneWidget);
  });
}
