import 'package:flutter/widgets.dart';
import 'package:flutter_localizations/flutter_localizations.dart';

import 'generated/events_localizations.dart';

export 'generated/events_localizations.dart';

typedef EventsStrings = EventsLocalizations;

abstract final class EventsL10n {
  static EventsLocalizations current = lookupEventsLocalizations(
    const Locale('en'),
  );
}

class EventsStringsScope extends StatelessWidget {
  const EventsStringsScope({super.key, required this.child});

  final Widget child;

  @override
  Widget build(BuildContext context) {
    final locale = _resolve(Localizations.maybeLocaleOf(context));
    EventsL10n.current = lookupEventsLocalizations(locale);
    return Localizations.override(
      context: context,
      locale: locale,
      delegates: const [
        EventsLocalizations.delegate,
        GlobalMaterialLocalizations.delegate,
        GlobalWidgetsLocalizations.delegate,
        GlobalCupertinoLocalizations.delegate,
      ],
      child: child,
    );
  }

  static Locale _resolve(Locale? ambient) {
    for (final locale in EventsStrings.supportedLocales) {
      if (locale.languageCode == ambient?.languageCode) return locale;
    }
    return const Locale('en');
  }
}
