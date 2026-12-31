import 'package:ar_society_app/core/utils/open_link.dart';
import 'package:flutter/material.dart';
import 'package:ar_society_app/core/l10n/app_locale.dart';
import 'package:flutter/services.dart' show AutofillHints;
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:ar_society_app/core/theme/app_theme.dart';
import 'package:ar_society_app/core/config/env.dart';
import 'package:ar_society_app/core/router/app_router.dart';
import 'package:ar_society_app/features/auth/presentation/providers/auth_provider.dart';
import 'package:ar_society_app/features/auth/presentation/widgets/forgot_password_dialog.dart';
import 'package:ar_society_app/features/resident_master/presentation/widgets/resident_master_widgets.dart'
    show rmPhoneValidator;
import 'package:ar_society_app/shared/widgets/app_form.dart';
import 'package:ar_society_app/shared/widgets/app_widgets.dart';
import 'package:ar_society_app/shared/widgets/auth_page.dart';

class LoginScreen extends ConsumerStatefulWidget {
  const LoginScreen({super.key});

  @override
  ConsumerState<LoginScreen> createState() => _LoginScreenState();
}

class _LoginScreenState extends ConsumerState<LoginScreen> {
  final _formKey    = GlobalKey<FormState>();
  final _emailCtrl  = TextEditingController();
  final _passCtrl   = TextEditingController();
  bool _obscurePass = true;

  @override
  void dispose() {
    _emailCtrl.dispose();
    _passCtrl.dispose();
    super.dispose();
  }

  Future<void> _submit() async {
    // The loading overlay blocks taps, not the keyboard: ignore Enter
    // pressed again while a sign-in is already in flight.
    if (ref.read(authProvider) is AuthLoading) return;
    if (!_formKey.currentState!.validate()) return;
    await ref.read(authProvider.notifier).login(
          email: _emailCtrl.text.trim(),
          password: _passCtrl.text,
        );
    // Navigation handled by GoRouter redirect on auth state change
  }

