import 'dart:async';
import 'dart:ui' show SemanticsAction;

import 'package:events_feature/core/auth_store.dart';
import 'package:events_feature/features/home/event_lists.dart';
import 'package:events_feature/features/home/events_home_screen.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:numer_ui/numer_ui.dart';

import 'events_test_support.dart';

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  setUp(() async {
    await setUpEvents();
    await AuthStore.save(token: 'user-token', role: 'user', userId: 7);
  });

  tearDown(AuthStore.clear);

  testWidgets('loading shows the skeleton', (tester) async {
    final pending = Completer<http.Response>();
    useFakeHttp((_) => pending.future);

    await tester.pumpWidget(eventsTestApp(const EventsHomeScreen()));
    await tester.pump(const Duration(milliseconds: 350));

    expect(find.byType(NumerSkeletonShape), findsOneWidget);
    expect(find.text('Nothing'), findsNothing);
    pending.complete(jsonResponse([]));
    await settle(tester);
  });

  testWidgets('an empty list shows the empty text', (tester) async {
    useFakeHttp(eventsRoute([]));

    await tester.pumpWidget(eventsTestApp(const EventsHomeScreen()));
    await settle(tester);

    expect(find.text('Nothing'), findsOneWidget);
    expect(find.byType(NumerSkeletonShape), findsNothing);
  });

  testWidgets('a failed request shows the error and retry refetches', (
    tester,
  ) async {
    var fail = true;
    final ok = eventsRoute([eventJson()]);
    final client = useFakeHttp((request) async {
      if (fail) return jsonResponse({'detail': 'Events are down'}, 503);
      return ok(request);
    });

    await tester.pumpWidget(eventsTestApp(const EventsHomeScreen()));
    await settle(tester);

    expect(find.text('Something went wrong'), findsOneWidget);
    final before = client.count('/api/flutter/events');
    fail = false;
    await tester.tap(find.text('Retry'));
    await settle(tester);

    expect(client.count('/api/flutter/events'), greaterThan(before));
    expect(find.text('Something went wrong'), findsNothing);
    expect(find.text('Robotics night'), findsOneWidget);
  });

  testWidgets('a list shows its rows', (tester) async {
    useFakeHttp(
      eventsRoute([
        eventJson(),
        eventJson(id: 2, token: 'token-2', title: 'Jazz evening'),
      ]),
    );

    await tester.pumpWidget(eventsTestApp(const EventsHomeScreen()));
    await settle(tester);

    expect(find.byType(EventRow), findsNWidgets(2));
    expect(find.text('Robotics night'), findsOneWidget);
    expect(find.text('Jazz evening'), findsOneWidget);
  });

  testWidgets('a student never asks for the review queue', (tester) async {
    final client = useFakeHttp(eventsRoute([eventJson()]));

    await tester.pumpWidget(eventsTestApp(const EventsHomeScreen()));
    await settle(tester);

    expect(client.count('/api/flutter/events/pending'), 0);
    expect(find.text('Robotics night'), findsOneWidget);
  });

  testWidgets('a row is announced as one button', (tester) async {
    final handle = tester.ensureSemantics();
    useFakeHttp(eventsRoute([eventJson()]));

    await tester.pumpWidget(eventsTestApp(const EventsHomeScreen()));
    await settle(tester);

    final row = tester.getSemantics(
      find.bySemanticsLabel(RegExp('Robotics night')),
    );
    expect(row.flagsCollection.isButton, isTrue);
    expect(row.getSemanticsData().hasAction(SemanticsAction.tap), isTrue);
    handle.dispose();
  });
}
