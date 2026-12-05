import 'dart:typed_data';

import 'package:dio/dio.dart';
import 'package:ar_society_app/core/api/api_client.dart';
import 'package:ar_society_app/features/share_register/data/share_register_api.dart' show apiDate;

DateTime? _date(Object? v) => v == null ? null : DateTime.tryParse(v.toString());
double _num(Object? v) => v == null ? 0 : double.tryParse(v.toString()) ?? 0;

/// (api value, label)
const kDispatchModes = <(String, String)>[
  ('hand', 'By hand'),
  ('post', 'By post'),
  ('email', 'By email'),
  ('whatsapp', 'By WhatsApp'),
  ('notice_board', 'On the notice board'),
];

String dispatchModeLabel(String? mode) =>
    kDispatchModes.firstWhere((m) => m.$1 == mode, orElse: () => ('', mode ?? '')).$2;

/// Meeting types that need a notice period, proxies and a quorum by flat.
bool isGeneralMeeting(String type) => type == 'agm' || type == 'sgm';

class AgmRules {
  final int noticeDaysGeneral;
  final int noticeDaysCommittee;
  final double quorumPercent;
  final int quorumMinimum;
  final bool adjournedWaivesQuorum;
  final int maxProxiesPerHolder;
  final bool isDefault;
  AgmRules.fromJson(Map<String, dynamic> j)
      : noticeDaysGeneral = j['notice_days_general'] as int,
        noticeDaysCommittee = j['notice_days_committee'] as int,
        quorumPercent = _num(j['quorum_percent']),
        quorumMinimum = j['quorum_minimum'] as int,
        adjournedWaivesQuorum = j['adjourned_waives_quorum'] as bool? ?? true,
        maxProxiesPerHolder = j['max_proxies_per_holder'] as int,
        isDefault = j['is_default'] as bool? ?? false;
}

class NoticeDraft {
  final DateTime noticeDate;
  final String subject;
  final List<String> agenda;
  final String body;
  final int requiredDays;
  final int daysGiven;
  final bool compliant;
  final DateTime latestNoticeDate;
  final List<String> warnings;
  NoticeDraft.fromJson(Map<String, dynamic> j)
      : noticeDate = _date(j['notice_date']) ?? DateTime.now(),
        subject = j['subject'] as String,
        agenda = [for (final a in j['agenda'] as List) a as String],
        body = j['body'] as String,
        requiredDays = j['required_days'] as int,
        daysGiven = j['days_given'] as int,
        compliant = j['compliant'] as bool? ?? false,
        latestNoticeDate = _date(j['latest_notice_date']) ?? DateTime.now(),
        warnings = [for (final w in (j['warnings'] as List? ?? const [])) w as String];
}

class DispatchRow {
  final String flatId;
  final String flatLabel;
  final bool served;
  final String? mode;
  final DateTime? dispatchedOn;
  final DateTime? acknowledgedOn;
  final bool? onTime;
  DispatchRow.fromJson(Map<String, dynamic> j)
      : flatId = j['flat_id'] as String,
        flatLabel = j['flat_label'] as String? ?? '',
        served = j['served'] as bool? ?? false,
        mode = j['mode'] as String?,
        dispatchedOn = _date(j['dispatched_on']),
        acknowledgedOn = _date(j['acknowledged_on']),
        onTime = j['on_time'] as bool?;
}

class IssuedNotice {
  final String id;
  final int revision;
  final DateTime noticeDate;
  final String body;
  final int members;
  final int served;
  final int acknowledged;
  final int late;
  final List<DispatchRow> rows;
  IssuedNotice.fromJson(Map<String, dynamic> j)
      : id = j['id'] as String,
        revision = j['revision'] as int,
        noticeDate = _date(j['notice_date']) ?? DateTime.now(),
        body = j['body'] as String,
        members = j['members'] as int,
        served = j['served'] as int,
        acknowledged = j['acknowledged'] as int,
        late = j['late'] as int,
        rows = [for (final r in j['rows'] as List) DispatchRow.fromJson(r as Map<String, dynamic>)];
}

class Proxy {
  final String id;
  final String flatId;
  final String flatLabel;
  final String givenBy;
  final String holderName;
  final String? holderFlatLabel;
  final DateTime receivedOn;
  final bool revoked;
  Proxy.fromJson(Map<String, dynamic> j)
      : id = j['id'] as String,
        flatId = j['flat_id'] as String,
        flatLabel = j['flat_label'] as String? ?? '',
        givenBy = j['given_by'] as String,
        holderName = j['holder_name'] as String,
        holderFlatLabel = j['holder_flat_label'] as String?,
        receivedOn = _date(j['received_on']) ?? DateTime.now(),
        revoked = j['revoked'] as bool? ?? false;
}

