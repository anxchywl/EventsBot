import 'dart:convert';

import 'package:events_feature/app.dart';
import 'package:events_feature/core/api_client.dart';
import 'package:events_feature/core/auth_store.dart';
import 'package:events_feature/core/cache_store.dart';
import 'package:events_feature/core/constants.dart';
import 'package:events_feature/core/exceptions.dart';
import 'package:firebase_core_platform_interface/firebase_core_platform_interface.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:shared_preferences/shared_preferences.dart';

import 'fake_host.dart';

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  late List<String?> bearers;

  setUp(() async {
    SharedPreferences.setMockInitialValues({});
    await AuthStore.init();
    await CacheStore.init();
    EventsApi.baseUrl = 'http://events.test';
    bearers = [];
  });

  tearDown(() async {
    setApiClientForTesting(http.Client());
    await AuthStore.clear();
  });

  void respondWith(List<int> statuses) {
    var call = 0;
    setApiClientForTesting(
      MockClient((request) async {
        bearers.add(request.headers['authorization']);
        final status = statuses[call < statuses.length ? call : 0];
        call++;
        if (status == 401) {
          return http.Response(jsonEncode({'detail': 'Expired'}), 401);
        }
        return http.Response(
          request.url.path == '/api/flutter/events/cover'
              ? jsonEncode({'cover_ref': 'cover-1'})
              : '[]',
          status,
        );
      }),
    );
  }

  test('every request awaits a fresh id token as its bearer', () async {
    final host = FakeHost(tokens: ['first', 'second']);
    AuthStore.useHost(host.session);
    respondWith([200]);

    await fetchCategories();
    await fetchCategories();

    expect(host.tokenCalls, 2);
    expect(bearers, ['Bearer first', 'Bearer second']);
    expect(AuthStore.token, isNull);
  });

  test(
    'a refreshed session resends the request once with a new token',
    () async {
      final host = FakeHost(tokens: ['stale', 'fresh'], refreshResult: true);
      AuthStore.useHost(host.session);
      respondWith([401, 200]);

      await fetchCategories();

      expect(bearers, ['Bearer stale', 'Bearer fresh']);
      expect(host.expiryCalls, 1);
    },
  );

  test(
    'a host that cannot refresh gets one request and the expired path',
    () async {
      final host = FakeHost(refreshResult: false);
      AuthStore.useHost(host.session);
      final expiries = AuthStore.sessionExpiryChanges.value;
      respondWith([401]);

      await expectLater(
        fetchCategories(),
        throwsA(isA<UnauthorizedException>()),
      );

      expect(bearers, hasLength(1));
      expect(host.expiryCalls, 1);
      expect(AuthStore.sessionExpiryChanges.value, expiries + 1);
    },
  );

  test('a second 401 is not retried again', () async {
    final host = FakeHost(tokens: ['stale', 'fresh'], refreshResult: true);
    AuthStore.useHost(host.session);
    final expiries = AuthStore.sessionExpiryChanges.value;
    respondWith([401, 401]);

    await expectLater(fetchCategories(), throwsA(isA<UnauthorizedException>()));

    expect(bearers, ['Bearer stale', 'Bearer fresh']);
    expect(host.expiryCalls, 1);
    expect(AuthStore.sessionExpiryChanges.value, expiries + 1);
  });

  test('a non-network token error propagates unchanged', () async {
    final failure = FirebaseException(
      plugin: 'firebase_auth',
      code: 'user-token-expired',
    );
    AuthStore.useHost(
      EventsHostSession(
        accountId: 'uid-1',
        idToken: ({bool forceRefresh = false}) async => throw failure,
        onSessionExpired: () async => throw StateError('unexpected refresh'),
      ),
    );
    respondWith([200]);

    await expectLater(fetchCategories(), throwsA(same(failure)));
    expect(bearers, isEmpty);
  });

  test('a cover upload is resent with the refreshed token', () async {
    final host = FakeHost(tokens: ['stale', 'fresh'], refreshResult: true);
    AuthStore.useHost(host.session);
    respondWith([401, 200]);

    final ref = await uploadCover(bytes: [1, 2, 3], filename: 'cover.png');

    expect(ref, 'cover-1');
    expect(bearers, ['Bearer stale', 'Bearer fresh']);
  });

  test('an account switch during the refresh is never retried', () async {
    final next = FakeHost(accountId: 'uid-2', tokens: ['b-token']);
    var refreshes = 0;
    AuthStore.useHost(
      EventsHostSession(
        accountId: 'uid-1',
        idToken: ({bool forceRefresh = false}) async => 'a-token',
        onSessionExpired: () async {
          refreshes++;
          AuthStore.useHost(next.session);
          return true;
        },
      ),
    );
    final expiries = AuthStore.sessionExpiryChanges.value;
    respondWith([401, 200]);

    await expectLater(fetchCategories(), throwsA(isA<UnauthorizedException>()));

    expect(refreshes, 1);
    expect(bearers, ['Bearer a-token']);
    expect(next.tokenCalls, 0);
    expect(AuthStore.sessionExpiryChanges.value, expiries);
  });

  test('a request without a base url fails before it is sent', () async {
    AuthStore.useHost(FakeHost().session);
    EventsApi.baseUrl = '';
    respondWith([200]);

    await expectLater(fetchCategories(), throwsStateError);

    expect(bearers, isEmpty);
  });
}
