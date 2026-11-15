import 'dart:io';

import 'package:events_feature/core/auth_store.dart';
import 'package:events_feature/core/cache_store.dart';
import 'package:events_feature/core/constants.dart';
import 'package:events_feature/core/event_reminders.dart';
import 'package:events_feature/core/realtime_updates.dart';
import 'package:events_feature/models/event_model.dart';
import 'package:flutter_test/flutter_test.dart';

import 'events_test_support.dart';
import 'fake_host.dart';
import 'fake_reminders.dart';

// a test binding would refuse the connection, so there is none here
void main() {
  test('a live cancel reaches an event that is set', () async {
    await setUpEvents();
    final server = await HttpServer.bind(InternetAddress.loopbackIPv4, 0);
    server.listen((request) async {
      final response = request.response..bufferOutput = false;
      response.headers.contentType = ContentType('text', 'event-stream');
      response.write(
        'event: event_status_changed\n'
        'data: {"event_id":1,"status":"cancelled"}\n\n',
      );
      await response.flush();
    });
    final reminders = FakeReminders();
    await reminders.set(eventReminderOf(EventModel.fromJson(eventJson()))!);
    HostReminders.current = reminders;
    useFakeHttp((_) async => jsonResponse({'detail': 'Event not found'}, 404));
    EventCache.instance.attachRealtime();
    EventsApi.baseUrl = 'http://127.0.0.1:${server.port}';
    AuthStore.useHost(FakeHost().session);
    await AuthStore.saveHost(role: 'user', userId: 7);

    final deadline = DateTime.now().add(const Duration(seconds: 10));
    while (reminders.cancelled.isEmpty && DateTime.now().isBefore(deadline)) {
      await Future<void>.delayed(const Duration(milliseconds: 20));
    }

    expect(reminders.cancelled, [1]);
    expect(reminders.cleared, isEmpty);
    HostReminders.current = null;
    await RealtimeUpdates.instance.disconnect();
    await server.close(force: true);
  });
}
