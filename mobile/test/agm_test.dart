import 'package:flutter_test/flutter_test.dart';
import 'package:ar_society_app/features/agm/data/agm_api.dart';

void main() {
  test('rules read their values and whether they are still the defaults', () {
    final r = AgmRules.fromJson({
      'notice_days_general': 14, 'notice_days_committee': 3, 'quorum_percent': '25.00', 'quorum_minimum': 2,
      'adjourned_waives_quorum': true, 'max_proxies_per_holder': 1, 'is_default': true,
    });
    expect(r.noticeDaysGeneral, 14);
    expect(r.quorumPercent, 25.0);
    expect(r.isDefault, isTrue);
  });

  test('a notice draft reads its compliance, latest date and warnings', () {
    final d = NoticeDraft.fromJson({
      'notice_date': '2026-12-05', 'subject': 'Notice of AGM', 'agenda': ['A', 'B'], 'body': 'text',
      'required_days': 14, 'days_given': 10, 'compliant': false, 'latest_notice_date': '2026-12-01',
      'warnings': ['Only 10 day(s) of notice: 14 are required.'],
    });
    expect(d.compliant, isFalse);
    expect(d.daysGiven, 10);
    expect(d.latestNoticeDate, DateTime(2026, 12, 1));
    expect(d.warnings, hasLength(1));
  });

  test('an issued notice reads its dispatch rows, including served-late and pending flats', () {
    final n = IssuedNotice.fromJson({
      'id': 'n1', 'revision': 2, 'notice_date': '2026-12-05', 'body': 'b', 'members': 2, 'served': 1,
      'acknowledged': 0, 'late': 1,
      'rows': [
        {'flat_id': 'f1', 'flat_label': 'A 101', 'served': true, 'mode': 'hand', 'dispatched_on': '2026-12-05',
         'acknowledged_on': null, 'on_time': false},
        {'flat_id': 'f2', 'flat_label': 'A 102', 'served': false, 'mode': null, 'dispatched_on': null,
         'acknowledged_on': null, 'on_time': null},
      ],
    });
    expect(n.revision, 2);
    expect(n.rows.first.onTime, isFalse);
    expect(n.rows.last.served, isFalse);
    expect(n.rows.last.dispatchedOn, isNull);
  });

  test('quorum reads who is present and how', () {
    final q = Quorum.fromJson({
      'members': 8, 'required': 3, 'present_self': 2, 'present_proxy': 1, 'present': 3, 'met': true, 'shortfall': 0,
      'adjourned_note': null, 'is_default_rules': false,
      'entries': [
        {'flat_id': 'f1', 'flat_label': 'A 100', 'mode': 'self'},
        {'flat_id': 'f3', 'flat_label': 'A 102', 'mode': 'proxy'},
      ],
    });
    expect(q.met, isTrue);
    expect(q.entries.last.mode, 'proxy');
    expect(q.presentSelf + q.presentProxy, q.present);
  });

  test('proxies and dispatch modes have readable labels, and only AGM / SGM are general meetings', () {
    expect(dispatchModeLabel('whatsapp'), 'By WhatsApp');
    expect(dispatchModeLabel('notice_board'), 'On the notice board');
    expect(isGeneralMeeting('agm'), isTrue);
    expect(isGeneralMeeting('sgm'), isTrue);
    expect(isGeneralMeeting('committee'), isFalse);
    final p = Proxy.fromJson({
      'id': 'p1', 'flat_id': 'f1', 'flat_label': 'A 100', 'given_by': 'Asha', 'holder_name': 'Ravi',
      'holder_flat_label': null, 'received_on': '2026-12-05', 'revoked': true,
    });
    expect(p.revoked, isTrue);
    expect(p.holderFlatLabel, isNull);
  });
}
