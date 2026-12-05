import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:ar_society_app/features/accounts_agent/data/assist_api.dart';
import 'package:ar_society_app/features/accounts_agent/presentation/widgets/agent_entry_cards.dart';

Dio _server(List<RequestOptions> seen, Object reply) {
  final dio = Dio();
  dio.interceptors.add(InterceptorsWrapper(onRequest: (options, handler) {
    seen.add(options);
    handler.resolve(Response(requestOptions: options, statusCode: 200, data: reply));
  }));
  return dio;
}

const _sorted = {
  'voucher_type': 'payment', 'voucher_date': '2026-12-05', 'amount': '18500.00', 'narration': 'Bought a new printer',
  'lines': [
    {'account': 'Office Equipment & Computers', 'debit': '18500.00', 'credit': '0.00'},
    {'account': 'Bank Account', 'debit': '0.00', 'credit': '18500.00'},
  ],
  'basis': ['Sorted by the agent as: Purchase of an asset.'], 'unclear': [], 'saved': false,
  'skill': {
    'key': 'capital_purchase', 'name': 'Purchase of an asset', 'kind': 'payment', 'summary': 'Something that lasts is an asset.',
    'reasons': ["Read from: 'bought', 'printer'."], 'cautions': ['A purchased asset is depreciated every year.'],
    'accounting': 'Dr Office Equipment & Computers · Cr Bank Account',
    'alternatives': [{'key': 'expense_payment', 'name': 'An ordinary expense'}],
  },
};

const _asks = {
  'lines': [], 'basis': [], 'unclear': [], 'saved': false,
  'questions': {
    'message': 'Loan instalment: how much of ₹50,000.00 is interest?',
    'treatment': {'key': 'loan_repayment', 'name': 'Loan instalment'},
    'questions': [
      {'id': 'interest', 'text': 'How much is interest?', 'kind': 'amount', 'default': '0', 'hint': 'From the loan statement'},
    ],
  },
};

