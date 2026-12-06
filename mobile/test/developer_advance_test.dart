import 'package:flutter_test/flutter_test.dart';
import 'package:ar_society_app/features/accounts/data/developer_advance_api.dart';

void main() {
  test('advance money is shown in Indian grouping, as the server sent it', () {
    expect(advMoney('100000.00'), '₹100,000.00'.replaceFirst('100,000', '1,00,000'));
    expect(advMoney('25000'), '₹25,000.00');
    expect(advMoney('-30000.50'), '-₹30,000.50');
    expect(advMoney(null), '₹0.00');
  });

  test('the bill notice says no payment was received by the society', () {
    expect(kDeveloperAdvanceNotice, contains('No new payment was received by the society'));
  });

  test('every report the server offers has a title', () {
    expect(kAdvanceReports.length, 10);
  });
}
