import 'dart:io';

import 'package:events_feature/core/auth_store.dart';
import 'package:events_feature/core/event_draft_store.dart';
import 'package:events_feature/features/submit/event_draft_keeper.dart';
import 'package:events_feature/features/submit/event_form.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:intl/date_symbol_data_local.dart';

import 'events_test_support.dart';

const _channel = MethodChannel('plugins.flutter.io/path_provider');
final _picture = Uint8List.fromList([0xFF, 0xD8, 0xFF, 1, 2, 3]);

void main() {
  final binding = TestWidgetsFlutterBinding.ensureInitialized();
  late Directory support;

  setUp(() async {
    await setUpEvents();
    await initializeDateFormatting('en');
    await AuthStore.save(token: 'token', role: 'user', userId: 7);
    support = await Directory.systemTemp.createTemp('events');
    binding.defaultBinaryMessenger.setMockMethodCallHandler(
      _channel,
      (_) async => support.path,
    );
  });

  tearDown(() async {
    binding.defaultBinaryMessenger.setMockMethodCallHandler(_channel, null);
    await support.delete(recursive: true);
    await AuthStore.clear();
  });

  List<File> files() =>
      support.listSync(recursive: true).whereType<File>().toList();

  Future<void> until(bool Function() isDone) async {
    for (var i = 0; i < 200 && !isDone(); i++) {
      await Future<void>.delayed(const Duration(milliseconds: 10));
    }
    expect(isDone(), isTrue);
  }

  test('a form left with a picture has it again', () async {
    var uploads = 0;
    useFakeHttp((_) async => jsonResponse({'cover_ref': 'ref-${++uploads}'}));
    final left = EventForm();
    final keeper = EventDraftKeeper(left);
    await keeper.restore();
    await left.cover.restore(_picture);
    expect(left.isChanged, isTrue);
    keeper.dispose();
    left.dispose();
    while (await EventDraftStore.load(7) == null) {
      await Future<void>.delayed(const Duration(milliseconds: 10));
    }
    expect(files(), hasLength(1));

    final opened = EventForm();
    final second = EventDraftKeeper(opened);
    expect(await second.restore(), isTrue);
    expect(opened.cover.bytes, _picture);
    await until(() => opened.cover.ref == 'ref-2');

    second.finish();
    await until(() => files().isEmpty);
    expect(await EventDraftStore.load(7), isNull);
    second.dispose();
    opened.dispose();
  });

  test('a picture the server lost is sent again with the event', () async {
    var uploads = 0;
    final refs = <String>[];
    final base = eventsRoute([]);
    useFakeHttp((request) async {
      if (request.url.path.endsWith('/cover')) {
        return jsonResponse({'cover_ref': 'ref-${++uploads}'});
      }
      if (request.method == 'GET') return base(request);
      final ref = RegExp('ref-[0-9]').firstMatch(request.body)![0]!;
      refs.add(ref);
      return ref == 'ref-1'
          ? jsonResponse({'detail': 'gone', 'code': 'cover_expired'}, 422)
          : jsonResponse(eventJson(id: 9, status: 'pending'));
    });
    final form = EventForm(day: DateTime(2099, 5))
      ..setStart(600)
      ..setEnd(660);
    await form.cover.restore(_picture);
    await form.send();
    expect(refs, ['ref-1', 'ref-2']);
    form.dispose();
  });
}
