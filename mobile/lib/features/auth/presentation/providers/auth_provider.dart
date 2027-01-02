import 'package:flutter/foundation.dart';
import 'package:ar_society_app/core/config/edition.dart';
import 'package:ar_society_app/core/api/api_client.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:ar_society_app/core/push/push_notifications.dart';
import 'package:ar_society_app/core/auth/biometric_preference.dart';
import 'package:ar_society_app/features/auth/data/repositories/auth_repository.dart';
import 'package:ar_society_app/features/auth/domain/entities/device_session.dart';
import 'package:ar_society_app/features/auth/domain/entities/society_choice.dart';
import 'package:ar_society_app/core/app_reset.dart';
import 'package:ar_society_app/features/auth/domain/entities/user_entity.dart';
import 'package:ar_society_app/features/auth/presentation/providers/biometric_provider.dart';

// ── Auth State ────────────────────────────────────────────────────────────────

sealed class AuthState {}

class AuthInitial extends AuthState {}

class AuthLoading extends AuthState {}

class AuthAuthenticated extends AuthState {
  final UserEntity user;
  AuthAuthenticated(this.user);
}

class AuthUnauthenticated extends AuthState {}

/// A saved login that could not be checked at start-up: the splash screen offers to try again.
class AuthUnreachable extends AuthState {
  final String message;
  AuthUnreachable(this.message);
}

/// Signing in found logins in several societies: the person picks one (the credentials are kept to send again).
class AuthChoosingSociety extends AuthState {
  final String email;
  final String password;
  final List<SocietyChoice> choices;
  AuthChoosingSociety(this.email, this.password, this.choices);
}

class AuthError extends AuthState {
  final String message;
  AuthError(this.message);
}

// ── Repository Provider ───────────────────────────────────────────────────────

final authRepositoryProvider = Provider<AuthRepository>((ref) {
  return AuthRepository();
});

// ── Auth Notifier ─────────────────────────────────────────────────────────────

class AuthNotifier extends StateNotifier<AuthState> {
  final AuthRepository _repo;
  final Ref _ref;

  AuthNotifier(this._repo, this._ref) : super(AuthInitial()) {
    // The server signed this device out while the app was open: go back to the sign-in screen.
    ApiClient.onSessionEnded = () {
      if (state is AuthAuthenticated) {
        state = AuthError('You were signed out. Please sign in again.');
      }
    };
  }

  /// Called on app startup — validates existing session. Unlike login(),
  /// this is a *restored* session the user didn't just re-enter a password
  /// for, so it's the one path that gates on biometric re-confirmation
  /// (when the device has opted in — see BiometricEnrollTrigger).
  Future<void> checkSession() async {
    debugPrint('[AUTH_STATE] checkSession → AuthLoading');
    state = AuthLoading();
    final result = await _repo.validateSession();
    switch (result) {
      case AuthSuccess(:final data):
        debugPrint('[AUTH_STATE] checkSession → AuthAuthenticated(${data.email})');
        if (!await _allowedInThisEdition(data)) return;
        // Lock before signing in, so the dashboard is never shown ahead of the fingerprint.
        if (!data.mustChangePassword && await BiometricPreference.isEnabled()) {
          _ref.read(biometricLockProvider.notifier).lock();
        }
        state = AuthAuthenticated(data);
      case AuthServerUnreachable(:final message):
        state = AuthUnreachable(message);
      case AuthFailure(:final message):
        debugPrint('[AUTH_STATE] checkSession → AuthUnauthenticated ($message)');
        state = AuthUnauthenticated();
    }
  }

  /// Called from login screen.
  Future<void> login({required String email, required String password, String? societyId}) async {
    debugPrint('[AUTH_STATE] login($email) → AuthLoading');
    state = AuthLoading();
    final result = await _repo.login(email: email, password: password, societyId: societyId);
    if (result is AuthNeedsChoice<UserEntity>) {
      state = AuthChoosingSociety(email, password, result.choices);
      return;
    }
    switch (result) {
      case AuthSuccess(:final data):
        debugPrint('[AUTH_STATE] login → AuthAuthenticated(${data.email}) '
            'roles=${data.roles} mustChange=${data.mustChangePassword}');
        if (!await _allowedInThisEdition(data)) return;
        state = AuthAuthenticated(data);
      case AuthFailure(:final message):
        debugPrint('[AUTH_STATE] login → AuthError($message)');
        state = AuthError(message);
    }
  }

