import 'package:dio/dio.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:ar_society_app/features/staff/data/daily_checklist_api.dart';

class _Api extends DailyChecklistApi {
  _Api() : super(dio: Dio());
  @override
  Future<List<PersonChoice>> people(String societyId) async => const [
        PersonChoice('u1', 'Rohit Yadav', ['Technical Staff']),
        PersonChoice('u2', 'Asha Rao', ['Accounts Entry']),
      ];
  @override
  Future<({Set<String> roleIds, Map<String, String> users})> assigneesOf(String templateId) async =>
      (roleIds: {'r1'}, users: {'u1': 'Rohit Yadav'});
}

void main() {
  test('assignees come back as role ids and named people', () async {
    final container = ProviderContainer(overrides: [dailyChecklistApiProvider.overrideWithValue(_Api())]);
    addTearDown(container.dispose);
    final api = container.read(dailyChecklistApiProvider);
    final given = await api.assigneesOf('t1');
    expect(given.roleIds, {'r1'});
    expect(given.users['u1'], 'Rohit Yadav');
    expect((await api.people('s1')).map((p) => p.name), ['Rohit Yadav', 'Asha Rao']);
  });
}
