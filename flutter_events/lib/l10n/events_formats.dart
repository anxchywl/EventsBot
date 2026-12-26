import 'package:intl/intl.dart';

import 'events_strings.dart';

String formatDecimal(num value, {int digits = 1}) =>
    NumberFormat.decimalPatternDigits(
      locale: EventsL10n.current.localeName,
      decimalDigits: digits,
    ).format(value);

String formatDate(DateTime date) =>
    DateFormat.yMd(EventsL10n.current.localeName).format(date);

String formatDateTime(DateTime date) =>
    DateFormat.yMd(EventsL10n.current.localeName).add_Hm().format(date);

String formatIsoDate(String value) {
  final date = DateTime.tryParse(value);
  return date == null ? value : formatDate(date);
}

// the days close by have names of their own
String dayTitle(DateTime day, DateTime today) {
  final strings = EventsL10n.current;
  if (day == today) return strings.today;
  if (day == DateTime(today.year, today.month, today.day + 1)) {
    return strings.tomorrow;
  }
  return longDay(day);
}

String longDay(DateTime day) {
  final locale = EventsL10n.current.localeName;
  return toBeginningOfSentenceCase(
    DateFormat.MMMMEEEEd(locale).format(day),
    locale,
  );
}

String monthName(DateTime day) => _capital(DateFormat.MMM, day);

String weekdayName(DateTime day) => _capital(DateFormat.EEEE, day);

String _capital(DateFormat Function(String) format, DateTime day) {
  final locale = EventsL10n.current.localeName;
  return toBeginningOfSentenceCase(format(locale).format(day), locale);
}

// the weekday cut short, for a value beside its name
String mediumDay(DateTime day) {
  final locale = EventsL10n.current.localeName;
  return toBeginningOfSentenceCase(
    DateFormat.MMMEd(locale).format(day),
    locale,
  );
}

String shortDay(DateTime day, DateTime today) {
  final locale = EventsL10n.current.localeName;
  return day.year == today.year
      ? DateFormat.MMMd(locale).format(day)
      : DateFormat.yMMMd(locale).format(day);
}

// the categories of the server are english, one it added later stays as it is
String categoryTitle(String name) {
  final strings = EventsL10n.current;
  return switch (name) {
    'Computer Science' => strings.categoryComputerScience,
    'Business' => strings.categoryBusiness,
    'Engineering' => strings.categoryEngineering,
    'Design' => strings.categoryDesign,
    'Career' => strings.categoryCareer,
    'Hackathons' => strings.categoryHackathons,
    'Workshops' => strings.categoryWorkshops,
    'Sport' => strings.categorySport,
    'Volunteering' => strings.categoryVolunteering,
    'Entertainment' => strings.categoryEntertainment,
    'Club Events' => strings.categoryClubEvents,
    _ => name,
  };
}

String clockTime(String time) => time.length > 5 ? time.substring(0, 5) : time;

String timeRange(String start, String? end) =>
    end == null ? clockTime(start) : '${clockTime(start)} – ${clockTime(end)}';

String clockOf(int minutes) =>
    '${'${minutes ~/ 60}'.padLeft(2, '0')}:${'${minutes % 60}'.padLeft(2, '0')}';
