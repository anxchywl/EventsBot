import 'package:events_feature/core/auth_store.dart';
import 'package:events_feature/core/cache_store.dart';
import 'package:events_feature/core/watching.dart';
import 'package:events_feature/features/home/events_home_screen.dart';
import 'package:events_feature/features/home/news_dot.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

import 'events_test_support.dart';

const _list = '/api/flutter/events';

bool _hasMark(WidgetTester tester) => tester
    .widgetList<NewsDot>(find.byType(NewsDot))
    .any((mark) => mark.isShown);

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  setUp(setUpEvents);
  tearDown(AuthStore.clear);

  FakeHttp serve({
    required List<Map<String, dynamic>> Function() mine,
    List<Map<String, dynamic>> Function()? requests,
    bool isOldServer = false,
  }) => useFakeHttp((request) async {
    final base = eventsRoute([eventJson()]);
    switch (request.url.path) {
      case '$_list/my':
        return jsonResponse(mine());
      case '$_list/pending':
        return jsonResponse(requests?.call() ?? []);
      case _list:
        final isPast = request.url.queryParameters['period'] == 'past';
        return jsonResponse([
          if (!isPast || isOldServer) eventJson(),
          if (isPast || isOldServer)
            eventJson(id: 2, title: 'Old one', date: campusDate(-9)),
        ]);
    }
    return base(request);
  });

  // its timers belong to no test
  Future<void> signIn(WidgetTester tester, String role) => tester.runAsync(
    () => AuthStore.save(token: 'token', role: role, userId: 7),
  );

  Future<void> close(WidgetTester tester) async {
    await tester.pumpWidget(const SizedBox());
    await tester.pump();
  }

  for (final isOldServer in [false, true]) {
    testWidgets('the past is asked for when it is shown, old: $isOldServer', (
      tester,
    ) async {
      await signIn(tester, 'user');
      final client = serve(mine: () => [], isOldServer: isOldServer);
      await tester.pumpWidget(eventsTestApp(const EventsHomeScreen()));
      await settle(tester);
      Iterable<String?> periods() => client.requests
          .where((request) => request.url.path == _list)
          .map((request) => request.url.queryParameters['period']);
      expect(periods(), ['upcoming']);
      expect(find.text('Old one'), findsNothing);

      await chooseSection(tester, 'Past');
      expect(periods(), contains('past'));
      expect(find.text('Old one'), findsOneWidget);
      expect(find.text('Robotics night'), findsNothing);
      await close(tester);
    });
  }

  testWidgets('a decision marks the title until my events are seen', (
    tester,
  ) async {
    await signIn(tester, 'user');
    var status = 'pending';
    serve(
      mine: () => [eventJson(id: 5, title: 'Mine', status: status)],
    );
    await tester.pumpWidget(eventsTestApp(const EventsHomeScreen()));
    await settle(tester);
    expect(_hasMark(tester), isFalse);

    status = 'needs_changes';
    await EventCache.instance.my(force: true);
    await tester.pumpAndSettle();
    expect(_hasMark(tester), isTrue);
    expect(find.bySemanticsLabel('Events, new'), findsOneWidget);

    await chooseSection(tester, 'My events');
    expect(_hasMark(tester), isFalse);
    await chooseSection(tester, 'Upcoming');
    expect(_hasMark(tester), isFalse);
    await close(tester);
  });

  testWidgets('a waiting request marks the title of a coordinator', (
    tester,
  ) async {
    await signIn(tester, 'admin');
    final waiting = [eventJson(id: 6, title: 'Ask', status: 'pending')];
    serve(mine: () => [], requests: () => waiting);
    await tester.pumpWidget(eventsTestApp(const EventsHomeScreen()));
    await settle(tester);
    expect(_hasMark(tester), isTrue);

    await chooseSection(tester, 'Requests');
    expect(_hasMark(tester), isFalse);

    waiting.add(eventJson(id: 8, title: 'Another', status: 'pending'));
    await chooseSection(tester, 'Upcoming');
    await EventCache.instance.pending(force: true);
    await tester.pumpAndSettle();
    expect(_hasMark(tester), isTrue);
    await close(tester);
  });

  testWidgets('nothing is asked for behind another tab or app', (tester) async {
    var asked = 0;
    Widget page({required bool isShown}) =>
        TickerMode(enabled: isShown, child: _Page(() => asked++));
    await tester.pumpWidget(page(isShown: true));
    await tester.pump(const Duration(seconds: 21));
    expect(asked, 1);

    await tester.pumpWidget(page(isShown: false));
    await tester.pump(const Duration(minutes: 2));
    expect(asked, 1);
    await tester.pumpWidget(page(isShown: true));
    expect(asked, 2);

    void send(AppLifecycleState state) =>
        tester.binding.handleAppLifecycleStateChanged(state);
    send(AppLifecycleState.inactive);
    send(AppLifecycleState.hidden);
    await tester.pump(const Duration(minutes: 2));
    expect(asked, 2);
    send(AppLifecycleState.inactive);
    send(AppLifecycleState.resumed);
    expect(asked, 3);
  });
}

class _Page extends StatefulWidget {
  const _Page(this.onAsk);

  final VoidCallback onAsk;

  @override
  State<_Page> createState() => _PageState();
}

class _PageState extends State<_Page> with Watching<_Page> {
  @override
  void onWatch() => widget.onAsk();

  @override
  Widget build(BuildContext context) => const SizedBox();
}
