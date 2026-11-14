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

// the events the person goes to, past ones too; the host decides when to remind
abstract interface class EventsReminders {
  bool isSet(int eventId);
  Future<void> set(EventReminder reminder);
  Future<void> clear(int eventId);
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

// keeps a set reminder in step with its event: gone or not approved clears it, a new start or title sets it again
void syncEventReminder(EventModel? before, EventModel? after) {
  final reminders = HostReminders.current;
  final id = after?.id ?? before?.id;
  if (reminders == null || id == null || !reminders.isSet(id)) return;
  final reminder = after == null || !after.isApproved
      ? null
      : eventReminderOf(after);
  if (reminder == null) {
    unawaited(_quietly(reminders.clear(id)));
    return;
  }
  if (before == null ||
      (eventStartsAt(before) == reminder.startsAt &&
          before.title == reminder.title)) {
    return;
  }
  unawaited(_quietly(reminders.set(reminder)));
}

// the host owns the reminder, a failed sync must not break the event update
Future<void> _quietly(Future<void> work) async {
  try {
    await work;
  } on Exception {
    return;
  }
}
