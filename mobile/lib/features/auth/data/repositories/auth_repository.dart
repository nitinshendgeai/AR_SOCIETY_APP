import 'package:flutter/foundation.dart';
import 'package:dio/dio.dart';
import 'package:ar_society_app/core/api/api_client.dart';
import 'package:ar_society_app/core/auth/token_storage.dart';
import 'package:ar_society_app/features/auth/data/datasources/auth_remote_datasource.dart';
import 'package:ar_society_app/features/auth/domain/entities/device_session.dart';
import 'package:ar_society_app/features/auth/domain/entities/society_choice.dart';
import 'package:ar_society_app/features/auth/domain/entities/user_entity.dart';

sealed class AuthResult<T> {}

class AuthSuccess<T> extends AuthResult<T> {
  final T data;
  AuthSuccess(this.data);
}

class AuthFailure<T> extends AuthResult<T> {
  final String message;
  AuthFailure(this.message);
}

/// The login belongs to several societies: ask which one (then call login again with the choice). A kind of
/// failure so code that only handles success/failure treats it as "not signed in yet".
class AuthNeedsChoice<T> extends AuthFailure<T> {
  final List<SocietyChoice> choices;
  AuthNeedsChoice(this.choices) : super('Choose a society');
}

/// There is a saved login, but the server could not be asked about it (no network, server down).
class AuthServerUnreachable<T> extends AuthFailure<T> {
  AuthServerUnreachable(super.message);
}

/// Auth repository: coordinates remote API + local token storage.
class AuthRepository {
  final AuthRemoteDataSource _remote;

  AuthRepository({AuthRemoteDataSource? remote})
      : _remote = remote ?? AuthRemoteDataSource();

  /// Login: call API, store tokens, return user entity.
  Future<AuthResult<UserEntity>> login({
    required String email,
    required String password,
    String? societyId,
  }) async {
    try {
      final outcome = await _remote.login(email: email, password: password, societyId: societyId);
      if (outcome.choices != null) return AuthNeedsChoice(outcome.choices!);
      final tokens = outcome.tokens!;
      await TokenStorage.saveTokens(
        accessToken: tokens.accessToken,
        refreshToken: tokens.refreshToken,
      );
      debugPrint('[TOKEN_SAVED] access and refresh tokens written to storage');
      final userModel = await _remote.getMe();
      final entity = userModel.toEntity();
      debugPrint('[AUTH_STATE_UPDATED] user=${entity.email} '
          'roles=${entity.roles} mustChangePassword=${entity.mustChangePassword}');
      return AuthSuccess(entity);
    } on DioException catch (e) {
      debugPrint('[LOGIN_ERROR] DioException: ${e.response?.statusCode} '
          '${e.response?.data} ${e.message}');
      return AuthFailure(parseApiError(e));
    } catch (e) {
      debugPrint('[LOGIN_ERROR] Unexpected: $e');
      return AuthFailure('Unexpected error: $e');
    }
  }

  /// Switch to this person's login in another society (new tokens, same device).
  Future<AuthResult<UserEntity>> switchSociety(String societyId) async {
    try {
      final tokens = await _remote.switchSociety(societyId);
      await TokenStorage.saveTokens(accessToken: tokens.accessToken, refreshToken: tokens.refreshToken);
      return AuthSuccess((await _remote.getMe()).toEntity());
    } on DioException catch (e) {
      return AuthFailure(parseApiError(e));
    } catch (e) {
      return AuthFailure('Could not switch society: $e');
    }
  }

  /// Validate existing session by fetching /auth/me.
  Future<AuthResult<UserEntity>> validateSession() async {
    try {
      final hasTokens = await TokenStorage.hasValidTokens();
      if (!hasTokens) return AuthFailure('No session');
      final userModel = await _remote.getMe();
      return AuthSuccess(userModel.toEntity());
    } on DioException catch (e) {
      if (e.response?.statusCode == 401) {
        await TokenStorage.clearTokens();
        return AuthFailure('Session expired');
      }
      final code = e.response?.statusCode;
      if (code == null || code >= 500) return AuthServerUnreachable(parseApiError(e));
      return AuthFailure(parseApiError(e));
    } catch (e) {
      return AuthFailure('Session validation failed');
    }
  }

  /// Change password for the currently authenticated user.
  Future<AuthResult<void>> changePassword({
    required String currentPassword,
    required String newPassword,
  }) async {
    try {
      await _remote.changePassword(
        currentPassword: currentPassword,
        newPassword: newPassword,
      );
      return AuthSuccess(null);
    } on DioException catch (e) {
      return AuthFailure(parseApiError(e));
    } catch (e) {
      return AuthFailure('Unexpected error: $e');
    }
  }

  /// Accept terms of service for the current user.
  Future<AuthResult<void>> acceptTerms() async {
    try {
      await _remote.acceptTerms();
      return AuthSuccess(null);
    } on DioException catch (e) {
      return AuthFailure(parseApiError(e));
    } catch (e) {
      return AuthFailure('Unexpected error: $e');
    }
  }

  /// Logout: end this device's session on the server (best effort — an offline device still signs
  /// out locally), then clear the stored tokens.
  Future<void> logout() async {
    try {
      await _remote.logout();
    } catch (_) {}
    await TokenStorage.clearTokens();
  }

  Future<AuthResult<List<DeviceSession>>> listSessions() async {
    try {
      return AuthSuccess(await _remote.listSessions());
    } on DioException catch (e) {
      return AuthFailure(parseApiError(e));
    } catch (e) {
      return AuthFailure('Could not load your devices');
    }
  }

  Future<AuthResult<void>> signOutDevice(String id) async {
    try {
      await _remote.signOutDevice(id);
      return AuthSuccess(null);
    } on DioException catch (e) {
      return AuthFailure(parseApiError(e));
    }
  }

  Future<AuthResult<void>> signOutOtherDevices() async {
    try {
      await _remote.signOutOtherDevices();
      return AuthSuccess(null);
    } on DioException catch (e) {
      return AuthFailure(parseApiError(e));
    }
  }
}
