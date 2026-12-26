import '../models/event_model.dart';

// event dates and times are campus local time, UTC+05:00 as in D-37
const Duration _campusOffset = Duration(hours: 5);
const Duration _usualLength = Duration(hours: 1);

// a night goes on until six in the morning, the server has the same rule
const int latestNightEnd = 6 * 60;

// the wall clock on campus, whatever zone the phone is in
DateTime campusNow([DateTime? now]) {
  final campus = (now ?? DateTime.now()).toUtc().add(_campusOffset);
  return DateTime(
    campus.year,
    campus.month,
    campus.day,
    campus.hour,
    campus.minute,
  );
}

DateTime campusToday([DateTime? now]) {
  final campus = campusNow(now);
  return DateTime(campus.year, campus.month, campus.day);
}

// calendar days, which are not always 24 hours apart
DateTime dayAfter(DateTime day, int days) =>
    DateTime(day.year, day.month, day.day + days);

DateTime? eventDay(EventModel event) {
  final date = DateTime.tryParse(event.eventDate);
  return date == null ? null : DateTime(date.year, date.month, date.day);
}

int? minutesOfDay(String? time) {
  final parts = time?.split(':');
  if (parts == null || parts.length < 2) return null;
  final hour = int.tryParse(parts[0]);
  final minute = int.tryParse(parts[1]);
  return hour == null || minute == null ? null : hour * 60 + minute;
}

DateTime campusInstant(DateTime day, int minutes) => DateTime.utc(
  day.year,
  day.month,
  day.day,
  0,
  minutes,
).subtract(_campusOffset);

bool endsNextDay(int start, int end) => end < start && end <= latestNightEnd;

DateTime? eventStartsAt(EventModel event) {
  final day = eventDay(event);
  final start = minutesOfDay(event.eventTime);
  return day == null || start == null ? null : campusInstant(day, start);
}

DateTime? eventEndsAt(EventModel event) {
  final day = eventDay(event);
  final start = minutesOfDay(event.eventTime);
  final end = minutesOfDay(event.eventEndTime);
  if (day == null || start == null || end == null) {
    return eventStartsAt(event)?.add(_usualLength);
  }
  return campusInstant(endsNextDay(start, end) ? dayAfter(day, 1) : day, end);
}

bool isEventOver(EventModel event, [DateTime? now]) =>
    !(eventEndsAt(event)?.isAfter(now ?? DateTime.now()) ?? false);
