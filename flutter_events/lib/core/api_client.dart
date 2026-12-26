import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:flutter/foundation.dart';
import 'package:http/http.dart' as http;
import 'package:http_parser/http_parser.dart' show MediaType;

import '../l10n/events_strings.dart';
import '../models/analytics_model.dart';
import '../models/category_model.dart';
import '../models/event_model.dart';
import 'auth_store.dart';
import 'campus_time.dart';
import 'constants.dart';
import 'exceptions.dart';
import 'host_session.dart';
import 'refusals.dart';

part 'api_request.dart';

/// Result of a successful login or registration.
class AuthResult {
  final String token;
  final String role;
  final String? firstName;
  final int userId;
  final bool isVerified;

  const AuthResult({
    required this.token,
    required this.role,
    required this.firstName,
    required this.userId,
    required this.isVerified,
  });

  factory AuthResult.fromJson(Map<String, dynamic> json) {
    return AuthResult(
      token: json['token'] as String,
      role: json['role'] as String,
      firstName: json['first_name'] as String?,
      userId: json['user_id'] as int,
      isVerified: json['is_verified'] as bool,
    );
  }
}

class SessionProfile {
  const SessionProfile({
    required this.role,
    required this.firstName,
    required this.userId,
    required this.isVerified,
    this.telegramLinked = false,
  });

  final String role;
  final String? firstName;
  final int userId;
  final bool isVerified;
  final bool telegramLinked;

  factory SessionProfile.fromJson(Map<String, dynamic> json) {
    return SessionProfile(
      role: json['role'] as String,
      firstName: json['first_name'] as String?,
      userId: json['user_id'] as int,
      isVerified: json['is_verified'] as bool,
      telegramLinked: json['telegram_linked'] as bool? ?? false,
    );
  }
}

bool _isOk(int code) => code >= 200 && code < 300;

Never _throwFor(http.Response response) {
  final (code, isFromApi) = _refusalOf(response.body);
  final message = refusalText(response.statusCode, code);
  switch (response.statusCode) {
    case 401:
      final requestToken = _requestTokens[response];
      if (requestToken != null) {
        unawaited(AuthStore.expireIfCurrent(requestToken));
      }
      throw UnauthorizedException(message, code: code);
    case 403:
      throw ForbiddenException(message, code: code);
    case 404 when isFromApi:
      throw NotFoundException(message, code: code);
    case 409:
      throw ConflictException(message, code: code);
    default:
      throw ApiException(response.statusCode, message, code: code);
  }
}

// an older server sends no code
(String?, bool isFromApi) _refusalOf(String body) {
  try {
    final answer = jsonDecode(body);
    if (answer is! Map) return (null, false);
    final code = answer['code'];
    return (code is String ? code : null, answer['detail'] is String);
  } on FormatException {
    return (null, false);
  }
}

Future<SessionProfile> bootstrapSession() async {
  final response = await _get(_uri('/api/flutter/auth/session'), auth: true);
  if (!_isOk(response.statusCode)) _throwFor(response);
  return SessionProfile.fromJson(
    jsonDecode(response.body) as Map<String, dynamic>,
  );
}

Future<Uri> requestTelegramLink() async {
  final response = await _post(
    _uri('/api/flutter/auth/telegram-link'),
    auth: true,
  );
  if (!_isOk(response.statusCode)) _throwFor(response);
  final body = jsonDecode(response.body) as Map<String, dynamic>;
  return Uri.parse(body['url'] as String);
}

// the whole going list as the server has it
class GoingAnswer {
  GoingAnswer.fromJson(Map<String, dynamic> json)
    : userId = json['user_id'] as int,
      ids = {...(json['event_ids'] as List<dynamic>).cast<int>()},
      events = [
        for (final event in json['events'] as List<dynamic>)
          EventModel.fromJson(event as Map<String, dynamic>),
      ],
      isTelegramReminding = json['reminders_from'] == 'telegram',
      isTelegramLinked = json['telegram_linked'] == true;

  final int userId;

  // also those that were taken down
  final Set<int> ids;
  final List<EventModel> events;
  final bool isTelegramReminding;
  final bool isTelegramLinked;
}

Future<GoingAnswer> sendGoing({
  required Iterable<int> add,
  required Iterable<int> remove,
  bool? remindInTelegram,
}) async {
  final response = await _post(
    _uri('/api/flutter/going'),
    auth: true,
    body: jsonEncode({
      'add': add.toList(),
      'remove': remove.toList(),
      if (remindInTelegram != null)
        'reminders_from': remindInTelegram ? 'telegram' : 'numer',
    }),
  );
  if (!_isOk(response.statusCode)) _throwFor(response);
  final body = jsonDecode(response.body);
  // a captive portal or proxy can answer 200 with something else
  if (body is! Map<String, dynamic>) {
    throw const FormatException('no going list');
  }
  return GoingAnswer.fromJson(body);
}

