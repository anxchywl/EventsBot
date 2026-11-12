import 'package:events_feature/core/auth_store.dart';
import 'package:events_feature/core/event_reminders.dart';
import 'package:events_feature/features/events/event_sheet.dart';
import 'package:events_feature/features/home/day_strip.dart';
import 'package:events_feature/features/home/event_lists.dart';
import 'package:events_feature/features/home/events_home_screen.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:numer_ui/numer_ui.dart';

import 'events_test_support.dart';

List<Map<String, dynamic>> get _week => [
  eventJson(
    id: 3,
    token: 'token-3',
    title: 'Chess evening',
    date: campusDate(4),
  ),
  eventJson(id: 2, token: 'token-2', title: 'Jazz evening', date: campusDate(1))
    ..['category'] = 'Music'
    ..['organizer_name'] = 'Jazz club'
    ..['cover_url'] = 'https://events.test/jazz.webp',
  eventJson(id: 4, token: 'token-4', title: 'Older one', date: campusDate(-9)),
  eventJson(id: 5, token: 'token-5', title: 'Old one', date: campusDate(-2))
    ..['cover_url'] = 'https://events.test/old.webp',
];

Future<void> _pump(
  WidgetTester tester, {
  String role = 'user',
  Widget? accountAction,
}) async {
  await tester.binding.setSurfaceSize(const Size(400, 900));
  addTearDown(() => tester.binding.setSurfaceSize(null));
  // its timers belong to no test
  await tester.runAsync(
    () => AuthStore.save(token: 'user-token', role: role, userId: 7),
  );
  useFakeHttp(eventsRoute(_week));
  await tester.pumpWidget(
    eventsTestApp(EventsHomeScreen(accountAction: accountAction)),
  );
  await settle(tester);
}

class _Kept implements EventsReminders {
  _Kept([this.kept = const {}]);

  final Set<int> kept;

  @override
  bool isSet(int eventId) => kept.contains(eventId);

  @override
  Future<void> set(EventReminder reminder) async {}

  @override
  Future<void> clear(int eventId) async {}
}

Finder _day(int daysFromToday) => find
    .descendant(
      of: find.descendant(
        of: find.byType(DayStrip),
        matching: find.byType(SingleChildScrollView),
      ),
      matching: find.byType(NumerPressable),
    )
    .at(daysFromToday);

