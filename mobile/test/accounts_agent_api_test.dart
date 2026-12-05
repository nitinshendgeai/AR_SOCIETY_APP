import 'package:dio/dio.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:ar_society_app/features/accounts_agent/data/accounts_agent_api.dart';

/// A server that records each request and answers with [reply].
Dio _server(List<RequestOptions> seen, Object reply) {
  final dio = Dio();
  dio.interceptors.add(InterceptorsWrapper(onRequest: (options, handler) {
    seen.add(options);
    handler.resolve(Response(requestOptions: options, statusCode: 200, data: reply));
  }));
  return dio;
}

const _proposal = {
  'id': 'p1',
  'finding_id': 'f1',
  'action_type': 'cancel_voucher',
  'status': 'PENDING',
  'title': 'Cancel duplicate PV/2026-27/0002',
  'explanation': 'x',
  'executable': true,
  'before': {
    'lines': [
      {'account': 'Security Charges', 'debit': '25000.00', 'credit': '0.00'},
      {'account': 'Bank Account', 'debit': '0.00', 'credit': '25000.00'},
    ]
  },
  'after': {'is_cancelled': true, 'lines': []},
  'impact': [
    {'account': 'Bank Account', 'debit_before': '0', 'credit_before': '25000', 'debit_after': '0', 'credit_after': '0', 'net_effect': '25000.0 Dr'}
  ],
  'result': null,
};

void main() {
  test('approving always sends the explicit confirmation the server requires', () async {
    final seen = <RequestOptions>[];
    final api = AccountsAgentApi(dio: _server(seen, _proposal));
    await api.approve('p1', note: 'checked');
    expect(seen.single.path, '/accounts-agent/proposals/p1/approve');
    expect((seen.single.data as Map)['confirm'], true);
  });

  test('a proposal that cancels a voucher is read as such, with its ledger impact', () {
    final p = AgentProposal.fromJson(Map<String, dynamic>.from(_proposal));
    expect(p.cancelsVoucher, isTrue);
    expect(p.before.length, 2);
    expect(p.before.first.debit, 25000);
    expect(p.impact.single.account, 'Bank Account');
  });

  test('findings are requested page by page with the filters, and never with a society id', () async {
    final seen = <RequestOptions>[];
    final api = AccountsAgentApi(dio: _server(seen, {'items': [], 'total': 0, 'page': 2, 'page_size': 25}));
    await api.findings(const FindingsFilter(severity: 'HIGH', query: ' stationery ', page: 2));
    final q = seen.single.queryParameters;
    expect(q['severity'], 'HIGH');
    expect(q['q'], 'stationery');
    expect(q['page'], 2);
    expect(q.containsKey('society_id'), isFalse);
  });

  test('the chosen sort order is sent to the server; the default is not sent', () async {
    final seen = <RequestOptions>[];
    final api = AccountsAgentApi(dio: _server(seen, {'items': [], 'total': 0, 'page': 1, 'page_size': 25}));
    await api.findings(const FindingsFilter());
    await api.findings(const FindingsFilter(sort: 'voucher_new', severity: 'HIGH'));
    expect(seen[0].queryParameters.containsKey('sort'), isFalse);
    expect(seen[1].queryParameters['sort'], 'voucher_new');
    expect(seen[1].queryParameters['severity'], 'HIGH');
  });

  test('changing the sort keeps the other filters, and is a different list for the cache', () {
    const base = FindingsFilter(severity: 'HIGH', query: 'x', page: 3);
    final sorted = base.copyWith(sort: 'oldest');
    expect(sorted.sort, 'oldest');
    expect(sorted.severity, 'HIGH');
    expect(sorted.query, 'x');
    expect(sorted == base, isFalse);
    expect(base.copyWith(page: 4).sort, 'severity');
    expect(findingSorts.first.$1, 'severity');
    expect({for (final o in findingSorts) o.$1}.length, findingSorts.length);
  });

  test('the automatic-correction switch is read (on when the server says nothing) and sent when changed', () async {
    const base = {
      'notify_min_severity': 'HIGH', 'z_threshold': 3.5, 'recurring_tolerance_pct': 10, 'duplicate_window_days': 7, 'learning_window_months': 3,
    };
    expect(AgentSettings.fromJson({...base}).autoPrepareCorrections, isTrue);
    expect(AgentSettings.fromJson({...base, 'auto_prepare_corrections': false}).autoPrepareCorrections, isFalse);
    final seen = <RequestOptions>[];
    final api = AccountsAgentApi(dio: _server(seen, {...base, 'monitoring_enabled': true, 'auto_prepare_corrections': false}));
    final s = await api.updateSettings(autoPrepareCorrections: false);
    expect(seen.single.data, {'auto_prepare_corrections': false});
    expect(s.autoPrepareCorrections, isFalse);
    await api.updateSettings(duplicateWindowDays: 5);
    expect((seen.last.data as Map).containsKey('auto_prepare_corrections'), isFalse);   // not sent unless it is being changed
  });

  test('statistics are never labelled as confirmed errors', () {
    expect(findingClassLabel('statistical_deviation'), 'Statistical deviation');
    expect(findingClassLabel('confirmed_validation_failure'), 'Confirmed validation failure');
  });
}
