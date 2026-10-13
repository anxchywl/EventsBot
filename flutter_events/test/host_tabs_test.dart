import 'package:events_feature/app.dart';
import 'package:events_feature/core/auth_store.dart';
import 'package:events_feature/features/shell/app_shell.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:numer_ui/compat.dart';

import 'events_test_support.dart';
import 'fake_host.dart';

Future<void> _pumpFeature(
  WidgetTester tester, {
  required String role,
  required EventsChrome chrome,
}) async {
  useFakeHttp(eventsRoute([eventJson()], role: role));
  await tester.pumpWidget(
    eventsTestApp(
      Scaffold(
        body: EventsFeature(
          session: FakeHost().session,
          baseUrl: Uri.parse('http://events.test'),
          chrome: chrome,
        ),
      ),
    ),
  );
  await settle(tester);
}

List<String> _tabLabels(WidgetTester tester) => [
  for (final tab in tester.widgetList<Tab>(find.byType(Tab))) tab.text!,
];

bool _hasBottomBar(WidgetTester tester) => tester
    .widgetList<Scaffold>(find.byType(Scaffold))
    .any((scaffold) => scaffold.bottomNavigationBar != null);

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  setUp(setUpEvents);

  tearDown(() async {
    AuthStore.useHost(null);
    await AuthStore.clear();
  });

  testWidgets('host chrome shows two tabs to a user and no bottom bar', (
    tester,
  ) async {
    await _pumpFeature(tester, role: 'user', chrome: EventsChrome.host);

    expect(_tabLabels(tester), ['Events', 'My requests']);
    expect(find.byType(TabBar), findsOneWidget);
    expect(find.byType(AppShell), findsNothing);
    expect(_hasBottomBar(tester), isFalse);
    expect(find.byType(AppSliverAppBar, skipOffstage: false), findsNothing);
    expect(find.byType(SegmentedButton<bool>), findsOneWidget);
    expect(find.widgetWithText(NumerFab, 'Submit event'), findsOneWidget);
    await tester.pumpWidget(const SizedBox());
  });

  testWidgets('host chrome shows four tabs to an admin and no bottom bar', (
    tester,
  ) async {
    await _pumpFeature(tester, role: 'admin', chrome: EventsChrome.host);

    expect(_tabLabels(tester), [
      'Events',
      'My requests',
      'Requests',
      'Analytics',
    ]);
    expect(find.byType(AppShell), findsNothing);
    expect(_hasBottomBar(tester), isFalse);
    expect(find.byType(AppSliverAppBar, skipOffstage: false), findsNothing);
    await tester.pumpWidget(const SizedBox());
  });

  testWidgets('a tab keeps its filters when the user comes back', (
    tester,
  ) async {
    await tester.binding.setSurfaceSize(const Size(400, 1000));
    addTearDown(() => tester.binding.setSurfaceSize(null));
    await _pumpFeature(tester, role: 'admin', chrome: EventsChrome.host);

    await tester.tap(find.widgetWithText(NumerRow, 'Sorting'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Furthest first'));
    await tester.pumpAndSettle();
    expect(find.widgetWithText(NumerRow, 'Furthest first'), findsOneWidget);

    for (final label in ['My requests', 'Analytics', 'Events']) {
      await tester.tap(find.widgetWithText(Tab, label));
      await settle(tester);
    }

    expect(find.widgetWithText(NumerRow, 'Furthest first'), findsOneWidget);
    expect(find.text('Clear all'), findsOneWidget);
    await tester.pumpWidget(const SizedBox());
  });

  testWidgets('own chrome keeps the bottom bar', (tester) async {
    await _pumpFeature(tester, role: 'user', chrome: EventsChrome.own);

    expect(find.byType(AppShell), findsOneWidget);
    expect(find.byType(TabBar), findsNothing);
    expect(find.byType(AppSliverAppBar), findsWidgets);
    expect(find.byType(NumerFab), findsNothing);
    expect(_hasBottomBar(tester), isTrue);
    await tester.pumpWidget(const SizedBox());
  });
}
