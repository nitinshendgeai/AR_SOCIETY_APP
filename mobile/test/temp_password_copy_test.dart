import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:ar_society_app/features/staff/presentation/widgets/staff_login_dialog.dart';
import 'package:ar_society_app/features/users/presentation/widgets/temp_password_dialog.dart';

/// The text last put on the clipboard.
List<String> _clipboard(WidgetTester tester) {
  final copied = <String>[];
  tester.binding.defaultBinaryMessenger.setMockMethodCallHandler(SystemChannels.platform, (call) async {
    if (call.method == 'Clipboard.setData') copied.add((call.arguments as Map)['text'] as String);
    return null;
  });
  return copied;
}

Future<void> _open(WidgetTester tester, void Function(BuildContext) show) async {
  await tester.pumpWidget(MaterialApp(
      home: Scaffold(body: Builder(builder: (c) => TextButton(onPressed: () => show(c), child: const Text('open'))))));
  await tester.tap(find.text('open'));
  await tester.pumpAndSettle();
}

void main() {
  testWidgets('the temporary password is copied from the password itself and from the button', (tester) async {
    final copied = _clipboard(tester);
    await _open(tester, (c) => showTempPasswordDialog(c, 'Ab3xYz9kQm2p'));
    await tester.tap(find.text('Ab3xYz9kQm2p'));
    await tester.pumpAndSettle();
    expect(copied, ['Ab3xYz9kQm2p']);
    await tester.tap(find.text('Copied'));
    await tester.pumpAndSettle();
    expect(copied, ['Ab3xYz9kQm2p', 'Ab3xYz9kQm2p']);
    expect(find.text('Copied'), findsOneWidget);
  });

  testWidgets('a staff login message can be copied', (tester) async {
    final copied = _clipboard(tester);
    await _open(tester, (c) => showStaffLoginDialog(c, name: 'Ravi', message: 'Sign in with 98… and Ab3x'));
    await tester.tap(find.text('Copy'));
    await tester.pumpAndSettle();
    expect(copied, ['Sign in with 98… and Ab3x']);
  });
}
