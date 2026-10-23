import 'dart:async';

import 'package:events_feature/core/api_client.dart';
import 'package:events_feature/core/exceptions.dart';
import 'package:events_feature/events_host.dart';
import 'package:events_feature/l10n/events_strings.dart';
import 'package:flutter/material.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:numer_ui/numer_ui.dart';

import '../../events_test_support.dart';

final _link = Uri.parse(
  'https://t.me/events_test_bot?startgroup=setup&admin=delete_messages+pin_messages',
);

// the host registers only its own delegates, so the screen must scope ours
Widget _hostApp(Widget child, {Locale locale = const Locale('en')}) {
  return MaterialApp(
    theme: NumerTheme.build(seed: Colors.indigo, brightness: Brightness.light),
    locale: locale,
    supportedLocales: const [Locale('en'), Locale('ru'), Locale('kk')],
    localizationsDelegates: GlobalMaterialLocalizations.delegates,
    home: child,
  );
}

EventsStrings _strings(String language) =>
    lookupEventsLocalizations(Locale(language));

void main() {
  setUp(setUpEvents);

  testWidgets('explains the bot and opens telegram with the group link', (
    tester,
  ) async {
    final opened = <Uri>[];
    await tester.pumpWidget(
      _hostApp(
        EventsAddToGroupScreen(
          loadLink: () async => _link,
          open: (url) async {
            opened.add(url);
            return true;
          },
        ),
      ),
    );
    await tester.pumpAndSettle();
    final s = _strings('en');

    expect(find.widgetWithText(AppBar, s.addToGroupTitle), findsOneWidget);
    expect(find.text(s.addToGroupMessages), findsOneWidget);
    await tester.scrollUntilVisible(find.text(s.addToGroupRemoveNote), 200);
    expect(find.text(s.addToGroupDelete), findsOneWidget);
    expect(find.text(s.addToGroupPin), findsOneWidget);

    await tester.tap(find.widgetWithText(FilledButton, s.addToGroupAction));
    await tester.pumpAndSettle();

    expect(opened, [_link]);
    expect(find.text(s.addToGroupFailed), findsNothing);
  });

  testWidgets('shows the strings of the host locale', (tester) async {
    await tester.pumpWidget(
      _hostApp(
        EventsAddToGroupScreen(
          loadLink: () async => _link,
          open: (_) async => true,
        ),
        locale: const Locale('ru'),
      ),
    );
    await tester.pumpAndSettle();

    expect(find.text(_strings('ru').addToGroupSeesTitle), findsOneWidget);
  });

  testWidgets('the button shows only a spinner while the link loads', (
    tester,
  ) async {
    final link = Completer<Uri>();
    await tester.pumpWidget(
      _hostApp(
        EventsAddToGroupScreen(
          loadLink: () => link.future,
          open: (_) async => true,
        ),
      ),
    );
    final button = find.byType(FilledButton);
    await tester.tap(button);
    await tester.pump();

    expect(tester.widget<FilledButton>(button).onPressed, isNull);
    expect(find.byType(CircularProgressIndicator), findsOneWidget);

    link.complete(_link);
    await tester.pumpAndSettle();
    expect(tester.widget<FilledButton>(button).onPressed, isNotNull);
  });

  testWidgets('a failed link request says what to do', (tester) async {
    await tester.pumpWidget(
      _hostApp(
        EventsAddToGroupScreen(
          loadLink: () async => throw const NetworkException('offline'),
          open: (_) async => true,
        ),
      ),
    );
    await tester.tap(find.byType(FilledButton));
    await tester.pumpAndSettle();

    expect(find.text(_strings('en').addToGroupFailed), findsOneWidget);
  });

  for (final failure in <Object>[
    StateError('the events base url is not set'),
    const FormatException('no add-to-group link'),
  ]) {
    testWidgets('${failure.runtimeType} frees the button again', (
      tester,
    ) async {
      await tester.pumpWidget(
        _hostApp(
          EventsAddToGroupScreen(
            loadLink: () async => throw failure,
            open: (_) async => true,
          ),
        ),
      );
      final button = find.byType(FilledButton);
      await tester.tap(button);
      await tester.pumpAndSettle();

      expect(tester.widget<FilledButton>(button).onPressed, isNotNull);
      expect(find.text(_strings('en').addToGroupFailed), findsOneWidget);
    });
  }

  testWidgets('telegram that does not open says what to do', (tester) async {
    await tester.pumpWidget(
      _hostApp(
        EventsAddToGroupScreen(
          loadLink: () async => _link,
          open: (_) async => false,
        ),
      ),
    );
    await tester.tap(find.byType(FilledButton));
    await tester.pumpAndSettle();

    expect(find.text(_strings('en').addToGroupFailed), findsOneWidget);
  });

  test('the link comes from the public endpoint', () async {
    final client = useFakeHttp(
      (_) async => jsonResponse({'url': _link.toString()}),
    );

    expect(await requestAddToGroupLink(), _link);
    expect(client.requests.single.url.path, '/api/telegram/add-to-group');
    expect(client.requests.single.headers['Authorization'], isNull);
  });

  test('a page that is not the link is a format error', () async {
    useFakeHttp((_) async => http.Response('<html>portal</html>', 200));

    await expectLater(requestAddToGroupLink(), throwsFormatException);
  });
}