Future<void> unlinkTelegram() async {
  final response = await _delete(
    _uri('/api/flutter/auth/telegram-link'),
    auth: true,
  );
  if (!_isOk(response.statusCode)) _throwFor(response);
}

Future<Uri> requestAddToGroupLink() async {
  final response = await _get(_uri('/api/telegram/add-to-group'));
  if (!_isOk(response.statusCode)) _throwFor(response);
  final body = jsonDecode(response.body);
  final url = body is Map ? body['url'] : null;
  // a captive portal or proxy can answer 200 with something else
  if (url is! String) throw const FormatException('no add-to-group link');
  return Uri.parse(url);
}

Future<AuthResult> login(String email, String password) async {
  final response = await _post(
    _uri('/api/flutter/auth/login'),
    body: jsonEncode({'email': email, 'password': password}),
  );
  if (!_isOk(response.statusCode)) _throwFor(response);
  return AuthResult.fromJson(jsonDecode(response.body) as Map<String, dynamic>);
}

Future<AuthResult> register(
  String email,
  String password,
  String firstName,
) async {
  final response = await _post(
    _uri('/api/flutter/auth/register'),
    body: jsonEncode({
      'email': email,
      'password': password,
      'first_name': firstName,
    }),
  );
  if (!_isOk(response.statusCode)) _throwFor(response);
  return AuthResult.fromJson(jsonDecode(response.body) as Map<String, dynamic>);
}

Future<List<EventModel>> fetchApprovedEvents({
  String? search,
  String? categorySlug,
}) async {
  // an older server lists the past ones here too
  final query = <String, String>{'period': 'upcoming'};
  if (search != null && search.isNotEmpty) query['search'] = search;
  if (categorySlug != null && categorySlug.isNotEmpty) {
    query['category_slug'] = categorySlug;
  }
  return _fetchEventPages('/api/flutter/events', query);
}

// the newest of them, an older server lists everything instead
Future<List<EventModel>> fetchPastEvents() async {
  final events = await _fetchEventPage('/api/flutter/events', const {
    'period': 'past',
  }, 0);
  final today = campusToday();
  return events.any((event) => eventDay(event)?.isAfter(today) ?? false)
      ? _fetchEventPages('/api/flutter/events', const {})
      : events;
}

Future<List<EventModel>> fetchMyEvents() async {
  return _fetchEventPages('/api/flutter/events/my', const {});
}

Future<Map<String, dynamic>> fetchOwnerEventAnalytics(int eventId) async {
  final response = await _get(
    _uri('/api/flutter/events/$eventId/analytics', null),
    auth: true,
  );
  if (!_isOk(response.statusCode)) _throwFor(response);
  return jsonDecode(response.body) as Map<String, dynamic>;
}

Future<List<EventModel>> fetchPendingEvents({
  bool includeRejected = false,
}) async {
  return _fetchEventPages('/api/flutter/events/pending', {
    if (includeRejected) 'include_rejected': 'true',
  });
}

Future<List<EventModel>> _fetchEventPages(
  String path,
  Map<String, String> baseQuery,
) async {
  final events = <EventModel>[];
  for (var offset = 0; offset <= 10000; offset += _pageSize) {
    final page = await _fetchEventPage(path, baseQuery, offset);
    events.addAll(page);
    if (page.length < _pageSize) break;
  }
  return events;
}

const _pageSize = 200;

Future<List<EventModel>> _fetchEventPage(
  String path,
  Map<String, String> query,
  int offset,
) async {
  final response = await _get(
    _uri(path, {...query, 'limit': '$_pageSize', 'offset': '$offset'}),
    auth: true,
  );
  if (!_isOk(response.statusCode)) _throwFor(response);
  return _decodeEventList(response.body);
}

Future<List<CategoryModel>> fetchCategories() async {
  final response = await _get(
    _uri('/api/flutter/events/categories'),
    auth: true,
  );
  if (!_isOk(response.statusCode)) _throwFor(response);
  final list = jsonDecode(response.body) as List<dynamic>;
  return list
      .map((e) => CategoryModel.fromJson(e as Map<String, dynamic>))
      .toList();
}

Future<EventModel> fetchEvent(int id) async {
  final response = await _get(_uri('/api/flutter/events/$id'), auth: true);
  if (!_isOk(response.statusCode)) _throwFor(response);
  return EventModel.fromJson(jsonDecode(response.body) as Map<String, dynamic>);
}

// only for the numbers, an older server does not know these
Future<void> countOpened(int id) => _count('opened', id);

Future<void> countRegister(int id) => _count('register', id);

Future<void> _count(String what, int id) async {
  try {
    await _post(_uri('/api/flutter/events/$id/$what'), auth: true);
  } on Exception catch (error) {
    debugPrint('$what not counted: ${error.runtimeType}');
  }
}

