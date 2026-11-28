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