  /// The field (APK) build is for residents, security, technical and gym staff; anyone else is signed out with a
  /// pointer to the web app. Always true in the full build. Returns false (and sets the error) when turned away.
  Future<bool> _allowedInThisEdition(UserEntity user) async {
    if (!AppEdition.isField || AppEdition.allowsUser(user)) return true;
    await _repo.logout();
    state = AuthError(AppEdition.webOnlyMessage);
    return false;
  }

  /// Back from the "choose a society" step to the sign-in form.
  void cancelChoice() {
    if (state is AuthChoosingSociety) state = AuthUnauthenticated();
  }

  /// Sign in to the society picked on the "choose a society" step.
  Future<void> chooseSociety(SocietyChoice choice) async {
    final s = state;
    if (s is! AuthChoosingSociety) return;
    await login(email: s.email, password: s.password, societyId: choice.societyId);
  }

  /// Switch to another society this person belongs to; the app then starts over with fresh data.
  Future<String?> switchSociety(String societyId) async {
    final result = await _repo.switchSociety(societyId);
    switch (result) {
      case AuthSuccess():
        AppReset.restart();
        return null;
      case AuthFailure(:final message):
        return message;
    }
  }

  /// Change password. On success, clears the mustChangePassword flag on the user.
  Future<AuthResult<void>> changePassword({
    required String currentPassword,
    required String newPassword,
  }) async {
    final result = await _repo.changePassword(
      currentPassword: currentPassword,
      newPassword: newPassword,
    );
    if (result is AuthSuccess && state is AuthAuthenticated) {
      final user = (state as AuthAuthenticated).user;
      state = AuthAuthenticated(user.copyWith(mustChangePassword: false));
    }
    return result;
  }

  /// Accept terms of service. Does not update local state — call refreshUser() after wizard completes.
  Future<AuthResult<void>> acceptTerms() async {
    return await _repo.acceptTerms();
  }

  /// Re-fetch user from /auth/me and update local state.
  Future<void> refreshUser() async {
    final result = await _repo.validateSession();
    if (result is AuthSuccess<UserEntity>) {
      state = AuthAuthenticated(result.data);
    }
    // On failure, keep existing auth state — don't log the user out.
  }

  /// Logout — clears tokens and redirects to login.
  Future<void> logout() async {
    // Stop this device getting the signed-out user's alerts (needs the
    // session, so before it's cleared).
    await PushNotifications.instance.unregister();
    await _repo.logout();
    _ref.read(biometricLockProvider.notifier).unlock();
    state = AuthUnauthenticated();
  }

  /// Clear error state (e.g., when user dismisses error).
  void clearError() {
    if (state is AuthError) state = AuthUnauthenticated();
  }

  /// Convenience getter for current user.
  UserEntity? get currentUser {
    final s = state;
    return s is AuthAuthenticated ? s.user : null;
  }
}

// ── Provider ──────────────────────────────────────────────────────────────────

final authProvider = StateNotifierProvider<AuthNotifier, AuthState>((ref) {
  final repo = ref.watch(authRepositoryProvider);
  return AuthNotifier(repo, ref);
});

/// Convenience provider — returns current user or null.
final currentUserProvider = Provider<UserEntity?>((ref) {
  final state = ref.watch(authProvider);
  return state is AuthAuthenticated ? state.user : null;
});

/// Convenience provider — true when authenticated.
final isAuthenticatedProvider = Provider<bool>((ref) {
  return ref.watch(authProvider) is AuthAuthenticated;
});


/// The devices signed in to this account (Account menu → Signed-in devices).
final deviceSessionsProvider = FutureProvider.autoDispose<List<DeviceSession>>((ref) async {
  final result = await ref.read(authRepositoryProvider).listSessions();
  return switch (result) {
    AuthSuccess(:final data) => data,
    AuthFailure(:final message) => throw Exception(message),
  };
});
