import 'dart:async';
import 'dart:convert';

import 'package:events_feature/core/auth_store.dart';
import 'package:events_feature/core/cache_store.dart';
import 'package:events_feature/core/campus_time.dart';
import 'package:events_feature/core/event_draft_store.dart';
import 'package:events_feature/features/my_events/my_event_sheet.dart';
import 'package:events_feature/features/submit/event_form.dart';
import 'package:events_feature/features/submit/event_form_sheet.dart';
import 'package:events_feature/models/event_model.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:numer_ui/numer_ui.dart';

import 'events_test_support.dart';

Finder _field(String hint) => find.byWidgetPredicate(
  (widget) => widget is TextField && widget.decoration?.hintText == hint,
);

Finder _action(IconData icon) => find.byWidgetPredicate(
  (widget) =>
      widget is NumerSheetBarAction && widget.icon == icon && widget.isShown,
);

Future<void> _open(
  WidgetTester tester,
  Future<void> Function(BuildContext context) open,
) async {
  tester.view
    ..devicePixelRatio = 1
    ..physicalSize = const Size(400, 1000);
  addTearDown(tester.view.reset);
  await tester.pumpWidget(
    eventsTestApp(
      Builder(
        builder: (context) => Scaffold(
          body: TextButton(
            onPressed: () => open(context),
            child: const Text('Open'),
          ),
        ),
      ),
    ),
  );
  await tester.tap(find.text('Open'));
  await settle(tester);
}

Future<void> _new(WidgetTester tester, {DateTime? day}) =>
    _open(tester, (context) => showEventFormSheet(context, day: day));

Future<void> _mine(WidgetTester tester, Map<String, dynamic> event) => _open(
  tester,
  (context) => showMyEventSheet(context, EventModel.fromJson(event)),
);

Future<void> _type(WidgetTester tester, String hint, String text) async {
  await tester.enterText(_field(hint), text);
  await tester.pumpAndSettle();
}

Future<void> _tap(WidgetTester tester, Finder finder) async {
  await tester.tap(finder);
  await tester.pumpAndSettle();
}

Future<void> _fillFirst(WidgetTester tester) async {
  await _type(tester, 'Name', 'Chess evening');
  await _type(tester, 'Club or organizer', 'Chess club');
  await _type(tester, 'About', 'Boards and tea');
  await _tap(tester, find.text('Music'));
}

Future<void> _fillSecond(WidgetTester tester) async {
  await _tap(tester, find.text('Starts'));
  await _tap(tester, find.byTooltip('Back'));
  await _type(tester, 'Place', 'Block 7');
}

typedef _Sent = List<(String, Map<String, dynamic>)>;

