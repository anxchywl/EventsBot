import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:events_feature/core/auth_store.dart';
import 'package:events_feature/core/cache_store.dart';
import 'package:events_feature/core/event_reminders.dart';
import 'package:events_feature/core/going_sync.dart';
import 'package:events_feature/models/event_model.dart';
import 'package:flutter_test/flutter_test.dart';

import 'events_test_support.dart';
import 'fake_host.dart';
import 'fake_reminders.dart';

// answers like the server, with a list of its own
class _Server {
  final Set<int> ids = {};
  final List<Map<String, dynamic>> asked = [];
  bool isDown = false;
  bool isTelegram = false;
  int userId = 7;
  Completer<void>? hold;

  late final FakeHttp http = useFakeHttp((request) async {
    if (isDown) throw const SocketException('down');
    final body = jsonDecode(request.body) as Map<String, dynamic>;
    asked.add(body);
    ids
      ..addAll((body['add'] as List).cast())
      ..removeAll((body['remove'] as List).cast<int>());
    if (body['reminders_from'] case final String channel) {
      isTelegram = channel == 'telegram';
    }
    final answer = jsonResponse({
      'user_id': userId,
      'event_ids': ids.toList(),
      'events': [
        for (final id in ids) eventJson(id: id, token: 't$id', title: 'E$id'),
      ],
      'reminders_from': isTelegram ? 'telegram' : null,
      'telegram_linked': true,
    });
    await hold?.future;
    return answer;
  });
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  late FakeReminders phone;
  late _Server server;

  Future<void> goHere(int id) => phone.set(
    eventReminderOf(EventModel.fromJson(eventJson(id: id, token: 't$id')))!,
  );

  setUp(() async {
    await setUpEvents();
    AuthStore.useHost(FakeHost().session);
    HostReminders.current = phone = FakeReminders();
    server = _Server()..http;
  });
  tearDown(() => HostReminders.current = null);

  test('both lists are put together the first time', () async {
    await goHere(1);
    server.ids.add(2);
    await GoingSync.instance.sync();
    expect(server.ids, {1, 2});
    expect(phone.stored.keys, {1, 2});

    await GoingSync.instance.sync();
    expect(server.asked.last, {'add': isEmpty, 'remove': isEmpty});
  });

  test('an answer taken back in telegram is taken back here', () async {
    await goHere(1);
    await GoingSync.instance.sync();
    server.ids.clear();
    await GoingSync.instance.sync();
    expect(phone.stored, isEmpty);
    expect(server.ids, isEmpty);
  });

  test('an answer taken back offline is sent later and not undone', () async {
    await goHere(1);
    await GoingSync.instance.sync();
    server.isDown = true;
    await phone.clear(1);
    GoingSync.instance.answered(1, isGoing: false);
    await GoingSync.instance.sync();
    expect(server.ids, {1});

    server.isDown = false;
    await GoingSync.instance.sync();
    expect(server.ids, isEmpty);
    expect(phone.stored, isEmpty);
  });

  test('an answer changed while a request is on its way stays', () async {
    await goHere(1);
    await GoingSync.instance.sync();
    server.hold = Completer();
    final running = GoingSync.instance.sync();
    await pumpEventQueue();
    await phone.clear(1);
    GoingSync.instance.answered(1, isGoing: false);
    server.hold!.complete();
    server.hold = null;
    await running;
    expect(phone.stored, isEmpty);
    expect(server.ids, isEmpty);
  });

  test('the plans stay on the phone when the account is unlinked', () async {
    await goHere(1);
    await GoingSync.instance.sync();
    // the server made a new user, its list is empty
    server
      ..userId = 8
      ..ids.clear();
    await GoingSync.instance.sync();
    expect(phone.stored.keys, {1});
    expect(server.ids, {1});
  });

  test('a phone that lost its list gets it back', () async {
    await goHere(1);
    await GoingSync.instance.sync();
    phone.stored.clear();
    await GoingSync.instance.sync();
    expect(phone.stored.keys, {1});
    expect(server.ids, {1});
  });

  test('a cancelled event stays on the phone and is not sent', () async {
    await goHere(1);
    await phone.markCancelled(1);
    await GoingSync.instance.sync();
    expect(server.ids, isEmpty);
    expect(phone.stored.keys, {1});
  });

  test('the answer of an account that left is dropped', () async {
    server.ids.add(2);
    server.hold = Completer();
    final running = GoingSync.instance.sync();
    await pumpEventQueue();
    await CacheStore.clearAll();
    server.hold!.complete();
    await running;
    expect(phone.stored, isEmpty);
  });

  test('the phone goes quiet when telegram reminds', () async {
    await GoingSync.instance.remindInTelegram(true);
    expect(server.isTelegram, isTrue);
    expect(phone.isLeftToTelegram, isTrue);
    expect(GoingSync.instance.isTelegramReminding.value, isTrue);

    server.isDown = true;
    await expectLater(
      GoingSync.instance.remindInTelegram(false),
      throwsA(isA<Exception>()),
    );
    expect(phone.isLeftToTelegram, isTrue);
    server.isDown = false;
    await GoingSync.instance.remindInTelegram(false);
    expect(phone.isLeftToTelegram, isFalse);
  });
}
