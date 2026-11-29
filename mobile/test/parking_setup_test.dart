import 'package:flutter_test/flutter_test.dart';
import 'package:ar_society_app/features/maintenance_billing/data/maintenance_billing_api.dart';

void main() {
  test('the parking billing form reads the zone, the rates and each shared cost', () {
    final s = ParkingSetup.fromJson({
      'zone_id': 'z1',
      'zones': [
        {'id': 'z1', 'name': 'Tower', 'monthly_rate': '1500.00'},
      ],
      'car_rate': '1500.00',
      'bike_rate': '200.00',
      'items': [
        {'code': 'tower_parking_amc', 'label': 'Tower parking AMC', 'head_name': 'Tower Parking AMC', 'enabled': true,
         'mode': 'monthly', 'amount': '6000.00', 'head_id': 'h1', 'ledgers_linked': 0},
        {'code': 'tower_parking_electricity', 'label': 'Parking meter bill', 'head_name': 'Parking Meter Bill',
         'enabled': true, 'mode': 'actual', 'amount': null, 'head_id': null, 'ledgers_linked': 2},
      ],
    });
    expect(s.zoneId, 'z1');
    expect(s.zones.single.name, 'Tower');
    expect(s.carRate, '1500.00');
    expect(s.bikeRate, '200.00');
    expect(s.items.map((i) => i.mode), ['monthly', 'actual']);
    expect(s.items.last.amount, isNull);
    expect(s.items.last.ledgersLinked, 2);
  });

  test('a society that has not set parking up yet reads as empty', () {
    final s = ParkingSetup.fromJson({'zone_id': null, 'zones': [], 'car_rate': null, 'bike_rate': null, 'items': []});
    expect(s.zoneId, isNull);
    expect(s.zones, isEmpty);
    expect(s.items, isEmpty);
  });
}