void main() {
  group('what the agent answers with', () {
    test('a sorted entry carries the entry type, why, the cautions and the types to switch to', () {
      final r = EntryDraftResult.fromJson(_sorted);
      expect(r.questions, isNull);
      expect(r.advice, isNull);
      final s = r.skill!;
      expect(s.key, 'capital_purchase');
      expect(s.name, 'Purchase of an asset');
      expect(s.reasons.single, contains('printer'));
      expect(s.cautions.single, contains('depreciated'));
      expect(s.accounting, startsWith('Dr Office Equipment'));
      expect(s.alternatives.single.key, 'expense_payment');
      expect(r.lines.length, 2);
    });

    test('a question is parsed with its kind, options and default, and names the entry type it belongs to', () {
      final r = EntryDraftResult.fromJson(_asks);
      expect(r.lines, isEmpty);
      final q = r.questions!;
      expect(q.treatmentKey, 'loan_repayment');
      expect(q.treatmentName, 'Loan instalment');
      expect(q.questions.single.kind, 'amount');
      expect(q.questions.single.defaultValue, '0');
      final choice = EntryQuestions.fromJson({
        'message': 'Which fund?',
        'questions': [
          {'id': 'fund', 'text': 'Which fund?', 'kind': 'choice', 'options': [{'value': 'sinking_fund', 'label': 'Sinking Fund'}]},
        ],
      });
      expect(choice.treatmentKey, isNull);
      expect(choice.questions.single.options.single.value, 'sinking_fund');
      expect(choice.questions.single.options.single.label, 'Sinking Fund');
    });

    test('advice names the page it belongs to', () {
      final r = EntryDraftResult.fromJson({
        'lines': [], 'basis': [], 'unclear': [], 'saved': false,
        'advice': {'title': 'Depreciation', 'message': 'Posted from Accounts → Depreciation.', 'route': 'depreciation', 'route_label': 'Open Depreciation'},
      });
      expect(r.advice!.route, 'depreciation');
      expect(r.advice!.routeLabel, 'Open Depreciation');
    });

    test('an entry type list is parsed from the server', () async {
      final seen = <RequestOptions>[];
      final api = AssistApi(dio: _server(seen, {
        'items': [
          {'key': 'tds_deposit', 'name': 'TDS deposited with the government', 'kind': 'payment', 'summary': 's', 'example': 'Deposited ₹6,200 TDS'},
        ],
      }));
      final items = await api.entryTreatments();
      expect(seen.single.path, endsWith('/entries/treatments'));
      expect(items.single.key, 'tds_deposit');
      expect(items.single.example, contains('TDS'));
    });
  });

  group('what the screen sends', () {
    test('the entry type and the answers go back with the description; empty answers are left out', () {
      final p = entryDraftPayload(
          text: 'Paid loan instalment', amount: '50000', treatment: 'loan_repayment', answers: {'interest': ' 12000 ', 'x': ' '}, save: false);
      expect(p['treatment'], 'loan_repayment');
      expect(p['answers'], {'interest': '12000'});
      final none = entryDraftPayload(text: 'Paid 450 for stationery', answers: {}, save: false);
      expect(none.containsKey('treatment'), isFalse);
      expect(none.containsKey('answers'), isFalse);
      expect(none.containsKey('voucher_type'), isFalse);        // "Agent decides": no type is sent
    });
  });

  group('the cards', () {
    Widget host(Widget child) => MaterialApp(home: Scaffold(body: SingleChildScrollView(child: child)));

    testWidgets('the skill card shows why, what to check, and lets the person change the type', (tester) async {
      var changed = 0;
      await tester.pumpWidget(host(EntrySkillCard(skill: EntrySkill.fromJson(_sorted['skill'] as Map<String, dynamic>), onChange: () => changed++)));
      expect(find.text('Purchase of an asset'), findsOneWidget);
      expect(find.textContaining("Read from: 'bought', 'printer'."), findsOneWidget);
      expect(find.byKey(const Key('entry-cautions')), findsOneWidget);
      expect(find.textContaining('depreciated every year'), findsOneWidget);
      await tester.tap(find.byKey(const Key('change-entry-type')));
      expect(changed, 1);
    });

    testWidgets('a skill card with nothing to check shows no caution box', (tester) async {
      final s = EntrySkill.fromJson({..._sorted['skill'] as Map<String, dynamic>, 'cautions': []});
      await tester.pumpWidget(host(EntrySkillCard(skill: s, onChange: () {})));
      expect(find.byKey(const Key('entry-cautions')), findsNothing);
    });

    testWidgets('an amount question starts at its default and sends the answer', (tester) async {
      Map<String, String>? sent;
      await tester.pumpWidget(host(EntryQuestionsCard(questions: EntryDraftResult.fromJson(_asks).questions!, onSubmit: (a) => sent = a)));
      expect(find.textContaining('how much of ₹50,000.00 is interest'), findsOneWidget);
      await tester.tap(find.byKey(const Key('question-continue')));
      expect(sent, {'interest': '0'});
      await tester.enterText(find.byKey(const Key('answer-interest')), '12000');
      await tester.tap(find.byKey(const Key('question-continue')));
      expect(sent, {'interest': '12000'});
    });

    testWidgets('a choice must be made before Continue works', (tester) async {
      Map<String, String>? sent;
      final q = EntryQuestions.fromJson({
        'message': 'Which fund is this paid from?',
        'questions': [
          {'id': 'fund', 'text': 'Which fund?', 'kind': 'choice', 'options': [
            {'value': 'sinking_fund', 'label': 'Sinking Fund'}, {'value': 'major_repair_fund', 'label': 'Major Repair Fund'}]},
        ],
      });
      await tester.pumpWidget(host(EntryQuestionsCard(questions: q, onSubmit: (a) => sent = a)));
      final button = find.byKey(const Key('question-continue'));
      expect(tester.widget<FilledButton>(button).onPressed, isNull);
      await tester.tap(find.byKey(const Key('answer-fund-major_repair_fund')));
      await tester.pump();
      expect(tester.widget<FilledButton>(button).onPressed, isNotNull);
      await tester.tap(button);
      expect(sent, {'fund': 'major_repair_fund'});
    });

    testWidgets('a text question needs words, and Continue waits while the agent is working', (tester) async {
      final q = EntryQuestions.fromJson({
        'message': 'Which flat?',
        'questions': [{'id': 'flat', 'text': 'Which flat is the refund for?', 'kind': 'text', 'hint': 'for example A-101'}],
      });
      Map<String, String>? sent;
      await tester.pumpWidget(host(EntryQuestionsCard(questions: q, busy: true, onSubmit: (a) => sent = a)));
      await tester.enterText(find.byKey(const Key('answer-flat')), 'A-101');
      await tester.pump();
      expect(tester.widget<FilledButton>(find.byKey(const Key('question-continue'))).onPressed, isNull);   // busy
      await tester.pumpWidget(host(EntryQuestionsCard(key: const ValueKey('again'), questions: q, onSubmit: (a) => sent = a)));
      expect(tester.widget<FilledButton>(find.byKey(const Key('question-continue'))).onPressed, isNull);   // nothing typed yet
      await tester.enterText(find.byKey(const Key('answer-flat')), 'A-101');
      await tester.pump();
      await tester.tap(find.byKey(const Key('question-continue')));
      expect(sent, {'flat': 'A-101'});
    });

    testWidgets('the advice card names where the entry belongs and opens it', (tester) async {
      var opened = 0;
      final a = EntryAdvice('Depreciation', 'Posted from Accounts → Depreciation.', 'depreciation', 'Open Depreciation');
      await tester.pumpWidget(host(EntryAdviceCard(advice: a, onOpen: () => opened++)));
      expect(find.textContaining('Posted from Accounts'), findsOneWidget);
      await tester.tap(find.text('Open Depreciation'));
      expect(opened, 1);
    });
  });
}