Future<String> uploadCover({
  required List<int> bytes,
  required String filename,
  String? contentType,
}) async {
  final uri = _uri('/api/flutter/events/cover');
  final response = await _request(
    (headers) async {
      final request = http.MultipartRequest('POST', uri);
      final authorization = headers['Authorization'];
      if (authorization != null) {
        request.headers['Authorization'] = authorization;
      }
      request.files.add(
        http.MultipartFile.fromBytes(
          'file',
          bytes,
          filename: filename,
          contentType: contentType != null
              ? MediaType.parse(contentType)
              : null,
        ),
      );
      return http.Response.fromStream(await _client.send(request));
    },
    auth: true,
    timeout: _kUploadTimeout,
  );
  if (!_isOk(response.statusCode)) _throwFor(response);
  final body = jsonDecode(response.body) as Map<String, dynamic>;
  final ref = body['cover_ref'];
  if (ref is! String || ref.isEmpty) {
    throw ApiException(
      response.statusCode,
      EventsL10n.current.somethingWentWrong,
    );
  }
  return ref;
}

Future<EventModel> submitEvent(Map<String, dynamic> body) async {
  final response = await _post(
    _uri('/api/flutter/events'),
    auth: true,
    body: jsonEncode(body),
  );
  if (!_isOk(response.statusCode)) _throwFor(response);
  return EventModel.fromJson(jsonDecode(response.body) as Map<String, dynamic>);
}

Future<EventModel> resubmitEvent(int id, Map<String, dynamic> fields) async {
  // POST /api/flutter/events/{id}/resubmit
  final response = await _post(
    _uri('/api/flutter/events/$id/resubmit'),
    auth: true,
    body: jsonEncode(fields),
  );
  if (!_isOk(response.statusCode)) _throwFor(response);
  return EventModel.fromJson(jsonDecode(response.body) as Map<String, dynamic>);
}

Future<EventModel> updateEventStatus(
  int id,
  String status,
  String? comment, {
  String? seenVersion,
}) async {
  final response = await _patch(
    _uri('/api/flutter/events/$id/status'),
    auth: true,
    body: jsonEncode({
      'status': status,
      'comment': comment,
      'seen_version': ?seenVersion,
    }),
  );
  if (!_isOk(response.statusCode)) _throwFor(response);
  return EventModel.fromJson(jsonDecode(response.body) as Map<String, dynamic>);
}

Future<EventModel> cancelEvent(int id, {String? comment}) async {
  final response = await _post(
    _uri('/api/flutter/events/$id/cancel'),
    auth: true,
    body: jsonEncode({'comment': comment}),
  );
  if (!_isOk(response.statusCode)) _throwFor(response);
  return EventModel.fromJson(jsonDecode(response.body) as Map<String, dynamic>);
}

Future<void> deleteEvent(int id) async {
  final response = await _delete(_uri('/api/flutter/events/$id'), auth: true);
  if (!_isOk(response.statusCode)) _throwFor(response);
}

List<EventModel> _decodeEventList(String body) {
  final list = jsonDecode(body) as List<dynamic>;
  return list
      .map((e) => EventModel.fromJson(e as Map<String, dynamic>))
      .toList();
}

// ── Coordinator analytics ────────────────────────────────────────────────────

/// Composable analytics filter set, mirrored 1:1 by the backend query params so
/// every panel loads against the same filtered event set.
class AnalyticsFilters {
  final String? dateFrom; // YYYY-MM-DD
  final String? dateTo; // YYYY-MM-DD
  final int? categoryId;
  final String? organizer;
  final String? status;
  final int? eventId;

  const AnalyticsFilters({
    this.dateFrom,
    this.dateTo,
    this.categoryId,
    this.organizer,
    this.status,
    this.eventId,
  });

  Map<String, String> toQuery() {
    final q = <String, String>{};
    if (dateFrom != null) q['date_from'] = dateFrom!;
    if (dateTo != null) q['date_to'] = dateTo!;
    if (categoryId != null) q['category_id'] = '$categoryId';
    if (organizer != null && organizer!.isNotEmpty) q['organizer'] = organizer!;
    if (status != null && status!.isNotEmpty) q['status'] = status!;
    if (eventId != null) q['event_id'] = '$eventId';
    return q;
  }
}

Future<Map<String, dynamic>> _getJson(
  String path,
  Map<String, String> query,
) async {
  final response = await _get(
    _uri(path, query.isEmpty ? null : query),
    auth: true,
  );
  if (!_isOk(response.statusCode)) _throwFor(response);
  return jsonDecode(response.body) as Map<String, dynamic>;
}

