import 'dart:async';
import 'dart:convert';

import 'package:events_feature/core/auth_store.dart';
import 'package:events_feature/core/event_reminders.dart';
import 'package:events_feature/core/going_sync.dart';
import 'package:events_feature/features/home/events_home_screen.dart';
import 'package:events_feature/features/my_events/telegram_link_sheet.dart';
import 'package:events_feature/l10n/events_strings.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:numer_ui/numer_ui.dart';

import '../../events_test_support.dart';
import '../../fake_host.dart';
import '../../fake_reminders.dart';

const _path = '/api/flutter/auth/telegram-link';
final _strings = lookupEventsLocalizations(const Locale('en'));

class _Server {
  bool isLinked = false;
  bool isGoingDown = false;
  String remindersFrom = 'numer';
  http.Response Function()? onUnlink;
  Completer<void>? hold;
  final changes = <String>[];

  Future<http.Response> call(http.Request request) async {
    if (request.url.path == '/api/flutter/auth/session') {
      return profile('user', telegramLinked: isLinked);
    }
    if (request.url.path == '/api/flutter/going') {
      if (isGoingDown) return jsonResponse({'detail': 'down'}, 503);
      final body = jsonDecode(request.body) as Map<String, dynamic>;
      remindersFrom = body['reminders_from'] as String? ?? remindersFrom;
      return jsonResponse({
        'user_id': 7,
        'event_ids': <int>[],
        'events': <Object>[],
        'reminders_from': remindersFrom,
        'telegram_linked': isLinked,
      });
    }
    if (request.url.path != _path) return eventsRoute([])(request);
    changes.add(request.method);
    await hold?.future;
    if (request.method == 'POST') {
      return jsonResponse({'url': 'https://t.me/bot?start=link_a'});
    }
    final answer = onUnlink?.call();
    if (answer != null) return answer;
    isLinked = false;
    return jsonResponse({'telegram_linked': false});
  }
}

Future<void> _openSheet(
  WidgetTester tester,
  _Server server, {
  Future<bool> Function(Uri)? open,
  Locale locale = const Locale('en'),
}) async {
  AuthStore.useHost(FakeHost().session);
  await tester.runAsync(
    () => AuthStore.saveHost(
      role: 'user',
      userId: 7,
      isTelegramLinked: server.isLinked,
    ),
  );
  useFakeHttp(server.call);
  await tester.pumpWidget(
    eventsTestApp(
      locale: locale,
      EventsHomeScreen(openLink: open ?? (_) async => true),
    ),
  );
  await settle(tester);
  final strings = lookupEventsLocalizations(locale);
  await chooseSection(tester, strings.myEvents);
  await tester.tap(find.byTooltip(strings.linkTelegram));
  await tester.pumpAndSettle();
}

Finder _button(String label) => find.widgetWithText(FilledButton, label);

Future<void> _resume(WidgetTester tester) async {
  for (final state in [AppLifecycleState.inactive, AppLifecycleState.resumed]) {
    tester.binding.handleAppLifecycleStateChanged(state);
  }
  await tester.runAsync(() => Future<void>.delayed(Duration.zero));
  await tester.pumpAndSettle();
}

Future<void> _confirmUnlink(WidgetTester tester) async {
  await tester.tap(_button(_strings.unlink));
  await tester.pumpAndSettle();
  expect(find.text(_strings.unlinkTelegramTitle), findsOneWidget);
  expect(find.byType(BottomSheet), findsOneWidget);
  await tester.tap(_button(_strings.unlink).hitTestable().last);
}

