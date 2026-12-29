import 'dart:convert';

import 'package:events_feature/events_host.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';

void main() {
  final refreshed = <bool>[];

  TelegramAccount account(
    Future<http.Response> Function(http.Request) answer, {
    bool renews = true,
  }) => TelegramAccount(
    baseUrl: Uri.parse('https://events.test/'),
    session: EventsHostSession(
      idToken: ({forceRefresh = false}) async {
        refreshed.add(forceRefresh);
        return 'token';
      },
      accountId: 'uid',
      onSessionExpired: () async => renews,
    ),
    client: MockClient(answer),
  );

  setUp(refreshed.clear);

  test('the state names the telegram account', () async {
    final state = await account((request) async {
      expect('${request.url}', 'https://events.test/api/flutter/auth/session');
      expect(request.headers['Authorization'], 'Bearer token');
      return http.Response(
        jsonEncode({'telegram_linked': true, 'telegram_name': '@alice'}),
        200,
      );
    }).state();

    expect((state.isLinked, state.name), (true, '@alice'));
  });

  test('a refused token is renewed once', () async {
    var calls = 0;
    final states = account(
      (_) async => ++calls == 1
          ? http.Response('{"detail":"no"}', 401)
          : http.Response('{"telegram_linked":false}', 200),
    );

    expect((await states.state()).isLinked, isFalse);
    expect(refreshed, [false, true]);
  });

  test('an old offer is not found, a taken one is a conflict', () async {
    await expectLater(
      account((_) async => http.Response('{"detail":"no"}', 404)).offer('a'),
      throwsA(isA<NotFoundException>()),
    );
    await expectLater(
      account(
        (_) async =>
            http.Response('{"detail":"no","code":"telegram_taken"}', 409),
      ).accept('a'),
      throwsA(
        isA<ConflictException>().having(
          (e) => e.code,
          'code',
          'telegram_taken',
        ),
      ),
    );
  });

  test('a page of a network login is no answer', () async {
    await expectLater(
      account((_) async => http.Response('<html>', 200)).state(),
      throwsA(isA<ApiException>()),
    );
  });
}