Future<AnalyticsSummary> fetchAnalyticsSummary(AnalyticsFilters filters) async {
  final json = await _getJson(
    '/api/flutter/analytics/summary',
    filters.toQuery(),
  );
  return AnalyticsSummary.fromJson(json);
}

Future<AnalyticsModeration> fetchAnalyticsModeration(
  AnalyticsFilters filters, {
  List<int> thresholds = const [24, 48],
}) async {
  final query = filters.toQuery();
  final response = await _get(
    _uri('/api/flutter/analytics/moderation', query).replace(
      queryParameters: {
        ...query,
        'thresholds': thresholds.map((h) => '$h').toList(),
      },
    ),
    auth: true,
  );
  if (!_isOk(response.statusCode)) _throwFor(response);
  return AnalyticsModeration.fromJson(
    jsonDecode(response.body) as Map<String, dynamic>,
  );
}

Future<AnalyticsEngagement> fetchAnalyticsEngagement(
  AnalyticsFilters filters, {
  int trendDays = 30,
}) async {
  final json = await _getJson('/api/flutter/analytics/engagement', {
    ...filters.toQuery(),
    'trend_days': '$trendDays',
  });
  return AnalyticsEngagement.fromJson(json);
}

Future<List<RankedEvent>> fetchAnalyticsTop(
  AnalyticsFilters filters, {
  String metric = 'views',
  int limit = 10,
  int offset = 0,
}) async {
  final response = await _get(
    _uri('/api/flutter/analytics/engagement/top', {
      ...filters.toQuery(),
      'metric': metric,
      'limit': '$limit',
      'offset': '$offset',
    }),
    auth: true,
  );
  if (!_isOk(response.statusCode)) _throwFor(response);
  final list = jsonDecode(response.body) as List<dynamic>;
  return list
      .map((e) => RankedEvent.fromJson(e as Map<String, dynamic>))
      .toList();
}

Future<AnalyticsRatings> fetchAnalyticsRatings(
  AnalyticsFilters filters, {
  int topLimit = 5,
}) async {
  final json = await _getJson('/api/flutter/analytics/ratings', {
    ...filters.toQuery(),
    'top_limit': '$topLimit',
  });
  return AnalyticsRatings.fromJson(json);
}

Future<List<AnalyticsCategory>> fetchAnalyticsCategories(
  AnalyticsFilters filters,
) async {
  final response = await _get(
    _uri('/api/flutter/analytics/categories', filters.toQuery()),
    auth: true,
  );
  if (!_isOk(response.statusCode)) _throwFor(response);
  final list = jsonDecode(response.body) as List<dynamic>;
  return list
      .map((e) => AnalyticsCategory.fromJson(e as Map<String, dynamic>))
      .toList();
}

Future<List<AnalyticsOrganizer>> fetchAnalyticsOrganizers(
  AnalyticsFilters filters, {
  int limit = 10,
  int offset = 0,
}) async {
  final response = await _get(
    _uri('/api/flutter/analytics/organizers', {
      ...filters.toQuery(),
      'limit': '$limit',
      'offset': '$offset',
    }),
    auth: true,
  );
  if (!_isOk(response.statusCode)) _throwFor(response);
  final list = jsonDecode(response.body) as List<dynamic>;
  return list
      .map((e) => AnalyticsOrganizer.fromJson(e as Map<String, dynamic>))
      .toList();
}

Future<EventModerationDetail> fetchEventModerationDetail(int eventId) async {
  final json = await _getJson('/api/flutter/analytics/moderation/event', {
    'event_id': '$eventId',
  });
  return EventModerationDetail.fromJson(json);
}

Future<List<EventReview>> fetchEventReviews(
  int eventId, {
  int limit = 20,
  int offset = 0,
}) async {
  final response = await _get(
    _uri('/api/flutter/analytics/ratings/reviews', {
      'event_id': '$eventId',
      'limit': '$limit',
      'offset': '$offset',
    }),
    auth: true,
  );
  if (!_isOk(response.statusCode)) _throwFor(response);
  final list = jsonDecode(response.body) as List<dynamic>;
  return list
      .map((e) => EventReview.fromJson(e as Map<String, dynamic>))
      .toList();
}

/// Paginated, searchable event list for the analytics event-picker.
Future<List<AnalyticsEventOption>> fetchAnalyticsEvents({
  String? search,
  int limit = 20,
  int offset = 0,
}) async {
  final query = <String, String>{'limit': '$limit', 'offset': '$offset'};
  if (search != null && search.trim().isNotEmpty) {
    query['search'] = search.trim();
  }
  final response = await _get(
    _uri('/api/flutter/analytics/events', query),
    auth: true,
  );
  if (!_isOk(response.statusCode)) _throwFor(response);
  final list = jsonDecode(response.body) as List<dynamic>;
  return list
      .map((e) => AnalyticsEventOption.fromJson(e as Map<String, dynamic>))
      .toList();
}
