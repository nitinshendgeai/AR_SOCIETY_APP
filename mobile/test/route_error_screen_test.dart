import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:go_router/go_router.dart';
import 'package:ar_society_app/core/router/route_error_screen.dart';

Widget _app(Widget errorPage) => MaterialApp.router(
      routerConfig: GoRouter(routes: [
        GoRoute(path: '/', builder: (_, __) => errorPage),
        GoRoute(path: '/resident', builder: (_, __) => const Scaffold(body: Text('resident home'))),
      ]),
    );

void main() {
  testWidgets('shows the address and the reason, and the button goes to the person\'s home', (tester) async {
    await tester.pumpWidget(_app(RouteErrorScreen(
      location: '/somewhere', home: '/resident', error: Exception('no route matched'))));
    await tester.pumpAndSettle();
    expect(find.text('Route not found: /somewhere'), findsOneWidget);
    expect(find.textContaining('no route matched'), findsOneWidget);
    await tester.tap(find.byKey(const Key('route-error-home')));
    await tester.pumpAndSettle();
    expect(find.text('resident home'), findsOneWidget);
  });

  testWidgets('when home is the page that failed, the way out is to sign in again', (tester) async {
    var signedOut = false;
    await tester.pumpWidget(_app(RouteErrorScreen(
        location: '/resident', home: '/resident', onSignInAgain: () => signedOut = true)));
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('route-error-home')), findsNothing);
    await tester.tap(find.byKey(const Key('route-error-sign-in')));
    expect(signedOut, isTrue);
  });
}
