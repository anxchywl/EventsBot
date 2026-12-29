import 'package:events_feature/app.dart';
import 'package:events_feature/core/auth_store.dart';
import 'package:events_feature/core/cache_store.dart';
import 'package:events_feature/core/constants.dart';
import 'package:events_feature/core/event_reminders.dart';
import 'package:events_feature/core/realtime_updates.dart';
import 'package:events_feature/features/events/event_sheet.dart';
import 'package:events_feature/features/home/events_home_screen.dart';
import 'package:events_feature/models/event_model.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:shared_preferences/shared_preferences.dart';

import 'events_test_support.dart';
import 'fake_host.dart';
import 'fake_reminders.dart';

void main() {
  testWidgets('shows the real student screen with local attendance', (
    tester,
  ) async {
    final client = useFakeHttp((request) async {
      fail('unexpected request to ${request.url}');
    });
    await tester.pumpWidget(
      eventsTestApp(
        EventsFeature.sample(
          events: [
            {
              ...eventJson(title: 'Sample robotics', date: '2020-01-01'),
              'cover_url': 'https://events.test/sample.png',
              'registration_url': 'https://events.test/register',
            },
            eventJson(id: 2, token: 'token-2', title: 'Sample concert'),
          ],
        ),
      ),
    );
    await settle(tester);

    expect(find.byType(EventsHomeScreen), findsOneWidget);
    expect(find.text('Sample robotics'), findsOneWidget);
    expect(find.text('Sample concert'), findsOneWidget);
    expect(find.byTooltip('New event'), findsNothing);

    await tester.tap(find.byTooltip('Going'));
    await settle(tester);
    expect(find.text('Nothing'), findsOneWidget);
    await tester.tap(find.byTooltip('Going'));
    await settle(tester);

    await tester.tap(find.text('Sample robotics'));
    await settle(tester);
    final sheet = tester.widget<EventSheet>(find.byType(EventSheet));
    expect(sheet.event.title, 'Sample robotics');
    expect(sheet.event.coverUrl, isNull);
    expect(find.text('Build and race robots'), findsOneWidget);
    expect(find.text('Register'), findsNothing);
    expect(find.byTooltip('Review event'), findsNothing);

    await tester.tap(find.text("I'm going"));
    await settle(tester);
    expect(find.text('Going'), findsOneWidget);
    tester.state<NavigatorState>(find.byType(Navigator)).pop();
    await settle(tester);

    await tester.tap(find.byTooltip('Going'));
    await settle(tester);
    expect(find.text('Sample robotics'), findsOneWidget);
    expect(find.text('Sample concert'), findsNothing);
    await tester.tap(find.text('Sample robotics'));
    await settle(tester);
    await tester.tap(find.text('Going'));
    await settle(tester);
    expect(find.text("I'm going"), findsOneWidget);
    tester.state<NavigatorState>(find.byType(Navigator)).pop();
    await settle(tester);
    expect(find.text('Nothing'), findsOneWidget);

    await tester.tap(find.text('Events'));
    await settle(tester);
    expect(find.text('Requests'), findsNothing);
    expect(find.text('Analytics'), findsNothing);
    await tester.tap(find.text('Past'));
    await settle(tester);
    expect(find.text('Nothing'), findsOneWidget);
    await chooseSection(tester, 'My events');
    expect(find.text('Nothing'), findsOneWidget);
    expect(find.byTooltip('Link Telegram'), findsNothing);
    expect(client.requests, isEmpty);
  });

  testWidgets('mounting and disposing leaves the live feature state alone', (
    tester,
  ) async {
    await setUpEvents();
    await RealtimeUpdates.instance.pause();
    final host = FakeHost();
    AuthStore.useHost(host.session);
    await AuthStore.saveHost(role: 'admin', userId: 7, isTelegramLinked: true);
    final liveJson = eventJson(title: 'Live event');
    final cached = EventModel.fromJson(liveJson);
    EventCache.instance.seed(cached);
    final reminder = eventReminderOf(cached)!;
    final reminders = FakeReminders()..stored[cached.id] = reminder;
    HostReminders.current = reminders;
    addTearDown(() async {
      HostReminders.current = null;
      AuthStore.useHost(null);
      await AuthStore.clear();
      RealtimeUpdates.instance.resume();
    });
    final client = useFakeHttp(eventsRoute([liveJson], role: 'admin'));
    final prefs = await SharedPreferences.getInstance();
    Map<String, Object?> snapshot() => {
      for (final key in prefs.getKeys()) key: prefs.get(key),
    };

    final saved = snapshot();
    final generation = CacheStore.generation;
    final authRevision = AuthStore.sessionChanges.value;
    final expiryRevision = AuthStore.sessionExpiryChanges.value;

    void expectLiveStateUnchanged() {
      expect(AuthStore.host, same(host.session));
      expect(AuthStore.isLoggedIn, isTrue);
      expect(AuthStore.role, 'admin');
      expect(AuthStore.userId, 7);
      expect(AuthStore.isTelegramLinked, isTrue);
      expect(AuthStore.sessionChanges.value, authRevision);
      expect(AuthStore.sessionExpiryChanges.value, expiryRevision);
      expect(EventsApi.baseUrl, 'http://events.test');
      expect(CacheStore.generation, generation);
      expect(EventCache.instance.peekEvent(cached.id), same(cached));
      expect(snapshot(), saved);
      expect(HostReminders.current, same(reminders));
      expect(reminders.stored, {cached.id: reminder});
      expect(reminders.sets, isEmpty);
      expect(reminders.cleared, isEmpty);
      expect(reminders.cancelled, isEmpty);
      expect(client.requests, isEmpty);
      expect(host.tokenCalls, 0);
    }

    await tester.pumpWidget(
      eventsTestApp(
        EventsFeature.sample(events: [eventJson(title: 'Sample event')]),
      ),
    );
    await settle(tester);
    expect(find.text('Live event'), findsNothing);
    await tester.tap(find.text('Sample event'));
    await settle(tester);
    await tester.tap(find.text("I'm going"));
    await settle(tester);
    expect(find.text('Going'), findsOneWidget);
    expectLiveStateUnchanged();
    await tester.tap(find.text('Going'));
    await settle(tester);
    expect(find.text("I'm going"), findsOneWidget);

    await tester.pumpWidget(const SizedBox());
    RealtimeUpdates.instance.ensureConnected();
    await tester.pump(const Duration(minutes: 2));
    expectLiveStateUnchanged();

    await tester.pumpWidget(
      eventsTestApp(
        EventsFeature(
          session: host.session,
          baseUrl: Uri.parse('http://events.test'),
          reminders: reminders,
        ),
      ),
    );
    await settle(tester);
    expect(client.count('/api/flutter/auth/session'), 1);
    expect(find.text('Live event'), findsOneWidget);
    expect(find.text('Sample event'), findsNothing);

    await tester.tap(find.text('Live event'));
    await settle(tester);
    expect(client.count('/api/flutter/events/1'), 1);
    expect(find.byTooltip('Review event'), findsOneWidget);
    expect(find.text('Going'), findsOneWidget);
    await tester.pumpWidget(const SizedBox());
    await RealtimeUpdates.instance.disconnect();
  });
}
