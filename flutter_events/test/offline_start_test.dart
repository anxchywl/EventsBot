import 'package:events_feature/app.dart';
import 'package:events_feature/core/auth_store.dart';
import 'package:events_feature/features/home/events_home_screen.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;

import 'events_test_support.dart';
import 'fake_host.dart';

Widget _feature(FakeHost host) => eventsTestApp(
  EventsFeature(
    session: host.session,
    baseUrl: Uri.parse('http://events.test'),
  ),
);

Future<void> _close(WidgetTester tester) async {
  await tester.pumpWidget(const SizedBox());
  await tester.pump();
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  setUp(setUpEvents);

  Future<void> visit(
    WidgetTester tester, {
    FakeHost? host,
    String role = 'user',
  }) async {
    useFakeHttp(eventsRoute([eventJson()], role: role));
    await tester.pumpWidget(_feature(host ?? FakeHost()));
    await settle(tester);
    await _close(tester);
  }

  void goOffline() =>
      useFakeHttp((_) async => throw http.ClientException('offline'));

  testWidgets('the saved events open without a network', (tester) async {
    await visit(tester);
    goOffline();
    await tester.pumpWidget(_feature(FakeHost()));
    await settle(tester);

    expect(find.byType(EventsHomeScreen), findsOneWidget);
    expect(find.text('Robotics night'), findsOneWidget);
    expect(AuthStore.firstName, 'Aruzhan');
    expect(find.text('No connection'), findsNothing);
    await _close(tester);
  });

  testWidgets('another account does not see them', (tester) async {
    await visit(tester);
    goOffline();
    await tester.pumpWidget(_feature(FakeHost(accountId: 'uid-2')));
    await settle(tester);

    expect(find.text('No connection'), findsOneWidget);
    expect(find.text('Robotics night'), findsNothing);
    await _close(tester);
  });

  testWidgets('a blocked account leaves the saved events', (tester) async {
    await visit(tester);
    useFakeHttp((_) async => jsonResponse({'detail': 'no'}, 403));
    await tester.pumpWidget(_feature(FakeHost()));
    await settle(tester);

    expect(find.text('Access denied'), findsOneWidget);
    expect(find.byType(EventsHomeScreen), findsNothing);
    await _close(tester);
  });

  testWidgets('a role taken away meanwhile starts the pages anew', (
    tester,
  ) async {
    await visit(tester, role: 'admin');
    useFakeHttp(eventsRoute([eventJson(title: 'Fresh night')]));
    await tester.pumpWidget(_feature(FakeHost()));
    await settle(tester);

    expect(AuthStore.isAdmin, isFalse);
    expect(find.text('Fresh night'), findsOneWidget);
    await _close(tester);
  });
}
