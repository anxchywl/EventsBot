/// Base exception for all API failures. [message] is safe to show to users.
class ApiException implements Exception {
  final int statusCode;
  final String message;

  // of the server, for what the app does about it
  final String? code;

  const ApiException(this.statusCode, this.message, {this.code});

  @override
  String toString() => message;
}

/// Thrown on HTTP 401 responses.
class UnauthorizedException extends ApiException {
  const UnauthorizedException(String message, {super.code})
    : super(401, message);
}

/// Thrown on HTTP 403 responses.
class ForbiddenException extends ApiException {
  const ForbiddenException(String message, {super.code}) : super(403, message);
}

// only when the api itself says so, a proxy can answer 404 too
class NotFoundException extends ApiException {
  const NotFoundException(String message, {super.code}) : super(404, message);
}

/// Thrown on HTTP 409 responses.
class ConflictException extends ApiException {
  const ConflictException(String message, {super.code}) : super(409, message);
}

class NetworkException extends ApiException {
  const NetworkException(String message) : super(0, message);
}
