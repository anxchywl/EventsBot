import 'dart:convert';

import 'package:events_feature/core/auth_store.dart';
import 'package:events_feature/core/cache_store.dart';
import 'package:events_feature/core/exceptions.dart';
import 'package:events_feature/features/events/event_sheet.dart';
import 'package:events_feature/features/events/moderation_screen.dart';
import 'package:events_feature/l10n/events_formats.dart';
import 'package:events_feature/l10n/events_strings.dart';
import 'package:events_feature/models/event_model.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;

import 'events_test_support.dart';

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  setUp(() async {
    await setUpEvents();
    await AuthStore.save(token: 'admin-token', role: 'admin', userId: 7);
  });

  tearDown(() async {
    EventsL10n.current = lookupEventsLocalizations(const Locale('en'));
    await AuthStore.clear();
  });

  Future<ApiException> refuse(Object body, int status) async {
    useFakeHttp((_) async => jsonResponse(body, status));
    try {
      await EventCache.instance.updateStatus(1, 'approved', null);
    } on ApiException catch (error) {
      return error;
    }
    fail('the refusal did not arrive');
  }

  test('a refusal is worded by the app in its own language', () async {
    EventsL10n.current = lookupEventsLocalizations(const Locale('ru'));
    final taken = await refuse({
      'detail': 'Place taken',
      'code': 'place_taken',
    }, 409);
    expect(taken, isA<ConflictException>());
    expect(taken.message, 'В это время там другое событие.');
    expect(taken.code, 'place_taken');

    final unknown = await refuse({'detail': 'New reason', 'code': 'new'}, 409);
    expect(unknown.message, 'Что-то пошло не так');
    expect((await refuse('Too Large', 413)).message, contains('Обложка'));
  });

  test('categories have names in every language', () {
    expect(categoryTitle('Career'), 'Career');
    EventsL10n.current = lookupEventsLocalizations(const Locale('kk'));
    expect(categoryTitle('Career'), 'Мансап');
    expect(categoryTitle('Robotics'), 'Robotics');
  });

  test('a list without the notes does not take them away', () async {
    final whole = {
      ...eventJson(status: 'pending'),
      'moderation_note': 'Bring a permit',
      'it_equipment': 'Projector',
      'version': 'v1',
    };
    useFakeHttp(eventsRoute([whole]));
    await EventCache.instance.event(1);
    useFakeHttp(eventsRoute([eventJson(title: 'Renamed')]));
    await EventCache.instance.approved(force: true);

    final event = EventCache.instance.peekEvent(1)!;
    expect(event.title, 'Renamed');
    expect(event.moderationNote, 'Bring a permit');
    expect(event.itEquipment, 'Projector');
    expect(event.version, 'v1');

    final saved = EventModel.fromJson(event.toJson());
    expect(saved.isWhole, isTrue);
    expect(
      EventModel.fromJson(EventModel.fromJson(eventJson()).toJson()).isWhole,
      isFalse,
    );
  });

  testWidgets('a decision names the state it was made about', (tester) async {
    tester.view
      ..devicePixelRatio = 1
      ..physicalSize = const Size(400, 1000);
    addTearDown(tester.view.reset);
    var version = 'v1';
    var title = 'Robotics night';
    Map<String, dynamic> waiting() => {
      ...eventJson(status: 'pending', title: title),
      'moderation_note': null,
      'version': version,
    };
    http.Request? sent;
    useFakeHttp((request) async {
      if (request.method != 'PATCH') return jsonResponse(waiting());
      sent = request;
      version = 'v2';
      title = 'Robotics day';
      return jsonResponse({
        'detail': 'changed',
        'code': 'changed_meanwhile',
      }, 409);
    });
    await tester.pumpWidget(
      eventsTestApp(ModerationScreen(event: EventModel.fromJson(waiting()))),
    );
    await settle(tester);
    await tester.tap(find.text('Approve'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Continue'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Approve').last);
    await tester.pumpAndSettle();

    expect(jsonDecode(sent!.body), containsPair('seen_version', 'v1'));
    expect(
      find.text('It has changed meanwhile. Look at it again.'),
      findsOneWidget,
    );
    expect(find.text('Robotics day'), findsOneWidget);
  });

  testWidgets('looks and registrations are counted, a failure stays quiet', (
    tester,
  ) async {
    final event = {...eventJson(), 'registration_url': 'https://nu.kz/form'};
    final base = eventsRoute([event]);
    final client = useFakeHttp(
      (request) async => request.method == 'POST'
          ? jsonResponse({'detail': 'Not Found'}, 404)
          : base(request),
    );
    final opened = <Uri>[];
    await tester.pumpWidget(
      eventsTestApp(
        Scaffold(
          body: EventSheet(
            event: EventModel.fromJson(event),
            openLink: (url) async {
              opened.add(url);
              return true;
            },
          ),
        ),
      ),
    );
    await settle(tester);
    expect(client.count('/api/flutter/events/1/opened'), 1);
    await tester.tap(find.text('Register'));
    await tester.pumpAndSettle();
    expect(client.count('/api/flutter/events/1/register'), 1);
    expect(opened, [Uri.parse('https://nu.kz/form')]);
  });
}
