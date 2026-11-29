import 'package:flutter/gestures.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:ar_society_app/features/maintenance_billing/data/maintenance_billing_api.dart';
import 'package:ar_society_app/features/maintenance_billing/presentation/widgets/hover_highlight.dart';

Map<String, dynamic> _line(String name, String amount) =>
    {'description': name, 'amount': amount, 'tax_amount': '0', 'total': amount};

void main() {
  _calcTests();
  _sourceTests();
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

void _calcTests() {
  test('a preview line carries how it was worked out, and an older answer without it still reads', () {
    final l = PreviewLine.fromJson({
      'description': 'Property Tax', 'amount': '1200', 'tax_amount': '0', 'total': '1200',
      'calc': '₹2 per sq ft per month × 600 sq ft × 1 mo',
    });
    expect(l.calc, '₹2 per sq ft per month × 600 sq ft × 1 mo');
    expect(PreviewLine.fromJson({'description': 'x', 'amount': '1', 'tax_amount': '0', 'total': '1'}).calc, '');
    expect(TowerLine.fromJson({'description': 'AMC', 'total': '250', 'is_zone_head': true, 'calc': 'c'}).calc, 'c');
  });
}

void _sourceTests() {
  test('the preview says which heads bill actual expenses', () {
    final p = CyclePreview.fromJson({
      'months': 1, 'flats_count': 0, 'total': '0', 'flats': [],
      'heads': [
        {'name': 'Housekeeping', 'source': 'actual', 'element_name': 'Housekeeping', 'billed': true, 'zone': false},
        {'name': 'Lift Maintenance', 'source': 'actual', 'element_name': 'Lift Maintenance', 'billed': false, 'zone': false},
        {'name': 'Security Services', 'source': 'typed', 'element_name': 'Security Services', 'billed': true, 'zone': false},
      ],
    });
    expect(p.heads.map((h) => h.source), ['actual', 'actual', 'typed']);
    expect(p.heads[1].billed, isFalse);
    // an older answer without heads or sources still reads
    expect(CyclePreview.fromJson({'months': 1, 'flats_count': 0, 'total': '0', 'flats': []}).heads, isEmpty);
    expect(PreviewLine.fromJson({'description': 'x', 'amount': '1', 'tax_amount': '0', 'total': '1', 'source': 'actual'}).source, 'actual');
    expect(PreviewLine.fromJson({'description': 'x', 'amount': '1', 'tax_amount': '0', 'total': '1'}).source, '');
    expect(TowerLine.fromJson({'description': 'AMC', 'total': '250', 'is_zone_head': true, 'source': 'actual'}).source, 'actual');
  });
}
