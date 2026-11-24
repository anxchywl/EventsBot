import 'package:events_feature/events_host.dart';
import 'package:flutter/foundation.dart';

class FakeReminders extends ChangeNotifier implements EventsReminders {
  final Map<int, EventReminder> stored = {};
  final List<EventReminder> sets = [];
  final List<int> cleared = [];
  final List<int> cancelled = [];
  bool failSet = false;
  bool? isLeftToTelegram;

  // an earlier host kept none
  bool hasTokens = true;

  @override
  bool isSet(int eventId) => stored.containsKey(eventId);

  @override
  Map<int, KeptEvent> get kept => {
    for (final MapEntry(:key, :value) in stored.entries)
      key: KeptEvent(
        title: value.title,
        startsAt: value.startsAt,
        publicToken: hasTokens ? value.publicToken : null,
        isCancelled: cancelled.contains(key),
      ),
  };

  @override
  Future<void> set(EventReminder reminder) async {
    if (failSet) throw Exception('store full');
    sets.add(reminder);
    cancelled.remove(reminder.eventId);
    stored[reminder.eventId] = reminder;
  }

  @override
  Future<void> markCancelled(int eventId) async => cancelled.add(eventId);

  @override
  Future<void> leaveToTelegram(bool isTelegramReminding) async =>
      isLeftToTelegram = isTelegramReminding;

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
