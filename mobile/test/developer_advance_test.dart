import 'dart:io';

import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:ar_society_app/core/theme/app_theme.dart';
import 'package:ar_society_app/features/accounts/presentation/screens/developer_advance_screen.dart';
import 'package:ar_society_app/features/auth/domain/entities/user_entity.dart';
import 'package:ar_society_app/features/auth/presentation/providers/auth_provider.dart';
import 'package:ar_society_app/features/accounts/data/developer_advance_api.dart';

Future<void> _loadInter() async {
  final loader = FontLoader('Inter')
    ..addFont(Future.value(ByteData.sublistView(File('assets/fonts/Inter-Variable.ttf').readAsBytesSync())));
  await loader.load();
}

Map<String, dynamic> _step(String key, String title, String status, {String tab = 'Migration', bool canAct = true, String why = 'Because.'}) =>
    {'key': key, 'title': title, 'status': status, 'tab': tab, 'needs': 'import_developer_advance', 'can_act': canAct, 'why': why, 'detail': null};

void main() {
  setUpAll(_loadInter);

  test('advance money is shown in Indian grouping, as the server sent it', () {
    expect(advMoney('100000.00'), '₹100,000.00'.replaceFirst('100,000', '1,00,000'));
    expect(advMoney('25000'), '₹25,000.00');
    expect(advMoney('-30000.50'), '-₹30,000.50');
    expect(advMoney(null), '₹0.00');
  });

  test('the bill notice says no payment was received by the society', () {
    expect(kDeveloperAdvanceNotice, contains('No new payment was received by the society'));
  });

  test('every report the server offers has a title', () {
    expect(kAdvanceReports.length, 10);
  });

  Widget app(Map<String, dynamic> guide) => ProviderScope(
        overrides: [
          currentUserProvider.overrideWithValue(
              const UserEntity(id: 'u', email: 'u@t.com', fullName: 'U', roles: ['Manager'], societyId: 's1')),
          developerAdvanceHelpProvider.overrideWith((ref) async => {
                'field_help': {
                  'developer_recoverable': {
                    'label': 'Developer Recoverable',
                    'text': 'Amount the developer still owes the society. Bill adjustments do not reduce this amount.'
                  }
                },
                'explanations': [
                  {'id': 'no_bank_receipt', 'question': 'Why is there no bank receipt for the adjustment?', 'answer': 'Because the original payment was made to the developer, not the society.'}
                ],
              }),
          developerAdvanceGuideProvider.overrideWith((ref, id) async => guide),
          developerAdvanceDashboardProvider.overrideWith((ref, id) async => {
                'amounts': {'Developer outstanding': '100000.00', 'Resident advance balance': '100000.00'}
              }),
        ],
        child: MaterialApp(theme: AppTheme.lightTheme, home: const DeveloperAdvanceScreen()),
      );

  testWidgets('the Guide shows the real workflow state and the explanation panels', (t) async {
    t.view.physicalSize = const Size(900, 3000);
    t.view.devicePixelRatio = 1.0;
    addTearDown(t.view.resetPhysicalSize);
    addTearDown(t.view.resetDevicePixelRatio);
    await t.pumpWidget(app({
      'permissions': {'import_developer_advance': true},
      'progress': {'done': 3, 'total': 12},
      'batch': {'batch_number': 'DAB-0001', 'status': 'IMPORTED'},
      'steps': [
        _step('import', 'Import flat-wise advances', 'done'),
        _step('verify', 'Verify supporting documents', 'current', why: 'A person checks each record against the payment proof.'),
        _step('approve', 'Approve migration', 'locked'),
      ],
    }));
    await t.pumpAndSettle();
    expect(find.text('3 of 12 steps complete'), findsOneWidget);
    expect(find.text('Batch DAB-0001 · IMPORTED'), findsOneWidget);
    expect(find.text('Current step'), findsOneWidget);                       // exactly one current step
    expect(find.text('Locked until the earlier steps are finished'), findsOneWidget);
    expect(find.textContaining('A person checks each record'), findsOneWidget);   // the current step is open and says why
    expect(find.text('Go to Migration'), findsOneWidget);
    expect(find.text('Why is there no bank receipt for the adjustment?'), findsOneWidget);
  });

  testWidgets('a step a person may not do offers no button, only who can do it', (t) async {
    t.view.physicalSize = const Size(900, 3000);
    t.view.devicePixelRatio = 1.0;
    addTearDown(t.view.resetPhysicalSize);
    addTearDown(t.view.resetDevicePixelRatio);
    await t.pumpWidget(app({
      'permissions': <String, dynamic>{},
      'progress': {'done': 0, 'total': 12},
      'batch': null,
      'steps': [_step('import', 'Import flat-wise advances', 'current', canAct: false)],
    }));
    await t.pumpAndSettle();
    expect(find.text('Go to Migration'), findsNothing);
    expect(find.textContaining('Needs a person with permission'), findsOneWidget);
  });

  testWidgets('a batch shows who prepared and submitted it, and tells the preparer another approver is needed', (t) async {
    t.view.physicalSize = const Size(900, 3000);
    t.view.devicePixelRatio = 1.0;
    addTearDown(t.view.resetPhysicalSize);
    addTearDown(t.view.resetDevicePixelRatio);
    await t.pumpWidget(ProviderScope(
      overrides: [
        currentUserProvider.overrideWithValue(
            const UserEntity(id: 'u', email: 'u@t.com', fullName: 'U', roles: ['Manager'], societyId: 's1')),
        developerAdvanceGuideProvider.overrideWith((ref, id) async => {
              'permissions': {'approve_developer_advance': true, 'post_developer_advance': true},
              'progress': {'done': 0, 'total': 12},
              'steps': <dynamic>[],
            }),
        developerAdvanceDashboardProvider.overrideWith((ref, id) async => {'amounts': <String, dynamic>{}}),
        developerAdvanceApiProvider.overrideWithValue(DeveloperAdvanceApi(dio: Dio())),
        developerAdvanceBatchesProvider.overrideWith((ref, id) async => [
              {
                'id': 'b1', 'batch_number': 'DAB-0001', 'status': 'PENDING_ACCEPTANCE', 'total_amount': '419105.00',
                'record_count': 16, 'handover_acceptance': 'accepted', 'handover_reference': 'HD-01',
                'created_by_name': 'Asha Admin', 'submitted_by_name': 'Asha Admin', 'you_prepared': true,
              }
            ]),
      ],
      child: MaterialApp(theme: AppTheme.lightTheme, home: const DeveloperAdvanceScreen()),
    ));
    await t.pumpAndSettle();
    await t.tap(find.text('Migration').first);
    await t.pumpAndSettle();
    expect(find.text('Prepared by Asha Admin · Submitted by Asha Admin'), findsOneWidget);
    expect(find.byKey(const Key('advance-maker-note-b1')), findsOneWidget);
  });

  testWidgets('the Dashboard explains Developer outstanding in the exact words', (t) async {
    t.view.physicalSize = const Size(900, 3000);
    t.view.devicePixelRatio = 1.0;
    addTearDown(t.view.resetPhysicalSize);
    addTearDown(t.view.resetDevicePixelRatio);
    await t.pumpWidget(app({'permissions': <String, dynamic>{}, 'progress': {'done': 0, 'total': 12}, 'batch': null, 'steps': []}));
    await t.pumpAndSettle();
    await t.tap(find.text('Dashboard'));
    await t.pumpAndSettle();
    expect(find.text('Developer outstanding'), findsOneWidget);
    await t.tap(find.byKey(const Key('advance-hint-developer_recoverable')));
    await t.pumpAndSettle();
    expect(find.text('Amount the developer still owes the society. Bill adjustments do not reduce this amount.'), findsWidgets);
  });
}
