import 'dart:async';

import 'package:flutter/foundation.dart';

import '../models/event_model.dart';
import 'campus_time.dart';

@immutable
class EventReminder {
  const EventReminder({
    required this.eventId,
    required this.publicToken,
    required this.title,
    required this.startsAt,
  });

  final int eventId;
  final String publicToken;
  final String title;
  final DateTime startsAt;
}

// what the host remembers of an event the person goes to
@immutable
class KeptEvent {
  const KeptEvent({
    required this.title,
    required this.startsAt,
    this.publicToken,
    this.isCancelled = false,
  });

  final String title;
  final DateTime startsAt;

  // null when the host kept it before it stored tokens
  final String? publicToken;
  final bool isCancelled;
}

// the events the person goes to, past ones too; the host decides when to remind
abstract interface class EventsReminders {
  bool isSet(int eventId);

  // every event that is set, by its id
  Map<int, KeptEvent> get kept;

  // also takes back a cancellation
  Future<void> set(EventReminder reminder);

  // the event does not take place, the person did not take the answer back
  Future<void> markCancelled(int eventId);
  Future<void> clear(int eventId);

  // the phone keeps the events and stays quiet about them
  Future<void> leaveToTelegram(bool isTelegramReminding);
}

// pushed screens sit on the host navigator, outside the feature's subtree
abstract final class HostReminders {
  static final ValueNotifier<EventsReminders?> _current = ValueNotifier(null);

  static EventsReminders? get current => _current.value;

  static set current(EventsReminders? value) => _current.value = value;

  // the detail rereads isSet when the host store is swapped
  static ValueListenable<EventsReminders?> get changes => _current;
}

EventReminder? eventReminderOf(EventModel event) {
  final startsAt = eventStartsAt(event);
  if (startsAt == null) return null;
  return EventReminder(
    eventId: event.id,
    publicToken: event.publicToken,
    title: event.title,
    startsAt: startsAt,
  );
}

// compares with what the host kept, the saved list may have been read anew
void syncEventReminder(EventModel event, Map<int, KeptEvent> keptEvents) {
  final kept = keptEvents[event.id];
  if (kept == null) return;
  if (!event.isApproved) return cancelEventReminder(event.id, keptEvents);
  final reminder = eventReminderOf(event);
  if (reminder == null || _isSame(kept, reminder)) return;
  unawaited(_quietly(HostReminders.current?.set(reminder)));
}

bool _isSame(KeptEvent kept, EventReminder reminder) =>
    !kept.isCancelled &&
    kept.title == reminder.title &&
    kept.publicToken == reminder.publicToken &&
    kept.startsAt.isAtSameMomentAs(reminder.startsAt);

void cancelEventReminder(int eventId, Map<int, KeptEvent> keptEvents) {
  if (keptEvents[eventId]?.isCancelled ?? true) return;
  unawaited(_quietly(HostReminders.current?.markCancelled(eventId)));
}

// the host owns the reminder, a failed sync must not break the event update
Future<void> _quietly(Future<void>? work) async {
  try {
    await work;
  } on Exception {
    return;
  }
}
