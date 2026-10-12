import 'package:events_feature/core/auth_store.dart';
import 'package:events_feature/features/events/events_screen.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:numer_ui/compat.dart';

import 'events_test_support.dart';

Future<void> _pumpList(WidgetTester tester) async {
  await tester.binding.setSurfaceSize(const Size(400, 1000));
  addTearDown(() => tester.binding.setSurfaceSize(null));
  useFakeHttp(eventsRoute([eventJson()]));
  await tester.pumpWidget(eventsTestApp(const EventsScreen()));
  await settle(tester);
}

Map<String, String?> _rows(WidgetTester tester) => {
  for (final row in tester.widgetList<NumerRow>(
    find.descendant(
      of: find.byType(NumerBlock),
      matching: find.byType(NumerRow),
    ),
  ))
    row.title: row.value,
};

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  setUp(() async {
    await setUpEvents();
    await AuthStore.save(token: 'user-token', role: 'user', userId: 7);
  });

  tearDown(AuthStore.clear);

  testWidgets('one row per filter shows its current value', (tester) async {
    await _pumpList(tester);

    expect(find.byType(NumerBlock), findsOneWidget);
    expect(_rows(tester), {
      'Sorting': 'Nearest first',
      'Relevance': 'Active',
      'Categories': 'All',
      'Organizers': 'All',
      'Locations': 'All',
    });
    for (final row in tester.widgetList<NumerRow>(find.byType(NumerRow))) {
      expect(row.showChevron, isTrue, reason: row.title);
    }
  });

  testWidgets('the sort row opens the sort sheet and shows the choice', (
    tester,
  ) async {
    await _pumpList(tester);

    await tester.tap(find.widgetWithText(NumerRow, 'Sorting'));
    await tester.pumpAndSettle();
    expect(find.text('Furthest first'), findsOneWidget);

    await tester.tap(find.text('Furthest first'));
    await tester.pumpAndSettle();
    expect(_rows(tester)['Sorting'], 'Furthest first');
    expect(find.text('Clear all'), findsOneWidget);
  });

  testWidgets('a category choice shows in its row', (tester) async {
    await _pumpList(tester);

    await tester.tap(find.widgetWithText(NumerRow, 'Categories'));
    await tester.pumpAndSettle();
    await tester.tap(find.widgetWithText(ListTile, 'Music'));
    await tester.pumpAndSettle();
    await tester.tapAt(const Offset(8, 8));
    await tester.pumpAndSettle();

    expect(_rows(tester)['Categories'], 'Music');
  });

  testWidgets('no chips or pills are in the tree', (tester) async {
    await _pumpList(tester);

    expect(find.byType(Chip), findsNothing);
    expect(find.byType(ChoiceChip), findsNothing);
    expect(find.byType(FilterChip), findsNothing);
    expect(
      find.byWidgetPredicate(
        (widget) => widget.runtimeType.toString() == '_EventFilterPill',
      ),
      findsNothing,
    );
  });

  testWidgets('search is a text field with a clear button while it has text', (
    tester,
  ) async {
    await _pumpList(tester);
    final search = find.byWidgetPredicate(
      (widget) =>
          widget is TextField &&
          widget.decoration?.labelText == 'Search events',
    );
    expect(search, findsOneWidget);
    expect(find.byTooltip('Clear search'), findsNothing);

    await tester.enterText(search, 'robot');
    await tester.pump();
    expect(find.byTooltip('Clear search'), findsOneWidget);

    await tester.tap(find.byTooltip('Clear search'));
    await tester.pump();
    expect(find.byTooltip('Clear search'), findsNothing);
    expect(find.text('robot'), findsNothing);
  });

  testWidgets('icon-only controls of the list have tooltips', (tester) async {
    await _pumpList(tester);

    expect(find.byTooltip('Calendar'), findsOneWidget);
    expect(find.byTooltip('Submit event'), findsOneWidget);
  });
}
