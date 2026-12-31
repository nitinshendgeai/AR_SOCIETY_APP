import 'package:flutter/foundation.dart' show kReleaseMode;
import 'package:flutter/material.dart';
import 'package:go_router/go_router.dart';

/// What the app shows when it cannot open an address: says which one and why, and offers a way out instead of
/// leaving the person on a blank page. [home] is where this person's own dashboard is (the login page when signed
/// out). When that is the very address that failed, going there again would only fail again, so the way out is to
/// sign in afresh ([onSignInAgain]).
class RouteErrorScreen extends StatelessWidget {
  final String location;
  final Object? error;
  final String home;
  final VoidCallback? onSignInAgain;
  const RouteErrorScreen({super.key, required this.location, required this.home, this.error, this.onSignInAgain});

  @override
  Widget build(BuildContext context) {
    final reason = error?.toString().trim() ?? '';
    final homeFails = home == location;
    return Scaffold(
      body: SafeArea(
        child: Center(
          child: Padding(
            padding: const EdgeInsets.all(24),
            child: Column(mainAxisSize: MainAxisSize.min, children: [
              const Icon(Icons.explore_off_rounded, size: 48),
              const SizedBox(height: 16),
              const Text('This page could not be opened', textAlign: TextAlign.center, style: TextStyle(fontSize: 18, fontWeight: FontWeight.w700)),
              const SizedBox(height: 8),
              Text('Route not found: $location', key: const Key('route-error-location'), textAlign: TextAlign.center),
              if (reason.isNotEmpty && !kReleaseMode) ...[
                const SizedBox(height: 8),
                Text(reason, key: const Key('route-error-reason'), textAlign: TextAlign.center, maxLines: 6, overflow: TextOverflow.ellipsis,
                    style: const TextStyle(fontSize: 12)),
              ],
              const SizedBox(height: 24),
              if (homeFails && onSignInAgain != null)
                FilledButton.icon(
                    key: const Key('route-error-sign-in'),
                    onPressed: onSignInAgain,
                    icon: const Icon(Icons.login_rounded),
                    label: const Text('Sign in again'))
              else
                FilledButton.icon(
                    key: const Key('route-error-home'),
                    onPressed: () => context.go(home),
                    icon: const Icon(Icons.home_rounded),
                    label: const Text('Go to my home')),
            ]),
          ),
        ),
      ),
    );
  }
}
