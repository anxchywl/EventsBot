part of 'api_client.dart';

Uri _uri(String path, [Map<String, String>? query]) {
  final baseUrl = EventsApi.baseUrl;
  if (baseUrl.isEmpty) throw StateError('the events base url is not set');
  final base = Uri.parse('$baseUrl$path');
  if (query == null || query.isEmpty) return base;
  return base.replace(queryParameters: query);
}

Future<Map<String, String>> _headers({
  bool auth = false,
  EventsHostSession? host,
}) async {
  final headers = {'Content-Type': 'application/json'};
  if (!auth) return headers;
  final String? token;
  try {
    token = host == null ? AuthStore.token : await host.idToken();
  } on Object catch (error) {
    if (!_isHostNetworkError(error)) rethrow;
    throw NetworkException(EventsL10n.current.networkUnavailable);
  }
  if (token != null) headers['Authorization'] = 'Bearer $token';
  return headers;
}

bool _isHostNetworkError(Object error) {
  try {
    // ignore: avoid_dynamic_calls
    final Object? code = (error as dynamic).code;
    return code is String && code == 'network-request-failed';
  } on NoSuchMethodError {
    return false;
  }
}

typedef _Send = Future<http.Response> Function(Map<String, String> headers);

http.Client _client = http.Client();
final Expando<String> _requestTokens = Expando<String>();
const _kTimeout = Duration(seconds: 10);
const _kUploadTimeout = Duration(seconds: 60);

@visibleForTesting
void setApiClientForTesting(http.Client client) {
  _client.close();
  _client = client;
}

Future<http.Response> _get(Uri uri, {bool auth = false}) =>
    _request((headers) => _client.get(uri, headers: headers), auth: auth);

Future<http.Response> _post(Uri uri, {bool auth = false, Object? body}) =>
    _request(
      (headers) => _client.post(uri, headers: headers, body: body),
      auth: auth,
    );

Future<http.Response> _patch(Uri uri, {bool auth = false, Object? body}) =>
    _request(
      (headers) => _client.patch(uri, headers: headers, body: body),
      auth: auth,
    );

Future<http.Response> _delete(Uri uri, {bool auth = false}) =>
    _request((headers) => _client.delete(uri, headers: headers), auth: auth);

Future<http.Response> _request(
  _Send send, {
  bool auth = false,
  Duration timeout = _kTimeout,
}) async {
  final host = auth ? AuthStore.host : null;
  final response = await _sendOnce(send, host, auth: auth, timeout: timeout);
  if (host == null || response.statusCode != 401) return response;
  if (!_isCurrent(host)) return response;
  final refreshed = await host.onSessionExpired();
  // the host may have switched accounts while it refreshed the session
  if (!_isCurrent(host)) return response;
  if (!refreshed) {
    await AuthStore.expireHost();
    return response;
  }
  final retried = await _sendOnce(send, host, auth: auth, timeout: timeout);
  if (retried.statusCode == 401 && _isCurrent(host)) {
    await AuthStore.expireHost();
  }
  return retried;
}

Future<http.Response> _sendOnce(
  _Send send,
  EventsHostSession? host, {
  required bool auth,
  required Duration timeout,
}) async {
  try {
    // the host token is awaited inside the try so its network failures map too
    final headers = await _headers(auth: auth, host: host).timeout(timeout);
    final response = await send(headers).timeout(timeout);
    if (host == null) _rememberRequestToken(response, headers);
    return response;
  } on TimeoutException {
    throw NetworkException(EventsL10n.current.networkUnavailable);
  } on SocketException {
    throw NetworkException(EventsL10n.current.networkUnavailable);
  } on http.ClientException {
    throw NetworkException(EventsL10n.current.networkUnavailable);
  }
}

// a late 401 from a previous account must not touch the one that replaced it
bool _isCurrent(EventsHostSession host) =>
    AuthStore.host?.accountId == host.accountId;

void _rememberRequestToken(
  http.Response response,
  Map<String, String>? headers,
) {
  final authorization = headers?['Authorization'];
  if (authorization == null || !authorization.startsWith('Bearer ')) return;
  final token = authorization.substring(7).trim();
  if (token.isNotEmpty) _requestTokens[response] = token;
}
