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
/// - 401 → token refresh → retry (the login is cleared only when the server refuses it)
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
    if (err.response?.statusCode != 401) return handler.next(err);

    final hadLogin = err.requestOptions.headers['Authorization'] != null;
    final (outcome, refreshError) = await _tryRefreshToken();
    switch (outcome) {
      case _Refresh.renewed:
        // Retry the original request with the new token, outside this queue (see [_plainClient]).
        final opts = err.requestOptions;
        final token = await TokenStorage.getAccessToken();
        opts.headers['Authorization'] = 'Bearer $token';
        // An upload's form can be sent only once, so the retry needs a fresh copy.
        final data = opts.data;
        if (data is FormData) opts.data = data.clone();
        try {
          return handler.resolve(await _plainClient().fetch<dynamic>(opts));
        } on DioException catch (e) {
          // Refused even with a new token: the session is over. Any other answer is the request's own result.
          if (e.response?.statusCode == 401) await _endSession(hadLogin);
          return handler.next(e);
        }
      case _Refresh.refused:
        await _endSession(hadLogin);
        return handler.next(err);
      case _Refresh.unavailable:
        // The login could not be renewed right now (no network, server restarting). Keep it, and report what
        // stopped the renewal rather than "session expired".
        return handler.next(refreshError!.copyWith(requestOptions: err.requestOptions));
    }
  }

  Future<void> _endSession(bool hadLogin) async {
    await TokenStorage.clearTokens();
    if (hadLogin) ApiClient.onSessionEnded?.call();
  }

  /// A separate, interceptor-free client for the refresh and the retried request. This interceptor is a
  /// QueuedInterceptor: it handles one error at a time, so a request sent through ApiClient.instance from here
  /// would, on failing, wait in the same queue for the very error handler that was waiting on it. The request then
  /// never finished, and neither did any later failing one.
  Dio _plainClient() => Dio(BaseOptions(
        baseUrl: Env.apiBaseUrl,
        connectTimeout: const Duration(milliseconds: AppConstants.connectTimeoutMs),
        receiveTimeout: const Duration(milliseconds: AppConstants.receiveTimeoutMs),
        headers: {'Content-Type': 'application/json', 'Accept': 'application/json'},
      ))
        ..httpClientAdapter = ApiClient.instance.httpClientAdapter;

  Future<(_Refresh, DioException?)> _tryRefreshToken() async {
    try {
      final refreshToken = await TokenStorage.getRefreshToken();
      if (refreshToken == null) return (_Refresh.refused, null);

      final response = await _plainClient().post(
        '/auth/refresh',
        data: {'refresh_token': refreshToken},
      );

      final data = response.data as Map<String, dynamic>;
      await TokenStorage.saveTokens(
        accessToken: data['access_token'] as String,
        refreshToken: data['refresh_token'] as String,
      );
      return (_Refresh.renewed, null);
    } on DioException catch (e) {
      // Only the server saying no ends the login.
      final code = e.response?.statusCode;
      if (code == 401 || code == 403) return (_Refresh.refused, null);
      return (_Refresh.unavailable, e);
    } catch (e) {
      return (_Refresh.unavailable, DioException(requestOptions: RequestOptions(path: '/auth/refresh'), error: e));
    }
  }
}

/// What came of trying to renew the login.
enum _Refresh { renewed, refused, unavailable }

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
