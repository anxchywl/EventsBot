import 'package:events_feature/app.dart';
import 'package:events_feature/core/auth_store.dart';
import 'package:events_feature/core/cache_store.dart';
import 'package:events_feature/features/events/event_sheet.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

import 'events_test_support.dart';
import 'fake_host.dart';

final _events = [
  eventJson(),
  eventJson(id: 2, token: 'token-2', title: 'Jazz evening'),
];

Widget _feature(String token, {String accountId = 'uid-1'}) => EventsFeature(
  session: FakeHost(accountId: accountId).session,
  baseUrl: Uri.parse('http://events.test'),
  initialEventToken: token,
);

int _openedId(WidgetTester tester) =>
    tester.widget<EventSheet>(find.byType(EventSheet)).event.id;

void _pop(WidgetTester tester) =>
    tester.state<NavigatorState>(find.byType(Navigator).first).pop();

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  setUp(setUpEvents);

  tearDown(() async {
    AuthStore.useHost(null);
    await AuthStore.clear();
  });

  Future<void> tall(WidgetTester tester) async {
    await tester.binding.setSurfaceSize(const Size(400, 1400));
    addTearDown(() => tester.binding.setSurfaceSize(null));
  }

  testWidgets('a listed token opens its detail once, also across sections', (
    tester,
  ) async {
    await tall(tester);
    useFakeHttp(eventsRoute(_events));
    await tester.pumpWidget(eventsTestApp(_feature('token-2')));
    await settle(tester);

    expect(_openedId(tester), 2);
    _pop(tester);
    await settle(tester);

    await chooseSection(tester, 'My events');
    await chooseSection(tester, 'Upcoming');
    await EventCache.instance.approved(force: true);
    await settle(tester);

    expect(find.byType(EventSheet), findsNothing);
    await tester.pumpWidget(const SizedBox());
  });

  testWidgets('an account switch does not open the event again', (
    tester,
  ) async {
    await tall(tester);
    useFakeHttp(eventsRoute(_events));
    await tester.pumpWidget(eventsTestApp(_feature('token-2')));
    await settle(tester);
    expect(_openedId(tester), 2);
    _pop(tester);
    await settle(tester);

    await tester.pumpWidget(
      eventsTestApp(_feature('token-2', accountId: 'uid-2')),
    );
    await settle(tester);

    expect(find.byType(EventSheet), findsNothing);
    expect(find.text('Jazz evening'), findsOneWidget);
    await tester.pumpWidget(const SizedBox());
  });

  testWidgets('an unknown token leaves the list', (tester) async {
    await tall(tester);
    useFakeHttp(eventsRoute(_events));
    await tester.pumpWidget(eventsTestApp(_feature('missing')));
    await settle(tester);

    expect(find.byType(EventSheet), findsNothing);
    expect(find.text('Jazz evening'), findsOneWidget);
    await tester.pumpWidget(const SizedBox());
  });

  testWidgets('a cached list without the event waits for the network', (
    tester,
  ) async {
    await tall(tester);
    var online = true;
    var listed = [_events.first];
    final route = eventsRoute(_events);
    useFakeHttp((request) async {
      if (request.url.path == '/api/flutter/auth/session') {
        return route(request);
      }
      if (!online) return jsonResponse({'detail': 'offline'}, 503);
      if (request.url.path == '/api/flutter/events') {
        return jsonResponse(listed);
      }
      return route(request);
    });
    await AuthStore.save(token: 'seed', role: 'user', userId: 7);
    await EventCache.instance.approved(force: true);
    online = false;

    await tester.pumpWidget(eventsTestApp(_feature('token-2')));
    await settle(tester);
    expect(find.byType(EventSheet), findsNothing);

    online = true;
    listed = _events;
    await EventCache.instance.approved(force: true);
    await settle(tester);

    expect(_openedId(tester), 2);
    await tester.pumpWidget(const SizedBox());
  });
}
