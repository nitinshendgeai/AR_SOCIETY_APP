import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:ar_society_app/core/theme/app_theme.dart';
import 'package:ar_society_app/features/maintenance_billing/data/maintenance_billing_api.dart';
import 'package:ar_society_app/features/maintenance_billing/presentation/providers/maintenance_billing_providers.dart';
import 'package:ar_society_app/features/maintenance_billing/presentation/widgets/category_field.dart';

void main() {
  testWidgets('the society\'s own categories follow the built-in ones; a switched-off one is not offered', (t) async {
    (String, String?)? chosen;
    await t.pumpWidget(ProviderScope(
      overrides: [
        maintenanceCategoriesProvider('s1').overrideWith((ref) async => const [
              MaintenanceCategory(id: 'c1', name: 'Solar', behavesLike: 'water'),
              MaintenanceCategory(id: 'c2', name: 'Old one', behavesLike: 'other', isActive: false),
            ]),
      ],
      child: MaterialApp(
          theme: AppTheme.lightTheme,
          home: Scaffold(
              body: CategoryField(societyId: 's1', category: 'other', onChanged: (c, id) => chosen = (c, id)))),
    ));
    await t.pumpAndSettle();
    await t.tap(find.text('Other'));
    await t.pumpAndSettle();
    expect(find.text('+ Add category'), findsOneWidget);
    expect(find.text('Old one'), findsNothing);
    await t.tap(find.text('Solar').last);
    await t.pumpAndSettle();
    expect(chosen, ('water', 'c1'));
  });
}
