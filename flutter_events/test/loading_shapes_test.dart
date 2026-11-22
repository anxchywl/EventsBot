import 'dart:async';

import 'package:events_feature/app.dart';
import 'package:events_feature/core/auth_store.dart';
import 'package:events_feature/features/coordinator/coordinator_dashboard_screen.dart';
import 'package:events_feature/features/coordinator/request_list_skeleton.dart';
import 'package:events_feature/features/event_manager/analytics_skeletons.dart';
import 'package:events_feature/features/event_manager/event_manager_screen.dart';
import 'package:events_feature/features/events/event_card.dart';
import 'package:events_feature/features/home/day_strip.dart';
import 'package:events_feature/features/home/event_list_skeleton.dart';
import 'package:events_feature/features/home/event_lists.dart';
import 'package:events_feature/features/home/events_home_screen.dart';
import 'package:events_feature/features/my_events/owner_analytics_screen.dart';
import 'package:events_feature/models/event_model.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:numer_ui/numer_ui.dart';

import 'events_test_support.dart';
import 'fake_host.dart';

const _bar = SliverToBoxAdapter(child: SizedBox(height: 56));

Finder _boxIn(Finder parent, Size size) => find.descendant(
  of: parent,
  matching: find.byWidgetPredicate(
    (widget) =>
        widget is NumerSkeletonBox &&
        widget.width == size.width &&
        widget.height == size.height,
  ),
);

void main() {
  setUp(() async {
    await setUpEvents();
    await AuthStore.save(token: 'token', role: 'admin', userId: 7);
  });
  tearDown(AuthStore.clear);

  // every request waits until the test lets it through
  Future<Completer<void>> pumpWaiting(
    WidgetTester tester,
    Widget screen,
    Future<http.Response> Function(http.Request) route, {
    Size size = const Size(390, 844),
  }) async {
    tester.view.physicalSize = size;
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    final gate = Completer<void>();
    useFakeHttp((request) async {
      await gate.future;
      return route(request);
    });
    await tester.pumpWidget(eventsTestApp(screen));
    await tester.pump();
    return gate;
  }

  for (final size in [const Size(390, 844), const Size(320, 640)]) {
    testWidgets('upcoming events take the rows kept at ${size.width}', (
      tester,
    ) async {
      final gate = await pumpWaiting(
        tester,
        const EventsHomeScreen(),
        eventsRoute([
          {...eventJson(date: campusDate(1)), 'title': 'Jazz', 'location': 'A'},
        ]),
        size: size,
      );
      final strip = tester.getRect(find.byType(DayStrip));
      final waiting = find.byType(EventListSkeleton);
      final cover = tester.getRect(
        _boxIn(waiting, const Size.square(eventCoverSide)).first,
      );
      gate.complete();
      await settle(tester);
      expect(waiting, findsNothing);
      expect(tester.getRect(find.byType(DayStrip)), strip);
      final row = tester.getRect(find.byType(EventRow));
      expect(row.right, cover.right + NumerSpace.lg);
      // without its photo a row is as high as its words, its top is the same
      expect(row.top, within(distance: 1, from: cover.top - eventRowInset));
      expect(tester.takeException(), isNull);
    });
  }

  testWidgets('the module starts with the page it opens', (tester) async {
    await AuthStore.clear();
    final gate = await pumpWaiting(
      tester,
      EventsFeature(
        session: FakeHost().session,
        baseUrl: Uri.parse('http://events.test'),
      ),
      eventsRoute([eventJson()]),
    );
    expect(find.byType(EventListSkeleton), findsOneWidget);
    expect(find.byType(DayStrip), findsOneWidget);
    gate.complete();
    await settle(tester);
    await tester.pumpWidget(const SizedBox());
    await tester.pump(const Duration(seconds: 30));
  });

  testWidgets('requests take the cards kept for them', (tester) async {
    final gate = await pumpWaiting(
      tester,
      const CoordinatorDashboardScreen(header: _bar),
      (request) async => jsonResponse([
        {
          ...eventJson(title: 'Jazz'),
          'location': 'A',
          'organizer_name': 'B',
          'status': 'pending',
        },
      ]),
    );
    final card = find.descendant(
      of: find.byType(RequestListSkeleton),
      matching: find.byType(NumerSkeletonBox),
    );
    expect(card, findsWidgets);
    final cover = tester.getRect(
      _boxIn(find.byType(RequestListSkeleton), const Size.square(76)).first,
    );
    gate.complete();
    await settle(tester);
    expect(find.byType(RequestListSkeleton), findsNothing);
    final shown = tester.getRect(find.byType(EventCard).first);
    expect(
      shown.topLeft + const Offset(NumerSpace.md, NumerSpace.md),
      within(distance: 1, from: cover.topLeft),
    );
    expect(shown.height, cover.height + NumerSpace.md * 2);
    await tester.pumpWidget(const SizedBox());
    await tester.pump(const Duration(seconds: 30));
  });

  testWidgets('analytics panels stand still and keep their height', (
    tester,
  ) async {
    final gate = await pumpWaiting(
      tester,
      const EventManagerScreen(header: _bar),
      (request) async => request.url.path.contains('summary')
          ? jsonResponse({'total_events': 3, 'average_event_rating': 4.5})
          : jsonResponse({'detail': 'down'}, 503),
      size: const Size(390, 1600),
    );
    await settle(tester);
    expect(find.byType(SummarySkeleton), findsOneWidget);
    // nothing pulses while it waits
    expect(tester.hasRunningAnimations, isFalse);
    final height = tester.getSize(find.byType(SummarySkeleton)).height;
    final title = find.text('Moderation health');
    final next = tester.getTopLeft(title);
    gate.complete();
    await settle(tester);
    expect(find.byType(SummarySkeleton), findsNothing);
    expect(height, greaterThan(300));
    expect(tester.getTopLeft(title), within(distance: 2, from: next));
    await tester.pumpWidget(const SizedBox());
    await tester.pump(const Duration(seconds: 30));
  });

  testWidgets('the analytics of one event wait without a pulse', (
    tester,
  ) async {
    final gate = await pumpWaiting(
      tester,
      OwnerAnalyticsScreen(event: EventModel.fromJson(eventJson())),
      (request) async => jsonResponse({'detail': 'down'}, 503),
    );
    await settle(tester);
    expect(find.byType(ModerationHistorySkeleton), findsOneWidget);
    expect(find.byType(EngagementSkeleton), findsOneWidget);
    expect(tester.hasRunningAnimations, isFalse);
    gate.complete();
    await settle(tester);
    expect(find.byType(ModerationHistorySkeleton), findsNothing);
    expect(find.text('Retry'), findsOneWidget);
  });
}