_Sent _serve(
  List<Map<String, dynamic>> events, {
  Future<http.Response> Function()? answer,
}) {
  final sent = <(String, Map<String, dynamic>)>[];
  final base = eventsRoute(events);
  useFakeHttp((request) async {
    if (request.method == 'GET') return base(request);
    sent.add((
      '${request.method} ${request.url.path}',
      request.body.isEmpty
          ? const {}
          : jsonDecode(request.body) as Map<String, dynamic>,
    ));
    if (answer != null) return answer();
    return jsonResponse({
      ...eventJson(id: 9, status: 'pending'),
      if (request.url.path.endsWith('/cancel')) ...{
        'id': 1,
        'status': 'cancelled',
      },
    });
  });
  return sent;
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  setUp(() async {
    await setUpEvents();
    await AuthStore.save(token: 'user-token', role: 'user', userId: 7);
  });

  tearDown(AuthStore.clear);

  final day = dayAfter(campusToday(), 8);

  testWidgets('three steps send one event', (tester) async {
    final sent = _serve([]);
    await _new(tester, day: day);
    expect(find.text('New event'), findsOneWidget);
    expect(_action(Icons.arrow_forward_rounded), findsNothing);

    await _fillFirst(tester);
    await _tap(tester, _action(Icons.arrow_forward_rounded));
    expect(find.text('When and where'), findsOneWidget);
    expect(_action(Icons.arrow_forward_rounded), findsNothing);

    await _fillSecond(tester);
    expect(find.text('15:00'), findsOneWidget);
    expect(find.text('16:00'), findsOneWidget);
    await _tap(tester, _action(Icons.arrow_forward_rounded));
    expect(find.text('If needed'), findsOneWidget);

    await _tap(tester, _action(Icons.check_rounded));
    expect(find.text('Sent'), findsOneWidget);
    final (path, body) = sent.single;
    expect(path, 'POST /api/flutter/events');
    expect(body['title'], 'Chess evening');
    expect(body['organizer_name'], 'Chess club');
    expect(body['description'], 'Boards and tea');
    expect(body['category_id'], 2);
    expect(body['event_date'], campusDate(8));
    expect(body['event_time'], '15:00');
    expect(body['event_end_time'], '16:00');
    expect(body['location'], 'Block 7');
    expect(body['registration_url'], isNull);
    expect(body['client_request_id'], hasLength(32));

    await tester.pump(const Duration(seconds: 3));
    await tester.pumpAndSettle();
    expect(find.text('Sent'), findsNothing);
    expect(await EventDraftStore.load(7), isNull);
  });

  testWidgets('a second tap does not send again', (tester) async {
    final answer = Completer<http.Response>();
    final sent = _serve([], answer: () => answer.future);
    await _new(tester, day: day);
    await _fillFirst(tester);
    await _tap(tester, _action(Icons.arrow_forward_rounded));
    await _fillSecond(tester);
    await _tap(tester, _action(Icons.arrow_forward_rounded));

    final check = tester.getCenter(_action(Icons.check_rounded));
    await tester.tapAt(check);
    await tester.tapAt(check);
    await tester.pump(const Duration(milliseconds: 100));
    // nothing closes it meanwhile
    await tester.tapAt(const Offset(8, 8));
    await tester.pump(const Duration(milliseconds: 500));
    expect(find.text('If needed'), findsOneWidget);
    expect(sent, hasLength(1));

    answer.complete(jsonResponse({'detail': 'Try later'}, 503));
    await tester.pumpAndSettle();
    expect(find.text('Something went wrong'), findsOneWidget);
    expect(_action(Icons.check_rounded), findsOneWidget);
  });

  testWidgets('a wrong link is said and holds the check back', (tester) async {
    _serve([]);
    await _new(tester, day: day);
    await _fillFirst(tester);
    await _tap(tester, _action(Icons.arrow_forward_rounded));
    await _fillSecond(tester);
    await _tap(tester, _action(Icons.arrow_forward_rounded));
    await _type(tester, 'Registration link', 'not a link');
    expect(find.text('Please enter a valid URL.'), findsOneWidget);
    expect(_action(Icons.check_rounded), findsNothing);
  });

  testWidgets('a taken place is said before the event is sent', (tester) async {
    _serve([
      eventJson(date: campusDate(8), time: '14:30')..['location'] = 'block 7',
    ]);
    await _new(tester, day: day);
    await _fillFirst(tester);
    await _tap(tester, _action(Icons.arrow_forward_rounded));
    await _fillSecond(tester);
    expect(find.textContaining('Robotics night'), findsOneWidget);
    expect(_action(Icons.arrow_forward_rounded), findsNothing);
  });

  testWidgets('a day is picked in place', (tester) async {
    _serve([]);
    await _new(tester);
    await _fillFirst(tester);
    await _tap(tester, _action(Icons.arrow_forward_rounded));
    await _tap(tester, find.text('Date'));
    await _tap(tester, find.byTooltip('Back'));
    expect(find.text('When and where'), findsOneWidget);

    await _tap(tester, find.text('Date'));
    await _tap(tester, find.bySemanticsLabel('Next month'));
    // a week starts on monday
    final today = campusToday();
    final picked = DateTime(today.year, today.month + 1, 15);
    final column = (tester.getCenter(find.text('15')).dx - 16) ~/ (368 / 7);
    expect(column, picked.weekday - DateTime.monday);
    await _tap(tester, find.text('15'));
    expect(find.text('When and where'), findsOneWidget);
    expect(find.textContaining(' 15'), findsOneWidget);
  });

  testWidgets('a closed form is there again and can start over', (
    tester,
  ) async {
    _serve([]);
    await _new(tester);
    await _type(tester, 'Name', 'Half an event');
    await tester.tapAt(const Offset(8, 8));
    await tester.pumpAndSettle();
    expect(find.text('New event'), findsNothing);

    await tester.tap(find.text('Open'));
    await settle(tester);
    expect(find.text('Half an event'), findsOneWidget);
    await _tap(tester, _action(Icons.delete_outline_rounded));
    expect(find.text('Half an event'), findsNothing);
    expect(_action(Icons.delete_outline_rounded), findsNothing);

    await tester.tapAt(const Offset(8, 8));
    await tester.pumpAndSettle();
    expect(await EventDraftStore.load(7), isNull);
  });

  testWidgets('only the field typed in is left', (tester) async {
    _serve([]);
    await _new(tester);
    await tester.tap(_field('Name'));
    showKeyboard(tester);
    await tester.pumpAndSettle();
    expect(find.text('New event'), findsNothing);
    expect(_field('About'), findsNothing);
    expect(_field('Name'), findsOneWidget);

    await tester.tap(find.text('Done'));
    tester.view.resetViewInsets();
    await tester.pumpAndSettle();
    expect(find.text('New event'), findsOneWidget);
    expect(_field('About'), findsOneWidget);
  });

  testWidgets('my event turns into its form and is sent again', (tester) async {
    final event = eventJson(status: 'needs_changes')
      ..['moderation_note'] = 'Another room please';
    final sent = _serve([event]);
    await _mine(tester, event);
    expect(find.text('Needs edits'), findsOneWidget);
    expect(find.text('Another room please'), findsOneWidget);

    await _tap(tester, _action(Icons.edit_outlined));
    expect(find.text('Edit event'), findsOneWidget);
    expect(find.text('Robotics night'), findsOneWidget);
    await _tap(tester, find.byTooltip('Back'));
    expect(find.text('Another room please'), findsOneWidget);

    await _tap(tester, _action(Icons.edit_outlined));
    await _tap(tester, _action(Icons.arrow_forward_rounded));
    await _type(tester, 'Place', 'Block 8');
    await _tap(tester, _action(Icons.arrow_forward_rounded));
    await _tap(tester, _action(Icons.check_rounded));
    final (path, body) = sent.single;
    expect(path, contains('/api/flutter/events/1'));
    expect(body['location'], 'Block 8');
    expect(body['event_time'], '18:00');
    expect(body['category_id'], 1);
    await tester.pump(const Duration(seconds: 3));
    await tester.pumpAndSettle();
  });

  group('an edit of a published event', () {
    final published = eventJson();
    Map<String, dynamic> edit(String status) => {
      ...eventJson(id: 2, token: 'token-2', title: 'Robotics day'),
      'status': status,
      'parent_event_id': 1,
    };

    // what my events holds when the sheet opens
    Future<_Sent> openWith(
      WidgetTester tester,
      List<Map<String, dynamic>> mine, {
      List<Map<String, dynamic>>? served,
    }) async {
      final sent = _serve(served ?? mine);
      for (final event in mine) {
        EventCache.instance.seed(EventModel.fromJson(event));
      }
      await _mine(tester, published);
      await _tap(tester, _action(Icons.edit_outlined));
      return sent;
    }

    Future<void> send(WidgetTester tester) async {
      await _tap(tester, _action(Icons.arrow_forward_rounded));
      await _tap(tester, _action(Icons.arrow_forward_rounded));
      await _tap(tester, _action(Icons.check_rounded));
    }

    for (final status in ['pending', 'resubmitted']) {
      testWidgets('that is $status opens again and is replaced', (
        tester,
      ) async {
        final sent = await openWith(tester, [published, edit(status)]);
        expect(find.text('Robotics day'), findsOneWidget);
        await send(tester);
        expect(sent.single.$1, 'POST /api/flutter/events/1/resubmit');
        expect(sent.single.$2['title'], 'Robotics day');
        expect(sent.single.$2['base_event_id'], 2);
        await tester.pump(const Duration(seconds: 3));
        await tester.pumpAndSettle();
      });
    }

    testWidgets('that was sent back is corrected itself', (tester) async {
      final sent = await openWith(tester, [published, edit('needs_changes')]);
      expect(find.text('Robotics day'), findsOneWidget);
      await send(tester);
      expect(sent.single.$1, 'POST /api/flutter/events/2/resubmit');
      expect(sent.single.$2.containsKey('base_event_id'), isFalse);
      await tester.pump(const Duration(seconds: 3));
      await tester.pumpAndSettle();
    });

    testWidgets('that was refused leaves the published one', (tester) async {
      final sent = await openWith(tester, [published, edit('rejected')]);
      expect(find.text('Robotics night'), findsOneWidget);
      await send(tester);
      expect(sent.single.$1, 'POST /api/flutter/events/1/resubmit');
      expect(sent.single.$2.containsKey('base_event_id'), isFalse);
      await tester.pump(const Duration(seconds: 3));
      await tester.pumpAndSettle();
    });

    testWidgets('that was decided unseen is asked for first', (tester) async {
      await openWith(
        tester,
        [published, edit('pending')],
        served: [
          {...published, 'title': 'Robotics day, approved'},
        ],
      );
      expect(find.text('Robotics day, approved'), findsOneWidget);
    });
  });

  testWidgets('a draft of an edit is dropped once the event changed', (
    tester,
  ) async {
    EventForm form(String place) => EventForm(
      editing: EventModel.fromJson(eventJson()..['location'] = place),
    );
    final before = form('Block C');
    before.texts[EventField.title]!.text = 'Changed';
    final draft = before.draftFor(7)!;
    final same = form('Block C');
    final other = form('Block D');
    expect(same.restore(draft), isTrue);
    expect(same.texts[EventField.title]!.text, 'Changed');
    expect(other.restore(draft), isFalse);
    expect(other.isChanged, isFalse);
    for (final form in [before, same, other]) {
      form.dispose();
    }
  });

  testWidgets('a published event is taken down and then deleted', (
    tester,
  ) async {
    final event = eventJson();
    final sent = _serve([event]);
    await _mine(tester, event);
    await _tap(tester, _action(Icons.delete_outline_rounded));
    expect(find.text('Delete event?'), findsOneWidget);
    expect(sent, isEmpty);

    await _tap(tester, find.widgetWithText(FilledButton, 'Delete'));
    expect(
      [for (final (path, _) in sent) path],
      ['POST /api/flutter/events/1/cancel', 'DELETE /api/flutter/events/1'],
    );
    expect(find.byType(MyEventSheet), findsNothing);
  });

  testWidgets('a rejected event is deleted at once and is not edited', (
    tester,
  ) async {
    final event = eventJson(status: 'rejected');
    final sent = _serve([event]);
    await _mine(tester, event);
    expect(_action(Icons.edit_outlined), findsNothing);
    await _tap(tester, _action(Icons.delete_outline_rounded));
    await _tap(tester, find.widgetWithText(FilledButton, 'Delete'));
    expect(sent.single.$1, 'DELETE /api/flutter/events/1');
  });

  testWidgets('an archived event only tells', (tester) async {
    final event = eventJson(status: 'archived');
    _serve([event]);
    await _mine(tester, event);
    expect(_action(Icons.edit_outlined), findsNothing);
    expect(_action(Icons.delete_outline_rounded), findsNothing);
  });

  testWidgets('a waiting request can be changed', (tester) async {
    final event = eventJson(status: 'pending', date: campusDate(9));
    final sent = _serve([event]);
    await _mine(tester, event);
    await _tap(tester, _action(Icons.edit_outlined));
    await _type(tester, 'Name', 'Robotics day');
    await _tap(tester, _action(Icons.arrow_forward_rounded));
    await _tap(tester, _action(Icons.arrow_forward_rounded));
    await _tap(tester, _action(Icons.check_rounded));
    expect(sent.single.$1, 'POST /api/flutter/events/1/resubmit');
    expect(sent.single.$2['title'], 'Robotics day');
    await tester.pumpAndSettle(const Duration(seconds: 3));
  });

  testWidgets('a coordinator reviews, edits and deletes an own event', (
    tester,
  ) async {
    await tester.runAsync(
      () => AuthStore.save(token: 'token', role: 'admin', userId: 7),
    );
    final event = eventJson();
    _serve([event]);
    await _mine(tester, event);
    expect(_action(Icons.fact_check_outlined), findsOneWidget);
    expect(_action(Icons.edit_outlined), findsOneWidget);
    expect(_action(Icons.delete_outline_rounded), findsOneWidget);
  });

  test('a night event meets the one that starts after midnight', () async {
    final event = eventJson(date: campusDate(9))
      ..['event_time'] = '00:30'
      ..['event_end_time'] = '03:00';
    useFakeHttp(eventsRoute([event]));
    final form = EventForm(day: dayAfter(campusToday(), 8));
    addTearDown(form.dispose);
    await form.loadOthers();
    form.texts[EventField.place]!.text = 'Block C';
    form
      ..setStart(22 * 60)
      ..setEnd(60);
    expect(form.problem(1), contains('Robotics night'));
    form.setEnd(30);
    expect(form.problem(1), isNull);
    form.setEnd(7 * 60);
    expect(form.problem(1), contains('06:00'));
  });

  test('the end follows the start only when it has to', () {
    final form = EventForm()
      ..openStart()
      ..setStart(18 * 60);
    expect(form.end, 19 * 60);
    form
      ..setEnd(20 * 60)
      ..openStart()
      ..setStart(23 * 60 + 30);
    expect(form.end, 30);
    expect(form.isOvernight, isTrue);
    form.setStart(17 * 60);
    expect(form.end, 20 * 60);
    form.dispose();
  });
}