  @override
  Widget build(BuildContext context) {
    final authState = ref.watch(authProvider);
    final isLoading = authState is AuthLoading;
    final errorMsg  = authState is AuthError ? authState.message : null;

    // Signing in found a login in more than one society: pick which to open.
    if (authState is AuthChoosingSociety) {
      return AuthPage(
        title: 'Choose your society',
        subtitle: 'These details are in more than one society',
        footer: TextButton(
          onPressed: () => ref.read(authProvider.notifier).cancelChoice(),
          child: Text(context.tr('Back')),
        ),
        child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          for (final c in authState.choices)
            Card(
              margin: const EdgeInsets.only(bottom: 10),
              child: ListTile(
                leading: Icon(Icons.apartment_rounded, color: AppTheme.primary),
                title: Text(c.societyName, style: const TextStyle(fontWeight: FontWeight.w600)),
                subtitle: c.roleLabel.isEmpty ? null : Text(c.roleLabel),
                trailing: const Icon(Icons.chevron_right_rounded),
                onTap: () => ref.read(authProvider.notifier).chooseSociety(c),
              ),
            ),
        ]),
      );
    }

    return AuthPage(
      title: 'Welcome back',
      subtitle: 'Sign in to ${Env.appName}',
      footer: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        _RegisterCTA(),
        // Demo format hint — debug/staging builds only: it shows how the login names are formed, which isn't
        // something to hand an unauthenticated visitor on a production login screen. It never shows a password:
        // every account gets its own random temporary password.
        if (!Env.isProduction) ...[
          const SizedBox(height: 16),
          _DemoFormatHint(),
        ],
      ]),
      child: AppLoadingOverlay(
        isLoading: isLoading,
        child: Form(
          key: _formKey,
          child: AutofillGroup(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                // Error banner
                if (errorMsg != null) ...[
                  AppErrorBanner(
                    message: errorMsg,
                    onDismiss: () => ref.read(authProvider.notifier).clearError(),
                  ),
                  const SizedBox(height: 16),
                ],

                // Email or mobile number — admin/committee/staff
                // accounts use email, resident/tenant accounts are
                // auto-provisioned by mobile number (see backend's
                // AuthService.login()/get_by_email_or_phone()).
                FormFieldBox(
                  label: 'Email or Mobile Number',
                  child: AppTextField(
                    label: '',
                    hint: 'Email or 10-digit mobile',
                    controller: _emailCtrl,
                    keyboardType: TextInputType.text,
                    textInputAction: TextInputAction.next,
                    autofillHints: const [AutofillHints.username],
                    validator: (v) {
                      if (v == null || v.trim().isEmpty) {
                        return 'Email or mobile number is required';
                      }
                      final input = v.trim();
                      if (input.contains('@')) {
                        if (!input.contains('.')) return 'Enter a valid email';
                        return null;
                      }
                      return rmPhoneValidator(input);
                    },
                  ),
                ),
                const SizedBox(height: 16),

                // Password
                FormFieldBox(
                  label: 'Password',
                  child: AppTextField(
                    label: '',
                    controller: _passCtrl,
                    obscureText: _obscurePass,
                    textInputAction: TextInputAction.done,
                    onFieldSubmitted: _submit,
                    autofillHints: const [AutofillHints.password],
                    suffixIcon: IconButton(
                      icon: Icon(
                        _obscurePass ? Icons.visibility_off_outlined : Icons.visibility_outlined,
                        color: AppTheme.textSecondary,
                        size: 20,
                      ),
                      tooltip: _obscurePass ? 'Show password' : 'Hide password',
                      onPressed: () => setState(() => _obscurePass = !_obscurePass),
                    ),
                    validator: (v) {
                      // Login only checks that something was typed —
                      // no minimum length here. That's a password-
                      // creation rule (see RegisterRequest/
                      // ChangePasswordRequest's 8-char minimum), and
                      // passwords set before that rule may be shorter.
                      if (v == null || v.isEmpty) {
                        return 'Password is required';
                      }
                      return null;
                    },
                  ),
                ),
                Align(
                  alignment: Alignment.centerRight,
                  child: TextButton(
                    onPressed: isLoading
                        ? null
                        : () => showForgotPasswordDialog(context, initialIdentifier: _emailCtrl.text),
                    child: Text(context.tr('Forgot password?')),
                  ),
                ),
                const SizedBox(height: 8),

                // Login button
                AppPrimaryButton(
                  label: 'Sign In',
                  isLoading: isLoading,
                  onPressed: _submit,
                  icon: Icons.login_rounded,
                ),
                const SizedBox(height: 4),
                Center(
                  child: TextButton(
                    onPressed: () => openLink(context, privacyPolicyUrl),
                    child: Text(context.tr('Privacy Policy')),
                  ),
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }
}

// ── Register CTA ──────────────────────────────────────────────────────────────

class _RegisterCTA extends StatelessWidget {
  @override
  Widget build(BuildContext context) {
    return GestureDetector(
      onTap: () => context.push(AppRoutes.registerSociety),
      child: Container(
        width: double.infinity,
        padding: const EdgeInsets.all(18),
        decoration: BoxDecoration(
          gradient: LinearGradient(
            colors: [
              AppTheme.primary.withOpacity(0.08),
              AppTheme.primaryDark.withOpacity(0.05),
            ],
          ),
          borderRadius: BorderRadius.circular(AppTheme.radiusL),
          border: Border.all(color: AppTheme.primary.withOpacity(0.25)),
        ),
        child: Row(
          children: [
            Container(
              padding: const EdgeInsets.all(10),
              decoration: BoxDecoration(
                color: AppTheme.primary.withOpacity(0.12),
                shape: BoxShape.circle,
              ),
              child: Icon(Icons.rocket_launch_rounded,
                  color: AppTheme.primary, size: 20),
            ),
            const SizedBox(width: 14),
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(context.tr('Register Your Society'),
                    style: TextStyle(
                      fontWeight: FontWeight.w700,
                      fontSize: 14,
                      color: AppTheme.textPrimary,
                    ),
                  ),
                  const SizedBox(height: 2),
                  Text(context.tr('Start a 30-day free trial — no credit card needed'),
                    style: TextStyle(
                      fontSize: 12,
                      color: AppTheme.textSecondary,
                    ),
                  ),
                ],
              ),
            ),
            Icon(Icons.arrow_forward_ios_rounded,
                size: 14, color: AppTheme.primary),
          ],
        ),
      ),
    );
  }
}

