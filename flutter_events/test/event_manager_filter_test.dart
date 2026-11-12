import 'package:events_feature/core/auth_store.dart';
import 'package:events_feature/features/event_manager/event_manager_screen.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

import 'events_test_support.dart';

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  setUp(() async {
    await setUpEvents();
    await AuthStore.save(token: 'admin-token', role: 'admin', userId: 7);
  });

  tearDown(AuthStore.clear);

  testWidgets('a pinned event is cleared by an icon button with a tooltip', (
    tester,
  ) async {
    await tester.binding.setSurfaceSize(const Size(400, 1000));
    addTearDown(() => tester.binding.setSurfaceSize(null));
    useFakeHttp((request) async {
      if (request.url.path == '/api/flutter/analytics/events') {
        return jsonResponse([
          {
            'id': 1,
            'title': 'Robotics night',
            'category': 'Tech',
            'event_date': '2099-05-01',
            'status': 'approved',
          },
        ]);
      }
      return jsonResponse({'detail': 'Unavailable in widget test'}, 503);
    });
    await tester.pumpWidget(
      eventsTestApp(const EventManagerScreen(header: SliverToBoxAdapter())),
    );
    await settle(tester);

    await tester.tap(find.text('All events').first);
    await settle(tester);
    await tester.tap(find.text('Robotics night'));
    await settle(tester);

    final clear = find.byTooltip('All events');
    expect(clear, findsOneWidget);
    final button = find.ancestor(of: clear, matching: find.byType(IconButton));
    expect(tester.getSize(button).height, greaterThanOrEqualTo(48));

    await tester.tap(clear);
    await settle(tester);
    expect(find.byTooltip('All events'), findsNothing);
    await tester.pumpWidget(const SizedBox());
  });
}
