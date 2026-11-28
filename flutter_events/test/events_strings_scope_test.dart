import 'package:events_feature/l10n/events_formats.dart';
import 'package:events_feature/l10n/events_strings.dart';
import 'package:flutter/material.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:intl/intl.dart';

Widget _host(Locale locale) => MaterialApp(
  locale: locale,
  supportedLocales: [locale],
  localizationsDelegates: GlobalMaterialLocalizations.delegates,
  home: const EventsStringsScope(child: _Probe()),
);

// const like the real screens, so only an inherited dependency rebuilds it
class _Probe extends StatelessWidget {
  const _Probe();

  @override
  Widget build(BuildContext context) {
    Theme.of(context);
    return Column(
      children: [
        Text(EventsL10n.current.retry),
        Text(
          DateFormat.MMMM(
            EventsL10n.current.localeName,
          ).format(DateTime(2026, 7)),
        ),
      ],
    );
  }
}

void main() {
  testWidgets('a russian host shows russian strings', (tester) async {
    await tester.pumpWidget(_host(const Locale('ru')));
    await tester.pumpAndSettle();

    expect(find.text('Повторить'), findsOneWidget);
    expect(find.text('июль'), findsOneWidget);
    expect(EventsL10n.current.localeName, 'ru');
  });

  testWidgets('an unsupported host language falls back to english', (
    tester,
  ) async {
    await tester.pumpWidget(_host(const Locale('de')));
    await tester.pumpAndSettle();

    expect(find.text('Retry'), findsOneWidget);
    expect(EventsL10n.current.localeName, 'en');
  });

  testWidgets('a language change rebuilds the screens in the scope', (
    tester,
  ) async {
    await tester.pumpWidget(_host(const Locale('ru')));
    await tester.pumpAndSettle();
    await tester.pumpWidget(_host(const Locale('kk')));
    await tester.pumpAndSettle();

    expect(find.text('Қайталау'), findsOneWidget);
    expect(find.text('Повторить'), findsNothing);
  });

  testWidgets('decimals and dates follow the language', (tester) async {
    await tester.pumpWidget(_host(const Locale('ru')));
    await tester.pumpAndSettle();

    expect(formatDecimal(1.5), '1,5');
    expect(formatIsoDate('2026-07-19'), '19.07.2026');
    expect(formatDateTime(DateTime(2026, 7, 19, 18, 5)), '19.07.2026 18:05');
    expect(formatIsoDate('not a date'), 'not a date');
  });

  test('plural forms follow the language', () {
    final russian = lookupEventsLocalizations(const Locale('ru'));
    expect(russian.eventCount(1), '1 событие');
    expect(russian.eventCount(3), '3 события');
    expect(russian.eventCount(5), '5 событий');
    expect(russian.eventCount(21), '21 событие');
  });
}
