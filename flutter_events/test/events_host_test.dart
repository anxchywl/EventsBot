import 'package:events_feature/app.dart';
import 'package:events_feature/core/auth_store.dart';
import 'package:events_feature/core/cache_store.dart';
import 'package:events_feature/core/event_reminders.dart';
import 'package:events_feature/events_host.dart';
import 'package:events_feature/features/events/event_sheet.dart';
import 'package:events_feature/models/event_model.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

import 'events_test_support.dart';
import 'fake_host.dart';

class FakeReminders extends ChangeNotifier implements EventsReminders {
  final Map<int, EventReminder> stored = {};
  final List<EventReminder> sets = [];
  final List<int> cleared = [];
  bool failSet = false;

  @override
  bool isSet(int eventId) => stored.containsKey(eventId);

  @override
  Future<void> set(EventReminder reminder) async {
    if (failSet) throw Exception('store full');
    sets.add(reminder);
    stored[reminder.eventId] = reminder;
  }

  void removeElsewhere(int eventId) {
    stored.remove(eventId);
    notifyListeners();
  }

  @override
  Future<void> clear(int eventId) async {
    stored.remove(eventId);
    cleared.add(eventId);
  }
}

Future<void> _pumpDetail(
  WidgetTester tester,
  Map<String, dynamic> event,
) async {
  useFakeHttp(eventsRoute([event]));
  await tester.pumpWidget(
    eventsTestApp(
      Scaffold(body: EventSheet(event: EventModel.fromJson(event))),
    ),
  );
  await settle(tester);
}

