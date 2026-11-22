import 'dart:convert';

import 'package:events_feature/app.dart';
import 'package:events_feature/core/api_client.dart';
import 'package:events_feature/core/auth_store.dart';
import 'package:events_feature/core/cache_store.dart';
import 'package:events_feature/core/campus_time.dart';
import 'package:events_feature/core/constants.dart';
import 'package:events_feature/l10n/events_strings.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:intl/intl.dart';
import 'package:numer_ui/numer_ui.dart';
import 'package:shared_preferences/shared_preferences.dart';

typedef FakeRoute = Future<http.Response> Function(http.Request request);

class FakeHttp extends http.BaseClient {
  FakeHttp(this.route);

  final FakeRoute route;
  final List<http.Request> requests = [];

  int count(String path) =>
      requests.where((request) => request.url.path == path).length;

  @override
  Future<http.StreamedResponse> send(http.BaseRequest request) async {
    final body = request is http.Request ? request.body : '';
    final copy = http.Request(request.method, request.url)
      ..headers.addAll(request.headers)
      ..body = body;
    requests.add(copy);
    final response = await route(copy);
    return http.StreamedResponse(
      Stream.value(response.bodyBytes),
      response.statusCode,
      headers: response.headers,
    );
  }
}

Future<void> setUpEvents() async {
  SharedPreferences.setMockInitialValues({});
  resetEventsFeatureRuntimeForTesting();
  EventsApi.baseUrl = 'http://events.test';
  AuthStore.useHost(null);
  await AuthStore.init();
  await CacheStore.init();
  await CacheStore.clearAll();
}

FakeHttp useFakeHttp(FakeRoute route) {
  final client = FakeHttp(route);
  setApiClientForTesting(client);
  addTearDown(() => setApiClientForTesting(http.Client()));
  return client;
}

Map<String, dynamic> eventJson({
  int id = 1,
  String token = 'token-1',
  String title = 'Robotics night',
  String date = '2099-05-01',
  String time = '18:00',
  String status = 'approved',
}) => {
  'id': id,
  'public_token': token,
  'title': title,
  'description': 'Build and race robots',
  'event_date': date,
  'event_time': time,
  'event_end_time': '20:00',
  'location': 'Block C',
  'category': 'Tech',
  'organizer_name': 'Robotics club',
  'status': status,
};

http.Response jsonResponse(Object body, [int status = 200]) =>
    http.Response(jsonEncode(body), status);

http.Response profile(String role, {bool telegramLinked = false}) =>
    jsonResponse({
      'user_id': 7,
      'role': role,
      'first_name': 'Aruzhan',
      'is_verified': true,
      'telegram_linked': telegramLinked,
    });

// lists, categories and detail fetches with the given approved events
FakeRoute eventsRoute(
  List<Map<String, dynamic>> approved, {
  String role = 'user',
}) {
  return (request) async {
    final path = request.url.path;
    if (path == '/api/flutter/auth/session') return profile(role);
    if (path == '/api/flutter/events') {
      return jsonResponse([
        for (final event in approved)
          if (event['status'] == 'approved') event,
      ]);
    }
    if (path == '/api/flutter/events/categories') {
      return jsonResponse([
        {'id': 1, 'name': 'Tech', 'slug': 'tech'},
        {'id': 2, 'name': 'Music', 'slug': 'music'},
      ]);
    }
    final detail = RegExp(r'^/api/flutter/events/(\d+)$').firstMatch(path);
    if (detail != null) {
      final id = int.parse(detail[1]!);
      final event = approved.where((event) => event['id'] == id).firstOrNull;
      return event == null
          ? jsonResponse({'detail': 'Event not found'}, 404)
          : jsonResponse(event);
    }
    return jsonResponse([]);
  };
}

Widget eventsTestApp(Widget child, {Locale locale = const Locale('en')}) {
  return MaterialApp(
    theme: NumerTheme.build(seed: Colors.indigo, brightness: Brightness.light),
    locale: locale,
    localizationsDelegates: EventsStrings.localizationsDelegates,
    supportedLocales: EventsStrings.supportedLocales,
    home: EventsStringsScope(child: child),
  );
}

// the skeleton waits 300 ms before it draws
Future<void> settle(WidgetTester tester) async {
  await tester.pump();
  await tester.pump(const Duration(milliseconds: 350));
  await tester.pumpAndSettle();
}

void showKeyboard(WidgetTester tester) {
  tester.view.viewInsets = const FakeViewPadding(bottom: 900);
  addTearDown(tester.view.resetViewInsets);
}

// through the menu under the title
Future<void> chooseSection(WidgetTester tester, String label) async {
  await tester.tap(find.byType(NumerTitleButton));
  await tester.pumpAndSettle();
  await tester.tap(find.text(label).last);
  await settle(tester);
}

String campusDate(int daysFromToday) =>
    DateFormat('yyyy-MM-dd').format(dayAfter(campusToday(), daysFromToday));
