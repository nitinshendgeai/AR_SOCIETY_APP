import 'package:flutter/gestures.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:ar_society_app/features/maintenance_billing/data/maintenance_billing_api.dart';
import 'package:ar_society_app/features/maintenance_billing/presentation/widgets/hover_highlight.dart';

Map<String, dynamic> _line(String name, String amount) =>
    {'description': name, 'amount': amount, 'tax_amount': '0', 'total': amount};

void main() {
  test('a flat\'s preview lines come largest amount first, ties in the bill\'s own order', () {
    final f = FlatPreview.fromJson({
      'flat_id': 'f1', 'flat_label': 'A Wing / 1001', 'previous_dues': '0', 'tax': '0', 'total': '3980.47',
      'lines': [
        _line('CCTV', '14.88'), _line('Security Services', '1078.80'), _line('Pest Control', '52.08'),
        _line('Housekeeping', '926.54'), _line('Fire Safety', '52.08'), _line('Common Electricity', '682.37'),
      ],
    });
    expect(f.linesByAmount.map((l) => l.description),
        ['Security Services', 'Housekeeping', 'Common Electricity', 'Pest Control', 'Fire Safety', 'CCTV']);
    // the bill's own order is untouched
    expect(f.lines.first.description, 'CCTV');
  });

  test('sortedByAmountDesc copes with empty and single lists', () {
    expect(sortedByAmountDesc<double>([], (x) => x), isEmpty);
    expect(sortedByAmountDesc<double>([5], (x) => x), [5]);
  });

  testWidgets('a row is highlighted while the mouse is over it', (tester) async {
    await tester.pumpWidget(const MaterialApp(home: Scaffold(body: HoverHighlight(child: Text('Lift Maintenance')))));
    Color? colour() => (tester.widget<AnimatedContainer>(find.byType(AnimatedContainer)).decoration as BoxDecoration).color;
    expect(colour(), Colors.transparent);

    final mouse = await tester.createGesture(kind: PointerDeviceKind.mouse);
    await mouse.addPointer(location: Offset.zero);
    addTearDown(mouse.removePointer);
    await mouse.moveTo(tester.getCenter(find.text('Lift Maintenance')));
    await tester.pump();
    expect(colour(), isNot(Colors.transparent));

    await mouse.moveTo(const Offset(700, 500));
    await tester.pump();
    expect(colour(), Colors.transparent);
  });
}
