import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:ar_society_app/core/navigation/app_menu.dart';
import 'package:ar_society_app/features/auth/domain/entities/user_entity.dart';

UserEntity _u(List<String> roles) => UserEntity(
    id: 'u1', email: 'u@example.com', fullName: 'Test User', roles: roles, societyId: 's1');

void main() {
  const grants = {'accounts', 'notices', 'my_bills', 'edit_my_info', 'visitors'};

  Set<String> codes(UserEntity u) =>
      {for (final c in visibleMenuCategories(grants, user: u, fieldEdition: false)) for (final i in c.items) i.formCode};

  test("a flat's own screens are hidden from someone who has no flat, even if granted", () {
    final c = codes(_u(['Accounts Entry']));
    expect(c, containsAll(['accounts', 'notices']));
    expect(c, isNot(contains('my_bills')));
    expect(c, isNot(contains('edit_my_info')));
  });

  test('a resident and a tenant keep them', () {
    expect(codes(_u(['Resident'])), containsAll(['my_bills', 'edit_my_info']));
    expect(codes(_u(['Tenant'])), containsAll(['my_bills', 'edit_my_info']));
  });

  test('the phone bar of an office role leads with its accounts screens, not bills or visitors', () {
    final tabs = phoneTabsFor(_u(['Accounts Entry']), grants);
    final labels = tabs.map((t) => t.label).toList();
    expect(labels, isNot(contains('Bills')));
    expect(labels, contains('Notices'));
  });
}
