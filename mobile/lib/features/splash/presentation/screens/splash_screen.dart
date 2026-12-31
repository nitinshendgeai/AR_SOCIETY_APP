import 'package:ar_society_app/core/l10n/app_locale.dart';
import 'package:flutter/foundation.dart' show kIsWeb;
import 'package:flutter/material.dart';
import 'package:ar_society_app/shared/widgets/dux_logo.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:ar_society_app/core/theme/app_theme.dart';
import 'package:ar_society_app/core/config/env.dart';
import 'package:ar_society_app/features/auth/presentation/providers/auth_provider.dart';

/// Splash background at animation progress [t] (0 → 1).
///
/// Web: brand navy from the first frame, matching the navy web loader. Android: the first frame is black, matching the
/// Android 7–11 launch screen (`launch_background.xml`), then it fades to brand navy together with the logo's fade-in.
/// The Android 12+ system splash's background is not yet verified on a device (Phase 9).
Color splashBackground(double t, {required bool web}) {
  if (web) return AppTheme.brandNavy;
  return Color.lerp(AppTheme.nativeSplashBlack, AppTheme.brandNavy, t.clamp(0.0, 1.0))!;
}

/// Splash screen shown at app startup.
/// Triggers session validation — GoRouter handles navigation after state change.
class SplashScreen extends ConsumerStatefulWidget {
  const SplashScreen({super.key});

  @override
  ConsumerState<SplashScreen> createState() => _SplashScreenState();
}

class _SplashScreenState extends ConsumerState<SplashScreen>
    with SingleTickerProviderStateMixin {
  late final AnimationController _controller;
  late final Animation<double> _fadeAnim;
  late final Animation<double> _scaleAnim;

  @override
  void initState() {
    super.initState();

    _controller = AnimationController(
      vsync: this,
      duration: const Duration(milliseconds: 900),
    );

    _fadeAnim = CurvedAnimation(parent: _controller, curve: Curves.easeIn);
    _scaleAnim = Tween<double>(begin: 0.85, end: 1.0).animate(
      CurvedAnimation(parent: _controller, curve: Curves.easeOutBack),
    );

    _controller.forward();

    // Trigger session check after brief animation start
    Future.delayed(const Duration(milliseconds: 400), () {
      if (mounted) {
        ref.read(authProvider.notifier).checkSession();
      }
    });
  }

  @override
  void dispose() {
    _controller.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final auth = ref.watch(authProvider);
    return AnimatedBuilder(
      animation: _fadeAnim,
      builder: (context, body) => Scaffold(
        backgroundColor: splashBackground(_fadeAnim.value, web: kIsWeb),
        body: body,
      ),
      child: SafeArea(
        child: Center(
          child: FadeTransition(
            opacity: _fadeAnim,
            child: ScaleTransition(
              scale: _scaleAnim,
              child: Column(
                mainAxisAlignment: MainAxisAlignment.center,
                children: [
                  // App icon / logo
                  const DuxLogo(size: 96),
                  const SizedBox(height: 24),
                  Text(
                    Env.appName,
                    style: const TextStyle(
                      color: Colors.white,
                      fontSize: 28,
                      fontWeight: FontWeight.w700,
                      letterSpacing: -0.5,
                    ),
                  ),
                  const SizedBox(height: 6),
                  Text(
                    'Society ERP',
                    style: TextStyle(
                      color: Colors.white.withOpacity(0.75),
                      fontSize: 14,
                      fontWeight: FontWeight.w400,
                      letterSpacing: 1.5,
                    ),
                  ),
                  const SizedBox(height: 80),
                  if (auth is AuthUnreachable) ...[
                    Text(context.tr('Cannot reach the server'),
                        textAlign: TextAlign.center,
                        style: const TextStyle(color: Colors.white, fontSize: 16, fontWeight: FontWeight.w600)),
                    const SizedBox(height: 16),
                    FilledButton.icon(
                      onPressed: () => ref.read(authProvider.notifier).checkSession(),
                      icon: const Icon(Icons.refresh_rounded),
                      label: Text(context.tr('Try again')),
                    ),
                  ] else
                    // Loading indicator
                    SizedBox(
                      width: 24,
                      height: 24,
                      child: CircularProgressIndicator(
                        strokeWidth: 2,
                        color: Colors.white.withOpacity(0.6),
                      ),
                    ),
                ],
              ),
            ),
          ),
        ),
      ),
    );
  }
}
