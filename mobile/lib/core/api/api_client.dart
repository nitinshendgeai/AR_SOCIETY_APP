import 'package:dio/dio.dart';
import 'package:logger/logger.dart';
import 'package:ar_society_app/core/config/constants.dart';
import 'package:ar_society_app/core/config/env.dart';
import 'package:ar_society_app/core/auth/token_storage.dart';
import 'package:ar_society_app/core/api/long_request_interceptor.dart';
import 'package:ar_society_app/core/api/retry_interceptor.dart';

final _logger = Logger();

/// Dio HTTP client with:
/// - JWT Bearer auth injection
/// - 401 → token refresh → retry
/// - Consistent error parsing
class ApiClient {
  static late Dio _dio;

  static Dio get instance => _dio;

  /// Called when a request that carried a login was refused and the login could not be renewed:
  /// the server signed this device out (password changed, "sign out other devices", account
  /// suspended) or the login expired. The app returns to the sign-in screen.
  static void Function()? onSessionEnded;

  static void initialize() {
    _dio = Dio(BaseOptions(
      baseUrl: Env.apiBaseUrl,
      connectTimeout: const Duration(milliseconds: AppConstants.connectTimeoutMs),
      receiveTimeout: const Duration(milliseconds: AppConstants.receiveTimeoutMs),
      headers: {
        'Content-Type': 'application/json',
        'Accept': 'application/json',
      },
    ));

    _dio.interceptors.addAll([
      LongRequestInterceptor(),
      _AuthInterceptor(),
      RetryInterceptor(_dio),
      if (!Env.isProduction) _LogInterceptor(),
    ]);
  }
}

/// Injects Authorization header and handles 401 → token refresh.
class _AuthInterceptor extends QueuedInterceptor {
  @override
  Future<void> onRequest(
    RequestOptions options,
    RequestInterceptorHandler handler,
  ) async {
    // Skip auth header for login/register/refresh endpoints
    final isAuthEndpoint = options.path.contains('/auth/login') ||
        options.path.contains('/auth/register') ||
        options.path.contains('/auth/refresh') ||
        options.path.contains('/auth/forgot-password') ||
        options.path.contains('/public/');

    if (!isAuthEndpoint) {
      final token = await TokenStorage.getAccessToken();
      if (token != null) {
        options.headers['Authorization'] = 'Bearer $token';
      }
    }
    handler.next(options);
  }

  @override
  Future<void> onError(
    DioException err,
    ErrorInterceptorHandler handler,
  ) async {
    if (err.response?.statusCode == 401) {
      // Attempt token refresh
      final refreshed = await _tryRefreshToken();
      if (refreshed) {
        // Retry original request with new token
        final opts = err.requestOptions;
        final token = await TokenStorage.getAccessToken();
        opts.headers['Authorization'] = 'Bearer $token';
        try {
          final response = await ApiClient.instance.fetch(opts);
          return handler.resolve(response);
        } catch (_) {}
      }
      // Refresh failed — clear tokens (session expired)
      final hadLogin = err.requestOptions.headers['Authorization'] != null;
      await TokenStorage.clearTokens();
      if (hadLogin) ApiClient.onSessionEnded?.call();
    }
    handler.next(err);
  }

  Future<bool> _tryRefreshToken() async {
    try {
      final refreshToken = await TokenStorage.getRefreshToken();
      if (refreshToken == null) return false;

      // A separate, interceptor-free client. This interceptor is a QueuedInterceptor: it handles
      // one error at a time, so sending the refresh through ApiClient.instance made a failing
      // refresh (expired or invalidated login) wait in the same queue for the very error handler
      // that was waiting on it. The request then never finished and the app sat on its logo.
      final plain = Dio(BaseOptions(
        baseUrl: Env.apiBaseUrl,
        connectTimeout: const Duration(milliseconds: AppConstants.connectTimeoutMs),
        receiveTimeout: const Duration(milliseconds: AppConstants.receiveTimeoutMs),
        headers: {'Content-Type': 'application/json', 'Accept': 'application/json'},
      ));
      final response = await plain.post(
        '/auth/refresh',
        data: {'refresh_token': refreshToken},
      );

      final data = response.data as Map<String, dynamic>;
      await TokenStorage.saveTokens(
        accessToken: data['access_token'] as String,
        refreshToken: data['refresh_token'] as String,
      );
      return true;
    } catch (_) {
      return false;
    }
  }
}