Widget _hostFeature({required String token, EventsReminders? reminders}) {
  return EventsFeature(
    session: FakeHost().session,
    baseUrl: Uri.parse('http://events.test'),
    reminders: reminders,
    initialEventToken: token,
  );
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  setUp(setUpEvents);

  tearDown(() async {
    HostReminders.current = null;
    AuthStore.useHost(null);
    await AuthStore.clear();
  });

  group('telegram', () {
    test('a link request returns the url', () async {
      AuthStore.useHost(FakeHost().session);
      final client = useFakeHttp((request) async {
        expect(request.method, 'POST');
        expect(request.url.path, '/api/flutter/auth/telegram-link');
        expect(request.headers['Authorization'], 'Bearer host-token');
        return jsonResponse({
          'url': 'https://t.me/events_bot?start=link_abc',
          'expires_in': 600,
        });
      });

      final url = await requestEventsTelegramLink();

      expect(url, Uri.parse('https://t.me/events_bot?start=link_abc'));
      expect(client.requests, hasLength(1));
    });

    test('an account that is already linked is a conflict', () async {
      AuthStore.useHost(FakeHost().session);
      useFakeHttp(
        (_) async => jsonResponse({'detail': 'Telegram already linked'}, 409),
      );

      await expectLater(
        requestEventsTelegramLink(),
        throwsA(isA<ConflictException>()),
      );
    });

    test('the session says whether telegram is linked', () async {
      AuthStore.useHost(FakeHost().session);
      useFakeHttp((request) async {
        expect(request.url.path, '/api/flutter/auth/session');
        return profile('user', telegramLinked: true);
      });

      expect(await eventsTelegramLinked(), isTrue);
    });

    test('a missing flag reads as not linked', () async {
      AuthStore.useHost(FakeHost().session);
      useFakeHttp(
        (_) async => jsonResponse({
          'user_id': 7,
          'role': 'user',
          'first_name': null,
          'is_verified': false,
        }),
      );

      expect(await eventsTelegramLinked(), isFalse);
    });

    test('both need a started feature', () async {
      final client = useFakeHttp((_) async => jsonResponse({}));

      await expectLater(requestEventsTelegramLink(), throwsStateError);
      await expectLater(eventsTelegramLinked(), throwsStateError);
      expect(client.requests, isEmpty);
    });
  });

  group('reminders', () {
    setUp(() => AuthStore.save(token: 'user-token', role: 'user', userId: 7));

    testWidgets('the detail sets and clears a reminder', (tester) async {
      final reminders = FakeReminders();
      HostReminders.current = reminders;
      await _pumpDetail(tester, eventJson(id: 4, title: 'Jazz evening'));

      expect(find.text('Remind me'), findsOneWidget);
      await tester.tap(find.text('Remind me'));
      await tester.pumpAndSettle();

      final reminder = reminders.stored[4]!;
      expect(reminder.eventId, 4);
      expect(reminder.publicToken, 'token-1');
      expect(reminder.title, 'Jazz evening');
      expect(reminder.startsAt, DateTime.utc(2099, 5, 1, 13));
      expect(find.text('Reminder set'), findsOneWidget);

      await tester.tap(find.text('Reminder set'));
      await tester.pumpAndSettle();
      expect(reminders.cleared, [4]);
      expect(find.text('Remind me'), findsOneWidget);
    });

    testWidgets('a failed set shows a message', (tester) async {
      HostReminders.current = FakeReminders()..failSet = true;
      await _pumpDetail(tester, eventJson());

      await tester.tap(find.text('Remind me'));
      await tester.pumpAndSettle();

      expect(
        find.text('Reminder could not be set. Try again.'),
        findsOneWidget,
      );
      expect(find.text('Remind me'), findsOneWidget);
    });

    testWidgets('a reminder removed elsewhere stops showing as set', (
      tester,
    ) async {
      final reminders = FakeReminders();
      HostReminders.current = reminders;
      await _pumpDetail(tester, eventJson());
      await tester.tap(find.text('Remind me'));
      await tester.pumpAndSettle();

      reminders.removeElsewhere(1);
      await tester.pump();
      expect(find.text('Remind me'), findsOneWidget);

      await tester.tap(find.text('Remind me'));
      await tester.pumpAndSettle();
      reminders.stored.remove(1);
      tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.paused);
      tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
      await tester.pump();
      expect(find.text('Remind me'), findsOneWidget);
    });

    testWidgets('no reminder button without reminders', (tester) async {
      await _pumpDetail(tester, eventJson());

      expect(find.text('Robotics night'), findsOneWidget);
      expect(find.text('Remind me'), findsNothing);
      expect(find.text('Reminder set'), findsNothing);
    });

    testWidgets('no reminder button for a started event', (tester) async {
      HostReminders.current = FakeReminders();
      await _pumpDetail(tester, eventJson(date: '2020-01-01'));

      expect(find.text('Remind me'), findsNothing);
    });

    testWidgets('no reminder button for an event that is not approved', (
      tester,
    ) async {
      HostReminders.current = FakeReminders();
      await _pumpDetail(tester, eventJson(status: 'pending'));

      expect(find.text('Remind me'), findsNothing);
    });

    testWidgets('the feature hands its reminders to the detail', (
      tester,
    ) async {
      final reminders = FakeReminders();
      useFakeHttp(eventsRoute([eventJson()]));
      await tester.pumpWidget(
        eventsTestApp(_hostFeature(token: 'none', reminders: reminders)),
      );
      await settle(tester);
      expect(HostReminders.current, same(reminders));

      await tester.pumpWidget(const SizedBox());
      expect(HostReminders.current, isNull);
    });
  });

  group('registration', () {
    setUp(() => AuthStore.save(token: 'user-token', role: 'user', userId: 7));

    Future<void> pumpSheet(
      WidgetTester tester,
      String? url, {
      Future<bool> Function(Uri)? openLink,
    }) async {
      final event = {...eventJson(), 'registration_url': url};
      useFakeHttp(eventsRoute([event]));
      await tester.pumpWidget(
        eventsTestApp(
          Scaffold(
            body: EventSheet(
              event: EventModel.fromJson(event),
              openLink: openLink,
            ),
          ),
        ),
      );
      await settle(tester);
    }

    testWidgets('the host opens the registration page', (tester) async {
      final opened = <Uri>[];
      await pumpSheet(
        tester,
        'https://example.com/join',
        openLink: (url) async {
          opened.add(url);
          return true;
        },
      );
      await tester.tap(find.text('Register'));
      await tester.pumpAndSettle();
      expect(opened, [Uri.parse('https://example.com/join')]);
    });

    testWidgets('no button without a web address', (tester) async {
      await pumpSheet(tester, null);
      expect(find.text('Register'), findsNothing);
      await tester.pumpWidget(const SizedBox());
      await CacheStore.clearAll();
      await pumpSheet(tester, 'javascript:alert(1)');
      expect(find.text('Register'), findsNothing);
    });
  });

  group('reminder sync', () {
    late FakeReminders reminders;
    late Map<String, dynamic> served;

    setUp(() async {
      await AuthStore.save(token: 'user-token', role: 'user', userId: 7);
      reminders = FakeReminders();
      HostReminders.current = reminders;
      served = eventJson();
      useFakeHttp((request) async {
        if (request.url.path.endsWith('/cancel')) {
          return jsonResponse({...served, 'status': 'cancelled'});
        }
        if (request.method == 'DELETE') return jsonResponse({});
        return jsonResponse(served);
      });
      await EventCache.instance.event(1, force: true);
      await reminders.set(eventReminderOf(EventModel.fromJson(served))!);
      reminders.sets.clear();
    });

    test('a cancel clears the reminder', () async {
      await EventCache.instance.cancel(1);
      await pumpEventQueue();
      expect(reminders.cleared, [1]);
    });

    test('a delete clears the reminder', () async {
      await EventCache.instance.delete(1);
      await pumpEventQueue();
      expect(reminders.cleared, [1]);
    });

    test('a patch that is no longer approved clears the reminder', () async {
      served = eventJson(status: 'needs_changes');
      await EventCache.instance.event(1, force: true);
      await pumpEventQueue();
      expect(reminders.cleared, [1]);
    });

    test('a new start sets the reminder again', () async {
      served = eventJson(time: '19:30');
      await EventCache.instance.event(1, force: true);
      await pumpEventQueue();
      expect(reminders.cleared, isEmpty);
      expect(reminders.sets.single.startsAt, DateTime.utc(2099, 5, 1, 14, 30));
    });

    test('an unchanged event leaves the reminder alone', () async {
      await EventCache.instance.event(1, force: true);
      await pumpEventQueue();
      expect(reminders.cleared, isEmpty);
      expect(reminders.sets, isEmpty);
    });

    test('an event without a reminder is left alone', () async {
      reminders.stored.clear();
      served = eventJson(status: 'cancelled');
      await EventCache.instance.event(1, force: true);
      await pumpEventQueue();
      expect(reminders.cleared, isEmpty);
    });
  });
}