// ── Demo format hint ──────────────────────────────────────────────────────────

class _DemoFormatHint extends StatefulWidget {
  @override
  State<_DemoFormatHint> createState() => _DemoFormatHintState();
}

class _DemoFormatHintState extends State<_DemoFormatHint> {
  bool _expanded = false;

  @override
  Widget build(BuildContext context) {
    return Container(
      decoration: BoxDecoration(
        color: AppTheme.primary.withOpacity(0.04),
        borderRadius: BorderRadius.circular(AppTheme.radiusM),
        border: Border.all(color: AppTheme.primary.withOpacity(0.18)),
      ),
      child: Column(children: [
        InkWell(
          borderRadius: BorderRadius.circular(AppTheme.radiusM),
          onTap: () => setState(() => _expanded = !_expanded),
          child: Padding(
            padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 12),
            child: Row(children: [
              Icon(Icons.help_outline_rounded,
                  color: AppTheme.primary, size: 16),
              const SizedBox(width: 8),
              Expanded(
                child: Text(context.tr('Demo Login Format'),
                  style: TextStyle(
                    fontSize: 13,
                    fontWeight: FontWeight.w600,
                    color: AppTheme.primary,
                  ),
                ),
              ),
              Icon(
                _expanded
                    ? Icons.expand_less_rounded
                    : Icons.expand_more_rounded,
                color: AppTheme.primary,
                size: 18,
              ),
            ]),
          ),
        ),
        if (_expanded) ...[
          const Divider(height: 1),
          Padding(
            padding: const EdgeInsets.all(14),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(context.tr('After registering, your login credentials follow this format:'),
                  style: TextStyle(fontSize: 12, color: AppTheme.textSecondary),
                ),
                const SizedBox(height: 10),
                _HintRow(label: 'Society Code', value: 'greenpark'),
                const SizedBox(height: 6),
                _HintRow(label: 'Admin Login',  value: 'admin@greenpark.com'),
                const SizedBox(height: 6),
                _HintRow(label: 'Password',     value: 'shown once, after you register'),
                const SizedBox(height: 10),
                Text(
                  'Replace "greenpark" with your society code (lowercase).\nYou must change the password on first login.',
                  style: TextStyle(
                    fontSize: 11,
                    color: AppTheme.textSecondary,
                    fontStyle: FontStyle.italic,
                  ),
                ),
                const SizedBox(height: 14),
                Text(
                  'Residents and tenants added by the society sign in with '
                  'their mobile number and the temporary password the society '
                  'office gives them, then must set a new password on first login.',
                  style: TextStyle(fontSize: 12, color: AppTheme.textSecondary),
                ),
              ],
            ),
          ),
        ],
      ]),
    );
  }
}

class _HintRow extends StatelessWidget {
  final String label;
  final String value;
  const _HintRow({required this.label, required this.value});

  @override
  Widget build(BuildContext context) {
    return Row(children: [
      SizedBox(
        width: 90,
        child: Text(label,
            style: TextStyle(
                fontSize: 12,
                color: AppTheme.textSecondary,
                fontWeight: FontWeight.w500)),
      ),
      Expanded(
        child: Text(
          value,
          style: TextStyle(
            fontSize: 12,
            color: AppTheme.textPrimary,
            fontFamily: 'monospace',
            fontWeight: FontWeight.w600,
          ),
        ),
      ),
    ]);
  }
}