/// Development request/response logger
class _LogInterceptor extends Interceptor {
  @override
  void onRequest(RequestOptions options, RequestInterceptorHandler handler) {
    _logger.d('[API] → ${options.method} ${options.uri}');
    if (options.data != null) _logger.d('[API]   body: ${options.data}');
    handler.next(options);
  }

  @override
  void onResponse(Response response, ResponseInterceptorHandler handler) {
    _logger.d('[API] ← ${response.statusCode} ${response.requestOptions.uri}');
    handler.next(response);
  }

  @override
  void onError(DioException err, ErrorInterceptorHandler handler) {
    _logger.e('[API] ✗ ${err.response?.statusCode} ${err.requestOptions.uri}: ${err.message}');
    handler.next(err);
  }
}

/// Parse Dio errors into human-readable messages.
/// Maps HTTP status codes to user-facing messages before falling back to
/// Dio exception types, so server errors never blame the user's internet.
String parseApiError(DioException e) {
  final statusCode = e.response?.statusCode;

  // Try to extract server-supplied detail from JSON body first. Most routes
  // raise HTTPException(detail=...), but errors converted by a global
  // exception handler (app/utils/exceptions.py — validation errors, DB
  // IntegrityErrors) use ErrorResponse's `message` field instead, so that's
  // checked as a fallback rather than falling through to a generic
  // "Request failed" text that discards a perfectly informative message.
  if (e.response?.data is Map) {
    final data = e.response!.data as Map<String, dynamic>;
    final detail = data['detail'];
    if (detail is String && detail.isNotEmpty) {
      // Surface detail only if it's a domain error (not a generic HTTP string)
      if (!detail.startsWith('Not Found') && !detail.startsWith('Internal Server')) {
        return detail;
      }
    }
    final message = data['message'];
    if (message is String && message.isNotEmpty) {
      // A validation failure carries what was wrong; say the first problem
      // rather than only "Validation failed".
      final errors = data['errors'];
      if (errors is List && errors.isNotEmpty && errors.first is Map) {
        final first = errors.first as Map;
        final text = ((first['message'] as String?) ?? '').replaceFirst('Value error, ', '').trim();
        if (text.isNotEmpty) {
          final field = ((first['field'] as String?) ?? '').trim();
          if (field.isEmpty) return text;
          final label = field.replaceAll('_', ' ').replaceAll('.', ' · ');
          return '${label[0].toUpperCase()}${label.substring(1)}: $text';
        }
      }
      return message;
    }
  }

  // Map HTTP status codes to friendly messages
  if (statusCode != null) {
    switch (statusCode) {
      case 401:
        return 'Session expired. Please log in again.';
      case 403:
        return 'Permission denied. You do not have access to this action.';
      case 404:
        return 'The requested resource was not found.';
      case 422:
        return 'Invalid request. Please check your input and try again.';
      case 500:
      case 502:
      case 503:
        return 'Server error. Please try again in a moment.';
    }
    // Other 4xx/5xx
    if (statusCode >= 400) return 'Request failed (HTTP $statusCode). Please try again.';
  }

  // Network-level errors (no HTTP response received)
  switch (e.type) {
    case DioExceptionType.connectionTimeout:
    case DioExceptionType.sendTimeout:
    case DioExceptionType.receiveTimeout:
      return 'Request timed out. The server may be starting up — please retry.';
    case DioExceptionType.connectionError:
      return 'Could not reach the server. Check your connection and try again.';
    case DioExceptionType.cancel:
      return 'Request was cancelled.';
    default:
      return 'Something went wrong. Please try again.';
  }
}

/// Friendly error text for any caught exception, for screens whose
/// repository layer doesn't already wrap failures (e.g. society_structure,
/// society_settings — those repositories forward DioException as-is rather
/// than mapping it to a result type). Always prefer this over interpolating
/// a caught exception directly into user-facing text, which would otherwise
/// leak raw DioException/RequestOptions dumps to the user.
String friendlyErrorMessage(Object e) {
  if (e is DioException) return parseApiError(e);
  // Repository layers commonly re-throw `Exception(message)` with an
  // already-friendly message (e.g. parsed from a DioException upstream) —
  // surface that instead of a generic fallback that would otherwise
  // discard it.
  if (e is Exception) {
    final text = e.toString();
    const prefix = 'Exception: ';
    if (text.startsWith(prefix) && text.length > prefix.length) {
      return text.substring(prefix.length);
    }
  }
  return 'Something went wrong. Please try again.';
}
