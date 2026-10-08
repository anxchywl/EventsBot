import 'dart:async';

import 'package:flutter/foundation.dart';

import '../models/event_model.dart';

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

// event dates and times are campus local time, UTC+05:00 as in D-37
const Duration _campusOffset = Duration(hours: 5);

DateTime? eventStartsAt(EventModel event) {
  final date = event.eventDate.split('-');
  final time = event.eventTime.split(':');
  if (date.length != 3 || time.length < 2) return null;
  final year = int.tryParse(date[0]);
  final month = int.tryParse(date[1]);
  final day = int.tryParse(date[2]);
  final hour = int.tryParse(time[0]);
  final minute = int.tryParse(time[1]);
  if (year == null ||
      month == null ||
      day == null ||
      hour == null ||
      minute == null) {
    return null;
  }
  return DateTime.utc(year, month, day, hour, minute).subtract(_campusOffset);
}