void main() {
  setUp(setUpEvents);

  tearDown(() async {
    HostReminders.current = null;
    AuthStore.useHost(null);
    await AuthStore.clear();
  });

  testWidgets('chooses who reminds and takes a failed choice back', (
    tester,
  ) async {
    final server = _Server()..isLinked = true;
    HostReminders.current = FakeReminders();
    await _openSheet(tester, server);
    await tester.runAsync(GoingSync.instance.sync);
    await tester.pumpAndSettle();
    expect(find.text(_strings.remindersFrom), findsOneWidget);

    Future<void> choose(String label) async {
      await tester.tap(find.widgetWithText(NumerWordChoice, label));
      await tester.runAsync(() => Future<void>.delayed(Duration.zero));
      await tester.pumpAndSettle();
    }

    bool isChosen(String label) => tester
        .widget<NumerWordChoice>(find.widgetWithText(NumerWordChoice, label))
        .isSelected;

    await choose(_strings.telegram);
    expect(server.remindersFrom, 'telegram');
    expect(isChosen(_strings.telegram), isTrue);

    server.isGoingDown = true;
    await choose(_strings.numer);
    expect(isChosen(_strings.telegram), isTrue);
    expect(find.text(_strings.reminderFailed), findsOneWidget);
  });

  testWidgets('links through the bot and shows it after coming back', (
    tester,
  ) async {
    final server = _Server();
    final opened = <Uri>[];
    await _openSheet(
      tester,
      server,
      open: (url) async {
        opened.add(url);
        return true;
      },
    );
    expect(find.text(_strings.telegramLinkBody), findsOneWidget);

    await tester.tap(_button(_strings.linkTelegram));
    await tester.pumpAndSettle();
    expect(opened, [Uri.parse('https://t.me/bot?start=link_a')]);

    server.isLinked = true;
    await _resume(tester);

    expect(find.text(_strings.telegramIsLinked), findsOneWidget);
    expect(_button(_strings.unlink), findsOneWidget);
    expect(AuthStore.isTelegramLinked, isTrue);
  });

  testWidgets('says when telegram does not open', (tester) async {
    await _openSheet(tester, _Server(), open: (_) async => false);
    await tester.tap(_button(_strings.linkTelegram));
    await tester.pumpAndSettle();
    expect(find.text(_strings.addToGroupFailed), findsOneWidget);
  });

  testWidgets('unlinks after a question in the same sheet', (tester) async {
    final server = _Server()..isLinked = true;
    await _openSheet(tester, server);
    server.hold = Completer();

    await _confirmUnlink(tester);
    await tester.pump();
    await tester.pump(const Duration(seconds: 1));
    expect(find.byType(CircularProgressIndicator), findsOneWidget);
    server.hold!.complete();
    await tester.runAsync(() => Future<void>.delayed(Duration.zero));
    await tester.pumpAndSettle();

    expect(server.changes, ['DELETE']);
    expect(find.text(_strings.telegramLinkBody), findsOneWidget);
    expect(find.byType(SnackBar), findsNothing);
    expect(AuthStore.isTelegramLinked, isFalse);
  });

  testWidgets('a refused question changes nothing', (tester) async {
    final server = _Server()..isLinked = true;
    await _openSheet(tester, server);
    await tester.tap(_button(_strings.unlink));
    await tester.pumpAndSettle();
    await tester.binding.handlePopRoute();
    await tester.pumpAndSettle();
    expect(server.changes, isEmpty);
    expect(AuthStore.isTelegramLinked, isTrue);
  });

  for (final status in [404, 405]) {
    testWidgets('an older server that answers $status is explained', (
      tester,
    ) async {
      final server = _Server()
        ..isLinked = true
        ..onUnlink = () =>
            jsonResponse({'detail': 'Method Not Allowed'}, status);
      await _openSheet(tester, server);
      await _confirmUnlink(tester);
      await tester.pumpAndSettle();
      expect(find.text(_strings.unlinkUnavailable), findsOneWidget);
      expect(find.text(_strings.telegramIsLinked), findsOneWidget);
    });
  }

  for (final language in ['ru', 'kk']) {
    testWidgets('fits a narrow phone with large text in $language', (
      tester,
    ) async {
      await tester.binding.setSurfaceSize(const Size(320, 640));
      addTearDown(() => tester.binding.setSurfaceSize(null));
      tester.platformDispatcher.textScaleFactorTestValue = 1.3;
      addTearDown(tester.platformDispatcher.clearTextScaleFactorTestValue);
      await _openSheet(
        tester,
        _Server()..isLinked = true,
        locale: Locale(language),
      );
      expect(find.byType(TelegramLinkSheet), findsOneWidget);
      expect(tester.takeException(), isNull);
    });
  }

  testWidgets('no icon without a host', (tester) async {
    await tester.runAsync(
      () => AuthStore.save(token: 'user-token', role: 'user', userId: 7),
    );
    useFakeHttp(eventsRoute([]));
    await tester.pumpWidget(
      eventsTestApp(EventsHomeScreen(openLink: (_) async => true)),
    );
    await settle(tester);
    await chooseSection(tester, 'My events');
    expect(find.byIcon(Icons.telegram), findsNothing);
  });
}
