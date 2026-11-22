import 'dart:async';
import 'dart:io';

import 'package:events_feature/app.dart';
import 'package:events_feature/core/auth_store.dart';
import 'package:events_feature/core/cache_store.dart';
import 'package:events_feature/core/event_reminders.dart';
import 'package:events_feature/models/event_model.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:shared_preferences/shared_preferences.dart';

import 'events_test_support.dart';
import 'fake_host.dart';
import 'fake_reminders.dart';

const _list = '/api/flutter/events';
const _detail = '/api/flutter/events/1';

// what a new process finds: the disk kept, the memory empty
Future<void> _restart() async {
  final prefs = await SharedPreferences.getInstance();
  final disk = {for (final key in prefs.getKeys()) key: prefs.get(key)!};
  AuthStore.useHost(null);
  await AuthStore.clear();
  SharedPreferences.setMockInitialValues(disk);
  resetEventsFeatureRuntimeForTesting();
  await initializeEventsFeature();
}

Future<void> _signIn({String account = 'uid-1', String role = 'user'}) {
  AuthStore.useHost(FakeHost(accountId: account).session);
  return AuthStore.saveHost(role: role, userId: 7);
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  late FakeReminders reminders;
  late List<Map<String, dynamic>> listed;
  late FutureOr<http.Response> Function() detail;
  late FakeHttp server;

  setUp(() async {
    await setUpEvents();
    await _signIn();
    reminders = FakeReminders();
    HostReminders.current = reminders;
    listed = [eventJson()];
    detail = () => jsonResponse({'detail': 'Event not found'}, 404);
    server = useFakeHttp((request) async {
      if (request.url.path == _list) return jsonResponse(listed);
      if (request.url.path == _detail) return detail();
      return jsonResponse([]);
    });
  });

  tearDown(() async {
    HostReminders.current = null;
    AuthStore.useHost(null);
    await AuthStore.clear();
  });

  Future<void> goTo(Map<String, dynamic> event) async {
    await reminders.set(eventReminderOf(EventModel.fromJson(event))!);
    reminders.sets.clear();
  }

  Future<void> refresh({String query = ''}) async {
    await EventCache.instance.approved(query: query, force: true);
    await pumpEventQueue();
  }

  group('a list', () {
    test('moves an event that changed while the app was closed', () async {
      await goTo(eventJson());
      await _restart();
      await _signIn();
      listed = [eventJson(title: 'Robotics day', date: '2099-05-02')];

      await refresh();

      expect(reminders.sets.single.title, 'Robotics day');
      expect(reminders.sets.single.startsAt, DateTime.utc(2099, 5, 2, 13));
    });

    test('leaves an unchanged event alone and asks nothing more', () async {
      await goTo(eventJson());
      await refresh();
      expect(reminders.sets, isEmpty);
      expect(reminders.cancelled, isEmpty);
      expect(server.count(_detail), 0);
    });

    test('tells a host that kept no token which event it is', () async {
      await goTo(eventJson(token: 'token-1'));
      reminders.hasTokens = false;
      await refresh();
      expect(reminders.sets.single.publicToken, 'token-1');

      reminders.hasTokens = true;
      reminders.sets.clear();
      await refresh();
      expect(reminders.sets, isEmpty);
    });

    test('without the event asks for it and marks it cancelled', () async {
      await goTo(eventJson());
      listed = [];
      await refresh();
      expect(server.count(_detail), 1);
      expect(reminders.cancelled, [1]);
      expect(reminders.cleared, isEmpty);

      await refresh();
      expect(server.count(_detail), 1);
    });

    test('an owner still sees a cancelled event, it counts too', () async {
      await goTo(eventJson());
      listed = [];
      detail = () => jsonResponse(eventJson(status: 'cancelled'));
      await refresh();
      expect(reminders.cancelled, [1]);
    });

    test('an event that comes back is set again', () async {
      await goTo(eventJson());
      listed = [];
      await refresh();
      listed = [eventJson()];
      await refresh();
      expect(reminders.sets.single.eventId, 1);
      expect(reminders.kept[1]!.isCancelled, isFalse);
    });

    test('without an event that has started asks nothing', () async {
      await goTo(eventJson(date: '2020-05-01'));
      listed = [];
      await refresh();
      expect(server.count(_detail), 0);
      expect(reminders.cancelled, isEmpty);
    });

    test('narrowed by a search says nothing about the rest', () async {
      await goTo(eventJson());
      listed = [];
      await refresh(query: 'chess');
      expect(server.count(_detail), 0);
      expect(reminders.cancelled, isEmpty);
    });

    test('that still has the event on its own page keeps it', () async {
      await goTo(eventJson());
      listed = [];
      detail = () => jsonResponse(eventJson());
      await refresh();
      expect(reminders.cancelled, isEmpty);
      expect(reminders.sets, isEmpty);
    });
  });

  group('no clear answer keeps the event', () {
    final answers = <String, FutureOr<http.Response> Function()>{
      'no connection': () => throw const SocketException('off'),
      'a server error': () => jsonResponse({'detail': 'Oops'}, 500),
      'a refusal': () => jsonResponse({'detail': 'No'}, 403),
      'too many requests': () => jsonResponse({'detail': 'Slow down'}, 429),
      'a signed-out session': () => jsonResponse({'detail': 'No'}, 401),
      'a proxy without the api': () => http.Response('<html></html>', 404),
      'a page of somebody else': () => http.Response('<html></html>', 200),
      'an empty body': () => jsonResponse({}),
    };
    for (final MapEntry(key: name, value: answer) in answers.entries) {
      test(name, () async {
        await goTo(eventJson());
        listed = [];
        detail = answer;
        await refresh();
        expect(server.count(_detail), greaterThan(0));
        expect(reminders.cancelled, isEmpty);
        expect(reminders.cleared, isEmpty);
      });
    }

    test('an account that changed meanwhile', () async {
      await goTo(eventJson());
      listed = [];
      final answer = Completer<http.Response>();
      detail = () => answer.future;
      await refresh();
      await _signIn(account: 'uid-2');
      answer.complete(jsonResponse({'detail': 'Event not found'}, 404));
      await pumpEventQueue();
      expect(reminders.cancelled, isEmpty);
    });

    test('a list that failed', () async {
      await goTo(eventJson());
      useFakeHttp((_) async => throw const SocketException('off'));
      await expectLater(refresh(), throwsA(isA<Exception>()));
      expect(reminders.cancelled, isEmpty);
    });
  });

  group('the saved events', () {
    setUp(refresh);

    test('stay for the same account after a restart', () async {
      await _restart();
      await _signIn();
      expect(EventCache.instance.peekApproved(), hasLength(1));
    });

    test('are not shown to another account', () async {
      await _restart();
      await _signIn(account: 'uid-2');
      expect(EventCache.instance.peekApproved(), isNull);
      expect(
        (await SharedPreferences.getInstance()).getString('cache_events'),
        isNull,
      );
    });

    test('are not shown after the role changed', () async {
      await _restart();
      await _signIn(role: 'admin');
      expect(EventCache.instance.peekApproved(), isNull);
    });

    test('of an app that wrote no owner are dropped', () async {
      await (await SharedPreferences.getInstance()).remove('cache_owner');
      await _restart();
      await _signIn();
      expect(EventCache.instance.peekApproved(), isNull);
    });
  });
}