class AttendanceEntry {
  final String flatId;
  final String flatLabel;
  final String mode; // self | proxy
  AttendanceEntry.fromJson(Map<String, dynamic> j)
      : flatId = j['flat_id'] as String,
        flatLabel = j['flat_label'] as String? ?? '',
        mode = j['mode'] as String;
}

class Quorum {
  final int members;
  final int required;
  final int presentSelf;
  final int presentProxy;
  final int present;
  final bool met;
  final int shortfall;
  final String? adjournedNote;
  final bool isDefaultRules;
  final List<AttendanceEntry> entries;
  Quorum.fromJson(Map<String, dynamic> j)
      : members = j['members'] as int,
        required = j['required'] as int,
        presentSelf = j['present_self'] as int,
        presentProxy = j['present_proxy'] as int,
        present = j['present'] as int,
        met = j['met'] as bool? ?? false,
        shortfall = j['shortfall'] as int? ?? 0,
        adjournedNote = j['adjourned_note'] as String?,
        isDefaultRules = j['is_default_rules'] as bool? ?? false,
        entries = [for (final e in (j['entries'] as List? ?? const [])) AttendanceEntry.fromJson(e as Map<String, dynamic>)];
}

class AgmApi {
  final Dio _dio;
  AgmApi({Dio? dio}) : _dio = dio ?? ApiClient.instance;

  Future<AgmRules> rules(String societyId) async =>
      AgmRules.fromJson((await _dio.get('/agm/rules/$societyId')).data as Map<String, dynamic>);

  Future<void> saveRules(Map<String, dynamic> body) => _dio.put('/agm/rules', data: body);

  Future<NoticeDraft> draft(String meetingId, Map<String, dynamic> body) async =>
      NoticeDraft.fromJson((await _dio.post('/agm/meetings/$meetingId/notice/draft', data: body)).data as Map<String, dynamic>);

  Future<IssuedNotice> issue(String meetingId, Map<String, dynamic> body) async =>
      IssuedNotice.fromJson((await _dio.post('/agm/meetings/$meetingId/notice', data: body)).data as Map<String, dynamic>);

  /// The notice as issued, on the society's letterhead.
  Future<Uint8List> noticePdf(String noticeId) async {
    final r = await _dio.get<List<int>>('/agm/notices/$noticeId/pdf', options: Options(responseType: ResponseType.bytes));
    return Uint8List.fromList(r.data!);
  }

  Future<List<IssuedNotice>> notices(String meetingId) async => [
        for (final n in (await _dio.get('/agm/meetings/$meetingId/notices')).data as List)
          IssuedNotice.fromJson(n as Map<String, dynamic>)
      ];

  Future<IssuedNotice> dispatch(String noticeId,
          {required String mode, required DateTime on, List<String>? flatIds}) async =>
      IssuedNotice.fromJson((await _dio.post('/agm/notices/$noticeId/dispatch',
              data: {'mode': mode, 'dispatched_on': apiDate(on), if (flatIds != null) 'flat_ids': flatIds}))
          .data as Map<String, dynamic>);

  Future<IssuedNotice> acknowledge(String noticeId, String flatId, DateTime on) async => IssuedNotice.fromJson(
      (await _dio.post('/agm/notices/$noticeId/flats/$flatId/acknowledge', data: {'acknowledged_on': apiDate(on)})).data
          as Map<String, dynamic>);

  Future<List<Proxy>> proxies(String meetingId) async => [
        for (final p in (await _dio.get('/agm/meetings/$meetingId/proxies')).data as List)
          Proxy.fromJson(p as Map<String, dynamic>)
      ];

  Future<Proxy> addProxy(String meetingId, Map<String, dynamic> body) async =>
      Proxy.fromJson((await _dio.post('/agm/meetings/$meetingId/proxies', data: body)).data as Map<String, dynamic>);

  Future<Proxy> revokeProxy(String id) async =>
      Proxy.fromJson((await _dio.post('/agm/proxies/$id/revoke')).data as Map<String, dynamic>);

  Future<Quorum> quorum(String meetingId) async =>
      Quorum.fromJson((await _dio.get('/agm/meetings/$meetingId/quorum')).data as Map<String, dynamic>);

  Future<Quorum> setAttendance(String meetingId, Map<String, String> modeByFlat) async => Quorum.fromJson((await _dio.put(
          '/agm/meetings/$meetingId/attendance',
          data: {'entries': [for (final e in modeByFlat.entries) {'flat_id': e.key, 'mode': e.value}]}))
      .data as Map<String, dynamic>);
}
