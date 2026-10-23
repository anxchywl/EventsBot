import 'package:events_feature/core/auth_store.dart';
import 'package:events_feature/features/event_manager/analytics_event_picker.dart';
import 'package:events_feature/features/events/event_detail_screen.dart';
import 'package:events_feature/features/events/events_screen.dart';
import 'package:events_feature/features/submit/submit_screen.dart';
import 'package:events_feature/l10n/events_strings.dart';
import 'package:events_feature/models/event_model.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:numer_ui/compat.dart';

import 'events_test_support.dart';

Finder _inSheet(Finder finder) =>
    find.descendant(of: find.byType(BottomSheet), matching: finder);

Finder get _done => _inSheet(find.widgetWithText(FilledButton, 'Done'));

Future<void> _tallSurface(WidgetTester tester) async {
  await tester.binding.setSurfaceSize(const Size(400, 1000));
  addTearDown(() => tester.binding.setSurfaceSize(null));
}

Widget _opener(Future<void> Function(BuildContext context) open) {
  return Builder(
    builder: (context) => Scaffold(
      body: Center(
        child: TextButton(
          onPressed: () => open(context),
          child: const Text('Open'),
        ),
      ),
    ),
  );
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  setUp(() async {
    await setUpEvents();
    await AuthStore.save(token: 'admin-token', role: 'admin', userId: 7);
  });

  tearDown(AuthStore.clear);

  testWidgets('the submit form keeps only the active field while typing', (
    tester,
  ) async {
    await _tallSurface(tester);
    useFakeHttp(eventsRoute([]));
    await tester.pumpWidget(
      eventsTestApp(
        _opener(
          (context) => showNumerFormSheet<bool>(
            context,
            builder: (_) => EventsStringsScope(
              child: SubmitScreen(asSheet: true, initialDate: DateTime(2099)),
            ),
          ),
        ),
      ),
    );
    await tester.tap(find.text('Open'));
    await settle(tester);
    expect(_inSheet(find.text('New event')), findsOneWidget);

    final place = find.byWidgetPredicate(
      (widget) => widget is AppTextField && widget.label == 'Place',
    );
    await tester.tap(
      find.descendant(of: place, matching: find.byType(TextFormField)),
    );
    showKeyboard(tester);
    await tester.pumpAndSettle();

    expect(_inSheet(find.text('New event')), findsNothing);
    expect(_inSheet(find.text('Date')), findsNothing);
    expect(place, findsOneWidget);
    expect(_done, findsOneWidget);
    expect(_inSheet(find.text('Next')), findsNothing);

    await tester.tap(_done);
    tester.view.resetViewInsets();
    await tester.pumpAndSettle();

    expect(_inSheet(find.text('New event')), findsOneWidget);
    expect(_inSheet(find.text('Date')), findsOneWidget);
    expect(_inSheet(find.text('Next')), findsOneWidget);
    expect(_done, findsNothing);
  });

  testWidgets('a long category list scrolls to its last entry', (tester) async {
    await _tallSurface(tester);
    final base = eventsRoute([]);
    useFakeHttp((request) async {
      if (request.url.path != '/api/flutter/events/categories') {
        return base(request);
      }
      return jsonResponse([
        for (var id = 1; id <= 30; id++)
          {'id': id, 'name': 'Category $id', 'slug': 'category-$id'},
      ]);
    });
    await tester.pumpWidget(
      eventsTestApp(
        _opener(
          (context) => showNumerFormSheet<bool>(
            context,
            builder: (_) => EventsStringsScope(
              child: SubmitScreen(
                asSheet: true,
                initialEvent: EventModel.fromJson(eventJson()),
              ),
            ),
          ),
        ),
      ),
    );
    await tester.tap(find.text('Open'));
    await settle(tester);
    await tester.tap(_inSheet(find.text('Next')));
    await tester.pumpAndSettle();
    await tester.tap(_inSheet(find.text('Category')));
    await tester.pumpAndSettle();
    expect(tester.takeException(), isNull);
    expect(_done.hitTestable(), findsOneWidget);

    final last = _inSheet(find.text('Category 30'));
    await tester.ensureVisible(last);
    await tester.pumpAndSettle();
    await tester.tap(last);
    await tester.pumpAndSettle();
    expect(_inSheet(find.text('Category 30')), findsOneWidget);
    expect(_inSheet(find.text('Title')), findsOneWidget);
  });

  testWidgets('the moderation comment keeps its action while typing', (
    tester,
  ) async {
    await _tallSurface(tester);
    final event = eventJson(status: 'pending');
    useFakeHttp(eventsRoute([event]));
    await tester.pumpWidget(
      eventsTestApp(EventDetailScreen(event: EventModel.fromJson(event))),
    );
    await settle(tester);

    await tester.tap(find.text('Reject').first);
    await tester.pumpAndSettle();
    await tester.tap(_inSheet(find.text('Continue')));
    await tester.pumpAndSettle();
    expect(_inSheet(find.text('Comment')), findsOneWidget);

    await tester.tap(_inSheet(find.byType(TextField)));
    showKeyboard(tester);
    await tester.pumpAndSettle();

    expect(_inSheet(find.text('Comment')), findsNothing);
    expect(_inSheet(find.byType(TextField)), findsOneWidget);
    expect(_inSheet(find.text('Reject')), findsOneWidget);
    expect(_done, findsNothing);
  });

  testWidgets('the category search keeps its matches while typing', (
    tester,
  ) async {
    await _tallSurface(tester);
    await AuthStore.save(token: 'user-token', role: 'user', userId: 7);
    useFakeHttp(eventsRoute([eventJson()]));
    await tester.pumpWidget(eventsTestApp(const EventsScreen()));
    await settle(tester);

    await tester.tap(find.widgetWithText(NumerRow, 'Categories'));
    await tester.pumpAndSettle();
    expect(_inSheet(find.text('Categories')), findsOneWidget);

    await tester.tap(_inSheet(find.byType(TextField)));
    showKeyboard(tester);
    await tester.enterText(_inSheet(find.byType(TextField)), 'mus');
    await tester.pumpAndSettle();

    expect(_inSheet(find.text('Categories')), findsNothing);
    expect(_inSheet(find.widgetWithText(ListTile, 'Music')), findsOneWidget);
    expect(_inSheet(find.widgetWithText(ListTile, 'Tech')), findsNothing);

    await tester.tap(_done);
    tester.view.resetViewInsets();
    await tester.pumpAndSettle();
    expect(_inSheet(find.text('Categories')), findsOneWidget);
    expect(_done, findsNothing);
  });

  testWidgets('the analytics event picker hides its title while typing', (
    tester,
  ) async {
    await _tallSurface(tester);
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
      return jsonResponse([]);
    });
    await tester.pumpWidget(
      eventsTestApp(_opener((context) => pickAnalyticsEvent(context))),
    );
    await tester.tap(find.text('Open'));
    await settle(tester);
    expect(_inSheet(find.text('Select event')), findsOneWidget);

    await tester.tap(_inSheet(find.byType(TextField)));
    showKeyboard(tester);
    await tester.pumpAndSettle();

    expect(_inSheet(find.text('Select event')), findsNothing);
    expect(_inSheet(find.byType(TextField)), findsOneWidget);
    expect(_done, findsOneWidget);

    await tester.tap(_done);
    tester.view.resetViewInsets();
    await tester.pumpAndSettle();
    expect(_inSheet(find.text('Select event')), findsOneWidget);
  });
}
