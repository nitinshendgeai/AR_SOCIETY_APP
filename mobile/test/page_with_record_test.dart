import 'package:flutter/widgets.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:ar_society_app/core/router/app_router.dart';

void main() {
  Widget build(Object? extra) =>
      pageWithRecord<String>(extra, (record) => Text('page $record'), () => const Text('list'));

  test('shows the page for its record, and the list when Back brings the page without it', () {
    expect((build('A 101') as Text).data, 'page A 101');
    expect((build(null) as Text).data, 'list');
    expect((build(<String, dynamic>{}) as Text).data, 'list');
  });
}
