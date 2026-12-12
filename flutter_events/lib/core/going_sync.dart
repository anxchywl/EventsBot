import 'dart:async';

import 'package:flutter/foundation.dart';

import 'api_client.dart';
import 'auth_store.dart';
import 'cache_store.dart';
import 'event_reminders.dart';

// keeps the going list of the host and the one on the server the same
class GoingSync {
  GoingSync._();

  static final GoingSync instance = GoingSync._();
  static const _key = 'cache_going';

  // null until the server has answered
  final ValueNotifier<bool?> isTelegramReminding = ValueNotifier(null);

  Future<void>? _running;
  bool _isWanted = false;

  void reset() => isTelegramReminding.value = null;

  void answered(int eventId, {required bool isGoing}) {
    final state = _State.read();
    isGoing ? state.removed.remove(eventId) : state.removed.add(eventId);
    state.write();
    unawaited(sync());
  }

  // what did not reach the server goes with the next one
  Future<void> sync() {
    _isWanted = true;
    return _running ??= _syncWhileWanted().whenComplete(() => _running = null);
  }

  Future<void> _syncWhileWanted() async {
    while (_isWanted) {
      _isWanted = false;
      try {
        await _exchange();
      } on Exception catch (error) {
        debugPrint('going not synced: ${error.runtimeType}');
      }
    }
  }

  Future<void> remindInTelegram(bool isOn) async {
    while (_running != null) {
      await _running;
    }
    final work = _exchange(remindInTelegram: isOn);
    _running = work.then((_) {}, onError: (_) {}).whenComplete(() {
      _running = null;
      if (_isWanted) unawaited(sync());
    });
    await work;
  }

  Future<void> _exchange({bool? remindInTelegram}) async {
    final host = HostReminders.current;
    if (host == null || AuthStore.host == null) return;
    final generation = CacheStore.generation;
    final before = _State.read();
    final known = before.known ?? const <int>{};
    final sent = {...before.removed};
    final answer = await sendGoing(
      add: _coming(
        host,
      ).where((id) => !known.contains(id) && !sent.contains(id)),
      remove: sent,
      remindInTelegram: remindInTelegram,
    );
    if (generation != CacheStore.generation ||
        !identical(host, HostReminders.current)) {
      return;
    }

    // read again, the person may have answered while this was on its way
    final state = _State.read();
    state.removed.removeAll(sent);
    final isOtherUser = before.userId != null && before.userId != answer.userId;
    state.userId = answer.userId;
    // a link or unlink changed the user, what the other one had says nothing
    state.known = isOtherUser ? null : answer.ids;
    state.write();
    if (isOtherUser) return _exchange(remindInTelegram: remindInTelegram);
    isTelegramReminding.value = answer.isTelegramReminding;
    await host.leaveToTelegram(answer.isTelegramReminding);
    for (final id in _coming(host)) {
      // taken back in telegram
      if (known.contains(id) && !answer.ids.contains(id)) await host.clear(id);
    }
    for (final event in answer.events) {
      if (host.isSet(event.id) || state.removed.contains(event.id)) continue;
      final reminder = eventReminderOf(event);
      if (reminder != null) await host.set(reminder);
    }
  }

  Set<int> _coming(EventsReminders host) {
    final now = DateTime.now();
    return {
      for (final MapEntry(key: id, value: event) in host.kept.entries)
        if (!event.isCancelled && event.startsAt.isAfter(now)) id,
    };
  }
}

class _State {
  _State(this.userId, this.known, this.removed);

  factory _State.read() {
    final json = CacheStore.readMap(GoingSync._key);
    Set<int>? ids(String name) => switch (json?[name]) {
      final List<dynamic> ids => ids.whereType<int>().toSet(),
      _ => null,
    };
    return _State(json?['user'] as int?, ids('known'), ids('removed') ?? {});
  }

  int? userId;

  // what the server had when it last answered, null before the first answer
  Set<int>? known;

  // answers taken back here that the server has not heard of
  final Set<int> removed;

  void write() => CacheStore.write(GoingSync._key, {
    'user': ?userId,
    if (known case final known?) 'known': known.toList(),
    'removed': removed.toList(),
  });
}