double _top(WidgetTester tester, String text) =>
    tester.getTopLeft(find.text(text)).dy;

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  setUp(setUpEvents);
  tearDown(AuthStore.clear);

  testWidgets('what is ahead stands under its days, the nearest first', (
    tester,
  ) async {
    await _pump(tester);

    expect(find.text('Tomorrow'), findsOneWidget);
    expect(_top(tester, 'Tomorrow'), lessThan(_top(tester, 'Jazz evening')));
    expect(
      _top(tester, 'Jazz evening'),
      lessThan(_top(tester, 'Chess evening')),
    );
    expect(find.text('Old one'), findsNothing);
    expect(find.text('18:00'), findsNWidgets(2));
    expect(find.text('20:00'), findsNWidgets(2));
  });

  testWidgets('an event shows its picture and no bell', (tester) async {
    HostReminders.current = _Kept();
    addTearDown(() => HostReminders.current = null);
    await _pump(tester);
    Finder picture(String title) => find.descendant(
      of: find.ancestor(
        of: find.text(title),
        matching: find.byType(NumerPressable),
      ),
      matching: find.byType(EventThumbnail),
    );

    expect(picture('Jazz evening'), findsOneWidget);
    expect(picture('Chess evening'), findsNothing);
    expect(find.byType(NumerBell), findsNothing);

    await chooseSection(tester, 'Past');
    expect(picture('Old one'), findsOneWidget);
    expect(picture('Older one'), findsNothing);
  });

  testWidgets('a day leaves its events and shows all when tapped again', (
    tester,
  ) async {
    await _pump(tester);

    await tester.tap(_day(1));
    await tester.pumpAndSettle();
    expect(find.text('Jazz evening'), findsOneWidget);
    expect(find.text('Chess evening'), findsNothing);

    await tester.tap(_day(2));
    await tester.pumpAndSettle();
    expect(find.text('Nothing'), findsOneWidget);

    await tester.tap(_day(2));
    await tester.pumpAndSettle();
    expect(find.text('Jazz evening'), findsOneWidget);
    expect(find.text('Chess evening'), findsOneWidget);
  });

  testWidgets('all days come back with one button', (tester) async {
    await _pump(tester);
    expect(find.text('All'), findsNothing);

    await tester.tap(_day(1));
    await tester.pumpAndSettle();
    expect(find.text('Chess evening'), findsNothing);

    await tester.tap(find.text('All'));
    await tester.pumpAndSettle();
    expect(find.text('Chess evening'), findsOneWidget);
    expect(find.text('All'), findsNothing);
  });

  testWidgets('a day at the edge stays in view beside the button', (
    tester,
  ) async {
    await _pump(tester);
    await tester.tap(_day(6));
    await tester.pumpAndSettle();
    expect(tester.getRect(_day(6)).right, lessThanOrEqualTo(400));

    await tester.tap(find.text('All'));
    await tester.pumpAndSettle();
    expect(tester.getRect(_day(0)).left, NumerSpace.sm + 2);
  });

  testWidgets('the heart leaves only the favorites', (tester) async {
    HostReminders.current = _Kept({2});
    addTearDown(() => HostReminders.current = null);
    await _pump(tester);
    await tester.tap(find.byTooltip('Favorites'));
    await tester.pumpAndSettle();
    expect(find.text('Jazz evening'), findsOneWidget);
    expect(find.text('Chess evening'), findsNothing);

    await tester.tap(find.byTooltip('Favorites'));
    await tester.pumpAndSettle();
    expect(find.text('Chess evening'), findsOneWidget);

    await chooseSection(tester, 'Past');
    expect(find.byTooltip('Favorites'), findsNothing);
  });

  testWidgets('no heart where nothing can be kept', (tester) async {
    await _pump(tester);
    expect(find.byTooltip('Favorites'), findsNothing);
  });

  testWidgets('the menu lists what a role can open', (tester) async {
    await _pump(tester);
    await tester.tap(find.byType(NumerTitleButton));
    await tester.pumpAndSettle();
    for (final label in ['Upcoming', 'Past', 'My events']) {
      expect(find.text(label), findsOneWidget);
    }
    expect(find.text('Requests'), findsNothing);
    expect(find.text('Analytics'), findsNothing);

    await tester.tap(find.text('Events'), warnIfMissed: false);
    await tester.pumpAndSettle();
    expect(find.text('Past'), findsNothing);

    await tester.pumpWidget(const SizedBox());
    await _pump(tester, role: 'admin');
    await tester.tap(find.byType(NumerTitleButton));
    await tester.pumpAndSettle();
    expect(find.text('Requests'), findsOneWidget);
    expect(find.text('Analytics'), findsOneWidget);
  });

  testWidgets('past events are those that ended, the latest first', (
    tester,
  ) async {
    await _pump(tester);
    await chooseSection(tester, 'Past');

    expect(find.text('Past events'), findsOneWidget);
    expect(_top(tester, 'Old one'), lessThan(_top(tester, 'Older one')));
    expect(find.text('Jazz evening'), findsNothing);
    expect(find.byType(DayStrip), findsNothing);
  });

  testWidgets('the account action stands only in my events', (tester) async {
    await _pump(tester, accountAction: const Text('Link'));
    expect(find.text('Link'), findsNothing);

    await chooseSection(tester, 'My events');
    expect(find.text('Link'), findsOneWidget);
    expect(find.byTooltip('Search'), findsNothing);
    expect(find.byTooltip('New event'), findsOneWidget);
  });

  testWidgets('requests and analytics keep the way out', (tester) async {
    await _pump(tester, role: 'admin');
    for (final label in ['Requests', 'Analytics', 'Upcoming']) {
      await chooseSection(tester, label);
      expect(find.byType(NumerTitleButton), findsOneWidget);
      expect(tester.takeException(), isNull);
    }
    expect(find.text('Jazz evening'), findsOneWidget);
  });

  testWidgets('search finds by name, club and place', (tester) async {
    await _pump(tester);
    await tester.tap(find.byTooltip('Search'));
    await tester.pumpAndSettle();
    expect(find.byType(DayStrip), findsNothing);
    expect(find.byType(TextField), findsOneWidget);

    await tester.enterText(find.byType(TextField), 'JAZZ CLUB');
    await tester.pumpAndSettle();
    expect(find.text('Jazz evening'), findsOneWidget);
    expect(find.text('Chess evening'), findsNothing);

    await tester.enterText(find.byType(TextField), 'nowhere');
    await tester.pumpAndSettle();
    expect(find.text('Nothing found'), findsOneWidget);
  });

  testWidgets('a category narrows the search', (tester) async {
    await _pump(tester);
    await tester.tap(find.byTooltip('Search'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Music'));
    await tester.pumpAndSettle();
    expect(find.text('Jazz evening'), findsOneWidget);
    expect(find.text('Chess evening'), findsNothing);

    await tester.tap(find.text('All'));
    await tester.pumpAndSettle();
    expect(find.text('Chess evening'), findsOneWidget);
  });

  testWidgets('back leaves the search before the page', (tester) async {
    await _pump(tester);
    await tester.tap(find.byTooltip('Search'));
    await tester.pumpAndSettle();
    await tester.enterText(find.byType(TextField), 'nowhere');
    await tester.pumpAndSettle();

    await tester.binding.handlePopRoute();
    await tester.pumpAndSettle();
    expect(find.byType(TextField), findsNothing);
    expect(find.byType(DayStrip), findsOneWidget);
    expect(find.text('Jazz evening'), findsOneWidget);
  });

  testWidgets('a row opens the event', (tester) async {
    await _pump(tester);
    await tester.tap(find.text('Jazz evening'));
    await tester.pumpAndSettle();
    expect(find.byType(EventSheet), findsOneWidget);
    expect(find.textContaining(', 18:00 – 20:00'), findsOneWidget);
    expect(find.text('Jazz club'), findsOneWidget);
    expect(find.byTooltip('Review event'), findsNothing);
  });

  testWidgets('large text on a small phone overflows nowhere', (tester) async {
    await tester.runAsync(
      () => AuthStore.save(token: 'user-token', role: 'user', userId: 7),
    );
    await tester.binding.setSurfaceSize(const Size(320, 568));
    addTearDown(() => tester.binding.setSurfaceSize(null));
    tester.platformDispatcher.textScaleFactorTestValue = 2;
    addTearDown(tester.platformDispatcher.clearTextScaleFactorTestValue);
    useFakeHttp(eventsRoute(_week));
    for (final locale in const [Locale('en'), Locale('ru'), Locale('kk')]) {
      await tester.pumpWidget(
        eventsTestApp(const EventsHomeScreen(), locale: locale),
      );
      await settle(tester);
      expect(tester.takeException(), isNull);
      await tester.tap(find.byType(NumerTitleButton));
      await tester.pumpAndSettle();
      expect(tester.takeException(), isNull);
      await tester.binding.handlePopRoute();
      await tester.pumpAndSettle();
      await tester.tap(find.text('Jazz evening'));
      await tester.pumpAndSettle();
      expect(tester.takeException(), isNull);
      await tester.pumpWidget(const SizedBox());
    }
  });
}
